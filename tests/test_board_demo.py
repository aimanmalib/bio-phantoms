"""The stuck-LED demo in the board kit: tools/board_demo.py (silicon/demo/,
demo.json from config/board_demo.toml) and silicon/pin_demo.py against the
fake console (tests/fake_console.py)."""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SILICON = REPO / "silicon"
sys.path.insert(0, str(REPO / "tools"))
import board_demo  # noqa: E402

CFG = board_demo.load()
DEMO = REPO / CFG["out_dir"]
KIT = json.loads((REPO / CFG["manifest"]).read_text())
EXPECTED = json.loads((SILICON / "expected.json").read_text())
LISTING_RE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{4,8})\s", re.M)
RUN_TIMEOUT_S = 60

try:
    import serial  # noqa: F401
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from fake_console import FakeConsole
except ImportError:  # pragma: no cover
    FakeConsole = None


def listing_bytes(results_md: str, build: str) -> bytes:
    """Bytes of the `<build>` listing in demo/stuck/RESULTS.md (little-endian halfwords/words)."""
    block = results_md.split(f"## Listing of the `{build}` build", 1)[1].split("```text", 1)[1].split("```", 1)[0]
    out = b""
    for _addr, word in LISTING_RE.findall(block):
        out += int(word, 16).to_bytes(len(word) // 2, "little")
    return out


class Manifest(unittest.TestCase):
    def test_check_passes_on_the_tracked_files(self):
        self.assertEqual(board_demo.check(CFG), [])

    def test_tracked_binaries_are_the_listed_builds(self):
        results = (REPO / "demo" / "stuck" / "RESULTS.md").read_text()
        for build in ("stuck", "patched"):
            with self.subTest(build=build):
                self.assertEqual((DEMO / f"{build}.bin").read_bytes(), listing_bytes(results, build))

    def test_probe_pins_are_led_pins_allowed_and_routed(self):
        header = {h["bio"]: h for h in CFG["header"]}
        for b in KIT["builds"]:
            gpio = b["probe"]["gpio"]
            self.assertTrue(int(b["led_pins"], 16) >> gpio & 1, b["id"])
            self.assertIn(gpio, CFG["console_allowed"])
            self.assertEqual(b["probe"]["name"], header[gpio]["name"])
            self.assertIn(b["probe"]["ground_pin"], CFG["ground_pins"])
            self.assertTrue(set(b["claim"]) <= set(CFG["console_allowed"]) & set(header))

    def test_stuck_and_patched_watch_the_same_pin_and_disagree(self):
        by_id = {b["id"]: b for b in KIT["builds"]}
        self.assertEqual(by_id["stuck"]["probe"], by_id["patched"]["probe"])
        self.assertNotEqual(by_id["stuck"]["expect"], by_id["patched"]["expect"])

    def test_unrouted_probe_is_refused(self):
        cfg = copy.deepcopy(CFG)
        next(b for b in cfg["build"] if b["id"] == "control")["probe"] = 20  # PC4: not on the header
        bins = {b["id"]: b"\0" for b in cfg["build"]}
        with self.assertRaisesRegex(ValueError, "control: probe GPIO 20"):
            board_demo.plan(cfg, board_demo.inputs(), bins)

    def test_probe_outside_the_led_mask_is_refused(self):
        cfg = copy.deepcopy(CFG)
        next(b for b in cfg["build"] if b["id"] == "control")["probe"] = 16
        bins = {b["id"]: b"\0" for b in cfg["build"]}
        with self.assertRaisesRegex(ValueError, "not one of its LED pins"):
            board_demo.plan(cfg, board_demo.inputs(), bins)

    def test_stale_manifest_is_reported(self):
        cfg = copy.deepcopy(CFG)
        cfg["clock_hz"] += 1
        self.assertTrue(any("stale" in e for e in board_demo.check(cfg)))

    def test_nearest_ground(self):
        self.assertEqual(board_demo.nearest_ground(14, CFG["ground_pins"]), 13)
        self.assertEqual(board_demo.nearest_ground(9, CFG["ground_pins"]), 8)

    def test_kit_read_me_and_recording_guide_match_demo_json(self):
        for doc in (SILICON / "README_BOARD.txt", SILICON / "ms" / "RAKAM-VIDEO.txt"):
            text = doc.read_text()
            for b in KIT["builds"]:
                p = b["probe"]
                line = next((ln for ln in text.splitlines() if ln.strip().startswith(b["id"] + " ")), "")
                with self.subTest(doc=doc.name, build=b["id"]):
                    self.assertIn(p["name"], line)
                    self.assertIn(f"pin {p['header_pin']}", line)
                    if "GND" in line:
                        self.assertIn(f"GND pin {p['ground_pin']}", line)
        self.assertIn(CFG["pinout_source"].split("/blob/")[1].split("/")[0], (SILICON / "README_BOARD.txt").read_text())

    def test_pin_numbers_live_in_config_not_in_the_kit_script(self):
        text = (SILICON / "pin_demo.py").read_text()
        for h in CFG["header"]:
            self.assertNotIn(h["name"], text)


class AbsorbSkipsPinDemoFiles(unittest.TestCase):
    def test_pin_demo_result_is_not_a_bad_replay_file(self):
        import absorb_board
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "20261215T000000Z-dabao-pins.json").write_text(
                json.dumps({"schema": "bio-phantoms.pin-demo.v1", "results": []}))
            runs, bad = absorb_board.load(Path(tmp), json.loads((SILICON / "result.schema.json").read_text()))
        self.assertEqual((runs, bad), ([], {}))


@unittest.skipIf(FakeConsole is None, "pyserial is not installed")
class PinDemoEndToEnd(unittest.TestCase):
    def run_demo(self, *extra, stdin=""):
        programs = {b["id"]: (DEMO / b["bin"]).read_bytes() for b in KIT["builds"]}
        with tempfile.TemporaryDirectory() as tmp, FakeConsole(EXPECTED, SILICON, "pass", programs) as fake:
            proc = subprocess.run(
                [sys.executable, str(SILICON / "pin_demo.py"), "--port", fake.port, "--out", tmp, *extra],
                input=stdin, capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
            files = sorted(Path(tmp).glob("*-pins.json"))
            doc = json.loads(files[0].read_text()) if files else None
            return proc, doc, fake.loaded, list(fake.received)

    def test_loads_each_build_with_its_pins_and_clock_and_records_answers(self):
        proc, doc, loaded, received = self.run_demo(stdin="off\non\nmaybe\non\n")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(loaded, [(b["id"], KIT["clock_hz"], b["claim"]) for b in KIT["builds"]])
        self.assertEqual(received[-1], "bio clear")
        self.assertEqual(doc["schema"], "bio-phantoms.pin-demo.v1")
        self.assertEqual([r["observed"] for r in doc["results"]], ["low", "high", "high"])
        self.assertTrue(all(r["agrees"] for r in doc["results"]))
        self.assertTrue(doc["cleared"])
        self.assertIn("header pin 14", proc.stdout)

    def test_hold_asks_nothing(self):
        proc, doc, loaded, _ = self.run_demo("--hold", "0", "--build", "stuck")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([x[0] for x in loaded], ["stuck"])
        self.assertIsNone(doc["results"][0]["observed"])
        self.assertNotIn("agrees", doc["results"][0])

    def test_end_of_input_clears_the_board(self):
        proc, doc, _, received = self.run_demo(stdin="")
        self.assertEqual(proc.returncode, 130)
        self.assertEqual(received[-1], "bio clear")
        self.assertEqual(doc["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
