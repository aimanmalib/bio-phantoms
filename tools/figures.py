#!/usr/bin/env python3
"""Write the README figures, docs/media/bitfield.svg and docs/media/waveform.svg, from data.

  python3 tools/figures.py           write both files
  python3 tools/figures.py --check   exit 1 if a file differs from what the data gives

The values drawn come from the demo results (`make demo`, demo/stuck/RESULTS.md) and from
spec/bio_spec.py: the instruction word is the one the results table names, its fields are
cut from the word here, and its decoding and register names come from the spec. Labels,
colours and sizes are in config/figures.toml. Standard library only; deterministic.
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path("config/figures.toml")
sys.path.insert(0, str(ROOT / "spec"))
from bio_spec import EVENT_WAIT_REG, FIFO_REGS, QUANTUM_REG, REGISTERS, decode  # noqa: E402

# Register numbers whose decoding by a field the instruction does not read has an effect.
ACTIVE = frozenset(FIFO_REGS) | {QUANTUM_REG, EVENT_WAIT_REG}
# Fields of a 32-bit word: name, high bit, low bit.
BIO_FIELDS = (("", 31, 25), ("rs2", 24, 20), ("rs1", 19, 15), ("", 14, 12), ("rd", 11, 7), ("op", 6, 0))
U_FIELDS = (("imm", 31, 12), ("rd", 11, 7), ("op", 6, 0))


@dataclass(frozen=True)
class Run:
    build: str
    pin: str
    led_pins: str
    rise: int | None
    limit: int


@dataclass(frozen=True)
class Demo:
    runs: dict
    phantom_addr: int
    word: int
    asm: str


def _cells(line: str) -> list[str]:
    return [c.strip().strip("`") for c in line.strip().strip("|").split("|")]


def parse_results(text: str, build: str) -> Demo:
    """Read the run table and the phantom word of ``build`` from demo/stuck/RESULTS.md."""
    lines = text.splitlines()
    head = next((i for i, ln in enumerate(lines) if ln.startswith("| Build |")), None)
    if head is None:
        raise ValueError("results: no '| Build |' table")
    cols = _cells(lines[head])
    runs, phantom = {}, None
    for ln in lines[head + 2:]:
        if not ln.startswith("|"):
            break
        row = dict(zip(cols, _cells(ln)))
        rise = row["First rise (cycle)"]
        runs[row["Build"]] = Run(row["Build"], row["Pin watched"], row["LED_PINS"],
                                 None if rise == "none" else int(rise), int(row["Cycle limit"]))
        if row["Build"] == build:
            phantom = row["U-type words with a phantom rs1 field"]
    m = re.match(r"0x([0-9a-f]+): ", phantom or "")
    if not m:
        raise ValueError(f"results: build {build!r} names no phantom word")
    addr = int(m.group(1), 16)
    start = text.find(f"## Listing of the `{build}` build")
    for ln in text[start:].splitlines()[1:] if start >= 0 else []:
        hit = re.match(r"\s*([0-9a-f]+):\s+([0-9a-f]+)\s+(\S+)\s+(\S+)", ln)
        if hit and int(hit.group(1), 16) == addr:
            return Demo(runs, addr, int(hit.group(2), 16), f"{hit.group(3)} {hit.group(4)}")
    raise ValueError(f"results: no listing line at 0x{addr:x} for build {build!r}")


def field(word: int, hi: int, lo: int) -> int:
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


def phantoms(word: int) -> list[tuple[str, int]]:
    """Register fields the instruction does not read but whose value has an effect."""
    insn = decode(word)
    out = []
    for name, hi, lo in BIO_FIELDS:
        if name.startswith("rs"):
            reg = field(word, hi, lo)
            if reg in ACTIVE and reg not in insn.reads:
                out.append((name, reg))
    return out


def _svg(width: int, height: int, look: dict, title: str, body: list[str]) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{escape(title)}" font-family="{escape(look["font"])}">\n'
        f"<title>{escape(title)}</title>\n"
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="{look["radius"]}" '
        f'fill="{look["background"]}" stroke="{look["border"]}"/>\n'
        + "\n".join(body) + "\n</svg>\n"
    )


def _text(x, y, s, size, fill, anchor="start", weight=None) -> str:
    w = f' font-weight="{weight}"' if weight else ""
    return f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{w}>{escape(s)}</text>'


def bitfield(demo: Demo, cfg: dict) -> str:
    look, fig = cfg["look"], cfg["bitfield"]
    w, pad = fig["width"], 40
    insn = decode(demo.word)
    if insn.length != 4:
        raise ValueError("bitfield: the phantom word must be a 32-bit instruction")
    hits = phantoms(demo.word)
    if not hits:
        raise ValueError(f"bitfield: 0x{demo.word:08x} has no phantom register field")
    hit_name, hit_reg = hits[0]
    cell = (w - 2 * pad) / 32
    x_of = lambda bit: pad + (31 - bit) * cell  # noqa: E731
    led = demo.runs[cfg["build"]].led_pins
    b = [_text(pad, 60, fig["title"], 30, look["text"], weight=700),
         _text(pad, 98, f"LED_PINS = {led} \u2192 0x{demo.word:08x} {demo.asm}", 21, look["muted"])]
    hi_f = next(f for f in BIO_FIELDS if f[0] == hit_name)
    y_bits = 136
    for bit in range(31, -1, -1):
        on = hi_f[2] <= bit <= hi_f[1]
        x = x_of(bit)
        b.append(f'<rect x="{x:g}" y="{y_bits}" width="{cell:g}" height="44" '
                 f'fill="{look["accent"] if on else look["background"]}" stroke="{look["border"]}"/>')
        b.append(_text(x + cell / 2, y_bits + 30, str(field(demo.word, bit, bit)), 19,
                       look["background"] if on else look["text"], "middle"))
    for bit in (31, 24, 19, 14, 11, 6, 0):
        b.append(_text(x_of(bit) + cell / 2, y_bits - 9, str(bit), 15, look["muted"], "middle"))

    def row(y, label, fields, highlight):
        b.append(_text(pad, y, label, 19, look["muted"]))
        for name, hi, lo in fields:
            x0, x1 = x_of(hi), x_of(lo) + cell
            val = field(demo.word, hi, lo)
            if name == "imm":
                txt = f"imm 0x{val:x}"
            elif name == "op":
                txt = insn.name
            elif name:
                txt = f"{name} {val}"
            else:
                txt = ""
            on = name == highlight
            b.append(f'<rect x="{x0:g}" y="{y + 10}" width="{x1 - x0:g}" height="48" '
                     f'fill="{look["accent"] if on else look["background"]}" stroke="{look["border"]}"/>')
            b.append(_text((x0 + x1) / 2, y + 42, txt, 21, look["background"] if on else look["text"],
                           "middle", 700 if on else None))
        return y + 58

    reads = ", ".join(f"x{r}" for r in sorted(insn.reads)) or fig["reads_none"]
    y = row(220, f'{fig["isa_row"]}: {reads}', U_FIELDS, None)
    y = row(y + 34, fig["bio_row"], BIO_FIELDS, hit_name)
    x0 = x_of(hi_f[1])
    b.append(f'<rect x="{pad}" y="{y}" width="{w - 2 * pad}" height="88" fill="{look["accent_soft"]}"/>')
    b.append(f'<rect x="{x0:g}" y="{y}" width="{5 * cell:g}" height="5" fill="{look["accent"]}"/>')
    b.append(_text(pad + 20, y + 38, f"x{hit_reg} = {REGISTERS[hit_reg][0]}", 22, look["text"], weight=700))
    b.append(_text(pad + 20, y + 70, fig["effect"], 21, look["text"]))
    return _svg(w, y + 88 + pad, look, f'{fig["title"]}: {demo.asm}', b)


def waveform(demo: Demo, cfg: dict) -> str:
    look, fig = cfg["look"], cfg["waveform"]
    w, pad = fig["width"], 40
    runs = [demo.runs[name] for name in cfg["lanes"]]
    limit = max(r.limit for r in runs)
    lin = fig["linear_cycles"]
    if any(r.rise is not None and r.rise >= lin for r in runs):
        raise ValueError("waveform: a rise falls after linear_cycles; raise it in config/figures.toml")
    px0, px1 = 196, w - pad - 16
    brk = px0 + (px1 - px0) * 0.74
    gap = 34
    x_of = lambda c: px0 + (brk - px0) * c / lin if c <= lin else px1  # noqa: E731
    b = [_text(pad, 60, fig["title"], 30, look["text"], weight=700)]
    lane_h, y0 = 96, 92
    for i, r in enumerate(runs):
        top = y0 + i * lane_h
        hi, lo = top + 22, top + 62
        stuck = r.rise is None
        color = look["accent"] if stuck else look["text"]
        b.append(_text(pad, top + 42, r.build, 23, look["text"], weight=700))
        b.append(_text(pad, top + 68, r.pin, 16, look["muted"]))
        if stuck:
            pts = [(px0, lo), (brk, lo)]
            tail = [(brk + gap, lo), (px1, lo)]
            note = (f"{fig['never']} in {limit:,} cycles", brk - 8, lo - 12, "end")
        else:
            xr = x_of(r.rise)
            pts = [(px0, lo), (xr, lo), (xr, hi), (brk, hi)]
            tail = [(brk + gap, hi), (px1, hi)]
            note = (f"{fig['rises']} {r.rise}", xr - 10, lo - 12, "end")
        for seg in (pts, tail):
            p = " ".join(f"{x:g},{y:g}" for x, y in seg)
            b.append(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="miter"/>')
        b.append(_text(note[1], note[2], note[0], 18, look["accent"] if stuck else look["muted"], note[3]))
        b.append(f'<line x1="{pad}" y1="{top + lane_h - 6}" x2="{w - pad}" y2="{top + lane_h - 6}" stroke="{look["border"]}"/>')
    axis = y0 + len(runs) * lane_h + 10
    for c in range(0, lin + 1, fig["tick_step"]):
        b.append(f'<line x1="{x_of(c):g}" y1="{axis}" x2="{x_of(c):g}" y2="{axis + 8}" stroke="{look["muted"]}"/>')
        b.append(_text(x_of(c), axis + 30, str(c), 17, look["muted"], "middle"))
    for dx in (12, 22):
        x = brk + dx
        b.append(f'<line x1="{x - 5:g}" y1="{y0}" x2="{x + 5:g}" y2="{axis}" stroke="{look["border"]}" stroke-width="2"/>')
    b.append(f'<line x1="{px1:g}" y1="{axis}" x2="{px1:g}" y2="{axis + 8}" stroke="{look["muted"]}"/>')
    b.append(_text(px1, axis + 30, f"{limit:,}", 17, look["muted"], "end"))
    b.append(_text(pad, axis + 30, "cycle", 17, look["muted"]))
    return _svg(w, axis + 30 + pad, look, fig["title"], b)


def outputs(root: Path) -> dict:
    with open(root / CONFIG, "rb") as fh:
        cfg = tomllib.load(fh)
    demo = parse_results((root / cfg["source"]).read_text(encoding="utf-8"), cfg["build"])
    return {cfg["bitfield"]["out"]: bitfield(demo, cfg), cfg["waveform"]["out"]: waveform(demo, cfg)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    bad = 0
    for rel, want in outputs(args.root).items():
        out = args.root / rel
        if args.check:
            if not out.is_file() or out.read_text(encoding="utf-8") != want:
                print(f"figures: {rel} differs from the data; run make figures", file=sys.stderr)
                bad = 1
            else:
                print(f"figures: {rel} matches the data")
        else:
            out.write_text(want, encoding="utf-8")
            print(f"figures: wrote {rel}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
