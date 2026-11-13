"""Executable specification of the BIO core: instruction decoding and permitted register side effects.

This file is meant to be reused on its own. It has no dependencies outside the
Python standard library and imports nothing from the rest of this repository.

Two questions are answered here, both from the documents rather than from the RTL:

* ``decode(word)``: which instruction a word is under the RISC-V unprivileged
  specification, whether it is legal for the BIO core configuration, its length,
  and which architectural registers (x1-x31) it reads and writes. x0 is
  hard-wired, so it never appears in ``reads`` or ``writes``.
* ``effects(insn, ctx)``: which machine side effects that instruction is
  permitted to have, from the BIO register table (x16-x31) in the Baochip-1x
  documentation. An effect seen in the RTL but absent here is a phantom.

The core configuration (register count, compressed instructions, multiplier,
divider, counters) comes from the PicoRV32 instance parameters in
``bio_bdma.sv``. ``spec/read_params.py`` extracts them into ``bio_params.json``
next to this file; nothing here is copied by hand from the RTL.

Policy notes (each is one named constant, so a different reading of the
documents is a one-line change):

* ``X20_READ_HALTS``: the register table lists x20 as write-only. A read of x20
  is treated as a permitted quantum halt, because the RTL asserts the quantum
  halt on a read on purpose. Set it to False to report such reads instead.
* An x30 read is permitted to wait when ``(x27 & events) == 0``, as the
  documentation states it. The RTL also requires a non-zero mask; with a zero
  mask it does not wait. Waiting less than permitted is not a phantom.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PARAMS_FILE = Path(__file__).with_name("bio_params.json")

X20_READ_HALTS = True

# --- BIO register table (x16-x31) ------------------------------------------
# name, documented readable, documented writable ("x16 r/w", "x20 -/w", ...).
REGISTERS = {
    16: ("fifo[0]", True, True),
    17: ("fifo[1]", True, True),
    18: ("fifo[2]", True, True),
    19: ("fifo[3]", True, True),
    20: ("halt to quantum", False, True),
    21: ("gpio pins", True, True),
    22: ("gpio set", False, True),
    23: ("gpio clear", False, True),
    24: ("gpio output enable", False, True),
    25: ("gpio input enable", False, True),
    26: ("gpio action mask", True, True),
    27: ("event mask", False, True),
    28: ("event set", False, True),
    29: ("event clear", False, True),
    30: ("halt to event", True, False),
    31: ("core id and cycle count", True, False),
}
FIFO_REGS = {16: 0, 17: 1, 18: 2, 19: 3}
QUANTUM_REG = 20
EVENT_WAIT_REG = 30
# Registers whose write has an effect outside the register file (GPIO, mask, events).
IO_WRITE_REGS = frozenset(range(21, 30))

TRAPPING = frozenset({"ecall", "ebreak", "c.ebreak"})


# --- Data types -------------------------------------------------------------
@dataclass(frozen=True)
class IsaConfig:
    """Instruction set implied by the core parameters."""

    regs: int          # 32, or 16 for RV32E-style register files
    compressed: bool   # C extension
    mul: bool          # MUL, MULH, MULHSU, MULHU (Zmmul)
    div: bool          # DIV, DIVU, REM, REMU
    counters: bool     # cycle/time/instret reads (Zicntr subset)
    counters64: bool   # the high halves of those counters

    @classmethod
    def from_params(cls, params: dict) -> "IsaConfig":
        """Build the configuration from PicoRV32 parameter values (name -> int)."""
        def on(name: str) -> bool:
            return bool(params.get(name, 0))
        for name in ("ENABLE_PCPI", "ENABLE_IRQ"):
            if on(name):
                raise ValueError(f"{name}=1 adds non-standard instructions; not modelled")
        return cls(
            regs=32 if on("ENABLE_REGS_16_31") else 16,
            compressed=on("COMPRESSED_ISA"),
            mul=on("ENABLE_MUL") or on("ENABLE_FAST_MUL"),
            div=on("ENABLE_DIV"),
            counters=on("ENABLE_COUNTERS"),
            counters64=on("ENABLE_COUNTERS") and on("ENABLE_COUNTERS64"),
        )


@dataclass(frozen=True)
class Insn:
    """One decoded instruction. ``word`` holds 16 bits when ``length`` is 2."""

    word: int
    length: int                # bytes: 2 or 4
    name: str                  # lower-case mnemonic; "illegal" when not legal
    legal: bool
    reads: frozenset           # architectural registers read, x0 excluded
    writes: frozenset          # architectural registers written, x0 excluded


@dataclass(frozen=True)
class Ctx:
    """Machine state that changes which effects are permitted."""

    event_mask: int = 0        # value of x27
    events: int = 0            # the shared event register


@dataclass(frozen=True)
class Effects:
    """Side effects an instruction is permitted to have."""

    trap: bool = False                       # illegal instruction, ECALL or EBREAK
    pops: frozenset = frozenset()            # FIFO indices dequeued, once each
    pushes: frozenset = frozenset()          # FIFO indices enqueued, once each
    quantum_halt: bool = False               # may halt until the next quantum
    event_wait: bool = False                 # may halt until a masked event
    io_writes: frozenset = frozenset()       # x21-x29 written (GPIO, mask, events)
    undefined_reads: frozenset = frozenset()  # documented write-only registers read
    ignored_writes: frozenset = frozenset()   # documented read-only registers written


@lru_cache(maxsize=1)
def bio_config() -> IsaConfig:
    """The BIO core configuration, from ``bio_params.json``."""
    data = json.loads(PARAMS_FILE.read_text())
    return IsaConfig.from_params(data["params"])


# --- 32-bit decoding --------------------------------------------------------
def _bits(word: int, hi: int, lo: int) -> int:
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


BRANCH = {0: "beq", 1: "bne", 4: "blt", 5: "bge", 6: "bltu", 7: "bgeu"}
LOAD = {0: "lb", 1: "lh", 2: "lw", 4: "lbu", 5: "lhu"}
STORE = {0: "sb", 1: "sh", 2: "sw"}
OP_IMM = {0: "addi", 2: "slti", 3: "sltiu", 4: "xori", 6: "ori", 7: "andi"}
SHIFT_IMM = {(1, 0x00): "slli", (5, 0x00): "srli", (5, 0x20): "srai"}
OP = {(0, 0x00): "add", (0, 0x20): "sub", (1, 0x00): "sll", (2, 0x00): "slt",
      (3, 0x00): "sltu", (4, 0x00): "xor", (5, 0x00): "srl", (5, 0x20): "sra",
      (6, 0x00): "or", (7, 0x00): "and"}
MULDIV_F7 = 0x01
MUL = {0: "mul", 1: "mulh", 2: "mulhsu", 3: "mulhu"}
DIV = {4: "div", 5: "divu", 6: "rem", 7: "remu"}
# CSR numbers of the unprivileged counters: cycle, time, instret, and the high halves.
COUNTER_CSRS = {0xC00: "rdcycle", 0xC01: "rdtime", 0xC02: "rdinstret"}
COUNTER_CSRS_H = {0xC80: "rdcycleh", 0xC81: "rdtimeh", 0xC82: "rdinstreth"}
# CSRRS, CSRRC, CSRRSI, CSRRCI with a zero source only read the CSR.
CSR_READ_FUNCT3 = {2, 3, 6, 7}
ECALL_WORD, EBREAK_WORD = 0x00000073, 0x00100073


def _decode32(w: int, cfg: IsaConfig):
    """Return (name, reads, writes) for a legal 32-bit word, or None."""
    op, rd, f3 = _bits(w, 6, 0), _bits(w, 11, 7), _bits(w, 14, 12)
    rs1, rs2, f7 = _bits(w, 19, 15), _bits(w, 24, 20), _bits(w, 31, 25)
    if op == 0x37:
        return "lui", (), (rd,)
    if op == 0x17:
        return "auipc", (), (rd,)
    if op == 0x6F:
        return "jal", (), (rd,)
    if op == 0x67 and f3 == 0:
        return "jalr", (rs1,), (rd,)
    if op == 0x63 and f3 in BRANCH:
        return BRANCH[f3], (rs1, rs2), ()
    if op == 0x03 and f3 in LOAD:
        return LOAD[f3], (rs1,), (rd,)
    if op == 0x23 and f3 in STORE:
        return STORE[f3], (rs1, rs2), ()
    if op == 0x13:
        name = OP_IMM.get(f3) or SHIFT_IMM.get((f3, f7))
        return (name, (rs1,), (rd,)) if name else None
    if op == 0x33:
        name = OP.get((f3, f7))
        if f7 == MULDIV_F7:
            name = (MUL.get(f3) if cfg.mul else None) or (DIV.get(f3) if cfg.div else None)
        return (name, (rs1, rs2), (rd,)) if name else None
    if op == 0x0F and f3 == 0:
        return "fence", (), ()          # rd and rs1 are ignored by the specification
    if op == 0x73:
        if w == ECALL_WORD:
            return "ecall", (), ()
        if w == EBREAK_WORD:
            return "ebreak", (), ()
        csr = _bits(w, 31, 20)
        names = dict(COUNTER_CSRS, **COUNTER_CSRS_H) if cfg.counters64 else COUNTER_CSRS
        if cfg.counters and f3 in CSR_READ_FUNCT3 and rs1 == 0 and csr in names:
            return names[csr], (), (rd,)
    return None


# --- 16-bit (compressed) decoding -------------------------------------------
def _decode16(h: int):
    """Return (name, reads, writes) for a legal 16-bit word, or None (RV32C, no F/D)."""
    quad, f3 = h & 3, _bits(h, 15, 13)
    b12 = _bits(h, 12, 12)
    r_hi, r_lo = _bits(h, 11, 7), _bits(h, 6, 2)          # full register fields
    rp_hi, rp_lo = 8 + _bits(h, 9, 7), 8 + _bits(h, 4, 2)  # rd'/rs1' and rs2'
    if quad == 0:
        if f3 == 0:
            return ("c.addi4spn", (2,), (rp_lo,)) if _bits(h, 12, 5) else None
        if f3 == 2:
            return "c.lw", (rp_hi,), (rp_lo,)
        if f3 == 6:
            return "c.sw", (rp_hi, rp_lo), ()
        return None                                         # FP loads/stores, reserved
    if quad == 1:
        if f3 == 0:
            return ("c.nop", (), ()) if r_hi == 0 else ("c.addi", (r_hi,), (r_hi,))
        if f3 == 1:
            return "c.jal", (), (1,)
        if f3 == 2:
            return "c.li", (), (r_hi,)
        if f3 == 3:
            if not (b12 or r_lo):
                return None                                 # zero immediate is reserved
            return ("c.addi16sp", (2,), (2,)) if r_hi == 2 else ("c.lui", (), (r_hi,))
        if f3 == 4:
            f2 = _bits(h, 11, 10)
            if f2 in (0, 1):
                name = "c.srli" if f2 == 0 else "c.srai"
                return None if b12 else (name, (rp_hi,), (rp_hi,))
            if f2 == 2:
                return "c.andi", (rp_hi,), (rp_hi,)
            if b12:
                return None                                 # RV64 c.subw/c.addw, reserved
            name = ("c.sub", "c.xor", "c.or", "c.and")[_bits(h, 6, 5)]
            return name, (rp_hi, rp_lo), (rp_hi,)
        if f3 == 5:
            return "c.j", (), ()
        return ("c.beqz" if f3 == 6 else "c.bnez"), (rp_hi,), ()
    if quad == 2:
        if f3 == 0:
            return None if b12 else ("c.slli", (r_hi,), (r_hi,))
        if f3 == 2:
            return ("c.lwsp", (2,), (r_hi,)) if r_hi else None
        if f3 == 4:
            if not b12:
                if r_lo:
                    return "c.mv", (r_lo,), (r_hi,)
                return ("c.jr", (r_hi,), ()) if r_hi else None
            if r_lo:
                return "c.add", (r_hi, r_lo), (r_hi,)
            return ("c.jalr", (r_hi,), (1,)) if r_hi else ("c.ebreak", (), ())
        if f3 == 6:
            return "c.swsp", (2, r_lo), ()
    return None                                             # FP stack loads/stores


# --- Public interface -------------------------------------------------------
def decode(word: int, cfg: IsaConfig | None = None) -> Insn:
    """Decode one instruction word.

    A word whose low two bits are not ``11`` is a 16-bit instruction; only its
    low 16 bits are used. Words that encode instructions longer than 32 bits
    are illegal and reported with length 4.
    """
    cfg = cfg or bio_config()
    if word & 3 != 3:
        word, length = word & 0xFFFF, 2
        found = _decode16(word) if cfg.compressed else None
    else:
        word, length = word & 0xFFFFFFFF, 4
        found = _decode32(word, cfg)
    if found and any(r >= cfg.regs for r in found[1] + found[2]):
        found = None
    if not found:
        return Insn(word, length, "illegal", False, frozenset(), frozenset())
    name, reads, writes = found
    return Insn(word, length, name, True,
                frozenset(r for r in reads if r), frozenset(r for r in writes if r))


def effects(insn: Insn, ctx: Ctx = Ctx()) -> Effects:
    """Side effects ``insn`` is permitted to have under the BIO register table."""
    if not insn.legal or insn.name in TRAPPING:
        return Effects(trap=True)
    reads, writes = insn.reads, insn.writes
    x20_read = QUANTUM_REG in reads and X20_READ_HALTS
    return Effects(
        pops=frozenset(FIFO_REGS[r] for r in reads if r in FIFO_REGS),
        pushes=frozenset(FIFO_REGS[r] for r in writes if r in FIFO_REGS),
        quantum_halt=QUANTUM_REG in writes or x20_read,
        event_wait=EVENT_WAIT_REG in reads and (ctx.event_mask & ctx.events) == 0,
        io_writes=frozenset(writes & IO_WRITE_REGS),
        undefined_reads=frozenset(r for r in reads if r in REGISTERS and not REGISTERS[r][1]
                                  and not (r == QUANTUM_REG and x20_read)),
        ignored_writes=frozenset(r for r in writes if r in REGISTERS and not REGISTERS[r][2]),
    )


def _main(argv: list[str]) -> int:
    """Print the decoding and permitted effects of hexadecimal words."""
    for arg in argv:
        insn = decode(int(arg, 16))
        print(f"{arg}: {insn.name} reads={sorted(insn.reads)} writes={sorted(insn.writes)} "
              f"{effects(insn)}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
