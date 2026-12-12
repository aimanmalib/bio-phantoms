#!/usr/bin/env python3
"""Run the public-key engine (PKE) of the Baochip-1x crypto block in simulation (ADR 0036).

Two other teams measured this engine on their boards: a job that only loads
operands (INVINIT) finishes, while the first job that needs the compute core
stops in control state 0x71 (J0, the Montgomery constant) and never finishes.
This tool runs the published RTL of the same engine in Verilator, under
several engine-clock settings, and records what the control state machine
does and whether the answers are right: four GCDs, J0, and modular add and
subtract on two moduli (ADR 0037).

Usage:
    tools/pke_spike.py fetch          fetch the pinned RTL into build/upstream/pke and check its hashes
    tools/pke_spike.py bundle DIR     put the RTL, the harness (sweep/pke_*) and the scenarios in DIR
    tools/pke_spike.py run            bundle, build and run in the pinned bio-sim image, then judge
    tools/pke_spike.py judge OUTDIR   read OUTDIR/out-*.txt and write results/pke-spike.json
                                      (exit 1 when an answer is wrong)
Settings: config/pke.toml.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULT = "results/pke-spike.json"
# Harness files in sweep/. The SystemVerilog ones are kept as `.sv.in` so that the
# repository tracks no `.sv` file (it holds no RTL); the bundle gets them as `.sv`.
HARNESS = ["pke_models.sv.in", "pke_top.sv.in", "pke_core_top.sv.in", "pke_main.cpp", "pke_core_main.cpp"]
STUCK_STATE = 0x71


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/pke.toml").read_text())


def num(v) -> int:
    return int(str(v), 0)


def rtl_hashes(cfg: dict) -> dict[str, str]:
    """Path -> SHA-256 from the `sha256sum`-format file the config names."""
    text = (ROOT / cfg["upstream"]["sha256_file"]).read_text()
    return {path: h for h, path in (line.split(None, 1) for line in text.splitlines() if line.strip())}


def fetch(cfg: dict) -> Path:
    """Sparse-fetch the pinned commit and check every listed file; return the checkout."""
    up, hashes = cfg["upstream"], rtl_hashes(cfg)
    dest = ROOT / up["work_dir"]
    git = ["git", "-C", str(dest)]
    have = subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True)
    if have.returncode != 0 or have.stdout.strip() != up["commit"]:
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True)
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["remote", "add", "origin", up["repo"]], check=True)
        subprocess.run(git + ["sparse-checkout", "set", "--no-cone", *hashes], check=True)
        subprocess.run(git + ["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", up["commit"]], check=True)
        subprocess.run(git + ["-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"], check=True)
    for rel, want in hashes.items():
        got = hashlib.sha256((dest / rel).read_bytes()).hexdigest()
        if got != want:
            raise SystemExit(f"pke_spike: {rel} does not match its pinned hash")
    return dest


def setup_lines(cfg: dict) -> list[str]:
    e = cfg["engine"]
    return ["reset", f"apbw 10 {e['nw_bits']:x}", f"apbw 14 {e['nw_bits']:x}", f"apbw 20 {e['opt_mask']:x}",
            "apbw 34 0", f"apbw 38 {e['pib1_ptr']:x}", "apbw 40 0"]


def load_lines(addr: int, value: int, words: int) -> list[str]:
    return [f"mem {addr + i:x} {(value >> (32 * i)) & 0xffffffff:x}" for i in range(words)]


def modular_ref(op: str, x: int, y: int, n: int) -> int:
    """Reference answer of one modular operation (Python integers)."""
    if op == "add":
        return (x + y) % n
    if op == "sub":
        return (x - y) % n
    if op == "mul":
        return (x * y) % n
    raise SystemExit(f"pke_spike: unknown modular operation {op!r}")


def modular_lines(cfg: dict) -> list[tuple[str, dict]]:
    """Load each modulus with RSAINIT, then run its operations and read each result.

    A block with `hcal = true` runs RSAINIT with the H calculation on: the engine reads
    a start value from the constant segment just after n and doubles it nw_bits times
    mod n. The harness writes 2^nw_bits mod n there, so H = 2^(2 * nw_bits) mod n,
    which the Montgomery product needs to return x * y mod n (ADR 0042)."""
    e, words = cfg["engine"], cfg["engine"]["nw_bits"] // 32
    cmds: list[tuple[str, dict]] = []
    mask = None
    for m in cfg.get("modular", []):
        n = num(m["n"])
        want = e["opt_mask_hcal"] if m.get("hcal") else e["opt_mask_modular"]
        if want != mask:
            mask = want
            cmds.append((f"apbw 20 {mask:x}", {}))
        cmds += [(c, {}) for c in load_lines(e["pcon_addr"], n, words)]
        if m.get("hcal"):
            seed = (1 << e["nw_bits"]) % n
            cmds += [(c, {}) for c in load_lines(e["pcon_addr"] + words, seed, words)]
        cmds.append((f"run {e['func_rsainit']:x} {e['max_cycles']}", {"job": "rsainit-n", "n": n}))
        for o in m["ops"]:
            x, y = num(o["x"]), num(o["y"])
            cmds += [(c, {}) for c in load_lines(e["gcd_a_addr"], x, words) + load_lines(e["gcd_b_addr"], y, words)]
            cmds.append((f"run {e['func_' + o['op']]:x} {e['max_cycles']}", {"job": o["op"]}))
            cmds.append((f"dump {e['out_addr']:x} {words}", {"answer": o["op"], "x": x, "y": y, "n": n}))
    return cmds


def plan(cfg: dict) -> dict[str, list[tuple[str, dict]]]:
    """Command file per scenario: (command line, what its reply means)."""
    e, words = cfg["engine"], cfg["engine"]["nw_bits"] // 32
    out: dict[str, list[tuple[str, dict]]] = {}
    for sc in cfg["scenario"]:
        cmds = [(c, {}) for c in setup_lines(cfg)]
        cmds.append((f"clk {sc['pke_period']} {sc['pke_en']}", {}))
        for name in ("invinit", "rsainit"):
            cmds.append((f"run {e['func_' + name]:x} {e['max_cycles']}", {"job": name}))
            cmds.append(("apbr c", {"flags": name}))
        if "restart_period" in sc:
            cmds.append((f"clk {sc['restart_period']} {sc['pke_en']}", {}))
            cmds.append((f"wait {e['max_cycles']}", {"job": "rsainit-after-restart"}))
        else:
            for g in cfg["gcd"]:
                a, b = num(g["a"]), num(g["b"])
                cmds += [(c, {}) for c in load_lines(e["gcd_a_addr"], a, words) + load_lines(e["gcd_b_addr"], b, words)]
                cmds.append((f"run {e['func_gcd']:x} {e['max_cycles']}", {"job": "gcd", "a": a, "b": b}))
                cmds.append((f"dump {e['out_addr']:x} {words}", {"answer": "gcd", "a": a, "b": b}))
            cmds += modular_lines(cfg)
        out[sc["name"]] = cmds
    core = cfg["core"]
    out["core"] = [("reset", {})] + [(f"run 32 {e['nw_bits']} 0 {num(n):064x} {core['max_cycles']}",
                                      {"job": "j0", "n": num(n)}) for n in core["moduli"]]
    return out


def bundle(cfg: dict, dest: Path) -> None:
    src = fetch(cfg)
    shutil.rmtree(dest, ignore_errors=True)
    for rel in rtl_hashes(cfg):
        (dest / "rtl" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, dest / "rtl" / rel)
    (dest / "h").mkdir()
    for name in HARNESS:
        shutil.copy2(ROOT / "sweep" / name, dest / "h" / name.removesuffix(".in"))
    (dest / "h/files.f").write_text("\n".join(cfg["sim"]["files"]) + "\n")
    (dest / "h/flags.txt").write_text(" ".join(cfg["sim"]["flags"]) + "\n")
    shutil.copy2(ROOT / "sweep/pke_build.sh", dest / "build.sh")
    for name, cmds in plan(cfg).items():
        (dest / f"cmds-{name}.txt").write_text("\n".join(c for c, _ in cmds) + "\n")


def parse_job(reply: str) -> dict:
    """`done|timeout CYCLES rd X wr Y trace S@C ...` -> result, cycles and state path."""
    parts = reply.split()
    trace = parts[parts.index("trace") + 1:]
    states = [{"state": f"0x{int(s, 16):02x}", "cycle": int(c)} for s, c in (t.split("@") for t in trace)]
    return {"result": parts[0], "cycles": int(parts[1]), "states": states}


def words_value(reply: str) -> int:
    return sum(int(w, 16) << (32 * i) for i, w in enumerate(reply.split()))


def judge_scenario(cmds: list[tuple[str, dict]], replies: list[str]) -> tuple[list[dict], list[str]]:
    if len(replies) != len(cmds):
        raise SystemExit(f"pke_spike: {len(cmds)} commands but {len(replies)} replies")
    jobs: list[dict] = []
    wrong: list[str] = []
    for (_, meaning), reply in zip(cmds, replies):
        if "job" in meaning:
            job = {"job": meaning["job"], **parse_job(reply)}
            if "n" in meaning:
                job["n"] = hex(meaning["n"])
            jobs.append(job)
        elif "flags" in meaning:
            jobs[-1]["flags"] = f"0x{int(reply, 16):02x}"
        elif meaning.get("answer") == "gcd":
            a, b, got = meaning["a"], meaning["b"], words_value(reply)
            want = math.gcd(a, b)
            jobs[-1].update({"a": hex(a), "b": hex(b), "want": hex(want), "got": hex(got), "ok": got == want})
            if got != want:
                wrong.append(f"gcd({a:#x}, {b:#x}) = {got:#x}, want {want:#x}")
        elif "answer" in meaning:
            op, x, y, n, got = meaning["answer"], meaning["x"], meaning["y"], meaning["n"], words_value(reply)
            want = modular_ref(op, x, y, n)
            jobs[-1].update({"x": hex(x), "y": hex(y), "n": hex(n), "want": hex(want), "got": hex(got), "ok": got == want})
            if got != want:
                wrong.append(f"{op}({x:#x}, {y:#x}) mod {n:#x} = {got:#x}, want {want:#x}")
    return jobs, wrong


def judge_core(cmds: list[tuple[str, dict]], replies: list[str]) -> tuple[list[dict], list[str]]:
    out, wrong = [], []
    for (_, meaning), reply in zip(cmds, replies):
        if meaning.get("job") != "j0":
            continue
        result, cycles, q = reply.split()
        n, got = meaning["n"], int(q, 16)
        want = (-pow(n, -1, 1 << 256)) % (1 << 256)
        ok = result == "done" and got == want
        out.append({"n": hex(n), "result": result, "cycles": int(cycles), "want": hex(want), "got": hex(got), "ok": ok})
        if not ok:
            wrong.append(f"J0 of {n:#x}: {result} {got:#x}, want {want:#x}")
    return out, wrong


def verdict(scenarios: list[dict]) -> str:
    """A: stuck at 0x71 with the engine clock running. B: runs right whenever the
    engine clock runs, stuck at 0x71 only when it is stopped. C: anything else."""
    def stuck(job: dict) -> bool:
        return job["result"] == "timeout" and job["states"] and job["states"][-1]["state"] == f"0x{STUCK_STATE:02x}"
    running = [s for s in scenarios if s["pke_period"]]
    stopped = [s for s in scenarios if not s["pke_period"]]
    if any(stuck(j) for s in running for j in s["jobs"]):
        return "A"
    all_done = all(j["result"] == "done" and j.get("ok", True) for s in running for j in s["jobs"])
    stop_sig = all(any(stuck(j) for j in s["jobs"] if j["job"] == "rsainit") and
                   all(j["result"] == "done" for j in s["jobs"] if j["job"] == "invinit") for s in stopped)
    return "B" if running and stopped and all_done and stop_sig else "C"


def judge(cfg: dict, outdir: Path) -> int:
    plans = plan(cfg)
    scenarios, wrong = [], []
    for sc in cfg["scenario"]:
        replies = (outdir / f"out-{sc['name']}.txt").read_text().splitlines()
        jobs, bad = judge_scenario(plans[sc["name"]], replies)
        scenarios.append({"name": sc["name"], "pke_period": sc["pke_period"], "pke_en": sc["pke_en"], "jobs": jobs})
        wrong += bad
    core, bad = judge_core(plans["core"], (outdir / "out-core.txt").read_text().splitlines())
    wrong += bad
    ver = outdir / "verilator.txt"
    doc = {
        "about": "Public-key engine of the Baochip-1x crypto block, published RTL in Verilator (ADR 0036).",
        "rtl": {"repo": cfg["upstream"]["repo"], "commit": cfg["upstream"]["commit"]},
        "simulator": ver.read_text().strip() if ver.exists() else "",
        "bus_clock_period_steps": 4,
        "stuck_state": f"0x{STUCK_STATE:02x}",
        "verdict": verdict(scenarios),
        "scenarios": scenarios,
        "core_j0": core,
        "wrong": wrong,
    }
    (ROOT / RESULT).write_text(json.dumps(doc, indent=1) + "\n")
    print(f"pke_spike: verdict {doc['verdict']}, {len(wrong)} wrong answers -> {RESULT}")
    return 1 if wrong else 0


def run_in_image(sim: dict, work: Path) -> None:
    """Run build.sh of a bundle folder in the pinned bio-sim image."""
    subprocess.run([sim["docker"], "run", "--rm", f"--cpus={sim['cpus']}", "-v", f"{work}:/w", "-w", "/w",
                    "--entrypoint", "sh", sim["image"], "build.sh"], check=True, timeout=sim["build_timeout_s"])


def cli(argv: list[str], cfg: dict, bundle_fn, judge_fn, work: Path, usage: str) -> int:
    """The fetch / bundle / run / judge commands shared by the RTL spike tools."""
    if argv[:1] == ["fetch"]:
        print(fetch(cfg))
        return 0
    if len(argv) == 2 and argv[0] == "bundle":
        bundle_fn(cfg, Path(argv[1]).resolve())
        return 0
    if argv[:1] == ["run"]:
        bundle_fn(cfg, work)
        run_in_image(cfg["sim"], work)
        return judge_fn(cfg, work / "out")
    if len(argv) == 2 and argv[0] == "judge":
        return judge_fn(cfg, Path(argv[1]))
    print(usage, file=sys.stderr)
    return 2


def main(argv: list[str]) -> int:
    return cli(argv, load_cfg(), bundle, judge, ROOT / "build/pke/bundle", __doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
