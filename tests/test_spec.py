"""Tests for spec/bio_spec.py and spec/read_params.py. Run: python3 -m unittest discover -s tests

Every instruction word below was checked against `riscv64-linux-gnu-objdump -m riscv:rv32
-M no-aliases,numeric` from the firmware toolchain image (demo/stuck/Dockerfile); the
comment after each word is that disassembly.
"""
from __future__ import annotations

import contextlib
import io
import re
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "spec"))
import bio_spec  # noqa: E402
import read_params  # noqa: E402
from bio_spec import Ctx, Effects, IsaConfig, decode, effects  # noqa: E402

SPEC_CFG = tomllib.loads((REPO / "config/spec.toml").read_text())

# word: (name, reads, writes)
VECTORS = {
    0x00100293: ("addi", set(), {5}),            # addi x5,x0,1
    0x00028C13: ("addi", {5}, {24}),             # addi x24,x5,0
    0x00028B13: ("addi", {5}, {22}),             # addi x22,x5,0
    0x00000B93: ("addi", set(), {23}),           # addi x23,x0,0
    0x0000006F: ("jal", set(), set()),           # jal x0,0
    0x00008337: ("lui", set(), {6}),             # lui x6,0x8
    0x00000A13: ("addi", set(), {20}),           # addi x20,x0,0
    0x01400337: ("lui", set(), {6}),             # lui x6,0x1400 (rs2 field 20)
    0x000A0337: ("lui", set(), {6}),             # lui x6,0xa0 (rs1 field 20)
    0x000A0317: ("auipc", set(), {6}),           # auipc x6,0xa0
    0x00008317: ("auipc", set(), {6}),           # auipc x6,0x8
    0x00080337: ("lui", set(), {6}),             # lui x6,0x80 (rs1 field 16)
    0x044E: ("c.slli", {8}, {8}),                # c.slli x8,0x13
    0x0452: ("c.slli", {8}, {8}),                # c.slli x8,0x14
    0x0001: ("c.nop", set(), set()),             # c.addi x0,0
    0x00028D93: ("addi", {5}, {27}),             # addi x27,x5,0
    0x000F0337: ("lui", set(), {6}),             # lui x6,0xf0 (rs1 field 30)
    0x000A0793: ("addi", {20}, {15}),            # addi x15,x20,0
    0x00080793: ("addi", {16}, {15}),            # addi x15,x16,0
    0x00042503: ("lw", {8}, {10}),               # lw x10,0(x8)
    0x00A8A023: ("sw", {10, 17}, set()),         # sw x10,0(x17)
    0x000F2783: ("lw", {30}, {15}),              # lw x15,0(x30)
    0x00400B13: ("addi", set(), {22}),           # addi x22,x0,4
    0x008A0A33: ("add", {8, 20}, {20}),          # add x20,x20,x8
    0x02C58533: ("mul", {11, 12}, {10}),         # mul x10,x11,x12
    0x00000073: ("ecall", set(), set()),         # ecall
    0x00100073: ("ebreak", set(), set()),        # ebreak
    0x0FF0000F: ("fence", set(), set()),         # fence iorw,iorw
    0x40C5D513: ("srai", {11}, {10}),            # srai x10,x11,0xc
    0x4502: ("c.lwsp", {2}, {10}),               # c.lwsp x10,0(x2)
    0xC02A: ("c.swsp", {2, 10}, set()),          # c.swsp x10,0(x2)
    0x8082: ("c.jr", {1}, set()),                # c.jr x1
    0x9302: ("c.jalr", {6}, {1}),                # c.jalr x6
    0x952E: ("c.add", {10, 11}, {10}),           # c.add x10,x11
    0x85C2: ("c.mv", {16}, {11}),                # c.mv x11,x16
    0x6785: ("c.lui", set(), {15}),              # c.lui x15,0x1
    0x6141: ("c.addi16sp", {2}, {2}),            # c.addi16sp x2,16
    0x900A: ("c.add", {2}, set()),               # c.add x0,x2 (hint)
    0x8455: ("c.srai", {8}, {8}),                # c.srai x8,0x15
    0x9002: ("c.ebreak", set(), set()),          # c.ebreak
    0x2005: ("c.jal", set(), {1}),               # c.jal
    0xC111: ("c.beqz", {10}, set()),             # c.beqz x10
}
ILLEGAL = {
    0x02C5C533: 4,   # div x10,x11,x12: no divider in this configuration
    0xC0002573: 4,   # csrrs x10,cycle,x0: counters disabled
    0x0000100F: 4,   # fence.i: not part of the configuration
    0x02C5D013: 4,   # srli with shamt[5] set: RV64 only
    0x00000000: 2,   # c.unimp
    0xFFFFFFFF: 4,   # encodings longer than 32 bits
    0x6000: 2,       # c.flw: no floating point
    0x9C4D: 2,       # c.subw: RV64 only
    0x9455: 2,       # c.srai with shamt[5] set: RV64 only
}

# One row per register of the BIO register table: the permitted effect of a read
# (`addi x5,xN,0`) and of a write (`addi xN,x0,0`). Written out, not derived from
# the table in bio_spec.py, so a change there shows up here.
READ_ROWS = {
    16: Effects(pops=frozenset({0})), 17: Effects(pops=frozenset({1})),
    18: Effects(pops=frozenset({2})), 19: Effects(pops=frozenset({3})),
    20: Effects(quantum_halt=True), 21: Effects(),
    **{n: Effects(undefined_reads=frozenset({n})) for n in (22, 23, 24, 25, 27, 28, 29)},
    26: Effects(), 30: Effects(event_wait=True), 31: Effects(),
}
WRITE_ROWS = {
    16: Effects(pushes=frozenset({0})), 17: Effects(pushes=frozenset({1})),
    18: Effects(pushes=frozenset({2})), 19: Effects(pushes=frozenset({3})),
    20: Effects(quantum_halt=True),
    **{n: Effects(io_writes=frozenset({n})) for n in range(21, 30)},
    30: Effects(ignored_writes=frozenset({30})), 31: Effects(ignored_writes=frozenset({31})),
}


def read_word(n: int) -> int:
    return (n << 15) | (5 << 7) | 0x13


def write_word(n: int) -> int:
    return (n << 7) | 0x13


class DecodeTest(unittest.TestCase):
    def test_vectors(self):
        self.assertGreaterEqual(len(VECTORS) + len(ILLEGAL), 40)
        for word, (name, reads, writes) in VECTORS.items():
            with self.subTest(word=f"{word:08x}"):
                insn = decode(word)
                self.assertTrue(insn.legal)
                self.assertEqual((insn.name, set(insn.reads), set(insn.writes)),
                                 (name, reads, writes))
                self.assertEqual(insn.length, 4 if word & 3 == 3 else 2)

    def test_illegal(self):
        for word, length in ILLEGAL.items():
            with self.subTest(word=f"{word:08x}"):
                insn = decode(word)
                self.assertFalse(insn.legal)
                self.assertEqual(insn.length, length)
                self.assertEqual(effects(insn), Effects(trap=True))

    def test_compressed_uses_low_half_only(self):
        self.assertEqual(decode(0xABCD0452).word, 0x0452)
        self.assertEqual(decode(0xABCD0452).name, "c.slli")

    def test_config_from_params(self):
        cfg = bio_spec.bio_config()
        self.assertEqual((cfg.regs, cfg.compressed, cfg.mul, cfg.div, cfg.counters),
                         (32, True, True, False, False))
        with self.assertRaises(ValueError):
            IsaConfig.from_params({"ENABLE_IRQ": 1})

    def test_sixteen_register_file(self):
        cfg = IsaConfig(regs=16, compressed=True, mul=False, div=True,
                        counters=True, counters64=False)
        self.assertFalse(decode(0x00000A13, cfg).legal)     # addi x20,x0,0
        self.assertTrue(decode(0x00100293, cfg).legal)      # addi x5,x0,1
        self.assertFalse(decode(0x85C2, cfg).legal)         # c.mv x11,x16
        self.assertFalse(decode(0x02C58533, cfg).legal)     # mul: no multiplier
        self.assertEqual(decode(0x02C5C533, cfg).name, "div")
        self.assertEqual(decode(0xC0002573, cfg).name, "rdcycle")
        self.assertFalse(decode(0xC8002573, cfg).legal)     # rdcycleh needs counters64
        self.assertFalse(decode(0x0452, IsaConfig(32, False, True, False, False, False)).legal)

    def test_counters64_adds_high_halves(self):
        # Regression: merging the two CSR tables raised TypeError when counters64 was set.
        cfg = IsaConfig(regs=32, compressed=True, mul=True, div=False,
                        counters=True, counters64=True)
        self.assertEqual(decode(0xC8002573, cfg).name, "rdcycleh")  # csrrs x10,cycleh,x0
        self.assertEqual(decode(0xC0002573, cfg).name, "rdcycle")
        self.assertEqual(decode(0xC8002573, cfg).writes, {10})


class EffectsTest(unittest.TestCase):
    def test_register_table_rows(self):
        for n in range(16, 32):
            with self.subTest(read=n):
                self.assertEqual(effects(decode(read_word(n))), READ_ROWS[n])
            with self.subTest(write=n):
                self.assertEqual(effects(decode(write_word(n))), WRITE_ROWS[n])

    def test_phantom_fields_are_not_permitted(self):
        for word in (0x000A0337, 0x000A0317, 0x01400337, 0x00080337, 0x000F0337, 0x0452):
            for ctx in (Ctx(), Ctx(event_mask=1)):
                with self.subTest(word=f"{word:08x}", ctx=ctx):
                    self.assertEqual(effects(decode(word), ctx), Effects())

    def test_event_wait_depends_on_mask_and_events(self):
        insn = decode(0x000F2783)                          # lw x15,0(x30)
        self.assertTrue(effects(insn, Ctx(event_mask=1, events=2)).event_wait)
        self.assertFalse(effects(insn, Ctx(event_mask=1, events=1)).event_wait)

    def test_fifo_address_reads_pop(self):
        self.assertEqual(effects(decode(0x00A8A023)).pops, {1})   # sw x10,0(x17)
        self.assertEqual(effects(decode(0x85C2)).pops, {0})       # c.mv x11,x16

    def test_x20_read_policy(self):
        insn = decode(0x000A0793)                          # addi x15,x20,0
        with mock.patch.object(bio_spec, "X20_READ_HALTS", False):
            self.assertEqual(effects(insn), Effects(undefined_reads=frozenset({20})))

    def test_ecall_traps(self):
        self.assertEqual(effects(decode(0x00000073)), Effects(trap=True))


SNIPPET = """\
`define ENABLE_MUL
`define GONE
`undef GONE
            picorv32 #(
                .ENABLE_REGS_16_31(1),
                .LATCHED_IRQ(32'h ffff_ffff),
`ifdef ENABLE_MUL
                .ENABLE_FAST_MUL(1),
`else
                .ENABLE_FAST_MUL(0),
`endif
`ifdef GONE
                .ENABLE_DIV(1),
`elsif ENABLE_MUL
                .ENABLE_DIV(0),
`endif
                .STACKADDR(MEM_SIZE_BYTES - 1)
            ) core
"""


class ReadParamsTest(unittest.TestCase):
    def test_block_with_conditionals(self):
        block = read_params.read_block(SNIPPET.splitlines(), "picorv32")
        self.assertEqual(block["instance"], "core")
        self.assertEqual(block["lines"], [4, 18])
        self.assertEqual(block["defines"], ["ENABLE_MUL"])
        self.assertEqual(block["params"], {
            "ENABLE_REGS_16_31": 1, "LATCHED_IRQ": 0xFFFFFFFF, "ENABLE_FAST_MUL": 1,
            "ENABLE_DIV": 0, "STACKADDR": "MEM_SIZE_BYTES - 1"})

    def test_missing_or_open_block(self):
        with self.assertRaises(ValueError):
            read_params.read_block(["module x;"], "picorv32")
        with self.assertRaises(ValueError):
            read_params.read_block(SNIPPET.splitlines()[:-1], "picorv32")

    def test_values(self):
        self.assertEqual(read_params.parse_value("32'h 0000_0010"), 16)
        self.assertEqual(read_params.parse_value("1"), 1)
        self.assertEqual(read_params.parse_value(" PC_SIZE_BITS "), "PC_SIZE_BITS")

    def test_tracked_file_matches_rtl(self):
        if not (REPO / SPEC_CFG["rtl"]).is_file():
            self.skipTest("upstream sources not fetched (make fetch)")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(read_params.main(["--check"]), 0)

    def test_register_table_matches_documentation(self):
        doc = REPO / SPEC_CFG["errata_doc"]
        if not doc.is_file():
            self.skipTest("upstream sources not fetched (make fetch)")
        rows = {int(n): (r == "r", w == "w") for n, r, w in
                re.findall(r"^- x(\d+) ([r-])/([w-]) ", doc.read_text(), re.M)}
        table = {n: (r, w) for n, (_, r, w) in bio_spec.REGISTERS.items()}
        self.assertEqual(rows, table)


if __name__ == "__main__":
    unittest.main()
