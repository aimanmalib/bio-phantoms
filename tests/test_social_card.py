"""tools/social_card.py: the link preview card is generated from config/social.toml and is up to date."""
import re
import struct
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import social_card  # noqa: E402


def read_png(data: bytes) -> tuple[int, int, list[bytes], bytes]:
    """(width, height, palette entries, decompressed scanlines) of an 8-bit palette PNG."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    while pos < len(data):
        (n,) = struct.unpack(">I", data[pos:pos + 4])
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        assert struct.unpack(">I", data[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(kind + body)
        chunks.setdefault(kind, b"")
        chunks[kind] += body
        pos += 12 + n
    w, h, depth, ctype = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    assert (depth, ctype) == (8, 3)
    pal = [chunks[b"PLTE"][i:i + 3] for i in range(0, len(chunks[b"PLTE"]), 3)]
    return w, h, pal, zlib.decompress(chunks[b"IDAT"])


class SocialCard(unittest.TestCase):
    def setUp(self):
        self.cfg, self.logo = social_card.load()

    def test_tracked_file_is_current(self):
        self.assertEqual(social_card.main(["--check"]), 0)

    def test_png_has_the_set_size_and_stays_under_the_byte_limit(self):
        data = social_card.render(self.cfg, self.logo)
        w, h, pal, raw = read_png(data)
        self.assertEqual((w, h), (self.cfg["width"], self.cfg["height"]))
        self.assertEqual(len(raw), h * (w + 1))
        self.assertEqual(len(pal), len(self.cfg["colours"]))
        self.assertLessEqual(len(data), self.cfg["max_bytes"])

    def test_same_settings_same_bytes(self):
        self.assertEqual(social_card.render(self.cfg, self.logo), social_card.render(dict(self.cfg), self.logo))

    def test_text_lines_fit_and_use_known_glyphs(self):
        for t in self.cfg["text"]:
            self.assertLessEqual(t["x"] + social_card.text_width(t["line"], t["scale"]), self.cfg["width"], t["line"])
            self.assertLessEqual(set(t["line"]), set(self.cfg["font"]), t["line"])

    def test_numbers_on_the_card_have_a_measured_row(self):
        measured = (ROOT / "docs/MEASURED.md").read_text(encoding="utf-8")
        for t in self.cfg["text"]:
            for num in re.findall(r"\d[\d,]{3,}\d", t["line"]):
                self.assertIn(num, measured, t["line"])

    def test_bit_strip_draws_the_set_field_in_the_accent(self):
        w, _, pal, raw = read_png(social_card.render(self.cfg, self.logo))
        b = self.cfg["bits"]
        row = raw[(b["y"] + 1) * (w + 1) + 1:(b["y"] + 2) * (w + 1)]
        names = list(self.cfg["colours"])
        for i in range(32):
            bit = 31 - i
            px = row[b["x"] + i * (b["cell"] + b["gap"]) + 1]
            on = (b["word"] >> bit) & 1
            if b["lo"] <= bit <= b["hi"]:
                self.assertEqual(names[px], "accent" if on else "accent_soft", bit)
            else:
                self.assertEqual(names[px], "text" if on else "line", bit)

    def test_bad_input_is_rejected(self):
        bad_glyph = dict(self.cfg, font=dict(self.cfg["font"], A=["#####"]))
        unknown = dict(self.cfg, text=[dict(self.cfg["text"][0], line="BIO?")])
        outside = dict(self.cfg, ghost=dict(self.cfg["ghost"], x=self.cfg["width"]))
        for cfg in (bad_glyph, unknown, outside):
            with self.assertRaises(ValueError):
                social_card.render(cfg, self.logo)


if __name__ == "__main__":
    unittest.main()
