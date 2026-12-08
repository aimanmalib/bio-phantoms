#!/usr/bin/env python3
"""Verdict for one case of the event register sweep (tools/events_sweep.py).

A row of sweep/events_main.cpp gives SFR_EVENT_STATUS after the case (what a
host reads) and the writes seen at the inputs of the two aggregators, cycle by
cycle. The writes of one cycle are one step of spec/events_spec.py; the
register starts at zero (reset). The classes:

* ``ok``: the status is one of the values the specification permits.
* ``dropped_write``: the specification does not permit the status, and the
  status is what a priority choice gives: in each cycle only the highest
  priority set mask and the highest priority clear mask reach the register
  (host path, then core 0, 1, 2, 3), every other write of that cycle is lost,
  and a bit both set and cleared keeps its value. ``detail`` names the lost
  writes. The specification with ``merge=False`` permits these values; the
  documents do not mention the loss.
* ``mismatch_unexplained``: neither, or the case did not finish, or a core trapped.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
import events_spec as es  # noqa: E402

PRIORITY = ("h", "0", "1", "2", "3")          # order of the aggregator inputs
SOURCE = {"h": "host", "0": "core0", "1": "core1", "2": "core2", "3": "core3"}
OP = {"s": "set", "c": "clear"}
CLASSES = ("ok", "dropped_write", "mismatch_unexplained")


@dataclass(frozen=True)
class Arrival:
    cycle: int
    src: str      # one of PRIORITY
    op: str       # "s" or "c"
    mask: int


def parse_arrivals(text: str) -> list[Arrival]:
    out = []
    for item in filter(None, text.split(";")):
        cyc, src, op, mask = item.split(":")
        if src not in SOURCE or op not in OP:
            raise ValueError(f"bad arrival {item!r}")
        out.append(Arrival(int(cyc), src, op, int(mask, 16)))
    return out


def by_cycle(arrivals: list[Arrival]) -> list[tuple[int, list[Arrival]]]:
    cycles: dict[int, list[Arrival]] = {}
    for a in arrivals:
        cycles.setdefault(a.cycle, []).append(a)
    return sorted(cycles.items())


def spec_permits(arrivals: list[Arrival], **policy) -> es.Permitted:
    steps = [[es.Write(SOURCE[a.src], OP[a.op], a.mask) for a in group] for _c, group in by_cycle(arrivals)]
    return es.run(0, steps, **policy)


def priority_model(arrivals: list[Arrival]) -> tuple[int, list[Arrival]]:
    """(free bits after the case, writes lost) under the priority choice above."""
    q, lost = 0, []
    for _c, group in by_cycle(arrivals):
        chosen = {}
        for op in OP:
            ws = sorted((a for a in group if a.op == op), key=lambda a: PRIORITY.index(a.src))
            chosen[op] = ws[0].mask if ws else 0
            lost += ws[1:]
        s, c = chosen["s"] & es.FREE_MASK, chosen["c"] & es.FREE_MASK
        q = (q | (s & ~c)) & ~(c & ~s)
    return q & es.FREE_MASK, lost


def describe(a: Arrival) -> str:
    return f"{SOURCE[a.src]} {OP[a.op]} {a.mask:#08x} @ {a.cycle}"


def classify(status: int, done: bool, trap: int, arrivals: list[Arrival]) -> tuple[str, str]:
    if not done:
        return "mismatch_unexplained", "the cores did not reach their last word"
    if trap:
        return "mismatch_unexplained", f"trap mask {trap:#x}"
    flags = status & ~es.FREE_MASK & 0xFFFFFFFF
    if flags:
        return "mismatch_unexplained", f"FIFO flag bits {flags:#010x} with no trigger slot enabled"
    free = status & es.FREE_MASK
    if spec_permits(arrivals).allows(free):
        return "ok", ""
    model, lost = priority_model(arrivals)
    if model == free and lost:
        return "dropped_write", "; ".join(describe(a) for a in lost)
    p = spec_permits(arrivals)
    return "mismatch_unexplained", f"status {free:#08x}, spec may1 {p.may1:#08x} may0 {p.may0:#08x}, model {model:#08x}"


def aligned(arrivals: list[Arrival], planned: list[list[tuple[str, str, int]]]) -> bool:
    """Whether the writes arrived in one cycle per planned slot, slot after slot, and
    nothing else arrived (the start value's write, before the cores start, has a
    negative cycle and is left out)."""
    groups = [sorted((a.src, a.op) for a in g) for c, g in by_cycle(arrivals) if c >= 0]
    return groups == [sorted((src, op) for src, op, _m in slot) for slot in planned]


def summarize(spaces: dict[str, list[dict]]) -> dict:
    """results/events-classes.json from the judged rows of each space (no simulation)."""
    out: dict = {"priority": [SOURCE[s] for s in PRIORITY], "spaces": {}}
    lost_by: dict[str, int] = {SOURCE[s]: 0 for s in PRIORITY}
    examples: dict[str, str] = {}
    merge_false_ok = True
    for name, rows in sorted(spaces.items()):
        t = {"cases": len(rows), "aligned": 0, **{c: 0 for c in CLASSES}}
        for r in rows:
            t[r["class"]] += 1
            t["aligned"] += int(r["aligned"])
            examples.setdefault(r["class"], r["id"])
            if r["class"] == "dropped_write":
                arrivals = parse_arrivals(r["arrivals"])
                for a in priority_model(arrivals)[1]:
                    lost_by[SOURCE[a.src]] += 1
                merge_false_ok &= spec_permits(arrivals, merge=False).allows(int(r["status"], 16))
        out["spaces"][name] = t
    out["dropped_write"] = {"lost_writes_by_source": lost_by,
                            "permitted_with_merge_false": merge_false_ok}
    out["examples"] = dict(sorted(examples.items()))
    return out
