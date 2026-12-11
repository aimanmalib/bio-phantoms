#!/usr/bin/env python3
"""Sweep the BIO FIFOs between the host and the cores (the third block) in the RTL.

The driver sweep/fifo_main.cpp is built once (Verilator, in the pinned bio-sim
image, against the RTL in that image; flags of config/sweep.toml) and runs many
cases in one container. A case is one FIFO, a start level (entries pushed by
the host before the cores start) and one or two steps; each step is a set of
operations (host push, pop or clear; core push or pop) meant to reach the FIFO
in the same aclk cycle. A first calibration run measures when each kind of
operation reaches the FIFO, and tools/fifo_plan.py chooses the core programs
and host pclk edges from it. The verdict (tools/fifo_verdict.py) uses the
cycles the driver saw, so a case that did not line up is still judged on what
happened; `aligned` says whether every step lined up as planned.

Usage:
    tools/fifo_sweep.py calibrate          print the calibration
    tools/fifo_sweep.py check              the known cases (config) must give their class
    tools/fifo_sweep.py run SPACE          sweep a space (one, two); resumes from
                                           build/sweep/fifo-SPACE.csv
    tools/fifo_sweep.py classes [--check|--rejudge]
                                           rewrite (or compare) results/fifo-classes.json
                                           from results/fifo-*.csv.gz (no simulation);
                                           --rejudge writes rows judged differently back
Settings: config/fifo.toml [sweep].
"""
from __future__ import annotations

import csv
import json
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fifo_verdict as fv  # noqa: E402
import sweep_driver  # noqa: E402
from events_sweep import read_gz, write_gz  # noqa: E402
from fifo_plan import (HOST_OP, SPIN, case_id, parse_id, plan, preload, program,  # noqa: E402
                       pushed, space_cases, step_times)

COLUMNS = ["id", "level", "drain", "hostreads", "done", "trap", "trace", "class", "detail", "aligned"]
CLASSES_JSON = "results/fifo-classes.json"


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/fifo.toml").read_text())["sweep"]


def build() -> Path:
    c = load_cfg()
    return sweep_driver.build("fifo", c["work_dir"], c["build"]["sources"], c["build"]["headers"])


def simulate(lines: list[tuple[str, str]], sink, budget: float | None = None) -> int:
    return sweep_driver.simulate(build(), load_cfg()["sim"], lines, sink, budget, "fifo")


def case_line(cid: str, fifo: int, level: int, host: list[tuple[int, int, int]], progs: list[list[int]]) -> str:
    parts = ["case", cid, str(fifo), str(level)] + [f"{v:#x}" for v in preload(level)] + [str(len(host))]
    for pclk, op, value in host:
        parts += [str(pclk), str(op), f"{value:#x}"]
    for prog in progs:
        parts += [str(len(prog))] + [f"{w:#x}" for w in prog]
    return " ".join(parts)


# ---------------------------------------------------------------- calibration

def _first(row: dict, token: str, nth: int = 0) -> int:
    hits = [c for c, _n, toks in fv.parse_trace(row["trace"]) if c >= 0 for t in toks if t.startswith(token)]
    return hits[nth]


def calibrate() -> dict:
    """c0, cpi, phase and w of a core operation (core 0, FIFO 0); h0 and hgap of the host."""
    prog = load_cfg()["program"]

    def core(ops, fills, level=0):
        return (0, level, [], [program(0, 0, ops, fills, prog)] + [[SPIN]] * 3)
    cases = {
        "cal-p": core([(0, "p")], [[]]),
        "cal-q": core([(0, "q")], [[]], 1),
        "cal-nop": core([(0, "p")], [[0x13]]),
        "cal-phase": core([(0, "p")], [[None]]),
        "cal-hp": (0, 0, [(0, HOST_OP["p"], pushed("h", 0)), (0, HOST_OP["p"], pushed("h", 1))], [[SPIN]] * 4),
        "cal-hq": (0, 2, [(0, HOST_OP["q"], 0)], [[SPIN]] * 4),
        "cal-hc": (0, 1, [(0, HOST_OP["c"], 0)], [[SPIN]] * 4),
    }
    for a in "pq":
        for b in "pq":
            cases[f"cal-{a}{b}"] = core([(0, a), (1, b)], [[], []], 2)
    rows = {}
    lines = [(k, case_line(k, f, lv, host, progs)) for k, (f, lv, host, progs) in cases.items()]
    simulate(lines, lambda r: rows.__setitem__(r["id"], r))
    tok = {"p": "0p", "q": "0q"}
    c0 = {k: _first(rows[f"cal-{k}"], tok[k]) for k in "pq"}
    cal = {"c0": c0, "cpi": _first(rows["cal-nop"], "0p") - c0["p"],
           "phase": _first(rows["cal-phase"], "0p") - c0["p"],
           "w": {a: {b: _first(rows[f"cal-{a}{b}"], tok[b], 1 if a == b else 0) - _first(rows[f"cal-{a}{b}"], tok[a])
                     for b in "pq"} for a in "pq"},
           "h0": {"p": _first(rows["cal-hp"], "hp"), "q": _first(rows["cal-hq"], "hq"), "c": _first(rows["cal-hc"], "hc")}}
    cal["hgap"] = _first(rows["cal-hp"], "hp", 1) - cal["h0"]["p"]
    return cal


# ---------------------------------------------------------------- runs

def judge(row: dict, cal: dict) -> dict:
    fifo, level, steps = parse_id(row["id"])
    cls, detail = fv.judge(level, row)
    at = {c: {(t[0], t[1]) for t in toks if t != "D" and not t.startswith("W=")}
          for c, _n, toks in fv.parse_trace(row["trace"])}
    times = step_times(steps, cal, load_cfg()["pclk_div"])
    aligned = all(set(step) <= at.get(t, set()) for step, t in zip(steps, times))
    return {**row, "class": cls, "detail": detail, "aligned": int(aligned)}


def lines_for(cases, cal: dict) -> list[tuple[str, str]]:
    cfg = load_cfg()
    out = []
    for fifo, level, steps in cases:
        cid = case_id(fifo, level, steps)
        host, progs = plan(fifo, steps, cal, cfg)
        out.append((cid, case_line(cid, fifo, level, host, progs)))
    return out


def run_space(name: str, limit: int | None) -> int:
    cfg = load_cfg()
    cal = calibrate()
    part = ROOT / cfg["work_dir"] / f"fifo-{name}.csv"
    rows: dict[str, dict] = {}
    if part.exists():
        with part.open(newline="") as f:
            rows = {r["id"]: r for r in csv.DictReader(f)}
    cases = list(space_cases(name, cfg))
    todo = [c for c in cases if case_id(*c) not in rows][:limit]
    t0 = time.monotonic()
    with part.open("a", newline="") as f:
        out = csv.DictWriter(f, fieldnames=COLUMNS)
        if not rows:
            out.writeheader()

        def sink(r):
            r = judge(r, cal)
            out.writerow(r)
            f.flush()
            rows[r["id"]] = r
        n = simulate(lines_for(todo, cal), sink, budget=cfg["chunk_seconds"])
    left = len(cases) - len(rows)
    print(f"fifo: {name}: ran {n} cases in {time.monotonic() - t0:.1f} s; {len(rows)} done, {left} left")
    print("fifo: " + json.dumps(tally(rows.values())))
    if left == 0:
        dest = ROOT / cfg["results_dir"] / f"fifo-{name}.csv.gz"
        write_gz(dest, [{k: rows[case_id(*c)][k] for k in COLUMNS} for c in cases], COLUMNS)
        print(f"fifo: wrote {dest.relative_to(ROOT)}")
        classes(False)
    return 0


def classes(check: bool, rejudge: bool = False) -> int:
    """Rewrite (or, with check, compare) results/fifo-classes.json, judging every row again.
    With rejudge, rows judged differently now are written back to their csv.gz (no simulation)."""
    cfg = load_cfg()
    spaces = {}
    for path in sorted((ROOT / cfg["results_dir"]).glob("fifo-*.csv.gz")):
        rows = read_gz(path)
        bad = 0
        for r in rows:
            got = fv.judge(parse_id(r["id"])[1], r)
            if got != (r["class"], r["detail"]):
                bad += 1
                if not rejudge:
                    print(f"fifo: {path.name}: {r['id']} is judged differently now")
                    return 1
                r["class"], r["detail"] = got
        if bad:
            write_gz(path, rows, COLUMNS)
            print(f"fifo: {path.name}: {bad} rows judged again and written back")
        spaces[path.name[len("fifo-"):-len(".csv.gz")]] = rows
    text = json.dumps(fv.summarize(spaces), indent=2) + "\n"
    dest = ROOT / CLASSES_JSON
    if check:
        if not dest.exists() or dest.read_text() != text:
            print(f"fifo: {CLASSES_JSON} is stale; run tools/fifo_sweep.py classes")
            return 1
        print(f"fifo: {CLASSES_JSON} follows from {len(spaces)} result files")
        return 0
    dest.write_text(text)
    print(f"fifo: wrote {CLASSES_JSON}")
    return 0


def check() -> int:
    """Run the known cases of config/fifo.toml [[sweep.check]] and compare their class."""
    cfg = load_cfg()
    t0 = time.monotonic()
    cal = calibrate()
    want = {c["id"]: c["class"] for c in cfg["check"]}
    got = {}
    simulate(lines_for([parse_id(c) for c in want], cal), lambda r: got.__setitem__(r["id"], judge(r, cal)))
    return sweep_driver.report_check("fifo", want, got, t0)


def tally(rows) -> dict:
    rows = list(rows)
    return {**fv.classes_of(rows), "aligned": sum(int(r["aligned"]) for r in rows)}


def main(argv: list[str] | None = None) -> int:
    a = sweep_driver.parse_cli(__doc__, argv)
    if a.cmd == "calibrate":
        print(json.dumps(calibrate()))
        return 0
    if a.cmd == "check":
        return check()
    if a.cmd == "classes":
        return classes(a.check, a.rejudge)
    return run_space(a.space, a.limit)


if __name__ == "__main__":
    sys.exit(main())
