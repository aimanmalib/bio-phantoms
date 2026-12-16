#!/usr/bin/env python3
"""Split the official check's misses into legal and illegal instruction words (`make legal-split`).

Reads the same sweep rows and hit rule as upstream/check_against_sweep.py and prints, for every
distinct word that hits a phantom register, whether it decodes as a legal RV32IMC instruction and
whether the official post-link check reports it. Prints JSON; writes split.json to $KELUAR when set.
"""
import collections
import json
import os
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for sub in ("tools", "spec", "upstream"):
    sys.path.insert(0, str(ROOT / sub))
from bio_spec import decode
from errata_map import class_key, rows
from explain import load_ecfg, official_flags
from sweep import load_cfg, w_pc
import tomllib
ccfg = tomllib.load(open(ROOT / "config/checker.toml", "rb"))
cfg, ecfg = load_cfg(), load_ecfg()
hit_parts = set(ccfg["hit_parts"])
def away(word, cls, r):
    return decode(word).name in ecfg["control"] and (int(r["pc"]) != w_pc(cfg) or "late" in cls)
words = {}
for _n, w, cls, _m, r, _mask in rows(cfg, ecfg, ROOT):
    words.setdefault(w, set()).add((class_key(cls), away(w, cls, r)))
stat = collections.Counter()
legal_missed_by_name = collections.Counter()
legal_hit_by_name = collections.Counter()
for w, ent in words.items():
    hits = [a for c, a in ent if hit_parts & set(c.split("+"))]
    hit = any(not a for a in hits)
    if not hit:
        continue
    name = decode(w).name
    ill = (name == "illegal")
    off = bool(official_flags(w, ecfg))
    stat[("illegal" if ill else "legal", "official_reports" if off else "official_misses")] += 1
    if not ill:
        legal_hit_by_name[name] += 1
        if not off:
            legal_missed_by_name[name] += 1
out = {"words": len(words), "split": {f"{a}/{b}": n for (a, b), n in sorted(stat.items())},
       "legal_hit_by_name": dict(legal_hit_by_name.most_common()), "legal_missed_by_name": dict(legal_missed_by_name.most_common())}
print(json.dumps(out, indent=1))
if os.environ.get("KELUAR"):
    Path(os.environ["KELUAR"]).joinpath("split.json").write_text(json.dumps(out, indent=1))
