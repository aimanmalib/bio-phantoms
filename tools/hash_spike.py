#!/usr/bin/env python3
"""Run the Keccak core of the Baochip-1x hash engine in simulation (ADR 0039).

Two other teams use the engine's "SHA3" mode on their boards as a raw
Keccak-f[1600] permutation; one of them read back lane 0 of the permuted
all-zero state as f1258f7940e1dde7, high 32-bit word first. This tool runs the
published RTL of the core (hashcore_sha3.sv) in Verilator, permutes the
all-zero state, its result and a set of random states, and compares every lane
with spec/hash_spec.py. It also reads two more RTL files for what the core
alone does not show: the steps of the SHA3 mode (no padding step) and the
order of the two 32-bit halves of each lane in memory.

Usage:
    tools/hash_spike.py fetch          fetch the pinned RTL into build/upstream/hash and check its hashes
    tools/hash_spike.py bundle DIR     put the RTL, sweep/hash_main.cpp and the commands in DIR
    tools/hash_spike.py run            bundle, build and run in the pinned bio-sim image, then judge
    tools/hash_spike.py judge OUTDIR   read OUTDIR/out-hash.txt and write results/hash-spike.json
                                       (exit 1 when a lane differs or a reading of the RTL fails)
Settings: config/hash.toml.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
import hash_spec as hs  # noqa: E402
from pke_spike import cli, fetch, rtl_hashes  # noqa: E402

RESULT = "results/hash-spike.json"
BUILD = """#!/bin/sh
set -eu
B=$(pwd)
OUT=${OUT:-$B/out}
mkdir -p "$OUT"
verilator --version > "$OUT/verilator.txt"
cd "$B/rtl/rtl/modules"
verilator $(cat "$B/flags.txt") --cc --exe --build -j 2 -Icommon/rtl --top-module hashcore_sha3 \\
  -Mdir "$B/obj" crypto_hash/rtl/hashcore_sha3.sv "$B/hash_main.cpp" > "$B/build.log" 2>&1 \\
  || { grep -m8 -B2 -E "error|Error" "$B/build.log"; exit 1; }
"$B/obj/Vhashcore_sha3" < "$B/cmds-hash.txt" > "$OUT/out-hash.txt"
"""


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/hash.toml").read_text())


def states(cfg: dict) -> list[tuple[str, list[int]]]:
    """Named input states: all-zero, its permutation, then the seeded random ones."""
    zero = [0] * 25
    rng = random.Random(cfg["states"]["seed"])
    rand = [(f"random-{i}", [rng.getrandbits(64) for _ in range(25)]) for i in range(cfg["states"]["count"])]
    return [("zero", zero), ("zero-twice", hs.keccak_f(zero))] + rand


def commands(cfg: dict) -> list[str]:
    lines = ["reset"] + [f"table {i} {w:016x}" for i, w in enumerate(hs.rtl_tables())]
    mx = cfg["sim"]["max_cycles"]
    return lines + [f"perm {mx} " + " ".join(f"{v:016x}" for v in st) for _, st in states(cfg)]


def find_line(text: str, pattern: str) -> int:
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(pattern, line):
            return n
    return 0


def testbench_tables(core_text: str) -> list[int]:
    """The parameter words the core's own testbench (tb_sha3) loads, read from the RTL file."""
    p0 = []
    for m in re.finditer(r"initial ramdat\[5\d\] = \{ 4'h0,([^}]*)\}", core_text):
        w = 0
        for field in m.group(1).split(","):
            w = (w << 6) | int(field.split("'d")[1])
        p0.append(w)
    block = re.search(r"initial ramdat\[55:78\] = \{(.*?)\};", core_text, re.S)
    p1 = [int(v, 16) for v in re.findall(r"64'h([0-9a-fA-F]{16})", block.group(1))] if block else []
    return p0 + p1


def sha3_steps(seq_text: str) -> tuple[int, list[str]]:
    """Line of the SHA3 case in the sequencer and the states it goes through."""
    lines = seq_text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"\s*HF_SHA3:\s*$", line)
                  and "case" in lines[i + 1]), None)
    if start is None:
        return 0, []
    steps: list[str] = []
    for line in lines[start + 2:]:
        if re.match(r"\s*endcase", line):
            break
        steps += [s for s in re.findall(r"mfsmnext = (MFSM_\w+)", line) if s not in steps]
    return start + 1, steps


def anchors(cfg: dict, src: Path) -> tuple[dict, list[str]]:
    """What the RTL files say, with line numbers; problems found."""
    up = cfg["upstream"]
    core = (src / up["core"]).read_text()
    seq = (src / up["sequencer"]).read_text()
    wrap = (src / up["wrapper"]).read_text()
    line, steps = sha3_steps(seq)
    out = {
        "tables_equal_core_testbench": testbench_tables(core) == hs.rtl_tables(),
        "sha3_mode": {"file": up["sequencer"], "line": line, "steps": steps, "pad_step": "MFSM_LD_PAD" in steps},
        "sha3_sizes": {"file": up["sequencer"], "line": find_line(seq, r"HT_SHA3:.*MSGSIZE = 50; STSIZE = 50")},
        "word_address": {"file": up["wrapper"], "line": find_line(wrap, r"assign ramptr\s*=.*\{ ramptr0, d64tog0 \}")},
        "word_order": {"file": up["wrapper"], "line": find_line(wrap, r"assign ramwdat32 = .*~d64tog \? ramwdat\[63:32\]")},
    }
    bad = []
    if not out["tables_equal_core_testbench"]:
        bad.append("parameter words differ from the core's testbench")
    if not steps or out["sha3_mode"]["pad_step"] or "MFSM_HF" not in steps:
        bad.append(f"SHA3 mode steps not as read: {steps}")
    bad += [f"{k} not found" for k in ("sha3_sizes", "word_address", "word_order") if not out[k]["line"]]
    return out, bad


def bundle(cfg: dict, dest: Path) -> None:
    src = fetch(cfg)
    shutil.rmtree(dest, ignore_errors=True)
    for rel in rtl_hashes(cfg):
        (dest / "rtl" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, dest / "rtl" / rel)
    shutil.copy2(ROOT / "sweep/hash_main.cpp", dest / "hash_main.cpp")
    (dest / "flags.txt").write_text(" ".join(cfg["sim"]["flags"]) + "\n")
    (dest / "build.sh").write_text(BUILD)
    (dest / "cmds-hash.txt").write_text("\n".join(commands(cfg)) + "\n")


def lanes_digest(lanes: list[int]) -> str:
    """SHA-256 of the 25 lanes as 16-digit hex words, lane 0 first: lets tools/hash_map.py check every lane."""
    return hashlib.sha256(" ".join(f"{v:016x}" for v in lanes).encode()).hexdigest()


def judge_lines(cfg: dict, replies: list[str]) -> tuple[list[dict], list[str]]:
    named = states(cfg)
    perms = [r for r in replies if r.startswith(("done", "timeout"))]
    if len(perms) != len(named):
        raise SystemExit(f"hash_spike: {len(named)} states but {len(perms)} replies")
    rows, wrong = [], []
    for (name, st), reply in zip(named, perms):
        parts = reply.split()
        got = [int(v, 16) for v in parts[2:]]
        want = hs.keccak_f(st)
        diff = [i for i in range(25) if i >= len(got) or got[i] != want[i]]
        rows.append({"state": name, "result": parts[0], "cycles": int(parts[1]), "lane0": f"0x{got[0]:016x}" if got else "",
                     "lanes_sha256": lanes_digest(got), "lanes_differ": diff, "ok": parts[0] == "done" and not diff})
        if not rows[-1]["ok"]:
            wrong.append(f"{name}: {parts[0]}, lanes {diff} differ from the specification")
    return rows, wrong


def judge(cfg: dict, outdir: Path, src: Path | None = None) -> int:
    rows, wrong = judge_lines(cfg, (outdir / "out-hash.txt").read_text().splitlines())
    read, bad = anchors(cfg, src or fetch(cfg))
    sil = cfg["silicon"]
    zero = next(r for r in rows if r["state"] == "zero")
    lane0 = int(zero["lane0"], 16) if zero["lane0"] else -1
    ver = outdir / "verilator.txt"
    doc = {
        "about": "Keccak core of the Baochip-1x hash engine, published RTL in Verilator, against spec/hash_spec.py (ADR 0039).",
        "rtl": {"repo": cfg["upstream"]["repo"], "commit": cfg["upstream"]["commit"], "file": cfg["upstream"]["core"]},
        "simulator": ver.read_text().strip() if ver.exists() else "",
        "states": rows,
        "zero_state": {"lane0_rtl": zero["lane0"], "lane0_their_board": sil["zero_state_lane0"],
                       "same": lane0 == int(sil["zero_state_lane0"], 16), "their_source": sil["source"],
                       "words_high_first": [f"{w:08x}" for w in hs.words32_high_first([max(lane0, 0)])]},
        "rtl_reading": read,
        "raw_mode_their_source": sil["raw_mode_source"],
        "wrong": wrong + bad,
    }
    if not doc["zero_state"]["same"]:
        doc["wrong"].append("lane 0 of the permuted zero state differs from their board")
    (ROOT / RESULT).write_text(json.dumps(doc, indent=1) + "\n")
    ok = sum(r["ok"] for r in rows)
    print(f"hash_spike: {ok} of {len(rows)} states equal the specification, {len(doc['wrong'])} problems -> {RESULT}")
    return 1 if doc["wrong"] else 0


def main(argv: list[str]) -> int:
    return cli(argv, load_cfg(), bundle, judge, ROOT / "build/hash/bundle", __doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
