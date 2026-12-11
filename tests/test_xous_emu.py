"""tools/xous_emu.py and silicon/xous/hosted/: the hosted run's result is taken out of
a console with other processes' lines in it, names its runner, counts its readings,
and stays out of the board results folder (ADR 0031)."""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import xous_emu  # noqa: E402

HOSTED = ROOT / "silicon" / "xous" / "hosted"
SCHEMA = json.loads((ROOT / "silicon" / "result.schema.json").read_text())
# A frozen app result (cut down from a host build), used as the body of a console.
DOC = json.loads((ROOT / "tests/fixtures/board-xous/20261210T101500Z-xous.json").read_text())


def console(doc: dict, noise_at: int = 2) -> str:
    """Console text as the hosted kernel prints it: a log line from another
    process lands inside the result, as in the measured run."""
    body = json.dumps(doc, indent=2).splitlines()
    body.insert(noise_at, "INFO:xous_names: my PID is 4 (services/xous-names/src/main.rs:350)")
    score = f"Score: {doc['score']} (exit {doc['exit']})"
    return "\n".join(["KERNEL: Starting initial processes:", "LOG: my PID is 3",
                      xous_emu.capture.BEGIN, *body, xous_emu.capture.END, score,
                      "[!] Terminating process with PID 5"]) + "\n"


def hosted(doc: dict, **changes) -> dict:
    return dict(doc, runner=xous_emu.RUNNER, firmware="xous-core 99bbfcc hosted",
                host="xous hosted mode, stand-in BIO block", **changes)


class Extract(unittest.TestCase):
    def test_log_lines_inside_the_result_are_dropped(self):
        self.assertEqual(xous_emu.result(console(DOC)), DOC)

    def test_without_the_filter_the_mixed_console_has_no_result(self):
        lines = console(DOC).splitlines()
        self.assertIsNone(xous_emu.capture.extract(lines))

    def test_json_lines_are_never_taken_for_log_lines(self):
        body = json.dumps(DOC, indent=2).splitlines()
        self.assertFalse([ln for ln in body if xous_emu.NOISE_RE.match(ln)])

    def test_build_info(self):
        info = xous_emu.build_info("xous-core abc123\nrustc 1.100.1 (x 2026)\nbuild_s 41\nkernel_exit 134\n")
        self.assertEqual(info, {"xous_core": "abc123", "rustc": "rustc 1.100.1 (x 2026)",
                                "build_s": 41, "kernel_exit": 134})

    def test_record_writes_a_file_check_accepts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            doc = dict(DOC, firmware="xous-core 99bbfcc hosted", host="xous hosted mode, stand-in BIO block")
            (d / "run.txt").write_text(console(doc))
            (d / "info.txt").write_text("xous-core 99bbfcc\nrustc 1.100.1\nkernel_exit 134\n")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = xous_emu.record(d / "run.txt", d / "info.txt", d / "out.json", SCHEMA)
            self.assertEqual(rc, 0)
            out = json.loads((d / "out.json").read_text())
            self.assertEqual(out["runner"], "xous-hosted")
            self.assertEqual(xous_emu.problems(out, SCHEMA), [])


class Problems(unittest.TestCase):
    def test_fixture_made_hosted_holds_up(self):
        self.assertEqual(xous_emu.problems(hosted(DOC), SCHEMA), [])

    def test_a_board_file_is_not_a_hosted_result(self):
        self.assertTrue(xous_emu.problems(dict(DOC, runner=None), SCHEMA))

    def test_a_score_that_does_not_count_the_readings_is_caught(self):
        self.assertTrue(xous_emu.problems(hosted(DOC, score="9 of 9 readings match the RTL"), SCHEMA))

    def test_host_must_name_the_stand_in_block(self):
        self.assertTrue(xous_emu.problems(dict(hosted(DOC), host="xous hosted"), SCHEMA))


class Committed(unittest.TestCase):
    """results/xous-emu.json as committed."""

    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(xous_emu.OUT.read_text())

    def test_holds_up(self):
        self.assertEqual(xous_emu.problems(self.doc, SCHEMA), [])

    def test_lives_outside_the_board_results_folder(self):
        self.assertEqual(xous_emu.OUT.parent.name, "results")
        self.assertFalse((ROOT / "silicon" / "results" / xous_emu.OUT.name).exists())

    def test_pinned_commit_and_seed_are_recorded(self):
        upstream = (ROOT / "config" / "upstream.toml").read_text()
        pin = re.search(r'\[xous_core\][^\[]*?commit = "([0-9a-f]{40})"', upstream)[1]
        self.assertEqual(self.doc["xous_core"], pin)
        self.assertIn(pin, self.doc["firmware"])
        self.assertRegex(self.doc["app"]["seed"], r"^0x[0-9a-f]{16}$")
        self.assertIn("not from a chip", self.doc["runner_note"])


class Crate(unittest.TestCase):
    def test_hosted_app_prints_the_markers_capture_looks_for(self):
        main = (HOSTED / "src" / "main.rs").read_text()
        self.assertIn(xous_emu.capture.BEGIN, main)
        self.assertIn(xous_emu.capture.END, main)
        self.assertIn("FakeBio", main)
        self.assertIn("xous::create_server_id", main)

    def test_run_script_takes_the_pin_from_config(self):
        script = (HOSTED / "run-hosted.sh").read_text()
        self.assertIn("config/upstream.toml", script)
        self.assertNotRegex(script, r"[0-9a-f]{40}")
        self.assertIn("apps-dabao/bio-phantoms-check/hosted", script)

    def test_check_target_is_in_make_check(self):
        make = (ROOT / "Makefile").read_text()
        check = next(ln for ln in make.splitlines() if ln.startswith("check:"))
        self.assertIn("xous-emu-check", check.split())


if __name__ == "__main__":
    unittest.main()
