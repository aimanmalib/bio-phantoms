"""`make crosscheck`: the formal check against the sweep map, both ways.

  clean  (bmc) A1-A3 hold to depth N from reset for every instruction stream
         and every free input, once the strobes the errata predicate permits
         are excluded: no phantom outside the map (formal within map).
  cross  (cover) every clause of the predicate has a reachable state where it
         alone permits a flagged strobe: no clause the core does not need
         (map within formal).

The predicate comes from results/classes.json ["formal_predicate"]
(tools/formal_predicate.py). Each cross witness word is checked against its
clause with spec/bio_spec.py. A failing clean run reports the word of the
counterexample. Output: results/formal-clean.json.
"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

import bio_spec
import formal
import formal_predicate as fp

CROSS_PREFIX = "fe_"


def word_at(work: Path, task: str, vcd: str, step: int, cfg: dict, signal: str = "fb_insn") -> int | None:
    rows = formal.parse_vcd((work / f"bio_{task}" / vcd).read_text(), cfg["core_module"], [signal])
    return rows[step].get(signal) if len(rows) > step else None


def clause_signal(clause: dict) -> str:
    """The shadow word a clause is about: an rd clause names the executed word."""
    return "fb_exec" if clause["field"] == "rd" else "fb_insn"


def describe(word: int | None) -> dict:
    if word is None:
        return {"word": None}
    insn = bio_spec.decode(word)
    k = fp.kind(word, insn.legal)
    length = k["length"]
    return {"word": f"0x{word & ((1 << 8 * length) - 1):0{2 * length}x}", "mnemonic": insn.name,
            "kind": fp.kind_tag(k)}


def check_clause(word: int, clause: dict, ecfg: dict) -> list[str]:
    insn = bio_spec.decode(word)
    k = fp.kind(word, insn.legal)
    problems = []
    if fp.kind_tag(k) != fp.kind_tag(clause):
        problems.append(f"word kind {fp.kind_tag(k)}, clause kind {fp.kind_tag(clause)}")
    if clause["field"] not in fp.candidates(word, insn, clause["group"], ecfg):
        problems.append(f"field {clause['field']} holds no untouched {clause['group']} register")
    return problems


def clean(cfg: dict, tag: str, work: Path) -> dict:
    rc = formal.run_sby(cfg, tag, work, "clean")
    log = (work / "clean.out").read_text()
    out = {"depth": cfg["clean"]["depth"], "status": "PASS" if rc == 0 else f"FAIL (exit {rc})",
           **formal.parse_summary(log)}
    if rc != 0 and "step" in out and (m := formal.TRACE.search(log)):
        out["counterexample"] = describe(word_at(work, "clean", m.group(1), out["step"], cfg))
    return out


def cross(cfg: dict, tag: str, work: Path, pred: dict, ecfg: dict) -> dict:
    rc = formal.run_sby(cfg, tag, work, "cross")
    log = (work / "cross.out").read_text()
    reached, unreached = formal.parse_cover_log(log, CROSS_PREFIX)
    clauses, problems = {}, []
    for c in pred["clauses"]:
        lab = c["label"]
        if lab not in reached:
            clauses[lab] = {"reached": False}
            continue
        r = reached[lab]
        word = word_at(work, "cross", r["vcd"], r["step"], cfg, clause_signal(c))
        probs = check_clause(word, c, ecfg) if word is not None else ["no fb_insn in trace"]
        problems += [f"{lab}: {p}" for p in probs]
        clauses[lab] = {"reached": True, "step": r["step"], **describe(word)}
    missing = sorted(lab for lab, v in clauses.items() if not v["reached"])
    return {"depth": cfg["cross"]["depth"], "status": "PASS" if rc == 0 else f"exit {rc}",
            "elapsed_s": formal.parse_summary(log).get("elapsed_s"), "clauses": clauses,
            "unreached": missing, "problems": problems}


def run(cfg: dict, tag: str, work: Path) -> int:
    root = formal.ROOT
    pred = json.loads((root / cfg["classes"]).read_text())["formal_predicate"]
    ecfg = tomllib.loads((root / "config/errata.toml").read_text())
    result = {"generated_by": "make crosscheck (tools/formal_cross.py)", "image": cfg["image"]["oss_cad_suite_date"],
              "predicate": {k: v for k, v in pred.items() if k != "clauses"} | {"clauses": len(pred["clauses"])}}
    result["clean"] = clean(cfg, tag, work)
    result["cross"] = cross(cfg, tag, work, pred, ecfg)
    (root / cfg["crosscheck"]).write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    summary = {"clean": {k: v for k, v in result["clean"].items()},
               "cross": {k: v for k, v in result["cross"].items() if k != "clauses"}}
    print(json.dumps(summary, sort_keys=True))
    ok = result["clean"]["status"] == "PASS" and not result["cross"]["unreached"] and not result["cross"]["problems"]
    return 0 if ok else 1
