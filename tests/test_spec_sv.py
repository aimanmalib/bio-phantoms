"""Tests for tools/spec_sv.py that need no container. Run: python3 -m unittest discover -s tests

The cross-check itself (Verilator) runs in `make spec-sv`, part of `make check`.
"""
from __future__ import annotations

import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import spec_sv  # noqa: E402

CFG = spec_sv.load_cfg()


class PackageTest(unittest.TestCase):
    def test_tracked_package_is_current(self):
        self.assertEqual((REPO / CFG["package"]).read_text(), spec_sv.package_text())

    def test_package_follows_params(self):
        text = spec_sv.package_text()
        cfg = spec_sv.bio_spec.bio_config()
        self.assertIn(f"BIO_REGS                   = {cfg.regs};", text)
        self.assertIn(f"BIO_COMPRESSED             = {int(cfg.compressed)};", text)
        self.assertIn("BIO_TABLE_MASK    = 32'hFFFF0000;", text)   # x16-x31


class DrawTest(unittest.TestCase):
    def test_deterministic(self):
        a = [spec_sv.draw(random.Random(7), CFG) for _ in range(50)]
        b = [spec_sv.draw(random.Random(7), CFG) for _ in range(50)]
        self.assertEqual(a, b)

    def test_kinds_and_ranges(self):
        rng = random.Random(CFG["seed"])
        draws = [spec_sv.draw(rng, CFG) for _ in range(2000)]
        short = [w for w, _, _ in draws if w & 3 != 3]
        self.assertTrue(short and all(w <= 0xFFFF for w in short))
        self.assertTrue(all(0 <= x < 1 << 32 for d in draws for x in d))
        self.assertTrue(any(m & e == 0 and m for _, m, e in draws))   # an x30 read may wait

    def test_unknown_kind(self):
        cfg = dict(CFG, weights={"nonsense": 1})
        with self.assertRaises(ValueError):
            spec_sv.draw(random.Random(1), cfg)


class ConfigTest(unittest.TestCase):
    def test_overrides_map_to_isa(self):
        isa = spec_sv.isa_for("rv32e_div_counters", CFG)
        self.assertEqual((isa.regs, isa.compressed, isa.div, isa.counters64), (16, False, True, True))
        self.assertEqual(spec_sv.isa_for("bio", CFG), spec_sv.bio_spec.bio_config())

    def test_unknown_override(self):
        cfg = dict(CFG, overrides={"x": {"FOO": True}})
        with self.assertRaises(ValueError):
            spec_sv.isa_for("x", cfg)

    def test_literals_keep_bit_width(self):
        self.assertEqual(spec_sv.sv_literal(True), "1'b1")
        self.assertEqual(spec_sv.sv_literal(16), "16")
        script = spec_sv.container_script(CFG)
        self.assertIn("'-GCOMPRESSED=1'\"'\"'b0'", script)   # quoted for sh
        self.assertEqual(script.count("verilator "), len(CFG["configs"]))


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)
        self.vectors = [(0x00000A13, 0, 0), (0x0000A503, 0, 0), (0x00000073, 0, 0)]

    def write(self, rows):
        text = "".join(" ".join(f"{x:x}" for x in r) + "\n" for r in rows)
        (self.work / "out-bio.txt").write_text(text)

    def test_matching_output(self):
        isa = spec_sv.isa_for("bio", CFG)
        self.write([spec_sv.expected(*v, isa) for v in self.vectors])
        self.assertEqual(spec_sv.compare("bio", CFG, self.vectors, self.work), [])

    def test_difference_and_short_output_reported(self):
        isa = spec_sv.isa_for("bio", CFG)
        rows = [list(spec_sv.expected(*v, isa)) for v in self.vectors]
        rows[0][spec_sv.COLUMNS.index("quantum_halt")] ^= 1
        self.write(rows[:2])
        diffs = spec_sv.compare("bio", CFG, self.vectors, self.work)
        self.assertEqual(len(diffs), 2)
        self.assertIn("quantum_halt", diffs[1])


if __name__ == "__main__":
    unittest.main()
