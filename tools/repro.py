#!/usr/bin/env python3
"""Replay the known phantom-register cases in the official bio-sim image.

For every case in repro/cases.toml this script writes a small program
(`.bin`) and a harness configuration (`.jsonc`), runs all of them in ONE
container of the pinned bio-sim image, reads the cycle at which the
monitored pin rises (mark A) and falls (mark B), and compares both with the
expected values. Any difference fails the run (exit 1).

The same container run also hashes the RTL inside the image and compares it
with config/upstream.toml, so the result is tied to the pinned sources.

Usage:
    tools/repro.py            all cases; rewrites repro/RESULTS.md
    tools/repro.py --quick    cases marked `quick = true`; writes nothing tracked
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NONE = "none"

EDGE_RE = re.compile(r"^\[mon\] cyc=(\d+) .*: (\d) -> (\d)\s*$")
DONE_RE = re.compile(r"^\[done\] .*\((\d+) cycles\)")
SELFTEST_RE = re.compile(r"^\[selftest\] .*-> (\w+)")


@dataclass
class Case:
    id: str
    meaning: str
    qdiv: int
    mark_a: int
    mark_b: int | str
    max_cycles: int
    words: list[int]
    label: str
    quick: bool


@dataclass
class Observed:
    mark_a: int | str
    mark_b: int | str
    cycles: int | None
    selftest: str


def load_toml(path: Path) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def build_cases(spec: dict, cfg: dict) -> list[Case]:
    """Expand repro/cases.toml into concrete programs."""
    prog = spec["program"]
    out = []
    for c in spec["case"]:
        if "word" in c:
            w, label = c["word"], f"{c['word']:08x}"
        else:
            lo, hi = c["half"]
            w, label = lo | (hi << 16), f"{lo:04x} + {hi:04x}"
        mask = bool(c.get("mask", False))
        words = list(prog["prefix"])
        if mask:
            words.insert(len(words) - 1, prog["mask_prefix"])
        words += [w] + list(prog["suffix"])
        out.append(Case(
            id=c["id"], meaning=c["meaning"], qdiv=c["qdiv"],
            mark_a=prog["mark_a_mask"] if mask else prog["mark_a"],
            mark_b=c["mark_b"],
            max_cycles=c.get("max_cycles", cfg["default_max_cycles"]),
            words=words, label=label, quick=bool(c.get("quick", False)),
        ))
    ids = [c.id for c in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case id in cases file")
    return out


def program_bytes(case: Case) -> bytes:
    return b"".join(struct.pack("<I", w) for w in case.words)


def harness_config(case: Case, cfg: dict) -> dict:
    regs = [dict(r) for r in cfg["base_registers"]]
    regs.append({"name": cfg["quantum_register"], "value": f"0x{case.qdiv:08X}"})
    return {
        "fclk_mhz": cfg["fclk_mhz"],
        "firmware": f"t/{case.id}.bin",
        "load_core": cfg["core"],
        "registers": regs,
        "start": {"cores": [cfg["core"]], "restart": True, "clkdiv_restart": True},
        "monitor": [{"signal": cfg["monitor_signal"], "bit": cfg["monitor_bit"]}],
        "run": {"max_cycles": case.max_cycles, "stop_on_trap": True},
    }


def container_script(cases: list[Case], sim: str, rtl_dir: str, rtl: dict) -> str:
    """Shell script run inside the image: hash the RTL, then every case."""
    lines = ["set -u", f"cd {shlex.quote(rtl_dir)}"]
    files = " ".join(shlex.quote(p) for p in sorted(rtl))
    lines.append(f"sha256sum {files} > /work/out/rtl.sha256")
    lines.append("cd /work")
    for c in cases:
        lines.append(f"{shlex.quote(sim)} t/{c.id}.jsonc > out/{c.id}.log 2>&1"
                     f" || echo exit=$? >> out/{c.id}.log")
    return "\n".join(lines) + "\n"


def parse_log(text: str) -> Observed:
    rise = fall = None
    cycles = None
    selftest = "missing"
    for raw in text.replace("\r", "\n").splitlines():
        line = raw.strip()
        if m := SELFTEST_RE.match(line):
            selftest = m.group(1)
        elif m := EDGE_RE.match(line):
            cyc, a, b = int(m.group(1)), m.group(2), m.group(3)
            if a == "0" and b == "1" and rise is None:
                rise = cyc
            elif a == "1" and b == "0" and rise is not None and fall is None:
                fall = cyc
        elif m := DONE_RE.match(line):
            cycles = int(m.group(1))
    return Observed(rise if rise is not None else NONE,
                    fall if fall is not None else NONE, cycles, selftest)


def check_case(case: Case, obs: Observed) -> list[str]:
    errs = []
    if obs.selftest != "PASS":
        errs.append(f"harness self-test {obs.selftest}")
    if obs.cycles is None:
        errs.append("simulation did not finish")
    if obs.mark_a != case.mark_a:
        errs.append(f"mark A {obs.mark_a}, expected {case.mark_a}")
    if obs.mark_b != case.mark_b:
        errs.append(f"mark B {obs.mark_b}, expected {case.mark_b}")
    return errs


def check_rtl(text: str, rtl: dict) -> list[str]:
    got = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2:
            got[parts[1].lstrip("*")] = parts[0]
    return [f"{p}: sha256 {got.get(p, 'missing')}, pinned {h}"
            for p, h in sorted(rtl.items()) if got.get(p) != h]


def render_table(cases: list[Case], seen: dict[str, Observed], image: str) -> str:
    rows = [
        "# Replay results",
        "",
        "Generated by `tools/repro.py` (`make repro`); do not edit by hand.",
        f"Image: `{image}`.",
        "Mark A / mark B: cycle at which `gpio_out[0]` rises / falls; `none` = no edge within the cycle limit.",
        "",
        "| Case | Instruction under test | Meaning | `sfr_qdiv0` | Cycle limit"
        " | Mark A | Mark B expected | Mark B observed | Match |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cases:
        o = seen[c.id]
        ok = "yes" if not check_case(c, o) else "**NO**"
        rows.append(f"| {c.id} | `{c.label}` | {c.meaning} | `0x{c.qdiv:08X}` | {c.max_cycles}"
                    f" | {o.mark_a} | {c.mark_b} | {o.mark_b} | {ok} |")
    return "\n".join(rows) + "\n"


def ensure_image(docker: str, image: str) -> str:
    """Pull the pinned image if it is not present; return its entrypoint."""
    insp = [docker, "image", "inspect", image, "--format", "{{json .Config.Entrypoint}}"]
    r = subprocess.run(insp, capture_output=True, text=True)
    if r.returncode != 0:
        subprocess.run([docker, "pull", image], check=True)
        r = subprocess.run(insp, capture_output=True, text=True, check=True)
    entry = json.loads(r.stdout)
    if not entry:
        raise RuntimeError(f"image {image} has no entrypoint")
    return entry[0]


def run_container(cfg: dict, image: str, work: Path) -> None:
    uid = f"{os.getuid()}:{os.getgid()}"
    cmd = [cfg["docker"], "run", "--rm", f"--cpus={cfg['cpus']}", "--network", "none",
           "--user", uid, "-v", f"{work}:/work", "--entrypoint", "sh", image, "/work/run.sh"]
    subprocess.run(cmd, check=True, timeout=cfg["container_timeout_s"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--quick", action="store_true", help="run the quick subset only")
    ap.add_argument("--config", default="config/repro.toml")
    ap.add_argument("--cases", default="repro/cases.toml")
    args = ap.parse_args(argv)

    cfg = load_toml(ROOT / args.config)
    up = load_toml(ROOT / "config/upstream.toml")
    image, rtl_dir, rtl = up["bio_sim"]["image"], up["bio_sim"]["image_rtl_dir"], up["rtl_sha256"]
    cases = build_cases(load_toml(ROOT / args.cases), cfg)
    if args.quick:
        cases = [c for c in cases if c.quick]

    work = ROOT / cfg["work_dir"]
    for sub in ("t", "out"):
        (work / sub).mkdir(parents=True, exist_ok=True)
        for old in (work / sub).iterdir():
            old.unlink()
    for c in cases:
        (work / "t" / f"{c.id}.bin").write_bytes(program_bytes(c))
        (work / "t" / f"{c.id}.jsonc").write_text(json.dumps(harness_config(c, cfg)) + "\n")

    sim = ensure_image(cfg["docker"], image)
    (work / "run.sh").write_text(container_script(cases, sim, rtl_dir, rtl))
    t0 = time.monotonic()
    run_container(cfg, image, work)
    wall = time.monotonic() - t0

    errors = [f"rtl: {e}" for e in check_rtl((work / "out/rtl.sha256").read_text(), rtl)]
    seen = {}
    for c in cases:
        log = work / "out" / f"{c.id}.log"
        seen[c.id] = parse_log(log.read_text(errors="replace") if log.exists() else "")
        errors += [f"{c.id}: {e}" for e in check_case(c, seen[c.id])]

    if not args.quick:
        (ROOT / cfg["results"]).write_text(render_table(cases, seen, image))
    mode = "quick" if args.quick else "full"
    matched = sum(1 for c in cases if not check_case(c, seen[c.id]))
    print(f"repro ({mode}): {len(cases)} cases, {matched} match,"
          f" container wall time {wall:.1f} s")
    for e in errors:
        print(f"  FAIL {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
