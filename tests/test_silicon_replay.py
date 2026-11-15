"""silicon/replay.py against the fake console (tests/fake_console.py): the
passing path, a differing board, a core that never resumes, old firmware, a
port that goes away, Ctrl-C, and port discovery."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SILICON = REPO / "silicon"
EXPECTED = json.loads((SILICON / "expected.json").read_text())
N_RUNS = len(EXPECTED["tests"]) * len(EXPECTED["clocks"])
RUN_TIMEOUT_S = 120

try:
    import serial  # noqa: F401
    sys.path.insert(0, str(SILICON))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import replay
    from fake_console import FakeConsole
except ImportError:  # pragma: no cover
    replay = None


@unittest.skipIf(replay is None, "pyserial is not installed")
class ReplayEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, fake, *extra):
        return subprocess.Popen(
            [sys.executable, str(SILICON / "replay.py"), "--port", fake.port, "--out", str(self.out), *extra],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def replay(self, mode, *extra):
        with FakeConsole(EXPECTED, SILICON, mode) as fake:
            proc = self.start(fake, *extra)
            out, _ = proc.communicate(timeout=RUN_TIMEOUT_S)
            time.sleep(0.2)
            received = list(fake.received)
        return proc.returncode, out, received, self.result()

    def result(self):
        files = sorted(self.out.glob("*.json"))
        self.assertEqual(len(files), 1, "one results file per run")
        self.assertTrue(files[0].with_suffix(".txt").is_file())
        return json.loads(files[0].read_text())

    def test_passing_board(self):
        rc, out, received, res = self.replay("pass")
        self.assertEqual(rc, replay.EXIT_MATCH, out)
        self.assertEqual(len(res["results"]), N_RUNS)
        self.assertEqual({r["verdict"] for r in res["results"]}, {"match"})
        self.assertEqual({r["core"] for r in res["results"]}, {0})
        self.assertEqual(received[-1], "bio clear")
        self.assertEqual(sum(1 for x in received if x == "bio reload"), N_RUNS)
        self.assertTrue(res["cleared"])
        self.assertEqual(res["firmware"], "Xous version: v0.10.2-fake")
        # Every run starts and ends with bio clear, the clock before the upload.
        first = received.index("bio clear")
        self.assertTrue(received[first + 1].startswith("bio clk "))

    def test_differing_board_is_reported_not_hidden(self):
        rc, out, _, res = self.replay("differ")
        self.assertEqual(rc, replay.EXIT_DIFFER, out)
        verdicts = {r["test"]: r["verdict"] for r in res["results"] if r["clock"] == "odd"}
        self.assertEqual(verdicts["t0-control"], "differs")
        self.assertIn("differs", out)

    def test_core_that_never_resumes(self):
        rc, out, received, res = self.replay("halt")
        self.assertEqual(rc, replay.EXIT_DIFFER, out)
        self.assertEqual(len(res["results"]), N_RUNS)
        for r in res["results"]:
            self.assertEqual(r["observed"], [[] for _ in r["expected"]])
            want = "match" if all(not e for e in r["expected"]) else "differs"
            self.assertEqual(r["verdict"], want, r["test"])
        self.assertEqual(received[-1], "bio clear")

    def test_old_firmware_exits_3_without_uploading(self):
        for mode in ("old", "nobio"):
            with self.subTest(mode=mode):
                for f in self.out.glob("*"):
                    f.unlink()
                rc, out, received, res = self.replay(mode)
                self.assertEqual(rc, replay.EXIT_FIRMWARE, out)
                self.assertIn(EXPECTED["console"]["min_firmware"], out)
                self.assertFalse(any(x.startswith("bio clk") for x in received))
                self.assertEqual(res["status"], "old-firmware")
                self.assertEqual(received[-1], "bio clear")

    def test_port_that_goes_away(self):
        rc, out, _, res = self.replay("vanish")
        self.assertEqual(rc, replay.EXIT_PORT, out)
        self.assertEqual(res["status"], "port-lost")
        self.assertFalse(res["cleared"])
        self.assertIn("went away", out)

    def test_ctrl_c_clears_the_board(self):
        with FakeConsole(EXPECTED, SILICON, "slow") as fake:
            proc = self.start(fake, "--test", "t4-bug1", "--clock", "odd")
            deadline = time.monotonic() + RUN_TIMEOUT_S
            while not any(x.startswith("bio rx 1 ") for x in fake.received):
                self.assertIsNone(proc.poll(), "replay ended before bio rx")
                self.assertLess(time.monotonic(), deadline, "replay never reached bio rx")
                time.sleep(0.05)
            proc.send_signal(signal.SIGINT)
            out, _ = proc.communicate(timeout=RUN_TIMEOUT_S)
            time.sleep(0.2)
            received = list(fake.received)
        self.assertEqual(proc.returncode, replay.EXIT_INTERRUPT, out)
        self.assertEqual(received[-1], "bio clear")
        res = self.result()
        self.assertEqual(res["status"], "interrupted")
        self.assertTrue(res["cleared"])


@unittest.skipIf(replay is None, "pyserial is not installed")
class ReplayPieces(unittest.TestCase):
    CFG = EXPECTED["console"]

    def test_chunk_matches_the_bio_loader_format(self):
        data = bytes(range(self.CFG["chunk_data_bytes"]))
        wire = replay.make_chunk(3, data, self.CFG)
        self.assertEqual(wire[:2], b"\x00\x03")
        self.assertEqual(wire[2:-4], data)
        self.assertEqual(struct.unpack(">I", wire[-4:])[0], zlib.crc32(wire[:-4]))
        self.assertEqual(len(base64.b64decode(base64.b64encode(wire))), 70)

    def test_parse_rx_drops_empty_reads(self):
        log = "INFO:dabao_console::cmds::bio: {} (apps-dabao/dabao-console/src/cmds/bio.rs:451)"
        lines = [log.format(x) for x in ("1", "5a5a0001", "timeout", "0")] + ["OK-ish noise"]
        self.assertEqual(replay.parse_rx(lines), (["0x00000001", "0x5A5A0001"], 3))

    def test_no_port_found(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(replay.list_ports, "comports", return_value=[]):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = replay.main(["--out", tmp])
            res = json.loads(next(Path(tmp).glob("*.json")).read_text())
        self.assertEqual(rc, replay.EXIT_PORT)
        self.assertEqual(res["status"], "no-port")

    def test_discovery_picks_the_port_that_answers_ver(self):
        with FakeConsole(EXPECTED, SILICON, "pass") as fake:
            ports = [mock.Mock(device="/nonexistent/tty0"), mock.Mock(device=fake.port)]
            with mock.patch.object(replay.list_ports, "comports", return_value=ports):
                device, version = replay.find_port(self.CFG, None)
        self.assertEqual(device, fake.port)
        self.assertTrue(version.startswith(replay.VERSION_PREFIX))


if __name__ == "__main__":
    unittest.main()
