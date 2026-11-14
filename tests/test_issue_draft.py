"""Tests for tools/issue_draft.py. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import issue_draft  # noqa: E402
import repro  # noqa: E402


def fake_refs(cfg: dict) -> dict[str, int]:
    return {name: 1000 + i for i, name in enumerate(sorted(cfg["refs"]))}


class LuiField(unittest.TestCase):
    def test_known_constants(self):
        self.assertEqual(issue_draft.lui_field(0x55AA55AA), 20)
        self.assertEqual(issue_draft.lui_field(0x00FF0000), 30)
        self.assertEqual(issue_draft.lui_field(0x00080000), 16)
        self.assertEqual(issue_draft.lui_field(0x00F00000), 0)

    def test_lo12_rounding(self):
        # 0x0009F800 rounds up to hi20 0xA0 (field 20), 0x0009F7FF stays at 0x9F (field 19).
        self.assertEqual(issue_draft.lui_field(0x0009F800), 20)
        self.assertEqual(issue_draft.lui_field(0x0009F7FF), 19)

    def test_wrong_constant_rejected(self):
        with self.assertRaises(ValueError):
            issue_draft.constants_text([{"value": 0x00F00000, "field": 30}])


class FindLine(unittest.TestCase):
    def test_pattern_and_anchor(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "f.sv"
            p.write_text("a = 1;\n// 19\na = 1;\n// 20\nx\na = 1;\n")
            self.assertEqual(issue_draft.find_line(p, "a = 1;"), 1)
            self.assertEqual(issue_draft.find_line(p, "a = 1;", "// 20"), 6)
            with self.assertRaises(ValueError):
                issue_draft.find_line(p, "missing")
            with self.assertRaises(ValueError):
                issue_draft.find_line(p, "a = 1;", "// 21")


class DemoFacts(unittest.TestCase):
    ROW = ("| Build | bio-sim tools | `LED_PINS` | Post-link check | U-type words with a phantom rs1 field"
           " | Pin watched | First rise (cycle) | Cycle limit |\n"
           "| stuck | unchanged | `0x00FF0000` | PASS | `0x000a: lui x11,0xff0` (field 30, event) | `gpio_out[16]`"
           " | {rise} | 120000 |")

    def test_stuck_row(self):
        facts = issue_draft.demo_facts(self.ROW.format(rise="none"))
        self.assertEqual(facts, {"demo_constant": "0x00FF0000", "demo_check": "PASS",
                                 "demo_hit": "lui x11,0xff0", "demo_limit": "120,000"})

    def test_columns_found_by_header(self):
        text = ("| Build | `LED_PINS` | Official post-link check | U-type words | Pin watched | First rise (cycle)"
                " | Cycle limit |\n| stuck | `0x00FF0000` | PASS | `0x000a: lui x11,0xff0` | `gpio_out[16]` | none"
                " | 120000 |")
        self.assertEqual(issue_draft.demo_facts(text)["demo_hit"], "lui x11,0xff0")
        with self.assertRaises(ValueError):
            issue_draft.demo_facts("| stuck | `0x00FF0000` | PASS | `0x000a: lui x11,0xff0` | x | none | 120000 |")

    def test_stuck_build_that_runs_is_rejected(self):
        with self.assertRaises(ValueError):
            issue_draft.demo_facts(self.ROW.format(rise="80"))


class Render(unittest.TestCase):
    def setUp(self):
        self.cfg = repro.load_toml(REPO / "config/issue.toml")
        self.text = issue_draft.render(REPO, self.cfg, fake_refs(self.cfg))

    def test_every_placeholder_filled(self):
        self.assertNotIn("$", self.text)
        self.assertNotIn("(TBD-", self.text)

    def test_cycles_come_from_cases(self):
        spec = repro.load_toml(REPO / "repro/cases.toml")
        cases = {c.id: c for c in repro.build_cases(spec, repro.load_toml(REPO / "config/repro.toml"))}
        for row in self.cfg["row"]:
            for cid in row["cases"] + row["controls"]:
                c = cases[cid]
                expect = f"none in {c.max_cycles:,}" if c.mark_b == repro.NONE else str(c.mark_b)
                self.assertIn(expect, self.text, cid)

    def test_line_refs_used(self):
        for n in fake_refs(self.cfg).values():
            if str(n) in self.text:
                return
        self.fail("no line reference in the draft")

    def test_case_ids_exist(self):
        spec = repro.load_toml(REPO / "repro/cases.toml")
        ids = {c["id"] for c in spec["case"]}
        listed = set(self.cfg["bug2_cases"])
        for row in self.cfg["row"]:
            listed |= set(row["cases"]) | set(row["controls"])
        self.assertLessEqual(listed, ids)

    def test_no_internal_words(self):
        words = [w.strip() for w in (REPO / "config/lint-internal.txt").read_text().splitlines()
                 if w.strip() and not w.startswith("#")]
        for w in words:
            self.assertIsNone(re.search(rf"\b{re.escape(w)}\b", self.text, re.I), w)


if __name__ == "__main__":
    unittest.main()
