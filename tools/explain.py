#!/usr/bin/env python3
"""Explain the sweep cases that tools/sweep.py leaves as `mismatch_unexplained`.

tools/sweep.py compares one case with the specification and marks it
`mismatch_unexplained` when the host verdict and the probes disagree in a way
its classifier has no class for. This module does not change that
classifier. It takes such a row and tries a fixed list of rules, each tied to
a mechanism in config/errata.toml (with the RTL lines that cause it). A rule
explains a case only when ALL of the case's observations fit it; otherwise
the case stays `mismatch_unexplained`.

    explain_row(row, word, mask, baseline, cfg, ecfg) -> (class, [mechanism ids])

Rules, tried in this order:
  held      the core is held at W for the rest of the run (quantum halt, event
            wait or an empty FIFO): pops beyond the specification, lost pushes
            and a missing trap are consequences of the hold
  lost_pop  the specification permits one pop, none happens, and both register
            fields name the same FIFO
  rd_pushed a word that writes no register (FENCE) pushes the FIFO its rd
            field names
  wander    a control transfer (or a store into the case program) continues
            outside the case program
"""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
from bio_spec import Ctx, decode, effects  # noqa: E402
from sweep import FIFOS, length, observe, spin_pc, w_pc  # noqa: E402

UNEXPLAINED = "mismatch_unexplained"
SWEEP_MECHANISM = {"phantom_quantum": "quantum_field", "phantom_event": "event_field",
                   "phantom_fifo": "fifo_field"}


def load_ecfg() -> dict:
    return tomllib.loads((ROOT / "config/errata.toml").read_text())


def fields(word: int) -> tuple[int, int]:
    """The two source-register fields as the core decodes them: [19:15], [24:20]
    for 32-bit words; [11:7], [6:2] for 16-bit words."""
    if length(word) == 4:
        return (word >> 15) & 31, (word >> 20) & 31
    return (word >> 7) & 31, (word >> 2) & 31


def official_flags(word: int, ecfg: dict) -> bool:
    """True when the official post-link check reports the word (it skips 16-bit words)."""
    o = ecfg["official"]
    if length(word) != 4:
        return False
    op = word & 0x7F
    return ((op in o["bug1_opcodes"] and (word >> 15) & 31 in o["bug1_rs1"])
            or (op in o["bug2_opcodes"] and (word >> 20) & 31 == o["bug2_rs2"]))


def sweep_mechanisms(cls: str) -> list[str]:
    """Mechanisms of a class that the sweep classifier gave itself."""
    out = []
    for part in cls.split("+"):
        m = SWEEP_MECHANISM.get(part.split("(")[0])
        if m and m not in out:
            out.append(m)
    return out


class Case:
    """The observations of one row that the rules need."""

    def __init__(self, r: dict, word: int, mask: bool, cfg: dict):
        self.o = observe(r, cfg)
        self.insn = decode(word)
        self.eff = effects(self.insn, Ctx(event_mask=1 if mask else 0, events=0))
        self.wb = {k: int(v) for k, v in r.items() if k.startswith("wb_")}
        self.lvl = [int(r[f"lvl{k}"]) for k in range(FIFOS)]
        self.cycles = int(r["cycles"])
        self.word = word
        self.w_pc = w_pc(cfg)
        self.spin_pc = spin_pc(cfg)

    def want(self, k: int) -> tuple[int, int]:
        return int(k in self.eff.pops), int(k in self.eff.pushes)

    def extra_pops(self) -> list[str]:
        return [f"phantom_fifo({k})" for k in range(FIFOS) if self.o.pops[k] > self.want(k)[0]]

    def fewer_pops(self) -> bool:
        return any(self.o.pops[k] < self.want(k)[0] for k in range(FIFOS))

    def unasked_halts(self, ecfg: dict) -> tuple[list[str], list[str]]:
        """A quantum halt or event wait the probe saw that the word does not ask
        for, when a field of the word holds x20 (x30); without the field the
        halt came from code reached after the case left W."""
        parts, mech, f = [], [], fields(self.word)
        if self.wb["wb_qhalt"] and not self.eff.quantum_halt and ecfg["quantum_reg"] in f:
            parts.append("phantom_quantum")
            mech.append("quantum_field")
        if self.wb["wb_evwait"] and not self.eff.event_wait and ecfg["event_reg"] in f:
            parts.append("phantom_event")
            mech.append("event_field")
        return parts, mech

    def probe_fits(self, k: int, stalled_reads: bool) -> bool:
        """The probe counts reads in unstalled cycles only. It may see one read more
        than the host on FIFO0 when FIFO0 is empty (the first stamp was popped too),
        and fewer when pops happened during a stall."""
        rd, pops = self.wb[f"wb_rd{k}"], self.o.pops[k]
        top = pops + (1 if k == 0 and self.lvl[0] == 0 else 0)
        return rd <= top and (stalled_reads or rd >= pops)


def held(c: Case, ecfg: dict) -> tuple[str, list[str]] | None:
    o, wb = c.o, c.wb
    if o.done or o.trap or o.pc != c.w_pc or wb["wb_stall"] < c.cycles - ecfg["stall_slack"]:
        return None
    if c.fewer_pops() or any(o.pushes[k] > c.want(k)[1] for k in range(FIFOS)):
        return None
    parts, mech = c.extra_pops(), []
    if wb["wb_qhalt"] or wb["wb_evwait"]:
        drained = any(wb[f"wb_rd{k}"] < o.pops[k] for k in range(FIFOS))
        if not all(c.probe_fits(k, True) for k in range(FIFOS)):
            return None
        if parts:
            mech.append("pop_while_stalled" if drained else "fifo_field")
        if wb["wb_qhalt"] and not c.eff.quantum_halt:
            parts.append("phantom_quantum(permanent)")
            mech.append("quantum_field")
        if wb["wb_evwait"]:
            if not c.eff.event_wait:
                parts.append("phantom_event")
                mech.append("event_field")
            else:
                mech.append("event_not_released")
    else:  # no halt and no wait: the only stall left is a read of an empty FIFO
        empty = [k for k in range(FIFOS) if c.lvl[k] == 0]
        if not empty or not parts or not all(c.probe_fits(k, True) for k in range(FIFOS)):
            return None
        mech.append("repeated_pop")
    if c.eff.trap:
        parts.append("trap_masked")
        mech.append("trap_masked")
    elif not parts and "event_not_released" not in mech:
        return None
    if any(o.pushes[k] < c.want(k)[1] for k in range(FIFOS)) and "event_not_released" not in mech:
        mech.append("no_write_back")
    return ("+".join(parts) if parts else "ok"), [m for m in mech if m != "no_write_back"]


def lost_fifos(c: Case, ecfg: dict) -> list[int] | None:
    """FIFOs with fewer pops than permitted, when each is named by both register
    fields (the rs2 branch then drops the pop); None when another FIFO is short."""
    rs1, rs2 = fields(c.word)
    lost = [k for k in range(FIFOS) if c.o.pops[k] < c.want(k)[0]]
    if any(rs1 != rs2 or rs1 != ecfg["fifo_regs"][k] for k in lost):
        return None
    return lost


def lost_pop(c: Case, ecfg: dict) -> tuple[str, list[str]] | None:
    o = c.o
    if not o.done or o.trap or c.eff.trap:
        return None
    lost = lost_fifos(c, ecfg)
    if not lost:
        return None
    if any(o.pops[j] > c.want(j)[0] or o.pushes[j] != c.want(j)[1] for j in range(FIFOS)):
        return None
    if any(c.wb[f"wb_rd{j}"] != o.pops[j] for j in range(FIFOS)):
        return None
    return "+".join(f"missing_pop({k})" for k in lost), ["missing_pop"]


def wander(c: Case, ecfg: dict) -> tuple[str, list[str]] | None:
    o, name = c.o, c.insn.name
    lost = lost_fifos(c, ecfg)
    if not c.insn.legal or lost is None:
        return None
    parts = [f"missing_pop({k})" for k in lost] + c.extra_pops() + ["wander"]
    mech = ["missing_pop"] if lost else []
    if name in ecfg["control"]:
        if o.pc == c.w_pc and (o.done or c.wb["wb_stall"] > 0):
            return None
        return "+".join(parts), mech + ["control_transfer"]
    if name in ecfg["stores"]:
        # The words after W (stamp, spin) are legal: a trap after W means the
        # store replaced one of them.
        if not (o.trap and c.wb["wb_ramwr"] > 0 and o.pc > c.w_pc):
            return None
        if any(c.wb[f"wb_rd{k}"] != o.pops[k] for k in range(FIFOS)):
            return None
        return "+".join(parts), mech + ["store_into_program"]
    return None


def rd_pushed(c: Case, ecfg: dict) -> tuple[str, list[str]] | None:
    """A 32-bit word the specification says writes nothing (FENCE) pushes the
    FIFO its rd field names, and nothing else differs."""
    rd = (c.word >> 7) & 31
    if length(c.word) != 4 or c.insn.writes or rd not in ecfg["fifo_regs"]:
        return None
    k, o = ecfg["fifo_regs"].index(rd), c.o
    if not o.done or o.trap or o.pushes[k] != c.want(k)[1] + 1:
        return None
    if any(o.pushes[j] != c.want(j)[1] for j in range(FIFOS) if j != k):
        return None
    if any(o.pops[j] != c.want(j)[0] for j in range(FIFOS)):
        return None
    return f"phantom_push({k})", ["rd_write"]


def rd_mechanisms(word: int, mech: list[str], ecfg: dict) -> list[str]:
    """A quantum halt of a word whose rd field, not a source field, holds x20
    and that writes nothing comes from the rd write (FENCE)."""
    q = ecfg["quantum_reg"]
    if ("quantum_field" in mech and length(word) == 4 and q not in fields(word)
            and (word >> 7) & 31 == q and not decode(word).writes):
        return ["rd_write" if m == "quantum_field" else m for m in mech]
    return mech


RULES = (held, lost_pop, rd_pushed, wander)


def with_unasked_halts(cls: str, mech: list[str], r: dict, word: int, mask: bool, cfg: dict,
                       ecfg: dict) -> tuple[str, list[str]]:
    """Add the quantum halt or event wait the probe saw for a word that does
    not ask for it (a field holds x20 or x30) when the class does not name it.
    A halt that ends before a trap or a jump, or that comes with an event wait,
    is otherwise not named (found by `make crosscheck`)."""
    if r["wb_qhalt"] == "0" and r["wb_evwait"] == "0":
        return cls, mech
    parts, more = Case(r, word, mask, cfg).unasked_halts(ecfg)
    have = {p.split("(")[0] for p in cls.split("+")}
    new = [(p, m) for p, m in zip(parts, more) if p not in have]
    if not new:
        return cls, mech
    base = [] if cls == "ok" else [cls]
    return "+".join(base + [p for p, _ in new]), mech + [m for _, m in new if m not in mech]


def explain_row(r: dict, word: int, mask: bool, cfg: dict, ecfg: dict) -> tuple[str, list[str]]:
    """(class, mechanisms) of a `mismatch_unexplained` row; unchanged when no rule fits."""
    c = Case(r, word, mask, cfg)
    for rule in RULES:
        got = rule(c, ecfg)
        if got:
            return got
    return UNEXPLAINED, []
