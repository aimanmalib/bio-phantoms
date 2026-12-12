"""The board console line protocol (silicon/board_console.py) against the
console modes of a Dabao, on the fake console (tests/fake_console.py).

The field report this guards against: on a real Dabao the kit printed "no
answer to ver xous", then "The console stopped answering: bio rx 0" and
"0 of 0". The boot1 boot loader (bao1x-boot/boot1/src/repl.rs) runs a command
only on CR and echoes it without a line end, so a kit that ends commands with
LF and reads lines up to LF sees nothing at all."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SILICON = REPO / "silicon"
EXPECTED = json.loads((SILICON / "expected.json").read_text())
CFG = EXPECTED["console"]
N_RUNS = len(EXPECTED["tests"]) * len(EXPECTED["clocks"])
RUN_TIMEOUT_S = 120

try:
    import serial
except ImportError:  # pragma: no cover
    serial = None
else:
    # Not inside the try: a kit without board_console.py must fail, not skip.
    sys.path.insert(0, str(SILICON))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import board_console
    import replay
    from fake_console import FakeConsole
sys.path.insert(0, str(REPO / "tools"))
import absorb_board  # noqa: E402

SCHEMA = json.loads((SILICON / "result.schema.json").read_text())


@unittest.skipIf(serial is None, "pyserial is not installed")
class ConsoleModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def open(self, fake):
        return serial.Serial(fake.port, CFG["baud"], timeout=CFG["read_poll_s"])

    def replay(self, mode):
        with FakeConsole(EXPECTED, SILICON, mode) as fake:
            proc = subprocess.run([sys.executable, str(SILICON / "replay.py"), "--port", fake.port,
                                   "--out", str(self.out)], capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
            time.sleep(0.2)
            port, received, raw_in = fake.port, list(fake.received), bytes(fake.raw_in)
        files = sorted(self.out.glob("*.json"))
        self.assertEqual(len(files), 1, "one results file per run")
        doc = json.loads(files[0].read_text())
        self.assertEqual(absorb_board.check(doc, SCHEMA), [], "result follows the schema")
        txt = files[0].with_suffix(".txt").read_text()
        return proc.returncode, proc.stdout + proc.stderr, doc, txt, port, received, raw_in

    def test_lf_does_not_run_on_boot1(self):
        """The old kit: `ver xous` + LF. boot1 drops the LF, runs nothing and
        echoes the command without a line end, so no line ever completes."""
        lf = dict(CFG, eol="\n")
        with FakeConsole(EXPECTED, SILICON, "boot1") as fake:
            ser = self.open(fake)
            try:
                transcript = []
                con = board_console.Console(ser, lf, transcript)
                with self.assertRaises(board_console.NoReply):
                    con.command("ver xous", (board_console.VERSION_PREFIX,), 1.0)
            finally:
                ser.close()
            self.assertEqual(fake.received, [])
        self.assertEqual(bytes(con.raw), b"ver xous")
        self.assertEqual(transcript, ["> ver xous", "<raw> b'ver xous' (echo of the command, no line end)"])

    def test_boot1_answers_cr_only(self):
        with FakeConsole(EXPECTED, SILICON, "boot1") as fake:
            ser = self.open(fake)
            try:
                transcript = []
                con = board_console.Console(ser, CFG, transcript)
                with self.assertRaises(board_console.NoReply):
                    con.command("ver xous", (board_console.VERSION_PREFIX,), 1.0)
            finally:
                ser.close()
            self.assertEqual(fake.received, ["ver xous"], "boot1 ran the command the kit sent")
            self.assertNotIn(b"\n", bytes(fake.raw_in))
            diag = board_console.probe(fake.port, CFG)
        self.assertIn("< Command not recognized: ver", transcript)
        self.assertEqual(diag["class"], "boot1")
        self.assertIsNone(diag["version"])

    def test_probe_reports_raw_bytes(self):
        for mode in ("boot1", "echo-only"):
            with self.subTest(mode=mode):
                for f in self.out.glob("*"):
                    f.unlink()
                rc, out, doc, txt, port, received, _ = self.replay(mode)
                self.assertEqual(rc, replay.EXIT_PORT, out)
                self.assertEqual(doc["status"], "no-console")
                self.assertEqual(doc["probe"]["class"], mode)
                self.assertGreater(doc["probe"]["bytes"], 0)
                self.assertIn("ver xous", doc["probe"]["preview"])
                self.assertIn("\nprobe:\n", txt)
                self.assertIn(f"  class: {mode}\n", txt)
                self.assertIn("    > ver xous\n", txt)
                self.assertIn(port, out)
                self.assertFalse(any(x.startswith("bio") for x in received), "nothing past the probe")

    def test_silent_port_message(self):
        rc, out, doc, txt, port, received, raw_in = self.replay("silent")
        self.assertEqual(rc, replay.EXIT_PORT, out)
        self.assertIn(port, out)
        self.assertIn("0 bytes", out)
        self.assertEqual(doc["status"], "no-console")
        self.assertEqual(doc["probe"]["class"], "silent")
        self.assertEqual(doc["probe"]["bytes"], 0)
        self.assertIn("  bytes: 0\n", txt)
        self.assertEqual(raw_in, CFG["eol"].encode() + b"ver xous" + CFG["eol"].encode())

    def test_pass_mode_with_cr(self):
        rc, out, doc, _, _, received, raw_in = self.replay("pass")
        self.assertEqual(rc, replay.EXIT_MATCH, out)
        self.assertEqual(doc["score"], f"{N_RUNS} of {N_RUNS} readings match the RTL")
        self.assertEqual(doc["probe"]["class"], "xous")
        self.assertIn(b"\r", raw_in)
        self.assertNotIn(b"\n", raw_in, "commands end with the configured CR only")
        self.assertEqual(received[-1], "bio clear")


@unittest.skipIf(serial is None, "pyserial is not installed")
class ClassifyTests(unittest.TestCase):
    def test_classes(self):
        sent = ["", "ver xous"]
        self.assertEqual(board_console.classify("Xous version: v0.10.2", b"", CFG, sent), "xous")
        self.assertEqual(board_console.classify(None, b"[console] ver xous\r\nCommands: echo\r\n", CFG, sent),
                         "xous-no-ver")
        self.assertEqual(board_console.classify(None, b"ver xous\r\nCommand not recognized: ver\r\n", CFG, sent),
                         "boot1")
        self.assertEqual(board_console.classify(None, b"", CFG, sent), "silent")
        self.assertEqual(board_console.classify(None, b"\rver xous\r", CFG, sent), "echo-only")
        self.assertEqual(board_console.classify(None, b"\x00\xff junk", CFG, sent), "garbage")

    def test_advice_names_the_port(self):
        for cls in ("boot1", "echo-only", "silent", "garbage", "busy"):
            diag = {"port": "/dev/ttyX", "class": cls, "bytes": 3, "preview": "b'abc'", "error": "busy"}
            self.assertIn("/dev/ttyX", board_console.advice(diag), cls)


if __name__ == "__main__":
    unittest.main()
