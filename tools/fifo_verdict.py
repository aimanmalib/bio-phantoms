#!/usr/bin/env python3
"""Judge one row of the FIFO sweep against spec/fifo_spec.py.

The driver (sweep/fifo_main.cpp) lists every aclk cycle in which the FIFO saw
an operation, what each operation did (a write stored, halted or neither; a
read halted or returned a value) and, after the run, the FIFO's level and
contents. The verdict walks those cycles in order: each cycle is one step of
the specification, started from every state the specification still permits.
An observation that no permitted outcome explains is named by the first rule
below that explains it, and the walk goes on from the states that rule gives:

* ``late_read``: a core read that halts while the specification's FIFO has
  an entry; the read completes in a later cycle. The documents give no
  latency, so this is timing, not a difference in what is read.
* ``lost_write``: a core write that did not halt and was not stored. The
  specification says a contested write halts until the core's turn comes up.
* ``ninth_entry``: a write stored while the specification's FIFO is full
  (8 entries); the step is explained by a 9-deep FIFO.

Anything else is ``mismatch_unexplained`` and the walk stops. At the end the
level and contents read over APB must be those of a permitted state.
"""
from __future__ import annotations

import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
import fifo_spec as spec  # noqa: E402

RULES = ("late_read", "lost_write", "ninth_entry")
# Every combination of rules, fewest first: the first one that explains a step names it.
RULE_SETS = [c for n in range(1, len(RULES) + 1) for c in combinations(RULES, n)]
LOST = "lost"
HOST_READ_ANY = "any"


def parse_trace(text: str) -> list[tuple[int, int, list[str]]]:
    """(cycle, repeats, tokens) for every record of the trace column."""
    out = []
    for rec in filter(None, text.split(";")):
        head, toks = rec.split(":", 1)
        cyc, _, n = head.partition("*")
        out.append((int(cyc), int(n or 1), toks.split("/")))
    return out


def observe(tokens: list[str], hostreads: list[int]) -> tuple[list[spec.Op], dict, dict]:
    """(operations, observed reads, observed writes) of one cycle; host reads are taken from `hostreads`."""
    stored = next((int(t[2:], 16) for t in tokens if t.startswith("W=")), None)
    ops, reads, writes = [], {}, {}
    for t in tokens:
        if t in ("D",) or t.startswith("W="):
            continue
        src = "host" if t[0] == "h" else f"core{t[0]}"
        kind, rest = t[1], t[2:]
        if kind == "c":
            ops.append(spec.Op(src, "clear"))
        elif kind == "p":
            value = int(rest.split("=")[1], 16)
            ops.append(spec.Op(src, "push", value))
            if rest.startswith("s"):
                writes[src] = spec.HALT
            elif stored == value:
                writes[src] = "enqueued"
            else:
                writes[src] = spec.DROPPED if src == "host" else LOST
        elif kind == "q":
            ops.append(spec.Op(src, "pop"))
            if src == "host":
                reads[src] = hostreads.pop(0) if hostreads else HOST_READ_ANY
            elif rest.startswith("s"):
                reads[src] = spec.HALT
            else:
                reads[src] = int(rest[1:], 16)
        else:
            raise ValueError(f"unknown token {t!r}")
    return ops, reads, writes


def _matches(outcome: spec.Outcome, reads: dict, writes: dict) -> bool:
    if dict(outcome.writes) != writes:
        return False
    got = dict(outcome.reads)
    if got.keys() != reads.keys():
        return False
    return all(v is None or reads[s] == HOST_READ_ANY or reads[s] == v for s, v in got.items())


def _apply(rules, ops, reads, writes, depth):
    """The step as each rule in `rules` reads it."""
    if "late_read" in rules:
        late = {s for s, v in reads.items() if v == spec.HALT}
        ops = [op for op in ops if not (op.kind == "pop" and op.source in late)]
        reads = {s: v for s, v in reads.items() if s not in late}
    if "lost_write" in rules:
        writes = {s: spec.HALT if v == LOST else v for s, v in writes.items()}
    return ops, reads, writes, (spec.DEPTH + 1 if "ninth_entry" in rules else depth)


def _step(states: set, ops, reads, writes, depth: int) -> set:
    old = spec.DEPTH
    spec.DEPTH = depth
    try:
        return {o.state for s in states for o in spec.step(s, ops) if _matches(o, reads, writes)}
    finally:
        spec.DEPTH = old


def _applies(rule: str, reads: dict, writes: dict, rules: frozenset) -> bool:
    if rule == "late_read":
        return spec.HALT in reads.values()
    if rule == "lost_write":
        return LOST in writes.values()
    return rule not in rules


def _advance(branches: dict, ops, reads, writes, cycle: int) -> dict:
    """One step from every branch: the plain reading, and each rule that applies on top of a branch's rules."""
    nxt: dict = {}
    for (state, rules), detail in branches.items():
        for extra in [()] + [c for c in RULE_SETS if all(_applies(x, reads, writes, rules) for x in c)]:
            used = rules | frozenset(extra)
            if extra:
                o, r, w, d = _apply(used, ops, reads, writes, spec.DEPTH)
            else:
                o, r, w, d = _apply(rules & {"ninth_entry"}, ops, reads, writes, spec.DEPTH)
            for s in _step({state}, o, r, w, d):
                key = (s, used)
                if key not in nxt:
                    nxt[key] = detail + tuple(f"{x}@{cycle}" for x in extra if x not in rules)
    return _prune(nxt)


def _prune(branches: dict) -> dict:
    """Drop a branch when the same state is reached with a subset of its rules."""
    keep = {}
    for (state, rules), detail in branches.items():
        if not any(s == state and r < rules for s, r in branches):
            keep[(state, rules)] = detail
    return keep


def judge(level: int, row: dict) -> tuple[str, str]:
    """(class, detail) of a row; `level` is the case's start level.

    Every branch of the walk carries the rules it used; at the end the branch
    with the fewest rules whose state matches the level and contents read over
    APB names the class.
    """
    from fifo_plan import preload  # noqa: E402 (tools/ is on the path of every caller)
    branches = {(spec.State(tuple(preload(level))), frozenset()): ()}
    hostreads = [int(v, 16) for v in filter(None, row["hostreads"].split(":"))]
    for cycle, n, tokens in parse_trace(row["trace"]):
        if cycle < 0:   # the start values, pushed before cycle 0
            continue
        ops, reads, writes = observe(tokens, hostreads)
        try:
            spec.check_ops(ops)
        except ValueError as e:
            return "mismatch_unexplained", f"{cycle}: {e}"
        for _ in range(min(n, 2)):  # a repeated cycle holds only halts: a second pass is a fixed point
            branches = _advance(branches, ops, reads, writes, cycle)
            if not branches:
                return "mismatch_unexplained", f"{cycle}: {'/'.join(tokens)}"
    drain = tuple(int(v, 16) for v in filter(None, row["drain"].split(":")))
    ends = [(rules, detail) for (s, rules), detail in branches.items() if s.entries == drain]
    if int(row["level"]) != len(drain) or not ends:
        return "mismatch_unexplained", f"final level {row['level']}"
    rules, detail = min(ends, key=lambda e: (len(e[0]), sorted(RULES.index(x) for x in e[0])))
    return ("+".join(sorted(rules, key=RULES.index)) or "ok"), " ".join(dict.fromkeys(detail))


def classes_of(rows) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["class"]] = counts.get(r["class"], 0) + 1
    return dict(sorted(counts.items()))


def summarize(spaces: dict[str, list[dict]]) -> dict:
    """Class counts per space and, per rule, the cases it names (first 20)."""
    out = {"spaces": {}, "rules": {}}
    for name, rows in sorted(spaces.items()):
        out["spaces"][name] = {"cases": len(rows), "classes": classes_of(rows),
                               "aligned": sum(int(r["aligned"]) for r in rows),
                               "done": sum(int(r["done"]) for r in rows)}
    for rule in RULES + ("mismatch_unexplained",):
        hit = [r["id"] for rows in spaces.values() for r in rows if rule in r["class"].split("+")]
        out["rules"][rule] = {"cases": len(hit), "first": hit[:20]}
    return out
