#!/usr/bin/env python3
"""Write docs/PKE-STALL.md from results/pke-spike.json (ADR 0036, ADR 0037).

Sets what two other teams measured on their boards (config/pke.toml [[board]],
their measurements, linked at a commit) against the published RTL as this
repository simulates it. Every answer in the results is checked again here
against Python integers (math.gcd, pow), from the inputs the results record, not
from the `want` the simulation run wrote. No simulation.

Usage:
    tools/pke_map.py            write the map
    tools/pke_map.py --check    exit 1 when an answer is wrong or the map is stale
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULT = "results/pke-spike.json"
FUNCS = {"gcd": "GCD", "add": "modular add", "sub": "modular subtract", "mul": "modular product (`RSAMM`)"}


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/pke.toml").read_text())


def reference(job: dict) -> int | None:
    """The right answer of one job from its recorded inputs, or None for jobs without one."""
    if job["job"] == "gcd":
        return math.gcd(int(job["a"], 16), int(job["b"], 16))
    x, y, n = (int(job[k], 16) if k in job else None for k in ("x", "y", "n"))
    if job["job"] == "add":
        return (x + y) % n
    if job["job"] == "sub":
        return (x - y) % n
    if job["job"] == "mul":
        return (x * y) % n
    return None


def j0_reference(n: int) -> int:
    return (-pow(n, -1, 1 << 256)) % (1 << 256)


def wrong_answers(doc: dict) -> list[str]:
    """Every job whose result is not `done` with the reference answer (stopped-clock jobs excepted)."""
    bad = []
    for sc in doc["scenarios"]:
        for job in sc["jobs"]:
            want = reference(job)
            if want is not None and (job["result"] != "done" or int(job["got"], 16) != want):
                bad.append(f"{sc['name']}: {job['job']} got {job['got']}, want {want:#x}")
            if sc["pke_period"] and job["result"] != "done":
                bad.append(f"{sc['name']}: {job['job']} {job['result']} with the engine clock running")
    for c in doc["core_j0"]:
        if c["result"] != "done" or int(c["got"], 16) != j0_reference(int(c["n"], 16)):
            bad.append(f"core: J0 of {c['n']} got {c['got']}")
    return bad


def short(h: str) -> str:
    v = int(h, 16)
    return f"{v}" if v < 1 << 32 else f"`{h[:8]}…{h[-4:]}` ({v.bit_length()} bits)"


def running(doc: dict) -> list[dict]:
    return [s for s in doc["scenarios"] if s["pke_period"]]


def stopped(doc: dict) -> list[dict]:
    return [s for s in doc["scenarios"] if not s["pke_period"]]


def jobs_named(scenarios: list[dict], name: str) -> list[dict]:
    return [j for s in scenarios for j in s["jobs"] if j["job"] == name]


def rtl_cell(doc: dict, name: str) -> tuple[str, str]:
    """(outcome with the engine clock running, sentence) for the board table."""
    run = jobs_named(running(doc), name)
    cyc = sorted({j["cycles"] for j in run})
    done = all(j["result"] == "done" for j in run) and run
    span = f"{cyc[0]:,}" if done and cyc[0] == cyc[-1] else (f"{cyc[0]:,}–{cyc[-1]:,}" if done else "")
    text = (f"finishes at all {len(running(doc))} clock ratios ({span} bus cycles)" if done
            else "does not finish with the engine clock running")
    stop = jobs_named(stopped(doc), name)
    if stop:
        last = stop[-1]["states"][-1]["state"] if stop[-1]["states"] else "?"
        text += ("; with the engine clock stopped it finishes too" if stop[-1]["result"] == "done"
                 else f"; with the engine clock stopped it stays at `{last}`")
    return ("done" if done else "stuck"), text


def board_table(doc: dict, cfg: dict) -> str:
    teams = {t["id"]: t for t in cfg["team"]}
    out = ["| Job | Their board (their measurement) | The published RTL (this repository) | Same? |", "|---|---|---|---|"]
    for b in cfg["board"]:
        who = ", ".join(f"[{teams[t]['name']}]({teams[t]['url']})" for t in b["teams"])
        outcome, text = rtl_cell(doc, b["job"])
        out.append(f"| {b['what']} | {b['board']}: {b['saw']} ({who}) | {outcome}: {text} | "
                   f"{'same' if outcome == b['board'] else 'different'} |")
    return "\n".join(out)


def ops_table(doc: dict) -> str:
    names = [s["name"] for s in running(doc)]
    out = ["| # | Operation | Inputs | RTL answer | Python | Bus cycles (" + ", ".join(names) + ") |",
           "|---|---|---|---|---|---|"]
    first = running(doc)[0]["jobs"]
    others = [s["jobs"] for s in running(doc)[1:]]
    k = 0
    for i, job in enumerate(first):
        want = reference(job)
        if want is None:
            continue
        k += 1
        if job["job"] == "gcd":
            inputs = f"a = {short(job['a'])}, b = {short(job['b'])}"
        else:
            inputs = f"x = {short(job['x'])}, y = {short(job['y'])}, n = {short(job['n'])}"
        cyc = [job["cycles"]] + [o[i]["cycles"] for o in others]
        out.append(f"| {k} | {FUNCS[job['job']]} | {inputs} | {short(job['got'])} | "
                   f"{'same' if int(job['got'], 16) == want else 'DIFFERENT'} | {', '.join(f'{c:,}' for c in cyc)} |")
    for c in doc["core_j0"]:
        k += 1
        same = int(c["got"], 16) == j0_reference(int(c["n"], 16))
        out.append(f"| {k} | J0 = −n⁻¹ mod 2²⁵⁶ (compute core alone) | n = {short(c['n'])} | {short(c['got'])} | "
                   f"{'same' if same else 'DIFFERENT'} | {c['cycles']:,} engine cycles |")
    return "\n".join(out)


def render(doc: dict, cfg: dict) -> str:
    sc = ", ".join(f"`{s['name']}` (engine clock period {s['pke_period']} steps)" for s in running(doc))
    lines = [
        "# The public-key engine: their boards against the published RTL",
        "",
        "Generated by `tools/pke_map.py` from `results/pke-spike.json`; do not edit. `make pke-spike` reruns the",
        f"simulation, `make pke-check` checks this file. RTL: baochip-1x `{doc['rtl']['commit'][:8]}`, {doc['simulator'].split(' rev')[0]};",
        "method in [ADR 0036](decisions/0036-simulating-the-public-key-engine.md) and",
        "[ADR 0037](decisions/0037-public-key-engine-table.md). The board columns are other teams' measurements,",
        "not ours; no board of ours ran the engine.",
        "",
        "## Board against RTL",
        "",
        board_table(doc, cfg),
        "",
        "Trust Issues also measured the engine clock net (`clkpke`) running at 41 MHz on their board. In this",
        "simulation the only setting that stops a job at `0x71` is an engine clock that does not reach the core.",
        f"Result class of the simulation: **{doc['verdict']}** (ADR 0036: right answers whenever the engine clock runs).",
        f"A third team's [SDK]({cfg['clock_source']['url']}) gives a likely cause. Its PKE driver sets PLL1 to",
        "VCO / 12 and the PKE divider to 0xFF, and notes that boot1 leaves PLL1 at the raw VCO, \"where the PKE",
        "fails\" (their SDK, their measurement). Their entry reports P-256 signatures, X25519 and Ed25519 on the",
        "board with that driver. This matches class B here: the published RTL is right whenever its engine clock",
        "is usable. So the two stalls point to clock setup on the board, not to a difference between the chip and",
        "the RTL. This simulation drives the engine clock directly and cannot confirm that.",
        "",
        "## Operations in the RTL, checked against Python",
        "",
        "Bus clock period: 4 steps. Engine clock settings, all running:",
        f"{sc}. `tools/pke_map.py` compares each answer with Python integers (`math.gcd`, `pow`).",
        "",
        ops_table(doc),
        "",
        "The modular product (`RSAMM`, 0x12) is two Montgomery steps, MM(MM(x, H), y), so it needs",
        "H = 2⁵¹² mod n in the engine RAM. `RSAINIT` with the H calculation on (option mask 0) reads a start value",
        "from the constant segment just after n and doubles it 256 times mod n; the harness writes 2²⁵⁶ mod n there",
        "([ADR 0042](decisions/0042-modular-product-needs-h.md)). With no start value, H is 0 and every product is 0.",
        "",
    ]
    return "\n".join(lines)


def run(check: bool, root: Path = ROOT) -> int:
    cfg = load_cfg(root)
    doc = json.loads((root / RESULT).read_text())
    bad = wrong_answers(doc)
    for b in bad:
        print(f"pke_map: {b}", file=sys.stderr)
    text = render(doc, cfg)
    path = root / cfg["map"]["out"]
    if check:
        stale = not path.exists() or path.read_text() != text
        if stale:
            print(f"pke_map: {cfg['map']['out']} is stale; run make pke-map", file=sys.stderr)
        return 1 if bad or stale else 0
    path.write_text(text)
    print(f"pke_map: wrote {cfg['map']['out']} ({len(bad)} wrong answers)")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    return run(ap.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())
