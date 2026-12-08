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


if __name__ == "__main__":
    unittest.main()
