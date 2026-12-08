"""tools/figures.py: the README figures are drawn from the demo results and the spec, and are up to date."""
import sys
import tempfile
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import figures  # noqa: E402

# A frozen copy of the shape of demo/stuck/RESULTS.md, with its own values.
FIXTURE = """# Demo results

| Build | bio-sim tools | `LED_PINS` | Post-link check | U-type words with a phantom rs1 field | Pin watched | First rise (cycle) | Cycle limit |
|---|---|---|---|---|---|---|---|
| stuck | unchanged | `0x00FF0000` | PASS | `0x000a: lui x11,0xff0` (field 30, event (H2)) | `gpio_out[16]` | none | 5000 |
| control | unchanged | `0x00F00000` | PASS | none | `gpio_out[20]` | 70 | 5000 |
| patched | patched | `0x00FF0000` | PASS | none | `gpio_out[16]` | 95 | 5000 |

## Listing of the `stuck` build (`stuck.dis`, register names from bio-sim)

```text
   8:	8daa                	mv	evmask,x10
   a:	00ff05b7          	lui	x11,0xff0
   e:	8d2e                	mv	gpmask,x11
```
"""


def texts(svg: str) -> list[str]:
    return [e.text for e in ET.fromstring(svg).iter() if e.tag.endswith("text")]


class Figures(unittest.TestCase):
    def setUp(self):
        with open(ROOT / figures.CONFIG, "rb") as fh:
            self.cfg = tomllib.load(fh)
        self.demo = figures.parse_results(FIXTURE, "stuck")

    def test_tracked_files_are_current(self):
        self.assertEqual(figures.main(["--check"]), 0)

    def test_results_are_read_from_the_table_and_listing(self):
        self.assertEqual(self.demo.word, 0x00FF05B7)
        self.assertEqual(self.demo.asm, "lui x11,0xff0")
        self.assertEqual(self.demo.runs["control"].rise, 70)
        self.assertIsNone(self.demo.runs["stuck"].rise)
        self.assertEqual(self.demo.runs["stuck"].limit, 5000)
        self.assertEqual(self.demo.runs["patched"].pin, "gpio_out[16]")

    def test_phantom_field_comes_from_the_word(self):
        self.assertEqual(figures.phantoms(0x00FF05B7), [("rs1", 30)])
        self.assertEqual(figures.phantoms(0x00F005B7), [])  # lui x11,0xf00: [19:15] = 0
        self.assertEqual(figures.phantoms(0x000A05B3), [])  # add x11,x20,x0 reads x20: not a phantom

    def test_bitfield_shows_the_bits_and_the_register(self):
        t = texts(figures.bitfield(self.demo, self.cfg))
        bits = [s for s in t if s in ("0", "1")]
        self.assertEqual("".join(bits[:32]), f"{0x00FF05B7:032b}")
        self.assertIn("rs1 30", t)
        self.assertIn("x30 = halt to event", t)
        self.assertIn("lui", t)

    def test_waveform_follows_the_cycles(self):
        t = texts(figures.waveform(self.demo, self.cfg))
        self.assertIn(f"{self.cfg['waveform']['rises']} 70", t)
        self.assertIn(f"{self.cfg['waveform']['rises']} 95", t)
        self.assertIn("5,000", t)

    def test_same_data_same_bytes(self):
        self.assertEqual(figures.waveform(self.demo, self.cfg), figures.waveform(self.demo, dict(self.cfg)))

    def test_bad_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            figures.parse_results(FIXTURE.replace("`0x000a: lui x11,0xff0`", "none"), "stuck")
        with self.assertRaises(ValueError):
            figures.parse_results(FIXTURE.replace("   a:\t00ff05b7", "   c:\t00ff05b7"), "stuck")
        late = figures.parse_results(FIXTURE.replace("| 70 |", "| 900 |"), "stuck")
        with self.assertRaises(ValueError):
            figures.waveform(late, self.cfg)
        plain = figures.parse_results(FIXTURE.replace("00ff05b7", "00f005b7"), "stuck")
        with self.assertRaises(ValueError):
            figures.bitfield(plain, self.cfg)

    def test_check_fails_on_stale_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / figures.CONFIG).write_bytes((ROOT / figures.CONFIG).read_bytes())
            (root / "demo/stuck").mkdir(parents=True)
            (root / self.cfg["source"]).write_text(FIXTURE)
            (root / "docs/media").mkdir(parents=True)
            self.assertEqual(figures.main(["--check", "--root", str(root)]), 1)
            self.assertEqual(figures.main(["--root", str(root)]), 0)
            self.assertEqual(figures.main(["--check", "--root", str(root)]), 0)
            (root / self.cfg["source"]).write_text(FIXTURE.replace("| 70 |", "| 71 |"))
            self.assertEqual(figures.main(["--check", "--root", str(root)]), 1)


if __name__ == "__main__":
    unittest.main()
