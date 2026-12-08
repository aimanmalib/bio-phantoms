#!/usr/bin/env python3
"""Run the terminal part of the 10-minute live demo (`make live-demo`), step by step, with times.

The steps come from config/live_demo.toml; the talk around them is docs/LIVE-DEMO.md.
A step either runs a command (its exit code must be 0) or shows repository data:
lines of a file, a text waveform drawn from demo/stuck/RESULTS.md, or the board kit
and its result files. The run ends with a table of step times, also written to the
rehearsal log. Exit 1 when a step fails, when the whole run is over `budget_s`, or
when a step changed a tracked file (the demo must leave the tree as it found it).

    python3 tools/live_demo.py            # run every step
    python3 tools/live_demo.py --pause    # wait for Enter between steps (live)
    python3 tools/live_demo.py --plan     # list the steps, run nothing
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import figures  # noqa: E402

CONFIG = Path("config/live_demo.toml")
SHOWS = ("excerpt", "wave", "board")


def load_config(root: Path, path: Path = CONFIG) -> dict:
    with open(root / path, "rb") as fh:
        cfg = tomllib.load(fh)
    ids = [s["id"] for s in cfg["step"]]
    if len(set(ids)) != len(ids):
        raise ValueError(f"live demo: duplicate step id in {ids}")
    for s in cfg["step"]:
        if ("run" in s) == ("show" in s):
            raise ValueError(f"live demo: step {s['id']!r} needs exactly one of run / show")
        if "show" in s and s["show"] not in SHOWS:
            raise ValueError(f"live demo: step {s['id']!r} shows unknown {s['show']!r}")
    return cfg


def excerpt(text: str, match: str, lines: int) -> list[str]:
    """The first ``lines`` lines of ``text`` that contain ``match``."""
    return [ln.rstrip() for ln in text.splitlines() if match in ln][:lines]


def section(text: str, name: str, lines: int) -> list[str]:
    """The lines under the unindented heading ``name`` up to the next one (at most ``lines``)."""
    out, inside = [], False
    for ln in text.splitlines():
        if ln and not ln[0].isspace():
            if inside:
                break
            inside = ln.strip() == name
            continue
        if inside:
            out.append(ln.rstrip())
    return [ln for ln in out if ln.strip()][:lines]


def wave(text: str, wcfg: dict) -> list[str]:
    """One text line per build: low until its first rise, high after; the outcome at the end."""
    demo = figures.parse_results(text, "stuck")
    cycles, width = wcfg["cycles"], wcfg["width"]
    rows = []
    for name in wcfg["builds"]:
        run = demo.runs[name]
        if run.rise is None:
            line, note = wcfg["low"] * width, f"no rise in {run.limit:,} cycles"
        else:
            at = min(width, round(width * run.rise / cycles))
            line, note = wcfg["low"] * at + wcfg["high"] * (width - at), f"rises at cycle {run.rise}"
        rows.append(f"{name:<8} {run.pin:<13} {line}  {note}")
    rows.append(f"{'':<8} {'cycle':<13} 0{'':<{width - 1 - len(str(cycles))}}{cycles}")
    return rows


def board(root: Path, step: dict) -> list[str]:
    out = section((root / step["file"]).read_text(), step["section"], step["lines"])
    found = sorted((root / step["results"]).glob("*.json")) if (root / step["results"]).is_dir() else []
    out.append("")
    if found:
        out += [f"board result: {p.relative_to(root)}" for p in found]
    else:
        out.append(f"No board result files in {step['results']}/ yet: the kit has not run on a board.")
    return out


def show(root: Path, cfg: dict, step: dict) -> list[str]:
    kind = step["show"]
    if kind == "excerpt":
        return excerpt((root / step["file"]).read_text(), step["match"], step["lines"])
    if kind == "wave":
        return wave((root / cfg["wave"]["results"]).read_text(), cfg["wave"])
    return board(root, step)


def tracked_changes(root: Path) -> str:
    r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root,
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def run_steps(root: Path, cfg: dict, pause: bool = False, out=sys.stdout) -> tuple[list[dict], float]:
    done, start = [], time.monotonic()
    for i, step in enumerate(cfg["step"]):
        if pause and i:
            input(cfg["pause_prompt"])
        print(f"\n== {step['id']}: {step['title']}", file=out, flush=True)
        t0 = time.monotonic()
        if "run" in step:
            print("$ " + " ".join(step["run"]), file=out, flush=True)
            ok = subprocess.run(step["run"], cwd=root, stdout=out, stderr=subprocess.STDOUT).returncode == 0
        else:
            try:
                print("\n".join(show(root, cfg, step)), file=out, flush=True)
                ok = True
            except (OSError, KeyError, ValueError) as err:
                print(f"live demo: {err}", file=out)
                ok = False
        done.append({"id": step["id"], "ok": ok, "s": time.monotonic() - t0})
        if not ok:
            break
    return done, time.monotonic() - start


def report(done: list[dict], total: float, budget: float, steps: int) -> tuple[list[str], bool]:
    lines = [f"{d['id']:<10} {'ok' if d['ok'] else 'FAILED':<7} {d['s']:6.1f} s" for d in done]
    ok = len(done) == steps and all(d["ok"] for d in done) and total <= budget
    lines.append(f"live demo: {sum(d['ok'] for d in done)} of {steps} steps ok, "
                 f"{total:.1f} s of a {budget:g} s budget{'' if total <= budget else ' (OVER)'}")
    return lines, ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pause", action="store_true", help="wait for Enter between steps")
    ap.add_argument("--plan", action="store_true", help="list the steps and run nothing")
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    cfg = load_config(args.root)
    if args.plan:
        for s in cfg["step"]:
            print(f"{s['id']:<10} {' '.join(s['run']) if 'run' in s else 'show ' + s['show']:<26} {s['title']}")
        return 0
    before = tracked_changes(args.root)
    done, total = run_steps(args.root, cfg, pause=args.pause)
    lines, ok = report(done, total, cfg["budget_s"], len(cfg["step"]))
    after = tracked_changes(args.root)
    if after != before:
        lines.append("live demo: tracked files changed during the run:\n" + after.rstrip())
        ok = False
    print("\n" + "\n".join(lines))
    log = args.root / cfg["log"]
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n" + "\n".join(lines) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
