#!/usr/bin/env python3
"""Write docs/FIFO-MAP.md from the FIFO sweep results.

Reads results/fifo-*.csv.gz (tools/fifo_sweep.py) and fills the template named
in config/fifo.toml [map]. Every table is counted from the rows' trace column
(what each operation did in each aclk cycle) and their final level, not from
the verdict's rules: the contested-write table shows whose value was stored,
so it shows the priority order rather than assume it. No simulation.

Usage:
    tools/fifo_map.py            write the map
    tools/fifo_map.py --check    exit 1 when the map differs from a fresh run
"""
from __future__ import annotations

import argparse
import csv
import gzip
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fifo_verdict as fv  # noqa: E402

SPACES = ("one", "two")
ORDER = ("h", "0", "1", "2", "3")   # trace codes, highest priority first (spec/fifo_spec.py SOURCES)
NAMES = dict(zip(ORDER, fv.spec.SOURCES))
RULES = fv.RULES


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/fifo.toml").read_text())


def read_space(root: Path, results_dir: str, name: str) -> list[dict]:
    with gzip.open(root / results_dir / f"fifo-{name}.csv.gz", "rt", newline="") as f:
        return list(csv.DictReader(f))


def num(n: int) -> str:
    return f"{n:,}"


def table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def cycles(row: dict):
    """(cycle, tokens, stored value or None) for every record after the start values."""
    for cyc, _n, toks in fv.parse_trace(row["trace"]):
        if cyc >= 0:
            yield cyc, toks, next((t[2:] for t in toks if t.startswith("W=")), None)


def pushes(toks: list[str]) -> list[tuple[str, bool, str]]:
    """(source code, halted, value) of every push token."""
    out = []
    for t in toks:
        if len(t) > 1 and t[1] == "p":
            out.append((t[0], t[2:].startswith("s"), t.split("=", 1)[1]))
    return out


def has_rule(row: dict, rule: str) -> bool:
    return rule in row["class"].split("+")


def spaces_table(spaces: dict[str, list[dict]]) -> str:
    rows = []
    for name in SPACES:
        rs = spaces[name]
        rows.append([f"`{name}`", num(len(rs)), num(sum(int(r["aligned"]) for r in rs)),
                     num(sum(r["class"] == "ok" for r in rs))]
                    + [num(sum(has_rule(r, k) for r in rs)) for k in RULES]
                    + [num(sum(r["class"] == "mismatch_unexplained" for r in rs))])
    return table(["Space", "Cases", "Lined up", "`ok`"] + [f"with `{k}`" for k in RULES]
                 + ["`mismatch_unexplained`"], rows)


def classes_table(spaces: dict[str, list[dict]]) -> str:
    c = {n: Counter(r["class"] for r in spaces[n]) for n in SPACES}
    names = sorted(set().union(*c.values()), key=lambda k: (k != "ok", k.count("+"), k))
    return table(["Class"] + [f"`{n}`" for n in SPACES], [[f"`{k}`"] + [num(c[n][k]) for n in SPACES] for k in names])


def contested(rows: list[dict]) -> dict[tuple[str, ...], Counter]:
    """Cycles in which two or more writes that did not halt reach the FIFO: writers
    (by priority) -> whose value was stored (`-` for none, `+` for more than one)."""
    out: dict[tuple[str, ...], Counter] = {}
    for r in rows:
        for _cyc, toks, stored in cycles(r):
            live = [(s, v) for s, halted, v in pushes(toks) if not halted]
            if len(live) < 2:
                continue
            win = [s for s, v in live if v == stored]
            key = tuple(sorted((s for s, _v in live), key=ORDER.index))
            out.setdefault(key, Counter())[win[0] if len(win) == 1 else ("-" if not win else "+")] += 1
    return out


def contested_table(rows: list[dict]) -> str:
    out = []
    for key, c in sorted(contested(rows).items(), key=lambda kv: (len(kv[0]), [ORDER.index(s) for s in kv[0]])):
        first = c[key[0]]
        out.append([", ".join(NAMES[s] for s in key), num(sum(c.values())), num(first),
                    num(sum(v for k, v in c.items() if k != key[0]))])
    return table(["Writers in the cycle", "Cycles", "Value of the first stored", "Any other outcome"], out)


def writes(spaces: dict[str, list[dict]]) -> dict[str, Counter]:
    """Per writer: every write, the ones stored, halted, and neither (the write is gone)."""
    out = {s: Counter() for s in ORDER}
    for rs in spaces.values():
        for r in rs:
            for _cyc, toks, stored in cycles(r):
                for s, halted, v in pushes(toks):
                    out[s]["writes"] += 1
                    out[s]["halted" if halted else ("stored" if v == stored else "gone")] += 1
    return out


def writes_table(spaces: dict[str, list[dict]]) -> str:
    w = writes(spaces)
    return table(["Writer", "Write operations", "Stored", "Halted", "Neither halted nor stored"],
                 [[NAMES[s], num(c["writes"]), num(c["stored"]), num(c["halted"]), num(c["gone"])]
                  for s, c in w.items()])


def read_delays(spaces: dict[str, list[dict]]) -> Counter:
    """Core reads that halted and then returned a value: aclk cycles from the cycle the
    value was stored to the cycle the read returned it."""
    out: Counter = Counter()
    for rs in spaces.values():
        for r in rs:
            stored_at: dict[str, int] = {}
            halted: set[str] = set()
            for cyc, toks, stored in cycles(r):
                if stored is not None:
                    stored_at.setdefault(stored, cyc)
                for t in toks:
                    if len(t) < 2 or t[1] != "q" or t[0] == "h":
                        continue
                    if t[2:].startswith("s"):
                        halted.add(t[0])
                    elif t[0] in halted:
                        halted.discard(t[0])
                        value = t.split("=", 1)[1]
                        if value in stored_at:
                            out[cyc - stored_at[value]] += 1
    return out


def span(c: Counter) -> str:
    lo, hi = min(c, default=0), max(c, default=0)
    return f"{lo}" if lo == hi else f"{lo} to {hi}"


def delays_table(spaces: dict[str, list[dict]]) -> str:
    return table(["Cycles from the write to the read's value", "Reads"],
                 [[d, num(n)] for d, n in sorted(read_delays(spaces).items())])


def examples_table(spaces: dict[str, list[dict]]) -> str:
    out = []
    for rule in RULES:
        r = next((r for n in SPACES for r in spaces[n] if r["class"] == rule), None)
        if r:
            out.append([f"`{rule}`", f"`{r['id']}`", r["level"], r["detail"]])
    return table(["Rule", "Case", "Level read at the end", "Where"], out)


def render(spaces: dict[str, list[dict]], cfg: dict, root: Path = ROOT) -> str:
    allrows = [r for n in SPACES for r in spaces[n]]
    w = writes(spaces)
    fields = {
        "cases": num(len(allrows)),
        "unexplained": num(sum(r["class"] == "mismatch_unexplained" for r in allrows)),
        "spaces_table": spaces_table(spaces),
        "classes_table": classes_table(spaces),
        "contested_table": contested_table(spaces["one"]),
        "writes_table": writes_table(spaces),
        "core_gone": num(sum(w[s]["gone"] for s in ORDER[1:])),
        "level_nine": num(sum(int(r["level"]) == fv.spec.DEPTH + 1 for r in allrows)),
        "delays_table": delays_table(spaces),
        "read_delay": span(read_delays(spaces)),
        "examples_table": examples_table(spaces),
        "priority": " > ".join(NAMES[s] for s in ORDER),
    }
    return (root / cfg["map"]["template"]).read_text().format(**fields)


def run(check: bool, root: Path = ROOT) -> int:
    cfg = load_cfg(root)
    spaces = {n: read_space(root, cfg["sweep"]["results_dir"], n) for n in SPACES}
    text = render(spaces, cfg, root)
    dest = root / cfg["map"]["md"]
    if check:
        if not dest.exists() or dest.read_text() != text:
            print(f"fifo-map: {cfg['map']['md']} differs from a fresh run; run `make fifo-map`", file=sys.stderr)
            return 1
        print(f"fifo-map: {cfg['map']['md']} is current")
        return 0
    dest.write_text(text)
    print(f"fifo-map: wrote {cfg['map']['md']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    return run(ap.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())
