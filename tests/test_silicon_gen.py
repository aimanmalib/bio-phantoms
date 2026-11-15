"""Tests for silicon/gen.py that need no container. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import hashlib
import json
import sys
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "silicon"))
sys.path.insert(0, str(REPO / "spec"))
import bio_spec  # noqa: E402
import gen  # noqa: E402

CFG = tomllib.loads((REPO / "config/silicon.toml").read_text())
EXPECTED = json.loads((REPO / CFG["expected"]).read_text())

LOG = (
    "[run] [###   ]  10%  12000/120000 cyc\r[run] [######]  100%\n"
    "[selftest] sfr_cfginfo @0x04 = 0x10000408 (expect 0x10000408) -> PASS\n"
    "[run] up to 120000 cycles\n"
    "[fifo_drain] bank 0 empty\n"
    "[fifo_write] bank 0 via sfr @0x010 (1 words)\n"
    "[fifo_drain] bank 0 level=2, reading 2\n"
    "[fifo_drain]   [0] = 0x5a5a0001  (s16=1)\n"
    "[fifo_drain]   [1] = 0x00000002  (s16=2)\n"
)


class DividerTest(unittest.TestCase):
    def test_exact_odd_and_even(self):
        self.assertEqual(gen.compute_divider(700_000_000, 2_745_098), (255, 2_745_098))
        self.assertEqual(gen.compute_divider(700_000_000, 2_734_375), (256, 2_734_375))

    def test_rounds_to_the_closer_divider(self):
        # 700 MHz / 2.74 MHz = 255.47: 255 gives 2,745,098 Hz (5,098 off), 256 gives 2,734,375 (5,625 off).
        self.assertEqual(gen.compute_divider(700_000_000, 2_740_000)[0], 255)
        # 700 MHz / 2.736 MHz = 255.85: 256 is closer.
        self.assertEqual(gen.compute_divider(700_000_000, 2_736_000)[0], 256)

    def test_bypass_and_clamp(self):
        self.assertEqual(gen.compute_divider(700_000_000, 700_000_000), (0, 700_000_000))
        self.assertEqual(gen.compute_divider(700_000_000, 1)[0], gen.DIV_MAX)

    def test_configured_clocks_have_one_odd_and_one_even_divider(self):
        divs = [gen.compute_divider(CFG["fclk_hz"], c["target_hz"])[0] for c in CFG["clock"]]
        self.assertEqual({d % 2 for d in divs}, {0, 1})


class ConfigTest(unittest.TestCase):
    def test_config_is_valid(self):
        self.assertEqual(gen.check_config(CFG), [])

    def test_bad_config_is_reported(self):
        bad = json.loads(json.dumps(CFG))
        bad["test"][0]["steps"] = ["rx", "wait"]
        bad["test"][1]["asm"] = []
        bad["clock"][0]["target_hz"] = CFG["console_max_hz"] + 1
        self.assertEqual(len(gen.check_config(bad)), 3)

    def test_words_decode_as_their_assembly(self):
        for t in CFG["test"]:
            for word, asm in zip(t["words"], t["asm"]):
                insn = bio_spec.decode(word)
                self.assertTrue(insn.legal, f"{t['id']}: {word:#010x}")
                self.assertEqual(insn.name, asm.split()[0], f"{t['id']}: {word:#010x}")
            self.assertEqual(t["words"][-1], 0x0000006F, f"{t['id']} must end in jal x0,0")


class HarnessTest(unittest.TestCase):
    def test_command_order_mirrors_the_console(self):
        t = next(t for t in CFG["test"] if t["steps"] == ["rx", "tx", "rx"])
        cmds = gen.harness_config(t, 0x00FF0000, CFG)["commands"]
        names = [c["cmd"] for c in cmds]
        n_ev = len(CFG["fifo_events"])
        self.assertEqual(names[:n_ev], ["fifo_event"] * n_ev)
        self.assertEqual(names[n_ev:], ["poke"] * (len(CFG["base_registers"]) + 1)
                         + ["load", "start", "run", "fifo_drain", "fifo_write", "run", "fifo_drain"])
        self.assertIn({"cmd": "poke", "name": "sfr_qdiv0", "value": "0x00FF0000"}, cmds)

    def test_parse_drains(self):
        self.assertEqual(gen.parse_drains(LOG), ([[], ["0x5A5A0001", "0x00000002"]], "PASS"))
        self.assertEqual(gen.parse_drains("")[1], "missing")


class ExpectedTest(unittest.TestCase):
    """silicon/expected.json and silicon/bins/ agree with the configuration."""

    def test_every_test_and_clock_is_present(self):
        self.assertEqual([t["id"] for t in EXPECTED["tests"]], [t["id"] for t in CFG["test"]])
        clocks = [c["id"] for c in CFG["clock"]]
        self.assertEqual(list(EXPECTED["clocks"]), clocks)
        for t, c in zip(EXPECTED["tests"], CFG["test"]):
            self.assertEqual(list(t["rx"]), clocks)
            for reads in t["rx"].values():
                self.assertEqual(len(reads), c["steps"].count("rx"))

    def test_bins_match_words(self):
        for t, c in zip(EXPECTED["tests"], CFG["test"]):
            data = (REPO / "silicon" / t["bin"]).read_bytes()
            self.assertEqual(data, gen.program_bytes(c))
            self.assertEqual(hashlib.sha256(data).hexdigest(), t["sha256"])

    def test_console_settings_follow_the_config(self):
        self.assertEqual(EXPECTED["console"], CFG["console"])

    def test_dividers_follow_the_config(self):
        for c in CFG["clock"]:
            div, freq = gen.compute_divider(CFG["fclk_hz"], c["target_hz"])
            got = EXPECTED["clocks"][c["id"]]
            self.assertEqual((got["divider"], got["actual_hz"]), (div, freq))
            self.assertEqual(got["qdiv"], f"0x{div << gen.DIV_SHIFT:08X}")


if __name__ == "__main__":
    unittest.main()
