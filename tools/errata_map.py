#!/usr/bin/env python3
"""Generate results/classes.json and docs/ERRATA-MAP.md from the finished sweep files.

Every row of results/sweep-<space>-<ctx>.csv.gz keeps the class tools/sweep.py
gave it, except `mismatch_unexplained` rows, which tools/explain.py explains
(or leaves). Rows are grouped by class names (parameters dropped) and
mechanisms. The output depends only on the input files and config/errata.toml:
running it twice gives the same bytes.

Usage:
    tools/errata_map.py            write both files
    tools/errata_map.py --check    exit 1 when either file differs from a fresh run
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "upstream"))
import patched  # noqa: E402
from bio_spec import decode  # noqa: E402
from explain import (UNEXPLAINED, explain_row, fields, load_ecfg, official_flags,  # noqa: E402
                     rd_mechanisms, sweep_mechanisms, with_unasked_halts)
from errata_md import render  # noqa: E402
from formal_predicate import Collector  # noqa: E402
from sweep import FIFOS, base_names, load_cfg, observe, program, w_pc  # noqa: E402

RELEASE_NOTE = "not released by sfr_event_set"


def class_key(cls: str) -> str:
    return "+".join(sorted(base_names(cls)))


def bio_fields(word: int, ecfg: dict) -> list[int]:
    bio = set(ecfg["fifo_regs"]) | {ecfg["quantum_reg"], ecfg["event_reg"]}
    return sorted({f for f in fields(word) if f in bio})


def held_word(w: int, r: dict, mask: bool, cfg: dict, ecfg: dict) -> int | None:
    """The word at the PC where an unfinished case stayed stalled for the rest
    of the run without a trap, when that PC is inside the case program and is
    not W (a jump landed there)."""
    pc = int(r["pc"])
    if r["done"] == "1" or r["trap"] == "1" or pc == w_pc(cfg):
        return None
    if int(r["wb_stall"]) < int(r["cycles"]) - ecfg["stall_slack"]:
        return None
    half = []
    for x in program(w, mask, cfg):
        half += [x & 0xFFFF, x >> 16]
    i = pc // 2
    if pc % 2 or i >= len(half):
        return None
    if half[i] & 3 != 3:
        return half[i]
    return half[i] | (half[i + 1] << 16) if i + 1 < len(half) else None


def rows(cfg: dict, ecfg: dict, root: Path):
    """(input name, word, final class, mechanisms, row) for every row of every input."""
    for space, ctx in ecfg["inputs"]:
        path = root / cfg["results_dir"] / f"sweep-{space}-{ctx}.csv.gz"
        mask = cfg["contexts"][ctx]["mask"]
        with gzip.open(path, "rt", newline="") as f:
            for r in csv.DictReader(f):
                w = int(r["word"], 16)
                cls = r["class"]
                if cls == UNEXPLAINED:
                    cls, mech = explain_row(r, w, mask, cfg, ecfg)
                else:
                    mech = rd_mechanisms(w, sweep_mechanisms(cls), ecfg)
                    if RELEASE_NOTE in r["detail"]:
                        mech.append("event_not_released")
                cls, mech = with_unasked_halts(cls, mech, r, w, mask, cfg, ecfg)
                yield f"{space}-{ctx}", w, cls, mech, r, mask


def collect(cfg: dict, ecfg: dict, root: Path) -> dict:
    """Group the cases; the patched post-link check (upstream/patched.py) is applied per word."""
    checker = patched.load(root, patched.load_cfg(root), fresh=True)
    reported: dict[int, bool] = {}
    inputs, groups, totals = {}, {}, {}
    hyp = {"H5": {}, "H6": {}, "H7": {}}
    pred = Collector(ecfg)
    for name, w, cls, mech, r, mask in rows(cfg, ecfg, root):
        key = (class_key(cls), tuple(mech))
        g = groups.setdefault(key, {"cases": {}, "words": set(), "names": {}, "fields": set(),
                                    "official": set(), "patched": set(), "examples": []})
        g["cases"][name] = g["cases"].get(name, 0) + 1
        g["words"].add(w)
        insn = decode(w)
        hw = held_word(w, r, mask, cfg, ecfg)
        pred.add(w, insn, base_names(cls), None if hw is None else (hw, decode(hw)))
        g["names"][insn.name] = g["names"].get(insn.name, 0) + 1
        g["fields"].update(bio_fields(w, ecfg))
        if official_flags(w, ecfg):
            g["official"].add(w)
        if w not in reported:
            reported[w] = bool(patched.kinds(checker, w))
        if reported[w]:
            g["patched"].add(w)
        if len(g["examples"]) < ecfg["examples"]:
            g["examples"].append({"input": name, "word": f"{w:#x}", "name": insn.name, "class": cls,
                                  "detail": r["detail"]})
        t = totals.setdefault(name, {})
        t[class_key(cls)] = t.get(class_key(cls), 0) + 1
        inputs[name] = inputs.get(name, 0) + 1
        hypotheses(hyp, name, w, insn, cls, r, cfg, ecfg)
    return {"inputs": inputs, "groups": groups, "totals": totals, "hyp": hyp, "pred": pred.result()}


def bump(d: dict, k: str) -> None:
    d[k] = d.get(k, 0) + 1


def hypotheses(hyp: dict, name: str, w: int, insn, cls: str, r: dict, cfg: dict, ecfg: dict) -> None:
    """H5: illegal words with a BIO field; H6: JAL with [19:15] in 16-19; H7: space c."""
    if not insn.legal and bio_fields(w, ecfg):
        bump(hyp["H5"], class_key(cls))
    if w & 3 == 3 and w & 0x7F == 0x6F and (w >> 15) & 31 in ecfg["fifo_regs"]:
        popped = any(observe(r, cfg).pops) or any(int(r[f"wb_rd{k}"]) for k in range(FIFOS))
        bump(hyp["H6"], "a FIFO entry left" if popped else "no FIFO entry left")
    if name.startswith("c-"):
        bump(hyp["H7"], class_key(cls))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def to_json(data: dict, cfg: dict, ecfg: dict, root: Path) -> str:
    groups = []
    for (cls, mech), g in sorted(data["groups"].items(), key=lambda kv: (-sum(kv[1]["cases"].values()), kv[0])):
        names = sorted(g["names"].items(), key=lambda kv: (-kv[1], kv[0]))
        groups.append({"class": cls, "mechanisms": list(mech), "cases": sum(g["cases"].values()),
                       "cases_per_input": g["cases"], "words": len(g["words"]),
                       "official_check_flags_words": len(g["official"]),
                       "patched_check_flags_words": len(g["patched"]),
                       "bio_fields": sorted(g["fields"]), "names": dict(names),
                       "examples": g["examples"]})
    unexplained = {k: v.get(UNEXPLAINED, 0) for k, v in data["totals"].items()}
    files = [{"input": f"{s}-{c}", "file": f"{cfg['results_dir']}/sweep-{s}-{c}.csv.gz",
              "sha256": digest(root / cfg["results_dir"] / f"sweep-{s}-{c}.csv.gz"),
              "cases": data["inputs"][f"{s}-{c}"]} for s, c in ecfg["inputs"]]
    out = {"generated_by": "tools/errata_map.py (do not edit)", "inputs": files,
           "cases": sum(data["inputs"].values()), "mismatch_unexplained": unexplained,
           "totals": data["totals"], "mechanisms": ecfg["mechanism"], "official_check": ecfg["official"],
           "patched_check": [p.name for p in patched.patches(root, patched.load_cfg(root))],
           "hypotheses": data["hyp"], "classes": groups,
           "formal_predicate": data["pred"]}
    return json.dumps(out, indent=1, sort_keys=True) + "\n"


def run(check: bool, root: Path = ROOT) -> int:
    cfg, ecfg = load_cfg(), load_ecfg()
    text_json = to_json(collect(cfg, ecfg, root), cfg, ecfg, root)
    text_md = render(json.loads(text_json), ecfg)
    out = {root / ecfg["classes_json"]: text_json, root / ecfg["map_md"]: text_md}
    if check:
        stale = [p.relative_to(root) for p, t in out.items() if not p.exists() or p.read_text() != t]
        for p in stale:
            print(f"errata-map: {p} differs from a fresh run; run `make errata-map`", file=sys.stderr)
        return 1 if stale else 0
    for p, t in out.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(t)
        print(f"errata-map: wrote {p.relative_to(root)}")
    left = sum(json.loads(text_json)["mismatch_unexplained"].values())
    print(f"errata-map: {json.loads(text_json)['cases']} cases, {left} mismatch_unexplained")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    return run(ap.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())
