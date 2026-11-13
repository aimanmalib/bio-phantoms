#!/usr/bin/env python3
"""Read the PicoRV32 instance parameters of the BIO cores from the RTL into spec/bio_params.json.

The parameter block is found by pattern (``<core_module> #(`` ... ``) <instance>``),
not by line number. Conditional lines (`` `ifdef `` / `` `ifndef `` / `` `else `` /
`` `endif ``) are resolved with the `` `define `` lines that come before the block.
Sized and plain numbers become integers; other values (parameter expressions)
are kept as text. The RTL file must match its hash in config/upstream.toml.

Usage:
    spec/read_params.py           write the output file
    spec/read_params.py --check   exit 1 if the output file differs from the RTL

Settings: config/spec.toml. Needs `make fetch` first (upstream sources in build/).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFINE_RE = re.compile(r"^\s*`define\s+(\w+)")
UNDEF_RE = re.compile(r"^\s*`undef\s+(\w+)")
COND_RE = re.compile(r"^\s*`(ifdef|ifndef|elsif|else|endif)\b\s*(\w*)")
PARAM_RE = re.compile(r"^\s*\.(\w+)\s*\((.*)\)\s*,?\s*(//.*)?$")
SIZED_RE = re.compile(r"^(\d+)?'\s*([hdbo])\s*([0-9a-fA-F_]+)$")
BASES = {"h": 16, "d": 10, "b": 2, "o": 8}


def parse_value(text: str) -> int | str:
    """Verilog literal -> int; anything else is returned as stripped text."""
    text = text.strip()
    m = SIZED_RE.match(text.replace(" ", ""))
    if m:
        return int(m.group(3).replace("_", ""), BASES[m.group(2).lower()])
    if re.fullmatch(r"\d[\d_]*", text):
        return int(text.replace("_", ""))
    return text


def read_block(lines: list[str], module: str) -> dict:
    """Parameters of the first ``<module> #( ... ) <instance>`` block."""
    start_re = re.compile(rf"^\s*{re.escape(module)}\s*#\s*\(")
    end_re = re.compile(r"^\s*\)\s*(\w+)\s*$")
    defines: set[str] = set()
    start = next((i for i, line in enumerate(lines) if start_re.match(line)), None)
    if start is None:
        raise ValueError(f"no '{module} #(' block found")
    for line in lines[:start]:
        if m := DEFINE_RE.match(line):
            defines.add(m.group(1))
        elif m := UNDEF_RE.match(line):
            defines.discard(m.group(1))
    params: dict[str, int | str] = {}
    active = [True]   # one entry per open conditional, plus the outer level
    taken = [True]    # whether a branch of that conditional was already active
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if m := COND_RE.match(line):
            kind, name = m.groups()
            if kind in ("ifdef", "ifndef"):
                hit = (name in defines) == (kind == "ifdef")
                active.append(active[-1] and hit)
                taken.append(hit)
            elif kind == "elsif":
                hit = not taken[-1] and name in defines
                active[-1] = active[-2] and hit
                taken[-1] = taken[-1] or hit
            elif kind == "else":
                active[-1] = active[-2] and not taken[-1]
            else:
                active.pop()
                taken.pop()
            continue
        if m := end_re.match(line):
            if len(active) != 1:
                raise ValueError("unbalanced conditional in parameter block")
            return {"module": module, "instance": m.group(1), "lines": [start + 1, i + 1],
                    "defines": sorted(defines), "params": params}
        if active[-1] and (m := PARAM_RE.match(line)):
            params[m.group(1)] = parse_value(m.group(2))
    raise ValueError(f"'{module} #(' block at line {start + 1} is not closed")


def build(root: Path, cfg: dict, upstream: dict) -> dict:
    rtl = root / cfg["rtl"]
    if not rtl.is_file():
        raise FileNotFoundError(f"{cfg['rtl']} missing; run `make fetch` first")
    data = rtl.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    expected = upstream["rtl_sha256"][cfg["rtl_key"]]
    if digest != expected:
        raise ValueError(f"{cfg['rtl']} sha256 {digest} != pinned {expected}")
    block = read_block(data.decode().splitlines(), cfg["core_module"])
    return {"source": cfg["rtl_key"], "sha256": digest, **block}


def render(result: dict) -> str:
    return json.dumps(result, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="compare instead of writing")
    ap.add_argument("--config", default=str(ROOT / "config/spec.toml"))
    args = ap.parse_args(argv)
    cfg = tomllib.loads(Path(args.config).read_text())
    upstream = tomllib.loads((ROOT / "config/upstream.toml").read_text())
    try:
        text = render(build(ROOT, cfg, upstream))
    except (OSError, ValueError) as exc:
        print(f"read_params: {exc}", file=sys.stderr)
        return 1
    out = ROOT / cfg["params"]
    if args.check:
        if not out.is_file() or out.read_text() != text:
            print(f"read_params: {cfg['params']} differs from the RTL; run `make params`",
                  file=sys.stderr)
            return 1
        print(f"read_params: {cfg['params']} matches {cfg['rtl']}")
        return 0
    out.write_text(text)
    print(f"read_params: wrote {cfg['params']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
