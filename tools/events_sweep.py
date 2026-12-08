#!/usr/bin/env python3
"""Sweep the BIO event register (the second block) in the RTL.

The driver sweep/events_main.cpp is built once (Verilator, in the pinned
bio-sim image, against the RTL in that image; flags of config/sweep.toml) and
runs many cases in one container. A case is a start value and one or two
slots; each slot is a set of writes (host, core 0-3; set or clear; a mask)
meant to reach the event register in the same aclk cycle. Every core runs the
same shape of program:

    lui/addi x6 ; lui/addi x7 ; nop * a ; W1 ; nop * b ; W2 ; jal x0,0

where W is `addi x28,xN,0` (set), `addi x29,xN,0` (clear) or, for a slot the
core does not write in, `addi x5,xN,0` (same timing, no event write). A first
calibration run measures when a core write and a host write reach the
aggregators, and the sled lengths and host pclk edges are chosen from it so
that the writes of a slot arrive together. The verdict (tools/events_verdict.py)
uses the cycle each write was seen in, so a case that did not line up is still
judged on what happened; `aligned` says whether it lined up.

Usage:
    tools/events_sweep.py calibrate          print the calibration
    tools/events_sweep.py check              the known cases (config) must give their class
    tools/events_sweep.py run SPACE          sweep a space (one, two); resumes from
                                             build/sweep/events-SPACE.csv
    tools/events_sweep.py classes [--check|--rejudge]
                                             rewrite (or compare) results/events-classes.json
                                             from results/events-*.csv.gz (no simulation);
                                             --rejudge writes rows judged differently back
Settings: config/events.toml [sweep].
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import events_verdict as ev  # noqa: E402
from events_plan import (CORES, SPIN, case_id, core_program, parse_id, plan,  # noqa: E402
                         space_cases, slot_times)
import sweep  # noqa: E402
from repro import ensure_image  # noqa: E402

COLUMNS = ["id", "status", "done", "trap", "arrivals", "class", "detail", "aligned"]
CLASSES_JSON = "results/events-classes.json"


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/events.toml").read_text())["sweep"]


# ---------------------------------------------------------------- driver

def build_dir() -> Path:
    scfg = sweep.load_cfg()
    b, e = scfg["build"], load_cfg()["build"]
    h = hashlib.sha256(sweep.image().encode())
    for part in (b["flags"], b["cflags"], b["top"]):
        h.update(repr(part).encode())
    for src in e["sources"] + e["headers"]:
        h.update((ROOT / src).read_bytes())
    return ROOT / load_cfg()["work_dir"] / f"events-obj-{h.hexdigest()[:12]}"


def build() -> Path:
    scfg, cfg = sweep.load_cfg(), load_cfg()
    obj = build_dir()
    exe = obj / "events_sim"
    if exe.exists():
        return exe
    for old in obj.parent.glob("events-obj-*"):
        shutil.rmtree(old)  # one events build is kept (they are rebuilt in about a minute)
    obj.mkdir(parents=True, exist_ok=True)
    b = scfg["build"]
    srcs = " ".join(f"/src/{s}" for s in cfg["build"]["sources"])
    script = (f"verilator {' '.join(b['flags'])} --top-module {b['top']} -f rtl.f {srcs} "
              f"--CFLAGS '{b['cflags']}' -Mdir /obj -o events_sim > /obj/build.log 2>&1")
    ensure_image(scfg["docker"], sweep.image())
    t0 = time.monotonic()
    r = subprocess.run(sweep.docker(scfg, obj) + ["-w", sweep.up_rtl_dir(), "--entrypoint", "sh",
                                                   sweep.image(), "-c", script], timeout=scfg["build_timeout_s"])
    if r.returncode != 0 or not exe.exists():
        print("\n".join((obj / "build.log").read_text().splitlines()[-20:]), file=sys.stderr)
        raise SystemExit(f"events: driver build failed (exit {r.returncode})")
    print(f"events: driver built in {time.monotonic() - t0:.1f} s ({obj.name})")
    return exe


def case_line(cid: str, start: int, host: list[tuple[int, str, int]], progs: list[list[int]]) -> str:
    parts = ["case", cid, f"{start:#x}", str(len(host))]
    for pclk, op, mask in host:
        parts += [str(pclk), "1" if op == "c" else "0", f"{mask:#x}"]
    for prog in progs:
        parts += [str(len(prog))] + [f"{w:#x}" for w in prog]
    return " ".join(parts)


def simulate(lines: list[tuple[str, str]], sink, budget: float | None = None) -> int:
    """Feed (id, case line) pairs to one container; `sink(row)` gets each output row as a dict."""
    scfg, cfg = sweep.load_cfg(), load_cfg()
    exe = build()
    proc = subprocess.Popen(sweep.docker(scfg, exe.parent) + ["--entrypoint", "/obj/events_sim", sweep.image()],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    proc.stdin.write("".join(f"param {k} {v}\n" for k, v in cfg["sim"].items()))
    header = proc.stdout.readline().rstrip("\n").split(",")
    t0, done = time.monotonic(), 0
    try:
        for cid, line in lines:
            if budget is not None and time.monotonic() - t0 > budget:
                break
            proc.stdin.write(line + "\n")
            proc.stdin.flush()
            while True:  # skip anything the RTL prints before the row
                out = proc.stdout.readline()
                if not out:
                    raise SystemExit(f"events: driver stopped at case {cid}")
                if out.startswith(cid + ","):
                    break
            sink(dict(zip(header, out.rstrip("\n").split(","))))
            done += 1
    finally:
        proc.stdin.close()
        proc.wait(timeout=60)
    return done


# ---------------------------------------------------------------- calibration

def calibrate() -> dict:
    """Cycle at which a write arrives: core write after no sled (c0), per nop (cpi),
    the next write after a write (w), host write at pclk 0 (h0) and back to back (hgap)."""
    cfg = load_cfg()
    one = core_program([("s", 1)], [0], cfg)
    sled = core_program([("s", 1)], [1], cfg)
    two = core_program([("s", 1), ("s", 2)], [0, 0], cfg)
    fill = core_program([None, ("s", 2)], [0, 0], cfg)
    phased = core_program([("s", 1)], [0], cfg, phase=1)
    idle = [SPIN]
    cases = {
        "cal-one": case_line("cal-one", 0, [], [one, idle, idle, idle]),
        "cal-sled": case_line("cal-sled", 0, [], [sled, idle, idle, idle]),
        "cal-two": case_line("cal-two", 0, [], [two, idle, idle, idle]),
        "cal-fill": case_line("cal-fill", 0, [], [fill, idle, idle, idle]),
        "cal-phase": case_line("cal-phase", 0, [], [phased, idle, idle, idle]),
        "cal-host": case_line("cal-host", 0, [(0, "s", 1), (0, "s", 2)], [idle] * CORES),
    }
    rows = {}
    simulate(list(cases.items()), lambda r: rows.__setitem__(r["id"], r))
    arr = {k: [a.cycle for a in ev.parse_arrivals(r["arrivals"]) if a.cycle >= 0] for k, r in rows.items()}
    cal = {"c0": arr["cal-one"][0], "cpi": arr["cal-sled"][0] - arr["cal-one"][0],
           "w": arr["cal-two"][1] - arr["cal-two"][0], "fill_w": arr["cal-fill"][0] - arr["cal-one"][0],
           "phase": arr["cal-phase"][0] - arr["cal-one"][0],
           "h0": arr["cal-host"][0], "hgap": arr["cal-host"][1] - arr["cal-host"][0], "arrivals": arr}
    return cal


# ---------------------------------------------------------------- runs

def judge(row: dict) -> dict:
    _start, slots = parse_id(row["id"])
    arrivals = ev.parse_arrivals(row["arrivals"])
    cls, detail = ev.classify(int(row["status"], 16), row["done"] == "1", int(row["trap"]), arrivals)
    return {**row, "class": cls, "detail": detail, "aligned": int(ev.aligned(arrivals, slots))}


def run_space(name: str, limit: int | None) -> int:
    cfg = load_cfg()
    cal = calibrate()
    part = ROOT / cfg["work_dir"] / f"events-{name}.csv"
    rows: dict[str, dict] = {}
    if part.exists():
        with part.open(newline="") as f:
            rows = {r["id"]: r for r in csv.DictReader(f)}
    cases = list(space_cases(name, cfg))
    todo = [(case_id(s, sl), s, sl) for s, sl in cases if case_id(s, sl) not in rows][:limit]
    lines = []
    for cid, start, slots in todo:
        host, progs = plan(start, slots, cal, cfg)
        lines.append((cid, case_line(cid, start, host, progs)))
    t0 = time.monotonic()
    with part.open("a", newline="") as f:
        out = csv.DictWriter(f, fieldnames=COLUMNS)
        if not rows:
            out.writeheader()

        def sink(r):
            r = judge(r)
            out.writerow(r)
            f.flush()
            rows[r["id"]] = r
        n = simulate(lines, sink, budget=cfg["chunk_seconds"])
    wall = time.monotonic() - t0
    left = len(cases) - len(rows)
    print(f"events: {name}: ran {n} cases in {wall:.1f} s; {len(rows)} done, {left} left")
    print("events: " + json.dumps(tally(rows.values())))
    if left == 0:
        dest = ROOT / cfg["results_dir"] / f"events-{name}.csv.gz"
        order = [case_id(s, sl) for s, sl in cases]
        write_gz(dest, [rows[c] for c in order])
        print(f"events: wrote {dest.relative_to(ROOT)}")
        classes(False)
    return 0


def write_gz(dest: Path, rows: list[dict]) -> None:
    buf = io.StringIO()
    out = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    out.writeheader()
    out.writerows({k: r[k] for k in COLUMNS} for r in rows)
    with gzip.GzipFile(dest, "wb", mtime=0) as g:
        g.write(buf.getvalue().encode())


def read_gz(path: Path) -> list[dict]:
    with gzip.open(path, "rt", newline="") as f:
        return list(csv.DictReader(f))


def classes(check: bool, rejudge: bool = False) -> int:
    """Rewrite (or, with check, compare) results/events-classes.json from the csv.gz files,
    judging every row again with the current verdict code. With rejudge, a row judged
    differently now is written back to its csv.gz instead of failing (no simulation)."""
    cfg = load_cfg()
    spaces = {}
    for path in sorted((ROOT / cfg["results_dir"]).glob("events-*.csv.gz")):
        rows = read_gz(path)
        again = [judge(r) for r in rows]
        bad = [r["id"] for r, a in zip(rows, again) if (r["class"], r["detail"], str(r["aligned"]))
               != (a["class"], a["detail"], str(a["aligned"]))]
        if bad and rejudge:
            write_gz(path, again)
            print(f"events: {path.name}: {len(bad)} rows judged again and written back")
            rows = again
        elif bad:
            print(f"events: {path.name}: {len(bad)} rows judged differently now, first {bad[0]}")
            return 1
        spaces[path.name[len("events-"):-len(".csv.gz")]] = rows
    text = json.dumps(ev.summarize(spaces), indent=2) + "\n"
    dest = ROOT / CLASSES_JSON
    if check:
        if not dest.exists() or dest.read_text() != text:
            print(f"events: {CLASSES_JSON} is stale; run tools/events_sweep.py classes")
            return 1
        print(f"events: {CLASSES_JSON} follows from {len(spaces)} result files")
        return 0
    dest.write_text(text)
    print(f"events: wrote {CLASSES_JSON}")
    return 0


def check() -> int:
    """Run the known cases of config/events.toml [[sweep.check]] and compare their class."""
    cfg = load_cfg()
    t0 = time.monotonic()
    cal = calibrate()
    lines, want = [], {}
    for c in cfg["check"]:
        start, slots = parse_id(c["id"])
        host, progs = plan(start, slots, cal, cfg)
        lines.append((c["id"], case_line(c["id"], start, host, progs)))
        want[c["id"]] = c["class"]
    got = {}
    simulate(lines, lambda r: got.__setitem__(r["id"], judge(r)))
    fails = 0
    for cid, cls in want.items():
        r = got[cid]
        ok = r["class"] == cls and r["aligned"] == 1
        fails += not ok
        print(f"  {'ok' if ok else 'FAIL':4} {cid}: {r['class']} aligned={r['aligned']} {r['detail']}")
    print(f"events-check: {len(want) - fails}/{len(want)} cases as expected; "
          f"{time.monotonic() - t0:.1f} s including the container")
    return 1 if fails else 0


def tally(rows) -> dict:
    t = {c: 0 for c in ev.CLASSES}
    t["aligned"] = 0
    for r in rows:
        t[r["class"]] += 1
        t["aligned"] += int(r["aligned"])
    return t


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("calibrate")
    sub.add_parser("check")
    c = sub.add_parser("classes")
    c.add_argument("--check", action="store_true")
    c.add_argument("--rejudge", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("space")
    r.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "calibrate":
        cal = calibrate()
        print(json.dumps(cal), "slots", slot_times(cal, load_cfg()))
        return 0
    if a.cmd == "check":
        return check()
    if a.cmd == "classes":
        return classes(a.check, a.rejudge)
    if a.cmd == "run":
        return run_space(a.space, a.limit)
    return 2


if __name__ == "__main__":
    sys.exit(main())
