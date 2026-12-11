#!/usr/bin/env python3
"""Build and run a batch sweep driver in the pinned bio-sim image.

Shared by the sweeps of the second and third blocks (tools/events_sweep.py,
tools/fifo_sweep.py). A driver is a Verilator model of bio-sim's RTL with one
C++ main from sweep/; it reads `param` and `case` lines on stdin and prints one
CSV row per case. The build flags, image and container settings come from
config/sweep.toml; the sources from the caller's config.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import sweep  # noqa: E402
from repro import ensure_image  # noqa: E402


def build_dir(name: str, work_dir: str, sources: list[str], headers: list[str]) -> Path:
    """Build folder of driver `name`; its hash covers the image, flags and sources."""
    b = sweep.load_cfg()["build"]
    h = hashlib.sha256(sweep.image().encode())
    for part in (b["flags"], b["cflags"], b["top"]):
        h.update(repr(part).encode())
    for src in sources + headers:
        h.update((ROOT / src).read_bytes())
    return ROOT / work_dir / f"{name}-obj-{h.hexdigest()[:12]}"


def build(name: str, work_dir: str, sources: list[str], headers: list[str]) -> Path:
    """The driver executable `<name>_sim`, built once per hash (older builds removed)."""
    scfg = sweep.load_cfg()
    obj = build_dir(name, work_dir, sources, headers)
    exe = obj / f"{name}_sim"
    if exe.exists():
        return exe
    for old in obj.parent.glob(f"{name}-obj-*"):
        shutil.rmtree(old)  # one build per driver is kept (they are rebuilt in about a minute)
    obj.mkdir(parents=True, exist_ok=True)
    b = scfg["build"]
    srcs = " ".join(f"/src/{s}" for s in sources)
    script = (f"verilator {' '.join(b['flags'])} --top-module {b['top']} -f rtl.f {srcs} "
              f"--CFLAGS '{b['cflags']}' -Mdir /obj -o {name}_sim > /obj/build.log 2>&1")
    ensure_image(scfg["docker"], sweep.image())
    t0 = time.monotonic()
    r = subprocess.run(sweep.docker(scfg, obj) + ["-w", sweep.up_rtl_dir(), "--entrypoint", "sh",
                                                   sweep.image(), "-c", script], timeout=scfg["build_timeout_s"])
    if r.returncode != 0 or not exe.exists():
        print("\n".join((obj / "build.log").read_text().splitlines()[-20:]), file=sys.stderr)
        raise SystemExit(f"{name}: driver build failed (exit {r.returncode})")
    print(f"{name}: driver built in {time.monotonic() - t0:.1f} s ({obj.name})")
    return exe


def simulate(exe: Path, sim: dict, lines: list[tuple[str, str]], sink, budget: float | None = None,
             name: str = "sweep") -> int:
    """Feed (id, case line) pairs to one container running `exe`; `sink(row)` gets each row as a dict."""
    scfg = sweep.load_cfg()
    proc = subprocess.Popen(sweep.docker(scfg, exe.parent) + ["--entrypoint", f"/obj/{exe.name}", sweep.image()],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    proc.stdin.write("".join(f"param {k} {v}\n" for k, v in sim.items()))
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
                    raise SystemExit(f"{name}: driver stopped at case {cid}")
                if out.startswith(cid + ","):
                    break
            sink(dict(zip(header, out.rstrip("\n").split(","))))
            done += 1
    finally:
        proc.stdin.close()
        proc.wait(timeout=60)
    return done


def report_check(name: str, want: dict[str, str], got: dict[str, dict], t0: float) -> int:
    """Print each known case against its expected class (and lined up); 1 when one differs."""
    fails = 0
    for cid, cls in want.items():
        r = got[cid]
        ok = r["class"] == cls and r["aligned"] == 1
        fails += not ok
        print(f"  {'ok' if ok else 'FAIL':4} {cid}: {r['class']} aligned={r['aligned']} {r['detail']}")
    print(f"{name}-check: {len(want) - fails}/{len(want)} cases as expected; "
          f"{time.monotonic() - t0:.1f} s including the container")
    return 1 if fails else 0


def parse_cli(doc: str, argv: list[str] | None) -> argparse.Namespace:
    """The commands every sweep tool has: calibrate, check, classes [--check|--rejudge], run SPACE [--limit N]."""
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("calibrate")
    sub.add_parser("check")
    c = sub.add_parser("classes")
    c.add_argument("--check", action="store_true")
    c.add_argument("--rejudge", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("space")
    r.add_argument("--limit", type=int)
    return ap.parse_args(argv)
