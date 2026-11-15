#!/usr/bin/env python3
"""Run the words that hit in wider contexts, and trace quantum halts (H4).

The minimum contexts of the sweep (event mask 0/1, quantum divider 255/256)
show which words hit. This tool runs a set of hit words in more contexts, one
factor at a time from divider 255: dividers 1, 16, 70, 256 and 4096, an
instruction just before W (16-bit or 32-bit), and core 3. Words, contexts and
limits: config/contexts.toml. The cases go through sweep/sweep_main.cpp and
are classified by tools/sweep.py, and the mismatches explained by
tools/explain.py, exactly as for the sweep results.

Usage:
    tools/contexts.py run      run the missing contexts (resumes from build/contexts/)
                               and write results/contexts.csv.gz and results/contexts.json
    tools/contexts.py h4       trace the H4 cases, write results/h4-pulses.csv.gz and results/h4.json
    tools/contexts.py doc      write docs/CONTEXTS.md from the two json files
    tools/contexts.py check    regenerate the json files and the doc from the csv files; fail on a difference
"""
from __future__ import annotations

import argparse
import copy
import csv
import gzip
import io
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import sweep  # noqa: E402
from contexts_doc import render  # noqa: E402
from explain import UNEXPLAINED, explain_row, load_ecfg, with_unasked_halts  # noqa: E402

TRACE = ("cycle", "pc", "qhalt", "penable", "quantum", "stall", "mem_valid", "mem_ready", "mem_la_read")
GENERATED = "tools/contexts.py (do not edit)"


def load() -> tuple[dict, dict]:
    return sweep.load_cfg(), tomllib.loads((ROOT / "config/contexts.toml").read_text())


# ---------------------------------------------------------------- contexts

def ctx_name(mask: bool, div: int, prefix: str = "", core: int = 0) -> str:
    return f"m{int(mask)}q{div}" + (f"-p{prefix}" if prefix else "") + (f"-k{core}" if core else "")


def contexts(cc: dict) -> list[dict]:
    """Every context of the matrix: name, mask, divider, prefix key, core."""
    m = cc["matrix"]
    out = []
    for mask in m["masks"]:
        out += [dict(mask=mask, div=d, prefix="", core=0) for d in m["dividers"]]
        out += [dict(mask=mask, div=m["base_divider"], prefix=p, core=0) for p in m["prefix"]]
        out += [dict(mask=mask, div=m["base_divider"], prefix="", core=int(k)) for k in m["cores"]]
    for c in out:
        c["name"] = ctx_name(c["mask"], c["div"], c["prefix"], c["core"])
    return out


def ctx_cfg(cfg: dict, cc: dict, c: dict) -> dict:
    """config/sweep.toml with the settings of one context (core, prefix, run length)."""
    out = copy.deepcopy(cfg)
    out["sim"]["core"] = c["core"]
    if c["core"]:
        out["sim"]["sentinels"] = cc["matrix"]["cores"][str(c["core"])]["sentinels"]
    out["program"]["prefix"] = cc["matrix"]["prefix"][c["prefix"]] if c["prefix"] else []
    out["sim"]["run_cycles"] = max(cfg["sim"]["run_cycles"], cc["matrix"]["run_quanta"] * c["div"])
    out["contexts"] = {c["name"]: {"mask": c["mask"], "qdiv": c["div"] << 16}}
    return out


def hit_words(cfg: dict, cc: dict) -> list[int]:
    """Clause examples of the formal predicate, then space-a words with a phantom class."""
    classes = json.loads((ROOT / cc["words"]["clauses_from"]).read_text())
    words = list(cc["words"]["extra"])
    words += [int(cl["example"], 16) for cl in classes["formal_predicate"]["clauses"]]
    for ctx in cc["words"]["space_a_contexts"]:
        words += [w for w, cls in sweep.result_classes(cfg, "a", ctx).items() if "phantom" in cls]
    seen: set[int] = set()
    return [w for w in words if not (w in seen or seen.add(w)) and w not in sweep.controls(cfg)]


def run_ctx(cfg: dict, cc: dict, c: dict, words: list[int]) -> None:
    """Run one context into build/contexts/<name>.csv (resumes complete rows)."""
    part = ROOT / cc["work_dir"] / f"{c['name']}.csv"
    todo = [(sweep.case_id(w, c["name"]), w, c["name"]) for w in sweep.controls(cfg) + words]
    n, wall, _h, _rows = sweep.run_part(ctx_cfg(cfg, cc, c), part, todo)
    if n:
        print(f"contexts: {c['name']}: {n} cases in {wall:.1f} s")


def classify_all(cfg: dict, cc: dict, words: list[int]) -> list[list]:
    """Classified rows of every context, in matrix then word order."""
    out = []
    for c in contexts(cc):
        header, rows = sweep.read_part(ROOT / cc["work_dir"] / f"{c['name']}.csv")
        ccfg = ctx_cfg(cfg, cc, c)
        cases = sweep.classified(ccfg, c["name"], sweep.controls(cfg) + words, header, rows)
        if len(cases) != len(words) + len(sweep.controls(cfg)):
            raise SystemExit(f"contexts: {c['name']} is not complete; run `tools/contexts.py run`")
        out += [row + [f"{w:#x}", sweep.length(w), c["name"], cls, detail] for w, row, cls, detail in cases]
        hdr = header
    return [hdr + list(sweep.EXTRA)] + out


def write_gz(path: Path, rows: list[list]) -> None:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
        gz.write(buf.getvalue().encode())


def read_gz(path: Path) -> list[dict]:
    with gzip.open(path, "rt", newline="") as f:
        return list(csv.DictReader(f))


def stale_fetch(r: dict, div: int, ccfg: dict, cc: dict) -> bool:
    """The divider-1 effect (config/contexts.toml [stale_fetch]): an x20 halt that
    stalled nothing, both stamps pushed, then a trap one word past the final jump."""
    o = sweep.observe(r, ccfg)
    return (div == cc["stale_fetch"]["divider"] and int(r["wb_qhalt"]) > 0 and int(r["wb_stall"]) == 0
            and o.trap and o.pc == sweep.spin_pc(ccfg) + 4 and len(r["fifo0"].split(":")) >= 2)


def final_class(r: dict, c: dict, ccfg: dict, ecfg: dict, cc: dict) -> str:
    """The class after tools/explain.py, as tools/errata_map.py gives it for the sweep,
    with the divider-1 rule of this tool."""
    w, cls = int(r["word"], 16), r["class"]
    if cls == UNEXPLAINED:
        cls, _mech = explain_row(r, w, c["mask"], ccfg, ecfg)
    if cls == UNEXPLAINED and stale_fetch(r, c["div"], ccfg, cc):
        cls = cc["stale_fetch"]["class"]
    return with_unasked_halts(cls, [], r, w, c["mask"], ccfg, ecfg)[0]


def summarize(cfg: dict, cc: dict, rows: list[dict]) -> dict:
    """Class counts per context and the words whose class differs from the base context."""
    ctxs = contexts(cc)
    ccfg = {c["name"]: (c, ctx_cfg(cfg, cc, c)) for c in ctxs}
    ecfg = load_ecfg()
    cls = {(r["ctx"], int(r["word"], 16)): final_class(r, *ccfg[r["ctx"]], ecfg, cc) for r in rows}
    words = [int(r["word"], 16) for r in rows if r["ctx"] == ctxs[0]["name"]]
    words = [w for w in words if w not in sweep.controls(cfg)]
    base = {m: ctx_name(m, cc["matrix"]["base_divider"]) for m in cc["matrix"]["masks"]}
    table = []
    for c in ctxs:
        tally = sweep.tally([(w, None, cls[(c["name"], w)], "") for w in words])
        changed: dict[str, list[str]] = {}
        for w in words:
            a, b = cls[(base[c["mask"]], w)], cls[(c["name"], w)]
            if sorted(sweep.base_names(a)) != sorted(sweep.base_names(b)):
                key = f"{'+'.join(sorted(sweep.base_names(a)))} > {'+'.join(sorted(sweep.base_names(b)))}"
                changed.setdefault(key, []).append(f"{w:#x}")
        table.append({"ctx": c["name"], "mask": c["mask"], "divider": c["div"], "prefix": c["prefix"],
                      "core": c["core"], "classes": tally,
                      "changed_from_base": dict(sorted(changed.items()))})
    return {"generated_by": GENERATED, "words": len(words), "cases": len(rows),
            "base": base[False], "contexts": table}


def cmd_run(cfg: dict, cc: dict) -> int:
    words = hit_words(cfg, cc)
    print(f"contexts: {len(words)} words x {len(contexts(cc))} contexts")
    for c in contexts(cc):
        run_ctx(cfg, cc, c, words)
    write_gz(ROOT / cc["results_csv"], classify_all(cfg, cc, words))
    return cmd_check(cfg, cc, write=True)


# ---------------------------------------------------------------- H4 traces

def h4_cases(cc: dict) -> list[dict]:
    h = cc["h4"]
    return [dict(word=w, div=d, prefix=p, mask=False, core=0, name=ctx_name(False, d, p))
            for p in h["prefixes"] for d in h["dividers"] for w in h["words"]]


def pulses(trace: list[list[str]]) -> list[dict]:
    """Every cycle of a trace where the quantum strobe ends a stall of a halted core."""
    t = [dict(zip(TRACE, map(int, f))) for f in trace]
    out = []
    for i, s in enumerate(t[:-1]):
        if s["quantum"] and s["qhalt"]:
            out.append({"cycle": s["cycle"], "pc": s["pc"], "fetch": s["mem_valid"], "ready": s["mem_ready"],
                        "ends_halt": int(not t[i + 1]["qhalt"]), "pc_next": t[i + 1]["pc"]})
    return out


def toggles(trace: list[list[str]]) -> tuple[int, int]:
    """(halted cycles with a fetch pending, of which mem_ready differs from the cycle before)."""
    t = [dict(zip(TRACE, map(int, f))) for f in trace]
    pend = [i for i in range(1, len(t)) if t[i]["qhalt"] and t[i]["stall"] and t[i]["mem_valid"]
            and t[i - 1]["mem_valid"]]
    return len(pend), sum(t[i]["mem_ready"] != t[i - 1]["mem_ready"] for i in pend)


def cmd_h4(cfg: dict, cc: dict) -> int:
    rows = [["case", "word", "divider", "prefix", "class", "pending_cycles", "pending_toggles",
             "cycle", "pc", "fetch", "ready", "ends_halt", "pc_next"]]
    for c in h4_cases(cc):
        ccfg = ctx_cfg(cfg, cc, c)
        ccfg["sim"]["trace_cycles"] = max(cc["h4"]["trace_cycles"], ccfg["sim"]["run_cycles"])
        got: dict[str, dict] = {}
        trace: list[list[str]] = []
        cases = [(sweep.case_id(w, c["name"]), w, c["name"]) for w in sweep.controls(cfg) + [c["word"]]]
        sweep.simulate(ccfg, cases, lambda h, v: got.__setitem__(v[0], dict(zip(h, v))),
                       trace=lambda f, cid=cases[-1][0]: trace.append(f[1:]) if f[0] == cid else None)
        base = sweep.baselines(got, c["name"], ccfg)
        cls, _detail = sweep.classify(got[cases[-1][0]], c["word"], False, base, ccfg)
        pend, flips = toggles(trace)
        head = [cases[-1][0], f"{c['word']:#x}", c["div"], c["prefix"], cls, pend, flips]
        ps = pulses(trace)
        rows += [head + [p[k] for k in ("cycle", "pc", "fetch", "ready", "ends_halt", "pc_next")] for p in ps]
        if not ps:
            rows.append(head + [""] * 6)
        print(f"contexts: h4 {cases[-1][0]}: {cls}, {len(ps)} pulses while halted")
    write_gz(ROOT / cc["h4_csv"], rows)
    return cmd_check(cfg, cc, write=True)


def h4_summary(cc: dict, rows: list[dict]) -> dict:
    cases: dict[str, dict] = {}
    rule = {"fetch_ready": [0, 0], "fetch_wait": [0, 0], "no_fetch": [0, 0]}  # [pulses, ending the halt]
    for r in rows:
        c = cases.setdefault(r["case"], {"case": r["case"], "word": r["word"], "divider": int(r["divider"]),
                                         "prefix": r["prefix"], "class": r["class"],
                                         "pending_cycles": int(r["pending_cycles"]),
                                         "pending_toggles": int(r["pending_toggles"]),
                                         "pulses": 0, "ended_by_pulse": None})
        if not r["cycle"]:
            continue
        c["pulses"] += 1
        kind = "no_fetch" if r["fetch"] == "0" else ("fetch_ready" if r["ready"] == "1" else "fetch_wait")
        rule[kind][0] += 1
        rule[kind][1] += int(r["ends_halt"])
        if r["ends_halt"] == "1" and c["ended_by_pulse"] is None:
            c["ended_by_pulse"] = c["pulses"]
    return {"generated_by": GENERATED, "cases": list(cases.values()),
            "pulses": {k: {"pulses": v[0], "ending_the_halt": v[1]} for k, v in rule.items()}}


# ---------------------------------------------------------------- check

def outputs(cfg: dict, cc: dict) -> dict[str, str]:
    """The generated files, as text, from the two csv files."""
    out = {}
    summ = h4 = None
    if (ROOT / cc["results_csv"]).exists():
        summ = summarize(cfg, cc, read_gz(ROOT / cc["results_csv"]))
        out[cc["results_json"]] = json.dumps(summ, indent=1, sort_keys=True) + "\n"
    if (ROOT / cc["h4_csv"]).exists():
        h4 = h4_summary(cc, read_gz(ROOT / cc["h4_csv"]))
        out[cc["h4_json"]] = json.dumps(h4, indent=1, sort_keys=True) + "\n"
    if summ and h4:
        out[cc["doc"]] = render(summ, h4, cc)
    return out


def cmd_check(cfg: dict, cc: dict, write: bool = False) -> int:
    diff = 0
    for rel, text in outputs(cfg, cc).items():
        path = ROOT / rel
        if write:
            path.write_text(text)
            print(f"contexts: wrote {rel}")
        elif not path.exists() or path.read_text() != text:
            print(f"contexts: {rel} differs from what the csv files give; run `tools/contexts.py doc`")
            diff = 1
    if not write:
        print("contexts-check: " + ("FAIL" if diff else "generated files match the csv files"))
    return diff


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["run", "h4", "doc", "check"])
    a = ap.parse_args(argv)
    cfg, cc = load()
    if a.cmd == "run":
        return cmd_run(cfg, cc)
    if a.cmd == "h4":
        return cmd_h4(cfg, cc)
    return cmd_check(cfg, cc, write=a.cmd == "doc")


if __name__ == "__main__":
    sys.exit(main())
