#!/usr/bin/env python3
"""Write docs/EVENTS-MAP.md from the event register sweep results.

Reads results/events-*.csv.gz (tools/events_sweep.py) and fills the template
named in config/events.toml [map]. Every table is counted from the rows: the
planned writes come from the case id, the outcome from the status the host
read. The pair and set/clear tables do not use the verdict's priority model;
they compare the status with what each candidate rule would give, so they
show the priority order rather than assume it. No simulation.

Usage:
    tools/events_map.py            write the map
    tools/events_map.py --check    exit 1 when the map differs from a fresh run
"""
from __future__ import annotations

import argparse
import csv
import gzip
import itertools
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import events_verdict as ev  # noqa: E402
from events_plan import parse_id  # noqa: E402

FREE = ev.es.FREE_MASK
OPS = ("s", "c")
SPACES = ("one", "two")


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/events.toml").read_text())


def read_space(root: Path, results_dir: str, name: str) -> list[dict]:
    with gzip.open(root / results_dir / f"events-{name}.csv.gz", "rt", newline="") as f:
        return list(csv.DictReader(f))


def apply(q: int, writes) -> int:
    """Register after one cycle in which every write in `writes` takes effect and a bit
    both set and cleared keeps its value."""
    s = c = 0
    for _src, op, mask in writes:
        if op == "s":
            s |= mask
        else:
            c |= mask
    s, c = s & FREE, c & FREE
    return (q | (s & ~c)) & ~(c & ~s) & FREE


def observed(row: dict) -> int:
    return int(row["status"], 16) & FREE


def num(n: int) -> str:
    return f"{n:,}"


def table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def spaces_table(spaces: dict[str, list[dict]]) -> str:
    rows = []
    for name in SPACES:
        cls = Counter(r["class"] for r in spaces[name])
        rows.append([f"`{name}`", num(len(spaces[name])), num(sum(int(r["aligned"]) for r in spaces[name])),
                     num(cls["ok"]), num(cls["dropped_write"]), num(cls["mismatch_unexplained"])])
    return table(["Space", "Cases", "Lined up", "`ok`", "`dropped_write`", "`mismatch_unexplained`"], rows)


def shape(slot) -> tuple[int, str]:
    ops = {op for _s, op, _m in slot}
    kind = {frozenset("s"): "set only", frozenset("c"): "clear only"}.get(frozenset(ops), "set and clear")
    return len(slot), kind


def shapes_table(rows: list[dict]) -> str:
    t: dict[tuple[int, str], Counter] = {}
    for r in rows:
        _start, slots = parse_id(r["id"])
        t.setdefault(shape(slots[0]), Counter())[r["class"]] += 1
    order = ("set only", "clear only", "set and clear")
    out = []
    for n, kind in sorted(t, key=lambda k: (k[0], order.index(k[1]))):
        c = t[(n, kind)]
        out.append([n, kind, num(sum(c.values())), num(c["ok"]), num(c["dropped_write"]),
                    num(c["mismatch_unexplained"])])
    return table(["Writers in the cycle", "Writes", "Cases", "`ok`", "`dropped_write`", "`mismatch_unexplained`"], out)


def pair_outcomes(rows: list[dict], order: list[str]) -> dict[tuple[str, str, str], Counter]:
    """For cases with exactly two writers in one cycle doing the same operation: which
    candidate rule the status matches. Keys (higher, lower, op) by `order`; outcome
    `higher`, `lower`, `both`, `other` or `either` (two rules give the same status)."""
    out: dict[tuple[str, str, str], Counter] = {}
    for r in rows:
        start, slots = parse_id(r["id"])
        slot = slots[0]
        if len(slot) != 2 or slot[0][1] != slot[1][1]:
            continue
        hi, lo = sorted(slot, key=lambda w: order.index(w[0]))
        cand = {"higher": apply(start, [hi]), "lower": apply(start, [lo]), "both": apply(start, slot)}
        match = [k for k, v in cand.items() if v == observed(r)]
        outcome = match[0] if len(match) == 1 else ("other" if not match else "either")
        out.setdefault((hi[0], lo[0], hi[1]), Counter())[outcome] += 1
    return out


def pairs_table(rows: list[dict], order: list[str], names: dict[str, str]) -> str:
    po = pair_outcomes(rows, order)
    out = []
    for hi, lo in itertools.combinations(order, 2):
        for op in OPS:
            c = po.get((hi, lo, op), Counter())
            out.append([names[hi], names[lo], ev.OP[op], num(sum(c.values())), num(c["higher"]),
                        num(c["lower"]), num(c["both"]), num(c["other"]), num(c["either"])])
    return table(["First writer", "Second writer", "Both", "Cases", "Only the first counts",
                  "Only the second counts", "Both count", "None of these", "Cannot tell"], out)


def set_clear_table(rows: list[dict]) -> str:
    """Two writers in one cycle, one sets and one clears, masks overlap: do the overlapping
    bits keep the start value?"""
    t: dict[int, Counter] = {}
    for r in rows:
        start, slots = parse_id(r["id"])
        slot = slots[0]
        if len(slot) != 2 or {w[1] for w in slot} != set(OPS):
            continue
        both = slot[0][2] & slot[1][2] & FREE
        if not both:
            continue
        kept = (observed(r) & both) == (start & both)
        t.setdefault(start, Counter())["kept" if kept else "changed"] += 1
    return table(["Start value", "Cases", "Bits keep the start value", "Bits change"],
                 [[f"`{s:#08x}`", num(sum(c.values())), num(c["kept"]), num(c["changed"])]
                  for s, c in sorted(t.items())])


def order_counts(rows: list[dict]) -> tuple[int, int, int]:
    """Space two: (cases where the second write undoes part of the first, of those the
    ones where the later write decides the overlapping bits, cases matching in-order)."""
    conflict = later = in_order = 0
    for r in rows:
        start, (a, b) = parse_id(r["id"])
        in_order += apply(apply(start, a), b) == observed(r)
        both = a[0][2] & b[0][2] & FREE
        if a[0][1] != b[0][1] and both:
            conflict += 1
            later += (observed(r) & both) == (both if b[0][1] == "s" else 0)
    return conflict, later, in_order


def lost_table(spaces: dict[str, list[dict]]) -> str:
    lost = ev.summarize({k: spaces[k] for k in SPACES})["dropped_write"]["lost_writes_by_source"]
    return table(["Writer", "Writes lost"], [[k, num(v)] for k, v in lost.items()])


def examples_table(rows: list[dict], order: list[str], names: dict[str, str]) -> str:
    seen: dict[tuple[str, str], dict] = {}
    for r in rows:
        if r["class"] != "dropped_write":
            continue
        start, slots = parse_id(r["id"])
        if len(slots[0]) != 2:
            continue
        hi, lo = sorted((w[0] for w in slots[0]), key=order.index)
        seen.setdefault((hi, lo), r)
    out = []
    for hi, lo in itertools.combinations(order, 2):
        r = seen.get((hi, lo))
        if r:
            out.append([f"`{r['id']}`", f"`{observed(r):#08x}`", r["detail"]])
    return table(["Case", "Status read", "Write lost"], out)


def render(spaces: dict[str, list[dict]], cfg: dict, root: Path = ROOT) -> str:
    names, order = ev.SOURCE, list(ev.PRIORITY)
    one, two = spaces["one"], spaces["two"]
    conflict, later, in_order = order_counts(two)
    total = sum(len(v) for v in spaces.values())
    fields = {
        "cases": num(total),
        "unexplained": num(sum(r["class"] == "mismatch_unexplained" for v in spaces.values() for r in v)),
        "spaces_table": spaces_table(spaces),
        "shapes_table": shapes_table(one),
        "pairs_table": pairs_table(one, order, names),
        "set_clear_table": set_clear_table(one),
        "two_cases": num(len(two)),
        "two_in_order": num(in_order),
        "two_conflict": num(conflict),
        "two_later": num(later),
        "lost_table": lost_table(spaces),
        "examples_table": examples_table(one, order, names),
        "priority": " > ".join(names[p] for p in order),
    }
    return (root / cfg["map"]["template"]).read_text().format(**fields)


def run(check: bool, root: Path = ROOT) -> int:
    cfg = load_cfg(root)
    spaces = {n: read_space(root, cfg["sweep"]["results_dir"], n) for n in SPACES}
    text = render(spaces, cfg, root)
    dest = root / cfg["map"]["md"]
    if check:
        if not dest.exists() or dest.read_text() != text:
            print(f"events-map: {cfg['map']['md']} differs from a fresh run; run `make events-map`", file=sys.stderr)
            return 1
        print(f"events-map: {cfg['map']['md']} is current")
        return 0
    dest.write_text(text)
    print(f"events-map: wrote {cfg['map']['md']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    return run(ap.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())
