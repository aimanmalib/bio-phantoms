"""The board console line protocol (silicon/board_console.py) against the
console modes of a Dabao, on the fake console (tests/fake_console.py).

The field report this guards against: on a real Dabao the kit printed "no
answer to ver xous", then "The console stopped answering: bio rx 0" and
"0 of 0". The boot1 boot loader (bao1x-boot/boot1/src/repl.rs) runs a command
only on CR and echoes it without a line end, so a kit that ends commands with
LF and reads lines up to LF sees nothing at all."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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

    def replay(self, mode, *extra):
        with FakeConsole(EXPECTED, SILICON, mode) as fake:
            proc = subprocess.run([sys.executable, str(SILICON / "replay.py"), "--port", fake.port,
                                   "--out", str(self.out), *extra], capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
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
                rc, out, doc, txt, port, received, _ = self.replay(mode, "--no-boot")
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


def usb(*fakes, gone=None):
    """A list_ports.comports stand-in: the fakes whose port is still open, as
    USB ports, plus a port without a USB id that must never be probed.
    `gone` = fakes listed only once that fake (the boot loader) closed."""
    def comports():
        ports = [mock.Mock(device="/dev/ttyS0", vid=None)]
        ports += [mock.Mock(device=f.port, vid=0x1209) for f in fakes if f.master is not None]
        if gone is not None and gone[0].master is None:
            ports += [mock.Mock(device=f.port, vid=0x1209) for f in gone[1:]]
        return ports
    return comports


@unittest.skipIf(serial is None, "pyserial is not installed")
class BootTests(unittest.TestCase):
    """A board in boot1 is sent `boot` (and nothing else), the other ports are
    tried, and --no-boot only reports. Runs replay.main in this process with
    the port list replaced by the fakes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, comports, *argv):
        buf = io.StringIO()
        with mock.patch.object(board_console.list_ports, "comports", side_effect=comports), \
                contextlib.redirect_stdout(buf):
            rc = replay.main(["--out", str(self.out), *argv])
        doc = json.loads(next(self.out.glob("*.json")).read_text())
        self.assertEqual(absorb_board.check(doc, SCHEMA), [], "result follows the schema")
        return rc, buf.getvalue(), doc, next(self.out.glob("*.txt")).read_text()

    def fast_expected(self):
        """expected.json with a short wait for the boot loader port to go."""
        exp = dict(EXPECTED, console=dict(CFG, boot_vanish_s=0.3))
        path = self.out / "fast" / "expected.json"
        path.parent.mkdir()
        path.write_text(json.dumps(exp))
        return str(path)

    def test_boot1_auto_boot_then_run(self):
        with FakeConsole(EXPECTED, SILICON, "boot1", on_boot="vanish") as loader, \
                FakeConsole(EXPECTED, SILICON, "pass") as xous:
            rc, out, doc, txt = self.main(usb(loader, gone=(loader, xous)), "--port", loader.port)
            received = list(loader.received)
        self.assertEqual(rc, replay.EXIT_MATCH, out)
        self.assertEqual(received, ["ver xous", "boot"])
        self.assertIn("boot loader (boot1)", out)
        self.assertEqual(doc["port"], xous.port, "the Xous console came back under another name")
        self.assertEqual(doc["score"], f"{N_RUNS} of {N_RUNS} readings match the RTL")
        self.assertEqual([b["port"] for b in doc["boot"]], [loader.port])
        self.assertEqual(doc["probe"]["boot_sent"], 1)
        self.assertEqual([p["class"] for p in doc["ports"]][:1], ["boot1"])
        self.assertIn(f"boot 1 on {loader.port}:", txt)
        self.assertIn(f"using {xous.port} instead", out)

    def test_harish_transcript_classified(self):
        """The reply a volunteer's Dabao gave to `ver xous` on 12 Dec 2026
        (tests/fixtures/board-harish/boot1-reply.json, paraphrased from a chat
        message, list cut at self_destruct; source link in the fixture): the
        kit must read it as the boot loader, send `boot` and nothing else,
        and then run on the Xous console that comes back."""
        report = json.loads((REPO / "tests/fixtures/board-harish/boot1-reply.json").read_text())
        self.assertEqual(report["typed"], "ver xous", "the kit's probe is what the volunteer typed")
        self.assertEqual(report["baud"], CFG["baud"])
        self.assertNotRegex(report["port"], r"V6V", "the port's serial number stays out of the repo")
        with FakeConsole(EXPECTED, SILICON, "boot1", boot1_reply=report["lines"]) as loader:
            diag = board_console.probe(loader.port, CFG)
        self.assertEqual(diag["class"], "boot1")
        with FakeConsole(EXPECTED, SILICON, "boot1", on_boot="vanish", boot1_reply=report["lines"]) as loader, \
                FakeConsole(EXPECTED, SILICON, "pass") as xous:
            rc, out, doc, _ = self.main(usb(loader, gone=(loader, xous)), "--port", loader.port, "--test", "t1-bug2")
            received = list(loader.received)
        self.assertEqual(received, ["ver xous", "boot"], "only `boot` is sent to the boot loader")
        self.assertIn("boot loader (boot1)", out)
        self.assertEqual(rc, replay.EXIT_MATCH, out)
        self.assertEqual(doc["ports"][0]["class"], "boot1")
        self.assertEqual(doc["port"], xous.port)

    def test_no_boot_flag_reports_only(self):
        with FakeConsole(EXPECTED, SILICON, "boot1") as loader:
            rc, out, doc, _ = self.main(usb(loader), "--port", loader.port, "--no-boot")
            received = list(loader.received)
        self.assertEqual(rc, replay.EXIT_PORT, out)
        self.assertEqual(doc["status"], "no-console")
        self.assertEqual(doc["probe"]["class"], "boot1")
        self.assertEqual(doc["boot"], [])
        self.assertNotIn("boot", received)
        self.assertIn("--no-boot", out)

    def test_other_ports_tried(self):
        with FakeConsole(EXPECTED, SILICON, "silent") as quiet, FakeConsole(EXPECTED, SILICON, "pass") as xous:
            rc, out, doc, txt = self.main(usb(quiet, xous), "--port", quiet.port, "--test", "t1-bug2")
        self.assertEqual(rc, replay.EXIT_MATCH, out)
        self.assertEqual([(p["port"], p["class"]) for p in doc["ports"]],
                         [(quiet.port, "silent"), (xous.port, "xous")], "the USB ports, not /dev/ttyS0")
        self.assertIn(f"{quiet.port}: silent, 0 bytes", out)
        self.assertIn(f"{quiet.port} answered as silent (0 bytes), not as a Dabao console; using {xous.port}", out)
        self.assertEqual(doc["port"], xous.port)
        self.assertIn(f"  {xous.port}: xous,", txt)

    def test_only_boot_command_sent_to_boot1(self):
        with FakeConsole(EXPECTED, SILICON, "boot1", on_boot="stay") as loader:
            rc, out, doc, _ = self.main(usb(loader), "--port", loader.port, "--expected", self.fast_expected())
            received = list(loader.received)
            with self.assertRaises(ValueError):
                board_console.send_boot(loader.port, dict(CFG, boot1_command="reset"))
            time.sleep(0.2)
            after = list(loader.received)
        self.assertEqual(CFG["boot1_command"], "boot")
        self.assertEqual(board_console.BOOT1_SAFE, {"boot"})
        self.assertEqual(rc, replay.EXIT_PORT, out)
        self.assertEqual(received.count("boot"), CFG["boot_attempts"])
        self.assertEqual(set(received), {"ver xous", "boot"}, "no boot1 command but `boot`")
        self.assertEqual(after, received, "a command outside the allow list is not sent")
        self.assertEqual(len(doc["boot"]), CFG["boot_attempts"])
        self.assertIn(f"sent `boot` {CFG['boot_attempts']} times", out)


class BoardReadmeTests(unittest.TestCase):
    def test_readmes_say_what_to_do_when_the_board_does_not_answer(self):
        en = (SILICON / "README_BOARD.txt").read_text()
        ms = (SILICON / "ms" / "BACA-DULU.txt").read_text()
        self.assertIn("If the board does not answer", en)
        self.assertIn("Jika papan tidak menjawab", ms)
        for text in (en, ms):
            self.assertIn("boot1", text)
            self.assertIn("--no-boot", text)
            self.assertIn("PROG", text)
            self.assertIn("probe:", text)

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
