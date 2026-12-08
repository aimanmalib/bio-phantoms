#!/usr/bin/env python3
"""Write silicon/xous/plan.txt, the run plan of the Xous self-test app, from data.

  python3 tools/xous_plan.py           write the plan
  python3 tools/xous_plan.py --check   exit 1 if the plan differs from what the data gives

The plan has two kinds of entries, both for every FIFO in config/xous.toml:

* `case`: a board test from config/silicon.toml, moved to FIFO k. The marker
  pushes write x16+k, the event mask names FIFO k's level event, and a FIFO
  field the word does not read names x16+k. The words the RTL gives are the
  ones silicon/expected.json holds for FIFO0; the move assumes the four FIFOs
  behave alike, which the app's run on the chip then checks.
* `clause`: a phantom clause of results/classes.json ["formal_predicate"]
  that one of the cases exercises. The app fills the clause's free bits from
  the chip's TRNG and runs the word in that case's program. A bit is free only
  when every filled-in word keeps the clause's kind, keeps the phantom field,
  and has no effect the specification permits (spec/bio_spec.py), so the
  expected words stay the case's.

Clauses no case exercises are listed as `skip`: there are no simulated words
for them yet.

The plan also has `event` entries (config/xous.toml [[event]], ADR 0027): one
two-word program per core that sets or clears event bits once, and the values
of the free event bits spec/events_spec.py permits after the four writes, when
concurrent writes merge and when any one writer's mask may take effect.
Standard library only; deterministic.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
from bio_spec import decode, effects  # noqa: E402
from events_spec import Write, step  # noqa: E402
from formal_predicate import candidates, kind, label  # noqa: E402

SCHEMA = "bio-phantoms.xous-plan.v1"
FIELD_LO = {4: {"f1": 15, "f2": 20}, 2: {"f1": 7, "f2": 2}}
NO_EFFECT_REGS = frozenset(range(1, 16))
EVENT_REG = {"set": 28, "clear": 29}   # x28 sets event bits, x29 clears them
SPIN = 0x0000006F                       # jal x0, 0: stay here


class PlanError(Exception):
    pass


def load(root: Path) -> tuple[dict, dict, dict, dict, dict]:
    xcfg = tomllib.loads((root / "config/xous.toml").read_text())
    scfg = tomllib.loads((root / "config/silicon.toml").read_text())
    ecfg = tomllib.loads((root / "config/errata.toml").read_text())
    expected = json.loads((root / scfg["expected"]).read_text())
    classes = json.loads((root / "results/classes.json").read_text())
    return xcfg, scfg, ecfg, expected, classes


def low(word: int) -> int:
    """The instruction a program word starts with (a compressed pair keeps its low half)."""
    return word if word & 3 == 3 else word & 0xFFFF


def quiet(insn) -> bool:
    """Legal, no control flow, and no effect the BIO register table permits."""
    e = effects(insn)
    touched = set(insn.reads) | set(insn.writes)
    return (insn.legal and not e.trap and touched <= NO_EFFECT_REGS
            and insn.name not in ("jal", "jalr", "c.j", "c.jal", "c.jr", "c.jalr")
            and not insn.name.startswith(("b", "c.b")))


def clause_hits(word: int, ecfg: dict, labels: set[str]) -> list[tuple[str, str, str]]:
    """(label, group, field) of every predicate clause `word` falls in."""
    w = low(word)
    insn = decode(w)
    out = []
    for group in ("fifo", "quantum", "event"):
        for field in candidates(w, insn, group, ecfg):
            lab = label(group, field, kind(w, insn.legal))
            if lab in labels:
                out.append((lab, group, field))
    return out


def set_field(word: int, lo: int, value: int) -> int:
    return (word & ~(31 << lo)) | (value << lo)


def retarget(word: int, k: int, xcfg: dict, slot: int) -> int:
    """`word` of a FIFO0 test, moved to FIFO k."""
    base = xcfg["fifo_reg_base"]
    w = low(word)
    insn = decode(w)
    if k == 0:
        return word
    if insn.writes == {base}:
        if w != word:
            raise PlanError(f"{word:#010x}: compressed FIFO write not supported")
        return set_field(word, 7, base + k)
    if insn.name == "lui" and insn.writes == {27}:
        bit = xcfg["event_bit_base"] + slot
        if word & 0xFFFFF000 != 1 << bit:
            raise PlanError(f"{word:#010x}: event mask is not FIFO0 slot {slot}")
        return (word & 0xFFF) | (1 << (bit + 2 * k))
    if (set(insn.reads) | set(insn.writes)) & set(range(base, base + 4)):
        raise PlanError(f"{word:#010x}: touches a FIFO register, no rule to move it")
    lo = FIELD_LO[4 if w == word else 2]
    out = word
    for field, v in zip(("f1", "f2"), ((w >> lo["f1"]) & 31, (w >> lo["f2"]) & 31)):
        if v == base:
            out = set_field(out, lo[field], base + k)
    return out


def special_regs(ecfg: dict) -> frozenset:
    return frozenset(ecfg["fifo_regs"]) | {ecfg["quantum_reg"], ecfg["event_reg"]}


def keeps(word: int, lab: str, group: str, field: str, ecfg: dict) -> bool:
    """`word` is quiet, of the clause's kind, and the clause's field is its only phantom field."""
    w = low(word)
    insn = decode(w)
    if not quiet(insn) or label(group, field, kind(w, insn.legal)) != lab:
        return False
    if field not in candidates(w, insn, group, ecfg):
        return False
    lo = FIELD_LO[4 if w & 3 == 3 else 2]
    others = [(w >> lo[f]) & 31 for f in ("f1", "f2") if f != field]
    if w & 3 == 3 and not insn.writes:
        others.append((w >> 7) & 31)
    return not set(others) & special_regs(ecfg)


def free_mask(word: int, lab: str, group: str, field: str, ecfg: dict, xcfg: dict) -> int:
    """Bits of `word` the app may fill at random (see the module docstring)."""
    length = 4 if word & 3 == 3 else 2
    lo = FIELD_LO[length][field]
    width = 32 if length == 4 else 16
    rng = random.Random(xcfg["seed"])
    free: list[int] = []
    for b in range(width):
        if lo <= b < lo + 5:
            continue
        trial = free + [b]
        if len(trial) <= xcfg["exhaustive_bits"]:
            combos = (sum(1 << f for i, f in enumerate(free) if n >> i & 1) for n in range(1 << len(free)))
        else:
            combos = (sum(1 << f for f in free if rng.random() < 0.5) for _ in range(xcfg["samples"]))
        base = word & ~sum(1 << f for f in trial)
        if all(keeps(base | (1 << b) | c, lab, group, field, ecfg) and keeps(base | c, lab, group, field, ecfg)
               for c in combos):
            free = trial
    return sum(1 << f for f in free)


def addi(rd: int, imm: int) -> int:
    """`addi rd, x0, imm` for 0 <= imm < 0x800."""
    if not 0 <= imm < 0x800:
        raise PlanError(f"event mask {imm:#x} does not fit one addi immediate")
    return (imm << 20) | (rd << 7) | 0x13


def permitted(start: int, writes: list[Write], merge: bool) -> str:
    p = step(start, writes, merge=merge)
    return f"{p.may1:#08x}:{p.may0:#08x}"


def event_lines(xcfg: dict) -> list[str]:
    lines = [f"event_repeats {xcfg['event_repeats']}", f"event_wait_ms {xcfg['event_wait_ms']}"]
    for ev in xcfg.get("event", []):
        if len(ev["writes"]) != len(xcfg["cores"]):
            raise PlanError(f"{ev['id']}: one write per core")
        writes = [Write(f"core{c}", op, mask) for c, (op, mask) in zip(xcfg["cores"], ev["writes"])]
        progs = "|".join(f"{addi(EVENT_REG[w.op], w.mask):#010x},{SPIN:#010x}" for w in writes)
        lines.append(f"event {ev['id']} start={ev['start']:#08x} programs={progs} "
                     f"merge={permitted(ev['start'], writes, True)} one={permitted(ev['start'], writes, False)}")
    return lines


def fmt_reads(reads: list[list[str]]) -> str:
    return "|".join(",".join(f"{int(w, 16):#x}" for w in r) or "-" for r in reads)


def build(root: Path = ROOT) -> str:
    xcfg, scfg, ecfg, expected, classes = load(root)
    clauses = {c["label"]: c for c in classes["formal_predicate"]["clauses"] if c["legal"]}
    slot = next(e["slot"] for e in scfg["fifo_events"] if e["greater_than"] and e["level"] == 1)
    exp = {t["id"]: t for t in expected["tests"]}
    lines = [
        "# Generated by tools/xous_plan.py (make xous-plan) from config/xous.toml, config/silicon.toml,",
        "# silicon/expected.json and results/classes.json. Do not edit by hand.",
        f"schema {SCHEMA}",
        f"expected_sha256 {hashlib.sha256((root / scfg['expected']).read_bytes()).hexdigest()}",
    ]
    lines += [f"rtl {p} {h}" for p, h in sorted(expected["rtl_sha256"].items())]
    lines += [
        f"min_firmware {expected['console']['min_firmware']}",
        f"sentinel {int(expected['sentinel'], 16):#x}",
        f"rx_timeout_ms {xcfg['rx_timeout_ms']}",
        f"start_delay_s {xcfg['start_delay_s']}",
        f"print_every_s {xcfg['print_every_s']}",
        f"words_per_clause {xcfg['words_per_clause']}",
        "cores " + " ".join(str(c) for c in xcfg["cores"]),
        "fifos " + " ".join(str(f) for f in xcfg["fifos"]),
    ]
    lines += [f"clock {cid} {c['actual_hz']} {c['qdiv']}" for cid, c in expected["clocks"].items()]
    for k in xcfg["fifos"]:
        for e in scfg["fifo_events"]:
            lines.append(f"trigger {k} {e['slot']} {e['level']} lt={int(e['less_than'])} "
                         f"gt={int(e['greater_than'])} eq={int(e['equal_to'])}")
    used: dict[str, str] = {}
    clause_lines = []
    for t in scfg["test"]:
        e = exp[t["id"]]
        for k in xcfg["fifos"]:
            words = [retarget(w, k, xcfg, slot) for w in t["words"]]
            reads = " ".join(f"{cid}={fmt_reads(e['rx'][cid])}" for cid in expected["clocks"])
            lines.append(f"case {t['id']} {k} steps={','.join(t['steps'])} "
                         f"words={','.join(f'{w:#010x}' for w in words)} {reads}")
            for i, w in enumerate(words):
                for lab, group, field in clause_hits(w, ecfg, set(clauses)):
                    if not keeps(w, lab, group, field, ecfg):
                        continue
                    used.setdefault(lab, t["id"])
                    if used[lab] != t["id"]:
                        continue
                    free = free_mask(w, lab, group, field, ecfg, xcfg)
                    clause_lines.append(f"clause {lab} {k} case={t['id']} slot={i} "
                                        f"fixed={w & ~free:#010x} free={free:#010x}")
    lines += clause_lines
    lines += [f"skip {lab} no-simulated-case" for lab in sorted(set(clauses) - set(used))]
    lines += event_lines(xcfg)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the plan file is out of date")
    args = ap.parse_args(argv)
    xcfg = tomllib.loads((ROOT / "config/xous.toml").read_text())
    path = ROOT / xcfg["plan"]
    text = build(ROOT)
    if args.check:
        if not path.exists() or path.read_text() != text:
            print(f"{xcfg['plan']} is out of date: run make xous-plan", file=sys.stderr)
            return 1
        print(f"{xcfg['plan']} up to date")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print(f"wrote {xcfg['plan']} ({text.count(chr(10))} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
