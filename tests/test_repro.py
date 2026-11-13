"""Tests for tools/repro.py that need no container. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import repro  # noqa: E402

CFG = {
    "fclk_mhz": 700, "core": 0, "default_max_cycles": 1000,
    "monitor_signal": "gpio_out", "monitor_bit": 0,
    "base_registers": [{"name": "sfr_config", "value": "0x000"}],
    "quantum_register": "sfr_qdiv0",
}
SPEC = {
    "program": {"prefix": [1, 2, 3], "suffix": [4, 5], "mask_prefix": 9,
                "mark_a": 52, "mark_a_mask": 56},
    "case": [
        {"id": "w", "word": 0x000A0337, "meaning": "m", "qdiv": 0x00FF0000, "mark_b": 806},
        {"id": "h", "half": [0x0452, 0x0001], "meaning": "m", "qdiv": 1, "mark_b": "none",
         "max_cycles": 40, "mask": True, "quick": True},
    ],
}
LOG = (
    "[run] [###   ]  10%  12000/120000 cyc\r[run] [######]  100%\n"
    "[selftest] sfr_cfginfo @0x04 = 0x10000408 (expect 0x10000408) -> PASS\n"
    "[mon] cyc=52 (1707888 ps)  gpio_out[0]: 0 -> 1\n"
    "[mon] cyc=806 (2784600 ps)  gpio_out[0]: 1 -> 0\n"
    "[done] sim_time = 178568544 ps  (120000 cycles)\n"
)


class BuildCases(unittest.TestCase):
    def setUp(self):
        self.w, self.h = repro.build_cases(SPEC, CFG)

    def test_word_program_layout(self):
        self.assertEqual(self.w.words, [1, 2, 3, 0x000A0337, 4, 5])
        self.assertEqual(self.w.mark_a, 52)
        self.assertEqual(self.w.max_cycles, 1000)
        self.assertEqual(self.w.label, "000a0337")
        self.assertEqual(repro.program_bytes(self.w)[12:16], bytes.fromhex("37030a00"))

    def test_half_pair_and_mask_variant(self):
        # mask word goes before the last prefix word (mark A)
        self.assertEqual(self.h.words[:4], [1, 2, 9, 3])
        self.assertEqual(self.h.mark_a, 56)
        self.assertEqual(self.h.max_cycles, 40)
        self.assertTrue(self.h.quick)
        lo, hi = struct.unpack("<HH", repro.program_bytes(self.h)[16:20])
        self.assertEqual((lo, hi), (0x0452, 0x0001))

    def test_duplicate_ids_rejected(self):
        spec = {"program": SPEC["program"], "case": [SPEC["case"][0], SPEC["case"][0]]}
        with self.assertRaises(ValueError):
            repro.build_cases(spec, CFG)

    def test_harness_config_shape(self):
        c = repro.harness_config(self.w, CFG)
        self.assertEqual(c["firmware"], "t/w.bin")
        self.assertEqual(c["registers"][-1], {"name": "sfr_qdiv0", "value": "0x00FF0000"})
        self.assertEqual(c["run"], {"max_cycles": 1000, "stop_on_trap": True})
        self.assertEqual(CFG["base_registers"], [{"name": "sfr_config", "value": "0x000"}])


class ParseAndCheck(unittest.TestCase):
    def setUp(self):
        self.w, self.h = repro.build_cases(SPEC, CFG)

    def test_parse_log(self):
        o = repro.parse_log(LOG)
        self.assertEqual((o.mark_a, o.mark_b, o.cycles, o.selftest), (52, 806, 120000, "PASS"))
        self.assertEqual(repro.check_case(self.w, o), [])

    def test_no_falling_edge_is_none(self):
        o = repro.parse_log(LOG.replace("[mon] cyc=806 (2784600 ps)  gpio_out[0]: 1 -> 0\n", ""))
        self.assertEqual(o.mark_b, "none")
        self.assertEqual(repro.check_case(self.w, o), ["mark B none, expected 806"])

    def test_unfinished_or_failed_selftest_fails(self):
        o = repro.parse_log(LOG.replace("PASS", "FAIL").replace("[done]", "[x]"))
        errs = repro.check_case(self.w, o)
        self.assertIn("harness self-test FAIL", errs)
        self.assertIn("simulation did not finish", errs)

    def test_rtl_hash_check(self):
        rtl = {"rtl/a.v": "aa", "rtl/b.sv": "bb"}
        self.assertEqual(repro.check_rtl("aa  rtl/a.v\nbb  rtl/b.sv\n", rtl), [])
        self.assertEqual(repro.check_rtl("aa  rtl/a.v\ncc  rtl/b.sv\n", rtl),
                         ["rtl/b.sv: sha256 cc, pinned bb"])

    def test_container_script_runs_every_case(self):
        s = repro.container_script([self.w, self.h], "/sim", "/opt/x", {"rtl/a.v": "aa"})
        self.assertIn("sha256sum rtl/a.v > /work/out/rtl.sha256", s)
        self.assertIn("/sim t/w.jsonc > out/w.log", s)
        self.assertIn("/sim t/h.jsonc > out/h.log", s)

    def test_table_marks_mismatch(self):
        good = repro.parse_log(LOG)
        bad = repro.parse_log(LOG)
        table = repro.render_table([self.w, self.h], {"w": good, "h": bad}, "img")
        self.assertIn("| w | `000a0337` |", table)
        self.assertIn("| yes |", table)
        self.assertIn("| **NO** |", table)


class TrackedCases(unittest.TestCase):
    """Shape of the tracked case file (values are the measured vectors)."""

    def test_cases_file_loads(self):
        cfg = repro.load_toml(REPO / "config/repro.toml")
        cases = repro.build_cases(repro.load_toml(REPO / "repro/cases.toml"), cfg)
        self.assertTrue(cases)
        self.assertTrue(any(c.quick for c in cases))
        for c in cases:
            self.assertTrue(c.mark_b == repro.NONE or isinstance(c.mark_b, int), c.id)


if __name__ == "__main__":
    unittest.main()
