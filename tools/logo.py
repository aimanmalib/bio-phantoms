#!/usr/bin/env python3
"""Write the README header mark, docs/media/logo.svg, from config/logo.toml.

  python3 tools/logo.py           write the file
  python3 tools/logo.py --check   exit 1 if the file differs from what the settings give

Standard library only; the output depends on the settings alone.
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path("config/logo.toml")


def render(cfg: dict) -> str:
    rows = cfg["pixels"]
    width = max(len(r) for r in rows)
    if any(len(r) != width for r in rows) or set("".join(rows)) - set("#o."):
        raise ValueError("pixels: rows must have the same length and use only '#', 'o' and '.'")
    cell, size = cfg["cell"], cfg["size"]
    x0 = (size - width * cell) // 2
    y0 = (size - len(rows) * cell) // 2
    fill = {"#": cfg["body"], "o": cfg["eyes"]}
    cells = []
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch in fill:
                cells.append(f'<rect x="{x0 + x * cell}" y="{y0 + y * cell}" width="{cell}" height="{cell}" fill="{fill[ch]}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}" '
        f'role="img" aria-label="{cfg["title"]}">\n'
        f'<title>{cfg["title"]}</title>\n'
        f'<rect width="{size}" height="{size}" rx="{cfg["radius"]}" fill="{cfg["background"]}"/>\n'
        f'<g shape-rendering="crispEdges">\n' + "\n".join(cells) + "\n</g>\n</svg>\n"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    with open(args.root / CONFIG, "rb") as fh:
        cfg = tomllib.load(fh)
    want = render(cfg)
    out = args.root / cfg["out"]
    if args.check:
        if not out.is_file() or out.read_text(encoding="utf-8") != want:
            print(f"logo: {cfg['out']} differs from {CONFIG}; run make logo", file=sys.stderr)
            return 1
        print(f"logo: {cfg['out']} matches {CONFIG}")
        return 0
    out.write_text(want, encoding="utf-8")
    print(f"logo: wrote {cfg['out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
