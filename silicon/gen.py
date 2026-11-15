#!/usr/bin/env python3
"""Build the board replay programs and their RTL expectations.

Every test in config/silicon.toml becomes silicon/bins/<id>.bin (its program
words, little-endian, no external toolchain). Each program then runs in the
pinned bio-sim image once per `bio clk` value, set up the way dabao-console
sets up core 0: the same FIFO0 level triggers, the quantum divider the console
would pick for that clock, then the test's `rx`/`tx` steps. The FIFO0 words
read at every `rx` step are written to silicon/expected.json, so the board
expectation comes from the RTL and not from hand.

  python3 silicon/gen.py          rewrite silicon/bins/ and silicon/expected.json
  python3 silicon/gen.py --check  exit 1 when either differs from a fresh run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from repro import (SELFTEST_RE, check_rtl, ensure_image, load_toml,  # noqa: E402
                   run_container)

DRAIN_WORD_RE = re.compile(r"^\[fifo_drain\]\s+\[\d+\] = 0x([0-9a-f]{8})")
DRAIN_HEAD_RE = re.compile(r"^\[fifo_drain\] bank (\d+) ")
STEPS = ("rx", "tx")
FIFO = 0
DIV_MAX = 0xFFFF
DIV_SHIFT = 16


def compute_divider(fclk_hz: int, target_hz: int) -> tuple[int, int]:
    """Integer divider and resulting frequency, as bao1x-hal compute_dividers.

    The console calls it with ClockMode::TargetFreqInt: floor and floor + 1 of
    fclk / target are both tried and the one closer to the target wins (ties to
    the smaller divider). A target at or above fclk bypasses the divider (0).
    """
    if target_hz >= fclk_hz:
        return 0, fclk_hz
    ideal = max(fclk_hz // target_hz, 1)
    if ideal > DIV_MAX:
        return DIV_MAX, divided_freq(fclk_hz, DIV_MAX)
    best = None
    for div in (ideal, min(ideal + 1, DIV_MAX)):
        freq = divided_freq(fclk_hz, div)
        if best is None or abs(freq - target_hz) < abs(best[1] - target_hz):
            best = (div, freq)
    return best


def divided_freq(fclk_hz: int, div: int) -> int:
    """fclk / div rounded to nearest (compute_freq with no fractional part)."""
    return (fclk_hz + div // 2) // div


def check_config(cfg: dict) -> list[str]:
    errs = []
    ids = [t["id"] for t in cfg["test"]]
    if len(set(ids)) != len(ids):
        errs.append("duplicate test id")
    for c in cfg["clock"]:
        if not 0 < c["target_hz"] <= cfg["console_max_hz"]:
            errs.append(f"clock {c['id']}: target outside 1..{cfg['console_max_hz']} Hz")
    for t in cfg["test"]:
        if len(t["words"]) != len(t["asm"]):
            errs.append(f"{t['id']}: words and asm differ in length")
        if 4 * len(t["words"]) > cfg["imem_bytes"]:
            errs.append(f"{t['id']}: program larger than {cfg['imem_bytes']} bytes")
        if not t["steps"] or any(s not in STEPS for s in t["steps"]):
            errs.append(f"{t['id']}: steps must be a non-empty list of {STEPS}")
    return errs


def program_bytes(test: dict) -> bytes:
    return b"".join(struct.pack("<I", w) for w in test["words"])


def harness_config(test: dict, qdiv: int, cfg: dict) -> dict:
    """bio-sim command list mirroring the console: triggers, divider, load, start, steps."""
    cmds = [{"cmd": "fifo_event", "fifo": e["fifo"], "slot": e["slot"], "level": e["level"],
             "less_than": e["less_than"], "greater_than": e["greater_than"],
             "equal_to": e["equal_to"]} for e in cfg["fifo_events"]]
    cmds += [{"cmd": "poke", "name": r["name"], "value": r["value"]} for r in cfg["base_registers"]]
    cmds.append({"cmd": "poke", "name": cfg["quantum_register"], "value": f"0x{qdiv:08X}"})
    cmds.append({"cmd": "load", "core": 0, "bin": f"t/{test['id']}.bin"})
    cmds.append({"cmd": "start", "cores": [0], "restart": True, "clkdiv_restart": True})
    for step in test["steps"]:
        if step == "rx":
            cmds.append({"cmd": "run", "cycles": cfg["phase_cycles"], "stop_on_trap": False})
            cmds.append({"cmd": "fifo_drain", "bank": FIFO})
        else:
            cmds.append({"cmd": "fifo_write", "bank": FIFO,
                         "data": [f"0x{cfg['sentinel']['value']:08X}"]})
    return {"fclk_mhz": cfg["fclk_hz"] / 1e6, "commands": cmds}


def parse_drains(text: str) -> tuple[list[list[str]], str]:
    """FIFO words read by each fifo_drain, in order, and the self-test verdict."""
    drains: list[list[str]] = []
    selftest = "missing"
    for raw in text.replace("\r", "\n").splitlines():
        line = raw.strip()
        if m := SELFTEST_RE.match(line):
            selftest = m.group(1)
        elif m := DRAIN_HEAD_RE.match(line):
            drains.append([])
        elif (m := DRAIN_WORD_RE.match(line)) and drains:
            drains[-1].append(f"0x{m.group(1).upper()}")
    return drains, selftest


def run_key(test: dict, clock: dict) -> str:
    return f"{test['id']}--{clock['id']}"


def container_script(keys: list[str], sim: str, rtl_dir: str, rtl: dict) -> str:
    lines = ["set -u", f"cd {shlex.quote(rtl_dir)}"]
    lines.append(f"sha256sum {' '.join(shlex.quote(p) for p in sorted(rtl))} > /work/out/rtl.sha256")
    lines.append("cd /work")
    for k in keys:
        lines.append(f"{shlex.quote(sim)} t/{k}.jsonc > out/{k}.log 2>&1 || echo exit=$? >> out/{k}.log")
    return "\n".join(lines) + "\n"


def build_expected(cfg: dict, up: dict, clocks: dict, observed: dict) -> dict:
    tests = []
    for t in cfg["test"]:
        tests.append({
            "id": t["id"], "meaning": t["meaning"], "asm": t["asm"],
            "bin": f"bins/{t['id']}.bin",
            "sha256": hashlib.sha256(program_bytes(t)).hexdigest(),
            "steps": t["steps"],
            "rx": {c: observed[f"{t['id']}--{c}"] for c in clocks},
        })
    return {
        "generated_by": "silicon/gen.py (make silicon); do not edit by hand",
        "image": up["bio_sim"]["image"],
        "rtl_sha256": up["rtl_sha256"],
        "fclk_hz": cfg["fclk_hz"],
        "phase_cycles": cfg["phase_cycles"],
        "sentinel": f"0x{cfg['sentinel']['value']:08X}",
        "console": cfg["console"],
        "clocks": clocks,
        "tests": tests,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when outputs are stale")
    ap.add_argument("--config", default="config/silicon.toml")
    args = ap.parse_args(argv)

    cfg = load_toml(ROOT / args.config)
    up = load_toml(ROOT / "config/upstream.toml")
    errors = check_config(cfg)
    if errors:
        print("\n".join(f"config: {e}" for e in errors), file=sys.stderr)
        return 2

    clocks = {}
    for c in cfg["clock"]:
        div, freq = compute_divider(cfg["fclk_hz"], c["target_hz"])
        clocks[c["id"]] = {"target_hz": c["target_hz"], "divider": div, "actual_hz": freq,
                           "qdiv": f"0x{div << DIV_SHIFT:08X}"}

    work = ROOT / cfg["work_dir"]
    for sub in ("t", "out"):
        (work / sub).mkdir(parents=True, exist_ok=True)
        for old in (work / sub).iterdir():
            old.unlink()
    keys = []
    for t in cfg["test"]:
        (work / "t" / f"{t['id']}.bin").write_bytes(program_bytes(t))
        for c in cfg["clock"]:
            k = run_key(t, c)
            keys.append(k)
            qdiv = clocks[c["id"]]["divider"] << DIV_SHIFT
            (work / "t" / f"{k}.jsonc").write_text(json.dumps(harness_config(t, qdiv, cfg)) + "\n")

    image, rtl_dir, rtl = up["bio_sim"]["image"], up["bio_sim"]["image_rtl_dir"], up["rtl_sha256"]
    sim = ensure_image(cfg["docker"], image)
    (work / "run.sh").write_text(container_script(keys, sim, rtl_dir, rtl))
    run_container(cfg, image, work)

    errors = [f"rtl: {e}" for e in check_rtl((work / "out/rtl.sha256").read_text(), rtl)]
    observed = {}
    for t in cfg["test"]:
        for c in cfg["clock"]:
            k = run_key(t, c)
            log = work / "out" / f"{k}.log"
            drains, selftest = parse_drains(log.read_text(errors="replace") if log.exists() else "")
            if selftest != "PASS":
                errors.append(f"{k}: harness self-test {selftest}")
            if len(drains) != t["steps"].count("rx"):
                errors.append(f"{k}: {len(drains)} FIFO reads, expected {t['steps'].count('rx')}")
            observed[k] = drains
    if errors:
        print("\n".join(f"FAIL {e}" for e in errors), file=sys.stderr)
        return 1

    expected = json.dumps(build_expected(cfg, up, clocks, observed), indent=2) + "\n"
    outputs = {ROOT / cfg["expected"]: expected.encode()}
    outputs.update({ROOT / cfg["bins_dir"] / f"{t['id']}.bin": program_bytes(t) for t in cfg["test"]})
    stale = [p for p, data in outputs.items() if not p.exists() or p.read_bytes() != data]
    bins = ROOT / cfg["bins_dir"]
    extra = sorted(p for p in bins.glob("*.bin") if p not in outputs) if bins.is_dir() else []
    stale += extra
    if args.check:
        for p in stale:
            print(f"stale: {p.relative_to(ROOT)}", file=sys.stderr)
        print(f"silicon: {len(keys)} runs, {len(stale)} stale files")
        return 1 if stale else 0
    for p in extra:
        p.unlink()
    for p, data in outputs.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    print(f"silicon: {len(keys)} runs, {len(outputs)} files written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
