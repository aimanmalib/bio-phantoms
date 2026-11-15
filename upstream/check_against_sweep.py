#!/usr/bin/env python3
"""M4: check the patched post-link check against every word of the sweep.

A word is a hit when one of its sweep cases (any context) has a class with a
part from `hit_parts` (config/checker.toml), after the explanations of
tools/explain.py, exactly as `make errata-map` reads them. Cases of a jump or
branch whose effect shows up after it left the word (the core ends at another
pc, or the quantum halt is late) are counted apart: that effect belongs to the
code at the jump target, not to the word.

The patched check (upstream/patches applied to bio-sim sw/, see
upstream/patched.py) then scans each word alone:

  false negative   a hit word it does not report (must be 0)
  false positive   a reported word with no hit case, grouped by the kinds
                   reported and the sweep classes of the word

The summary goes to results/checker.json. Usage:
    upstream/check_against_sweep.py           write the summary
    upstream/check_against_sweep.py --check   exit 1 when it differs from a fresh run
Both exit 1 when there is a false negative. The word classes take about two
minutes to read from the sweep files and are cached in build/.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("tools", "spec", "upstream"):
    sys.path.insert(0, str(ROOT / sub))
import patched  # noqa: E402
from bio_spec import decode  # noqa: E402
from errata_map import class_key, rows  # noqa: E402
from explain import load_ecfg, official_flags  # noqa: E402
from sweep import load_cfg, w_pc  # noqa: E402


def cache_key(root: Path, cfg: dict, ecfg: dict, ccfg: dict) -> str:
    h = hashlib.sha256()
    files = [f"{cfg['results_dir']}/sweep-{s}-{c}.csv.gz" for s, c in ecfg["inputs"]] + ccfg["cache_inputs"]
    for name in files:
        h.update(name.encode() + b"\0" + (root / name).read_bytes())
    return h.hexdigest()


def away(word: int, cls: str, r: dict, cfg: dict, ecfg: dict) -> bool:
    """The case of a jump or branch shows its effect after leaving the word."""
    return decode(word).name in ecfg["control"] and (int(r["pc"]) != w_pc(cfg) or "late" in cls)


def word_classes(root: Path, cfg: dict, ecfg: dict, ccfg: dict) -> dict[int, list]:
    """word -> sorted [class, away] pairs over all sweep cases (cached)."""
    key = cache_key(root, cfg, ecfg, ccfg)
    cache = root / ccfg["cache"]
    if cache.exists():
        with gzip.open(cache, "rt") as f:
            data = json.load(f)
        if data.get("key") == key:
            return {int(w, 16): v for w, v in data["words"].items()}
    words: dict[int, set] = {}
    for _name, w, cls, _mech, r, _mask in rows(cfg, ecfg, root):
        words.setdefault(w, set()).add((class_key(cls), away(w, cls, r, cfg, ecfg)))
    out = {w: sorted([list(e) for e in v]) for w, v in words.items()}
    cache.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(cache, "wt") as f:
        json.dump({"key": key, "words": {f"{w:#x}": v for w, v in sorted(out.items())}}, f)
    return out


def is_hit(entries: list, hit_parts: set) -> tuple[bool, bool]:
    """(hit, hit only at a jump target)."""
    hits = [a for cls, a in entries if hit_parts & set(cls.split("+"))]
    return any(not a for a in hits), bool(hits) and all(hits)


def summarize(words: dict[int, list], mod, ecfg: dict, ccfg: dict, patch_files: list[Path]) -> dict:
    hit_parts = set(ccfg["hit_parts"])
    fn, fp, kind_words = [], {}, {}
    n_hit = n_flag = n_away = off_fn = off_fp = 0
    for w in sorted(words):
        hit, only_away = is_hit(words[w], hit_parts)
        k = patched.kinds(mod, w)
        n_hit += hit
        n_flag += bool(k)
        n_away += only_away
        for kind in k:
            kind_words[kind] = kind_words.get(kind, 0) + 1
        off = official_flags(w, ecfg)
        off_fn += hit and not off
        off_fp += off and not hit
        if hit and not k:
            fn.append(f"{w:#x}")
        if k and not hit:
            g = fp.setdefault((tuple(k), tuple(sorted({c for c, _a in words[w]}))), [])
            g.append(w)
    groups = [{"kinds": list(kk), "classes": list(cc), "words": len(ws),
               "examples": [f"{w:#x} {decode(w).name}" for w in ws[:ccfg["examples"]]]}
              for (kk, cc), ws in sorted(fp.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    return {"generated_by": "upstream/check_against_sweep.py (do not edit)",
            "patches": [{"file": p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else p.name,
                         "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in patch_files],
            "hit_parts": ccfg["hit_parts"], "words": len(words), "hit_words": n_hit,
            "hit_only_at_jump_target": n_away, "flagged_words": n_flag,
            "false_negatives": fn, "false_positive_words": sum(g["words"] for g in groups),
            "kinds": dict(sorted(kind_words.items())),
            "official_check": {"false_negatives": off_fn, "false_positives": off_fp},
            "false_positives": groups}


def run(check: bool, root: Path = ROOT) -> int:
    cfg, ecfg, ccfg = load_cfg(), load_ecfg(), patched.load_cfg(root)
    mod = patched.load(root, ccfg, fresh=True)
    data = summarize(word_classes(root, cfg, ecfg, ccfg), mod, ecfg, ccfg, patched.patches(root, ccfg))
    text = json.dumps(data, indent=1, sort_keys=True) + "\n"
    out = root / ccfg["result"]
    print(f"check-against-sweep: {data['words']} words, {data['hit_words']} hit, {data['flagged_words']} reported,"
          f" {len(data['false_negatives'])} false negatives, {data['false_positive_words']} false positives"
          f" (official check: {data['official_check']['false_negatives']} false negatives)")
    status = 0
    if data["false_negatives"]:
        print(f"check-against-sweep: missed {', '.join(data['false_negatives'][:20])}", file=sys.stderr)
        status = 1
    if check:
        if not out.exists() or out.read_text() != text:
            print(f"check-against-sweep: {ccfg['result']} differs from a fresh run;"
                  " run `make check-against-sweep`", file=sys.stderr)
            status = 1
    else:
        out.write_text(text)
        print(f"check-against-sweep: wrote {ccfg['result']}")
    return status


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    return run(ap.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())
