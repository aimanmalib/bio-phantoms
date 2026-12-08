#!/usr/bin/env python3
"""Write the link preview card, docs/media/social.png, from config/social.toml.

  python3 tools/social_card.py           write the file
  python3 tools/social_card.py --check   exit 1 if the file differs from what the settings give

The card is drawn on a pixel grid: the ghost of config/logo.toml, lines of text in the
5 x 7 pixel font of config/social.toml, and one instruction word as a strip of bits.
Standard library only (zlib, struct); the bytes depend on the two settings files alone.
"""
from __future__ import annotations

import argparse
import struct
import sys
import tomllib
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path("config/social.toml")
LOGO = Path("config/logo.toml")
GLYPH_W, GLYPH_H, ADVANCE = 5, 7, 6


def load(root: Path = ROOT) -> tuple[dict, dict]:
    with open(root / CONFIG, "rb") as f:
        cfg = tomllib.load(f)
    with open(root / LOGO, "rb") as f:
        logo = tomllib.load(f)
    return cfg, logo


def check_font(font: dict) -> None:
    for ch, rows in font.items():
        if len(ch) != 1 or len(rows) != GLYPH_H or any(len(r) != GLYPH_W or set(r) - set("#.") for r in rows):
            raise ValueError(f"font: glyph {ch!r} must be {GLYPH_H} rows of {GLYPH_W} '#'/'.' characters")


def text_width(line: str, scale: int) -> int:
    return (len(line) * ADVANCE - 1) * scale


class Canvas:
    def __init__(self, width: int, height: int, colours: dict[str, str], background: str):
        self.width, self.height = width, height
        self.names = list(colours)
        self.index = {name: i for i, name in enumerate(self.names)}
        self.colours = colours
        self.rows = [bytearray([self.index[background]]) * width for _ in range(height)]

    def rect(self, x: int, y: int, w: int, h: int, colour: str) -> None:
        if x < 0 or y < 0 or x + w > self.width or y + h > self.height:
            raise ValueError(f"shape at ({x}, {y}) size {w}x{h} falls outside the {self.width}x{self.height} card")
        value = self.index[colour]
        for row in self.rows[y:y + h]:
            row[x:x + w] = bytes([value]) * w

    def png(self) -> bytes:
        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        palette = b"".join(bytes.fromhex(self.colours[n].lstrip("#")) for n in self.names)
        raw = b"".join(b"\x00" + bytes(row) for row in self.rows)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height, 8, 3, 0, 0, 0))
            + chunk(b"PLTE", palette)
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b"")
        )


def render(cfg: dict, logo: dict) -> bytes:
    font = cfg["font"]
    check_font(font)
    canvas = Canvas(cfg["width"], cfg["height"], cfg["colours"], "background")

    g = cfg["ghost"]
    fill = {"#": "text", "o": "accent"}
    for y, row in enumerate(logo["pixels"]):
        for x, ch in enumerate(row):
            if ch in fill:
                canvas.rect(g["x"] + x * g["cell"], g["y"] + y * g["cell"], g["cell"], g["cell"], fill[ch])

    for t in cfg["text"]:
        missing = sorted(set(t["line"]) - set(font))
        if missing:
            raise ValueError(f"font: no glyph for {''.join(missing)!r} in {t['line']!r}")
        s = t["scale"]
        for i, ch in enumerate(t["line"]):
            for gy, row in enumerate(font[ch]):
                for gx, bit in enumerate(row):
                    if bit == "#":
                        canvas.rect(t["x"] + (i * ADVANCE + gx) * s, t["y"] + gy * s, s, s, t["colour"])

    b = cfg["bits"]
    for i in range(32):
        bit = 31 - i
        on = (b["word"] >> bit) & 1
        field = b["lo"] <= bit <= b["hi"]
        colour = ("accent" if on else "accent_soft") if field else ("text" if on else "line")
        canvas.rect(b["x"] + i * (b["cell"] + b["gap"]), b["y"], b["cell"], b["height"], colour)
    return canvas.png()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the tracked file is stale")
    args = ap.parse_args(argv)
    cfg, logo = load()
    data = render(cfg, logo)
    if len(data) > cfg["max_bytes"]:
        print(f"social card is {len(data)} bytes, over max_bytes {cfg['max_bytes']}", file=sys.stderr)
        return 1
    out = ROOT / cfg["out"]
    if args.check:
        if not out.exists() or out.read_bytes() != data:
            print(f"{cfg['out']} is stale: run `make social`", file=sys.stderr)
            return 1
        return 0
    out.write_bytes(data)
    print(f"wrote {cfg['out']} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
