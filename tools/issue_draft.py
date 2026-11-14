#!/usr/bin/env python3
"""Fill the upstream issue draft from measured data.

The text is tools/templates/upstream-issue.md. Every number in it comes from
repro/cases.toml (cycles that `make repro` checks), demo/stuck/RESULTS.md
(`make demo`), config/upstream.toml (commit) or from the fetched upstream
sources (line references, located by pattern so they follow the pin).

Usage:
    tools/issue_draft.py              write the draft (default build/issue-draft.md)
    tools/issue_draft.py --out FILE
Needs `make fetch` first for the line references.
"""
from __future__ import annotations

import argparse
import re
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repro  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path("tools/templates/upstream-issue.md")


def lui_field(value: int) -> int:
    """Bits [19:15] of the `lui` word that loads `value` (hi20 after lo12 rounding)."""
    hi20 = ((value + 0x800) >> 12) & 0xFFFFF
    return (hi20 >> 3) & 31


def find_line(path: Path, pattern: str, anchor: str | None = None) -> int:
    """1-based number of the first line containing `pattern` (after `anchor` if given)."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    start = 0
    if anchor is not None:
        hits = [i for i, line in enumerate(lines) if anchor in line]
        if not hits:
            raise ValueError(f"{path}: anchor not found: {anchor!r}")
        start = hits[0] + 1
    for i in range(start, len(lines)):
        if pattern in lines[i]:
            return i + 1
    raise ValueError(f"{path}: pattern not found: {pattern!r}")


def locate_refs(upstream: Path, refs: dict) -> dict[str, int]:
    return {name: find_line(upstream / r["file"], r["pattern"], r.get("anchor"))
            for name, r in refs.items()}


def mark_b_text(case: repro.Case) -> str:
    if case.mark_b == repro.NONE:
        return f"none in {case.max_cycles:,}"
    return str(case.mark_b)


def effect(cases: list[repro.Case]) -> str:
    """`806 with sfr_qdiv0 = 0x00FF0000; none in 120,000 with ...` grouped by result."""
    groups: dict[str, list[str]] = {}
    for c in cases:
        groups.setdefault(mark_b_text(c), []).append(f"`0x{c.qdiv:08X}`")
    return "; ".join(f"{res} with `sfr_qdiv0` = {', '.join(qs)}" for res, qs in groups.items())


CONTROL_TAG = re.compile(r"\s*\((compressed )?control\)")


def control_text(c: repro.Case) -> str:
    """`lui x6,0x8: 60` (same quantum divider as the first case of the row)."""
    return f"{CONTROL_TAG.sub('', c.meaning)}: {mark_b_text(c)}"


def table(rows: list[dict], by_id: dict[str, repro.Case]) -> str:
    out = []
    for row in rows:
        cases = [by_id[i] for i in row["cases"]]
        words = sorted({c.label for c in cases})
        instr = f"`{row['instruction']}` ({', '.join(f'`{w}`' for w in words)})"
        ctrl = "; ".join(control_text(by_id[i]) for i in row["controls"])
        out.append(f"| {instr} | {row['field']} | {effect(cases)} | {ctrl} |")
    return "\n".join(out)


# Columns of the demo table read here, by text in their header (case ignored).
DEMO_COLUMNS = {"pins": "`LED_PINS`", "check": "Post-link check", "hit": "U-type words",
                "rise": "First rise", "limit": "Cycle limit"}


def demo_facts(results: str) -> dict[str, str]:
    """Read the `stuck` row of demo/stuck/RESULTS.md, finding columns by their header."""
    col = None
    for line in results.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] == "Build":
            col = {k: next((i for i, c in enumerate(cells) if h.lower() in c.lower()), None)
                   for k, h in DEMO_COLUMNS.items()}
            if None in col.values():
                raise ValueError("demo/stuck/RESULTS.md: table header lacks a needed column")
        elif col and cells and cells[0] == "stuck" and len(cells) > max(col.values()):
            hit = re.search(r"`0x[0-9a-f]+: ([^`]+)`", cells[col["hit"]])
            if hit is None or cells[col["rise"]] != repro.NONE:
                raise ValueError("demo/stuck/RESULTS.md: the stuck build shows no hit or no hang")
            return {"demo_constant": cells[col["pins"]].strip("`"), "demo_check": cells[col["check"]],
                    "demo_hit": hit.group(1), "demo_limit": f"{int(cells[col['limit']]):,}"}
    raise ValueError("demo/stuck/RESULTS.md: no `stuck` row")


def constants_text(constants: list[dict]) -> str:
    parts = []
    for c in constants:
        if lui_field(c["value"]) != c["field"]:
            raise ValueError(f"constant 0x{c['value']:08X} gives field {lui_field(c['value'])}, not {c['field']}")
        hi20 = ((c["value"] + 0x800) >> 12) & 0xFFFFF
        parts.append(f"`0x{c['value']:08X}` (`lui 0x{hi20:X}`, field {c['field']})")
    return " or ".join(parts)


def render(root: Path, cfg: dict, line_refs: dict[str, int]) -> str:
    spec = repro.load_toml(root / "repro/cases.toml")
    rcfg = repro.load_toml(root / "config/repro.toml")
    up = repro.load_toml(root / "config/upstream.toml")
    by_id = {c.id: c for c in repro.build_cases(spec, rcfg)}
    bug2 = [by_id[i] for i in cfg["bug2_cases"]]
    prog = spec["program"]
    values = {
        "bio_sim_short": up["bio_sim"]["commit"][:7],
        "program_words": str(len(prog["prefix"]) + 1 + len(prog["suffix"])),
        "program_words_mask": str(len(prog["prefix"]) + 2 + len(prog["suffix"])),
        "table": table(cfg["row"], by_id),
        "bug2_word": bug2[0].label,
        "bug2_effect": effect(bug2),
        "constants": constants_text(cfg["constants"]),
        "repro_url": f"{cfg['repo_url']}/tree/main/{cfg['repro_path']}",
        "silicon_sentence": cfg["silicon_sentence"],
        **demo_facts((root / "demo/stuck/RESULTS.md").read_text(encoding="utf-8")),
        **{f"{name}_line": str(n) for name, n in line_refs.items()},
    }
    return string.Template((root / TEMPLATE).read_text(encoding="utf-8")).substitute(values)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", help="output file (default from config/issue.toml)")
    args = ap.parse_args(argv)
    try:
        cfg = repro.load_toml(ROOT / "config/issue.toml")
        refs = locate_refs(ROOT / cfg["upstream_dir"], cfg["refs"])
        text = render(ROOT, cfg, refs)
    except (OSError, KeyError, ValueError) as exc:
        print(f"issue-draft: {exc}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else ROOT / cfg["out"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    for name, n in sorted(refs.items()):
        print(f"{name}: {cfg['refs'][name]['file']} line {n}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
