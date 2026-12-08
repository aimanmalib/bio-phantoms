#!/usr/bin/env python3
"""Measure whether a set of the BIO event register reaches SFR_EVENT_STATUS.

In bio_bdma.sv, aggregated_events has two drivers: bits [23:0] come from the
event_aggregator cell, bits [31:24] from an always_ff. Verilator 5.020 builds
the word as one variable and writes it back from the always_ff's delayed
copy, so a new [23:0] can be lost. `split_var` (sweep/split.vlt) builds the
two parts separately. This tool runs the same script on both builds
(ADR 0023). The RTL is not modified. Settings: config/split.toml.

Usage:
    tools/split_check.py biosim   the pinned bio-sim harness as published, then
                                  rebuilt by its own Makefile with sweep/split.vlt
    tools/split_check.py sweep    cases from results/sweep-*.csv.gz again through
                                  sweep/sweep_main.cpp built as committed (control:
                                  no difference) and with sweep/split.vlt
    tools/split_check.py all      both; writes results/split-check.json
"""
from __future__ import annotations

import argparse
import collections
import copy
import csv
import gzip
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import sweep  # noqa: E402
from repro import ensure_image  # noqa: E402

SPLIT_VLT = "sweep/split.vlt"
PROBE_LINE = re.compile(r'-var\s+"aggregated_events"')
PEEK = re.compile(r"^\[peek\] sfr @0x040 = 0x([0-9a-f]{8})$", re.M)
FIFO_READ = re.compile(r"^\[fifo_read\]\s+\[0\] = 0x([0-9a-f]{8})$", re.M)


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/split.toml").read_text())


# ---------------------------------------------------------------- bio-sim

def i_type(rd: int, rs1: int, imm: int) -> int:
    """addi rd, rs1, imm (imm in -2048..2047)."""
    if not -2048 <= imm < 2048:
        raise ValueError(f"immediate {imm} out of range")
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (rd << 7) | 0x13


def core_program(b: dict) -> list[int]:
    """addi x28,x0,core_set ; addi x16,x0,core_push ; jal x0,0."""
    return [i_type(28, 0, b["core_set"]), i_type(16, 0, b["core_push"]), 0x0000006F]


def biosim_script(b: dict, bin_name: str) -> dict:
    """The bio-sim command list: four reads of sfr_event_status and one FIFO0 pop."""
    status = {"cmd": "peek", "name": "sfr_event_status"}
    return {"commands": [
        status,
        {"cmd": "poke", "name": "sfr_event_set", "value": f"{b['host_set']:#x}"},
        {"cmd": "run", "cycles": b["host_cycles"]}, status,
        {"cmd": "poke", "name": "sfr_event_clr", "value": f"{b['host_clr']:#x}"},
        {"cmd": "run", "cycles": b["host_cycles"]}, status,
        {"cmd": "load", "core": 0, "bin": bin_name},
        {"cmd": "start", "cores": [0], "restart": True, "clkdiv_restart": True},
        {"cmd": "run", "cycles": b["core_cycles"]}, status,
        {"cmd": "fifo_read", "bank": 0, "count": 1},
    ]}


def rtl_expect(b: dict) -> list[int]:
    """sfr_event_status after each step, read from the RTL (bits [23:0], FIFOs empty)."""
    after_set = b["host_set"]
    after_clr = after_set & ~b["host_clr"]
    return [0, after_set, after_clr, after_clr | b["core_set"]]


def parse_log(text: str) -> dict:
    status = [int(v, 16) for v in PEEK.findall(text)]
    fifo = FIFO_READ.findall(text)
    return {"status": status, "fifo0": int(fifo[0], 16) if fifo else None}


def label(status: list[int], fifo0: int | None, b: dict) -> str:
    if fifo0 != b["core_push"]:
        return "core did not run"
    return "as the RTL" if status == rtl_expect(b) else "sets lost"


def docker_base(work: Path) -> list[str]:
    return ["docker", "run", "--rm", "--cpus=1", "--network", "none",
            "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{ROOT}:/src:ro", "-v", f"{work}:/w", "-w", "/w"]


def split_build_script(rtl_dir: str) -> str:
    """Rebuild the harness with its own Makefile; the only change is one more Verilator file."""
    return (f"set -e; cp -r {rtl_dir} /tmp/bs; rm -rf /tmp/bs/build; "
            f"make -C /tmp/bs build VERILATOR='verilator /src/{SPLIT_VLT}' > /w/split-build.log 2>&1; "
            "cp /tmp/bs/build/bio_sim /w/bio_sim_split")


def biosim(cfg: dict) -> dict:
    b = cfg["biosim"]
    up = tomllib.loads((ROOT / "config/upstream.toml").read_text())["bio_sim"]
    image, rtl_dir = up["image"], up["image_rtl_dir"]
    key = hashlib.sha256((image + (ROOT / SPLIT_VLT).read_text()).encode()).hexdigest()[:12]
    work = ROOT / cfg["work_dir"] / f"biosim-{key}"
    work.mkdir(parents=True, exist_ok=True)
    (work / "core.bin").write_bytes(b"".join(struct.pack("<I", w) for w in core_program(b)))
    (work / "script.json").write_text(json.dumps(biosim_script(b, "core.bin")) + "\n")
    ensure_image("docker", image)
    base = docker_base(work)
    if not (work / "bio_sim_split").exists():
        t0 = time.monotonic()
        r = subprocess.run(base + ["--tmpfs", "/tmp:exec,size=3g", "--entrypoint", "sh", image, "-c",
                                   split_build_script(rtl_dir)], timeout=b["build_timeout_s"])
        if r.returncode != 0:
            raise SystemExit(f"split-check: bio-sim rebuild failed (exit {r.returncode}), see {work}/split-build.log")
        print(f"split-check: bio-sim rebuilt with {SPLIT_VLT} in {time.monotonic() - t0:.0f} s")
    out = {"image": image, "script": biosim_script(b, "core.bin")["commands"], "rtl_expect": rtl_expect(b)}
    for name, exe in (("published", f"{rtl_dir}/build/bio_sim"), ("split_var", "/w/bio_sim_split")):
        r = subprocess.run(base + ["--entrypoint", exe, image, "script.json"], capture_output=True, text=True,
                           timeout=b["run_timeout_s"])
        got = parse_log(r.stdout)
        got["verdict"] = label(got["status"], got["fifo0"], b)
        out[name] = got
        print(f"split-check: bio-sim {name}: sfr_event_status "
              + " ".join(f"{v:#010x}" for v in got["status"]) + f" ({got['verdict']})")
    return out


# ---------------------------------------------------------------- first sweep driver

def probes_vlt(text: str) -> str:
    """sweep/sweep.vlt without the aggregated_events probe (a public variable is not split)."""
    lines = text.splitlines(keepends=True)
    kept = [ln for ln in lines if not PROBE_LINE.search(ln)]
    if len(lines) - len(kept) != 1:
        raise SystemExit("split-check: expected one aggregated_events line in sweep/sweep.vlt")
    return "".join(kept)


def variant_cfg(cfg: dict, base: dict, split: bool) -> dict:
    """The sweep settings for one build in its own work dir (build/sweep is left alone).

    split=False: sweep/sweep.vlt as committed (the build behind results/).
    split=True: the same probes without aggregated_events, plus sweep/split.vlt."""
    out = copy.deepcopy(base)
    work = Path(cfg["work_dir"]) / ("sweep-split" if split else "sweep-published")
    (ROOT / work).mkdir(parents=True, exist_ok=True)
    out["work_dir"] = str(work)
    if split:
        vlt = work / "probes.vlt"
        (ROOT / vlt).write_text(probes_vlt((ROOT / "sweep/sweep.vlt").read_text()))
        out["build"]["sources"] = [s for s in base["build"]["sources"] if not s.endswith(".vlt")] + [str(vlt), SPLIT_VLT]
        out["build"]["cflags"] = base["build"]["cflags"] + " -DSWEEP_SPLIT_EVENTS"
    return out


def run_rows(vcfg: dict, cases: list[tuple[str, int, str]], reuse: bool) -> dict[str, dict]:
    """Raw rows of `cases` from one build, kept in its work dir for --reuse."""
    raw = ROOT / vcfg["work_dir"] / "rows.json.gz"
    rows: dict[str, dict] = json.loads(gzip.decompress(raw.read_bytes())) if reuse and raw.exists() else {}
    if any(cid not in rows for cid, _, _ in cases):
        t0 = time.monotonic()
        n = sweep.simulate(vcfg, cases, lambda h, v: rows.__setitem__(v[0], dict(zip(h, v))))
        print(f"split-check: {n} cases through {vcfg['work_dir']} in {time.monotonic() - t0:.0f} s")
        raw.write_bytes(gzip.compress(json.dumps(rows).encode()))
    return rows


def read_rows(base: dict, space: str, ctx: str) -> list[dict]:
    path = ROOT / base["results_dir"] / f"sweep-{space}-{ctx}.csv.gz"
    with gzip.open(path, "rt", newline="") as f:
        return list(csv.DictReader(f))


def pick(rows: list[dict], cap: int | None) -> list[dict]:
    """Rows where an event release was attempted; at most `cap`, at a fixed step."""
    hit = [r for r in rows if r["released"] != "-1"]
    if cap is None or len(hit) <= cap:
        return hit
    step = -(-len(hit) // cap)
    return hit[::step]


def verdict_row(r: dict) -> dict:
    """The row without wb_events: hex, informative only, and in the split build a host read."""
    return {k: v for k, v in r.items() if k != "wb_events"}


def compare_rows(old: dict, new: dict, columns: list[str]) -> list[str]:
    return [c for c in columns if old[c] != new[c]]


def sweep_part(cfg: dict, reuse: bool = False) -> dict:
    base = sweep.load_cfg()
    s = cfg["sweep"]
    groups = [(sp, ctx, s["sample_max"]) for sp, ctx in s["rerun"]] + [(sp, ctx, None) for sp, ctx in s["control"]]
    picked: dict[tuple[str, str], list[dict]] = {}
    old_all: dict[str, dict] = {}
    cases = []
    for sp, ctx, cap in groups:
        rows = read_rows(base, sp, ctx)
        old_all.update({r["id"]: r for r in rows})
        chosen = rows if cap is None else pick(rows, cap)
        picked[(sp, ctx)] = chosen
        cases += [(r["id"], int(r["word"], 16), ctx) for r in chosen]
    for ctx in sorted({ctx for _, ctx, _ in groups}):
        cases += [(sweep.case_id(w, ctx), w, ctx) for w in sweep.controls(base)]
    cases = list(dict.fromkeys(cases))
    out = {}
    for name, split in (("sweep.vlt", False), ("split_var", True)):
        new = run_rows(variant_cfg(cfg, base, split), cases, reuse)
        out[name] = {"files": []}
        for (sp, ctx), chosen in picked.items():
            f = summarise(base, s["host_columns"], sp, ctx, chosen, old_all, new)
            out[name]["files"].append(f)
            print(f"  {name} {sp} {ctx}: {f['cases']} cases, host columns differ in {f['host_differ']}, "
                  f"released {f['released_old']} > {f['released_new']}, class changed {f['class_changed']}")
    return out


def summarise(base: dict, columns: list[str], sp: str, ctx: str, chosen: list[dict], old_all: dict,
              new: dict) -> dict:
    mask = base["contexts"][ctx]["mask"]
    b_old, b_new = sweep.baselines(old_all, ctx, base), sweep.baselines(new, ctx, base)
    cols, rel_old, rel_new, moves = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    differ = 0
    for r in chosen:
        n = new[r["id"]]
        diff = compare_rows(r, n, columns)
        differ += bool(diff)
        cols.update(diff)
        rel_old[r["released"]] += 1
        rel_new[n["released"]] += 1
        w = int(r["word"], 16)
        c_old = sweep.classify(verdict_row(r), w, mask, b_old, base)[0]
        c_new = sweep.classify(verdict_row(n), w, mask, b_new, base)[0]
        if c_old != c_new:
            moves[f"{c_old} > {c_new}"] += 1
    return {"space": sp, "ctx": ctx, "cases": len(chosen), "host_differ": differ,
            "columns": dict(sorted(cols.items())), "released_old": dict(sorted(rel_old.items())),
            "released_new": dict(sorted(rel_new.items())), "class_changed": sum(moves.values()),
            "class_moves": dict(moves.most_common())}


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("part", choices=["biosim", "sweep", "all"])
    ap.add_argument("--reuse", action="store_true", help="sweep: reuse the raw rows of the last run in work_dir")
    args = ap.parse_args(argv)
    cfg = load_cfg()
    path = ROOT / cfg["result"]
    result = json.loads(path.read_text()) if path.exists() else {}
    if args.part in ("biosim", "all"):
        result["biosim"] = biosim(cfg)
    if args.part in ("sweep", "all"):
        result["sweep"] = sweep_part(cfg, args.reuse)
    path.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(f"split-check: wrote {cfg['result']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
