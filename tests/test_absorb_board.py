"""tools/absorb_board.py on frozen board runs (tests/fixtures/board/): schema
check, MEASURED rows, the Tested on / README / credit sentences, and the
idempotent rewrite of the Board runs section."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures" / "board"
# A Xous app result (cut down from a host build of silicon/xous/ and given the
# fields the board image writes: no wall clock, firmware from xous-core) and a
# header pin demo file, as silicon/xous/capture.py and silicon/pin_demo.py name them.
BOARD_XOUS = REPO / "tests" / "fixtures" / "board-xous"
XOUS_FILE, PINS_FILE = "20261210T101500Z-xous.json", "20261210T102000Z-dabao-pins.json"
sys.path.insert(0, str(REPO / "tools"))
import absorb_board as ab  # noqa: E402

SCHEMA = json.loads(ab.SCHEMA_FILE.read_text())


class Absorb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def copy(self, *names):
        for n in names:
            shutil.copy(FIXTURES / n, self.dir / n)

    def test_fixtures_follow_the_schema_except_the_broken_one(self):
        runs, bad = ab.load(FIXTURES, SCHEMA)
        self.assertEqual(sorted(r["file"] for r in runs), ["run-differ.json", "run-match.json"])
        self.assertEqual(list(bad), ["run-broken.json"])
        self.assertIn("$: missing results", bad["run-broken.json"])

    def test_schema_rejects_wrong_types_and_values(self):
        doc = json.loads((FIXTURES / "run-match.json").read_text())
        doc["results"][0]["verdict"] = "fine"
        doc["results"][0]["elapsed_ms"] = "95"
        doc["exit"] = True
        errs = ab.check(doc, SCHEMA)
        self.assertTrue(any("verdict" in e for e in errs), errs)
        self.assertTrue(any("elapsed_ms" in e for e in errs), errs)
        self.assertTrue(any(e.startswith("$.exit") for e in errs), errs)

    def test_volunteer_rows_and_sentences(self):
        self.copy("run-differ.json", "run-match.json")
        runs, _ = ab.load(self.dir, SCHEMA)
        out = ab.absorb(runs, "volunteer", "A. Volunteer")
        self.assertEqual(out["tested_on"], "Both")
        self.assertEqual(len(out["rows"]), 2)
        for line in out["rows"]:
            self.assertTrue(line.startswith("| ") and line.endswith(" |"))
            self.assertIn("a volunteer's Dabao (run by A. Volunteer)", line)
            self.assertIn("ms per test x clock", line)
        differ = next(r for r in out["rows"] if "run-differ" in r)
        self.assertIn("0 of 4 readings match the RTL", differ)
        self.assertIn("t4-bug1/even differs", differ)
        latest = runs[-1]["score"]
        self.assertEqual(out["readme"], f"Replayed on a volunteer's Dabao (credited: A. Volunteer): {latest}.")
        self.assertIn("A. Volunteer", out["credit"])
        self.assertNotIn("stock Dabao", " ".join(out["rows"]) + out["readme"])

    def test_own_board_wording_and_no_runs(self):
        self.copy("run-match.json")
        out = ab.absorb(ab.load(self.dir, SCHEMA)[0], "own", None)
        self.assertEqual(out["readme"], "Replayed on a stock Dabao: 4 of 4 readings match the RTL.")
        self.assertIsNone(out["credit"])
        empty = ab.absorb([], "own", None)
        self.assertEqual(empty["tested_on"], "BIO simulator only")
        self.assertIsNone(empty["readme"])

    def test_unfinished_run_is_a_row_but_not_tested_on(self):
        doc = json.loads((FIXTURES / "run-match.json").read_text())
        doc.update(status="port-lost", exit=2)
        (self.dir / "lost.json").write_text(json.dumps(doc))
        out = ab.absorb(ab.load(self.dir, SCHEMA)[0], "own", None)
        self.assertEqual(len(out["rows"]), 1)
        self.assertEqual(out["tested_on"], "BIO simulator only")

    def test_write_measured_appends_once_then_replaces(self):
        measured = self.dir / "MEASURED.md"
        measured.write_text("# Measured\n\n## Other\n\n| a | b | c |\n")
        self.assertTrue(ab.write_measured(measured, ["| r1 |"]))
        self.assertFalse(ab.write_measured(measured, ["| r1 |"]))
        self.assertTrue(ab.write_measured(measured, ["| r1 |", "| r2 |"]))
        text = measured.read_text()
        self.assertEqual(text.count(ab.BEGIN), 1)
        self.assertIn("| r2 |", text)
        self.assertTrue(text.startswith("# Measured\n\n## Other\n"))

    def test_cli_exit_and_credit_required(self):
        self.copy("run-match.json")
        measured = self.dir / "M.md"
        measured.write_text("# M\n")
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = ab.main(["--results", str(self.dir), "--measured", str(measured), "--board", "own", "--write"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(buf.getvalue())["measured_changed"])
        self.assertIn(ab.HEADING, measured.read_text())
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            ab.main(["--results", str(self.dir), "--board", "volunteer"])



class XousAndPins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for n in (XOUS_FILE, PINS_FILE):
            shutil.copy(BOARD_XOUS / n, self.dir / n)
        shutil.copy(FIXTURES / "run-match.json", self.dir / "run-match.json")

    def tearDown(self):
        self.tmp.cleanup()

    def absorb(self, board="own", credit=None):
        runs, bad = ab.load(self.dir, SCHEMA)
        self.assertEqual(bad, {})
        return runs, ab.absorb(runs, board, credit, ab.load_pins(self.dir))

    def test_xous_file_follows_the_board_schema_and_is_told_apart(self):
        runs, _ = ab.load(self.dir, SCHEMA)
        kinds = {r["file"]: ab.is_xous(r) for r in runs}
        self.assertEqual(kinds, {"run-match.json": False, XOUS_FILE: True})

    def test_date_comes_from_the_file_name_when_the_board_has_no_clock(self):
        runs, out = self.absorb()
        xous = next(r for r in runs if ab.is_xous(r))
        self.assertEqual(xous["started"], "board clock not set")
        self.assertEqual(xous["when"], "2026-12-10T10:15:00Z")
        line = next(r for r in out["rows"] if XOUS_FILE in r)
        self.assertTrue(line.startswith("| 2026-12-10 | "), line)
        self.assertIn("(board clock)", line)

    def test_xous_wording_never_says_stock(self):
        _, out = self.absorb()
        line = next(r for r in out["rows"] if XOUS_FILE in r)
        self.assertIn("as a test board", line)
        self.assertIn("event register: 2 merged, 1 one-writer, 1 outside (of 4 event readings)", line)
        self.assertNotIn("stock", line + out["readme_xous"])
        self.assertEqual(out["readme_xous"],
                         "Run on a Dabao test board running the Xous app: 2 of 3 readings match the RTL; "
                         "event register: 2 merged, 1 one-writer, 1 outside (of 4 event readings).")
        # The stock replay keeps its own sentence.
        self.assertEqual(out["readme"], "Replayed on a stock Dabao: 4 of 4 readings match the RTL.")

    def test_events_outside_the_specification_are_listed(self):
        _, out = self.absorb()
        self.assertEqual(out["events"]["summary"], "2 merged, 1 one-writer, 1 outside (of 4 event readings)")
        self.assertEqual(len(out["events"]["outside"]), 1)
        self.assertIn("status 0x00000000", out["events"]["outside"][0])

    def test_pin_demo_rows_and_summary(self):
        _, out = self.absorb("volunteer", "A. Volunteer")
        self.assertEqual(out["pins"], "2 of 2 pins seen as the RTL predicts")
        line = next(r for r in out["rows"] if PINS_FILE in r)
        self.assertIn("stuck PC0 (pin 14): RTL low, seen low", line)
        self.assertIn("patched PC0 (pin 14): RTL high, seen not answered", line)
        self.assertIn("a volunteer's Dabao (run by A. Volunteer)", line)
        self.assertIn("test board running the Xous app (credited: A. Volunteer)", out["readme_xous"])

    def test_xous_or_pins_alone_count_as_a_board_run(self):
        (self.dir / "run-match.json").unlink()
        (self.dir / PINS_FILE).unlink()
        _, out = self.absorb()
        self.assertEqual(out["tested_on"], "Both")
        self.assertIsNone(out["readme"])
        (self.dir / XOUS_FILE).unlink()
        shutil.copy(BOARD_XOUS / PINS_FILE, self.dir / PINS_FILE)
        _, out = self.absorb()
        self.assertEqual(out["tested_on"], "Both")
        self.assertIsNone(out["events"])
        # A pin run nobody answered is a row, not a board result.
        doc = json.loads((self.dir / PINS_FILE).read_text())
        for r in doc["results"]:
            r["observed"] = None
        (self.dir / PINS_FILE).write_text(json.dumps(doc))
        _, out = self.absorb()
        self.assertEqual(out["tested_on"], "BIO simulator only")
        self.assertEqual(len(out["rows"]), 1)

    def test_cli_writes_pin_rows_too(self):
        import contextlib
        import io
        measured = self.dir / "M.md"
        measured.write_text("# M\n")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = ab.main(["--results", str(self.dir), "--measured", str(measured), "--board", "own", "--write"])
        self.assertEqual(rc, 0)
        self.assertIsNotNone(json.loads(buf.getvalue())["readme_xous"])
        self.assertEqual(measured.read_text().count("silicon/results/"), 3)


if __name__ == "__main__":
    unittest.main()
