"""silicon/xous/capture.py: finding one whole result between the board app's
marker lines, and the board crate and the guides agreeing with it and the plan."""
from __future__ import annotations

import json
import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "silicon" / "xous"))
import capture  # noqa: E402

XCFG = tomllib.loads((ROOT / "config/xous.toml").read_text())
BOARD = (ROOT / "silicon/xous/board/src/main.rs").read_text()


def copy(doc: dict, prefix: str = "") -> list:
    body = json.dumps(doc, indent=2).splitlines()
    return [prefix + capture.BEGIN] + [prefix + b if prefix else b for b in body] + [prefix + capture.END]


DOC = {"schema": capture.SCHEMA, "exit": 0, "score": "2 of 2 readings match the RTL", "results": [1, 2]}


class Extract(unittest.TestCase):
    def test_one_whole_copy(self):
        lines = ["boot noise"] + copy(DOC) + ["Score: 2 of 2"]
        self.assertEqual(capture.extract(lines), DOC)

    def test_no_end_marker_yet(self):
        self.assertIsNone(capture.extract(copy(DOC)[:-1]))

    def test_a_copy_cut_short_is_skipped_for_the_next_one(self):
        cut = copy(DOC)
        lines = cut[:3] + cut[-1:] + copy(DOC)
        self.assertEqual(capture.extract(lines), DOC)

    def test_markers_after_a_log_prefix_are_found(self):
        lines = ["INFO:bio_phantoms_board: " + capture.BEGIN] + json.dumps(DOC).splitlines() + ["x " + capture.END]
        self.assertEqual(capture.extract(lines), DOC)

    def test_other_schema_is_not_taken(self):
        self.assertIsNone(capture.extract(copy(dict(DOC, schema="something-else"))))

    def test_carriage_returns_are_dropped(self):
        self.assertEqual(capture.extract([ln + "\r\n" for ln in copy(DOC)]), DOC)

    def test_file_name(self):
        self.assertEqual(capture.out_name(DOC, 0), "19700101T000000Z-xous.json")


class Agreement(unittest.TestCase):
    def test_board_prints_the_markers_capture_looks_for(self):
        for name, value in (("BEGIN", capture.BEGIN), ("END", capture.END)):
            m = re.search(rf'const {name}: &str = "([^"]+)";', BOARD)
            self.assertIsNotNone(m, name)
            self.assertEqual(m.group(1), value)

    def test_plan_carries_the_board_timings(self):
        plan = (ROOT / XCFG["plan"]).read_text().splitlines()
        for key in ("start_delay_s", "print_every_s"):
            self.assertIn(f"{key} {XCFG[key]}", plan)

    def test_malay_guide_states_the_configured_timings(self):
        text = (ROOT / "silicon/ms/PASANG-PAPAN-UJIAN.txt").read_text()
        self.assertIn(f"menunggu {XCFG['start_delay_s']} saat", text)
        self.assertIn(f"setiap {XCFG['print_every_s']} saat", text)

    def test_capture_has_no_dependency_but_pyserial(self):
        imports = re.findall(r"^\s*(?:import|from) (\w+)", (ROOT / "silicon/xous/capture.py").read_text(), re.M)
        allowed = {"__future__", "argparse", "json", "sys", "time", "pathlib", "serial"}
        self.assertLessEqual(set(imports), allowed)


if __name__ == "__main__":
    unittest.main()
