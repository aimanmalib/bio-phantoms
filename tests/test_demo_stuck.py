"""Tests for tools/demo_stuck.py that need no container. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import demo_stuck  # noqa: E402
import repro  # noqa: E402

CLASSES = {20: "quantum", 30: "event"}
U_TYPE = {0x37, 0x17}


def words(*ws: int) -> bytes:
    return b"".join(struct.pack("<I", w) for w in ws)


def obs(rise) -> repro.Observed:
    return repro.Observed(rise, repro.NONE, 1000, "PASS")


class LedPins(unittest.TestCase):
    def test_reads_first_define(self):
        src = "#define LED_PINS 0x00F00000u\n#ifndef LED_PINS\n#define LED_PINS 0x00FF0000u\n#endif\n"
        self.assertEqual(demo_stuck.led_pins(src), 0x00F00000)

    def test_control_define_wins(self):
        src = "#ifndef LED_PINS\n#define LED_PINS 0x00FF0000u\n#endif\n"
        ctl = demo_stuck.control_source(src, "LED_PINS 0x00F00000u")
        self.assertEqual(demo_stuck.led_pins(src), 0x00FF0000)
        self.assertEqual(demo_stuck.led_pins(ctl), 0x00F00000)

    def test_missing_define(self):
        with self.assertRaises(ValueError):
            demo_stuck.led_pins("int x;\n")

    def test_demo_source_parses(self):
        src = (REPO / "demo/stuck/main.c").read_text()
        self.assertGreater(demo_stuck.led_pins(src), 0)

    def test_lowest_pin(self):
        self.assertEqual(demo_stuck.lowest_pin(0x00FF0000), 16)
        self.assertEqual(demo_stuck.lowest_pin(0x00F00000), 20)
        with self.assertRaises(ValueError):
            demo_stuck.lowest_pin(0)


class UTypeHits(unittest.TestCase):
    def test_lui_rs1_30_and_20(self):
        image = words(0x00FF05B7, 0x000A0337, 0x00008337)  # lui x11,0xff0; lui x6,0xa0; lui x6,0x8
        hits = demo_stuck.u_type_hits(image, U_TYPE, CLASSES)
        self.assertEqual([(pc, f) for pc, _w, f, _l in hits], [(0, 30), (4, 20)])

    def test_auipc_counts_other_opcodes_do_not(self):
        image = words(0x000A0317, 0x000A0313)  # auipc x6,0xa0; addi x6,x20,0
        hits = demo_stuck.u_type_hits(image, U_TYPE, CLASSES)
        self.assertEqual([pc for pc, *_ in hits], [0])

    def test_compressed_halfwords_shift_alignment(self):
        # c.li x10,1 (0x4505) then lui x11,0xff0 at offset 2
        image = struct.pack("<H", 0x4505) + words(0x00FF05B7)
        hits = demo_stuck.u_type_hits(image, U_TYPE, CLASSES)
        self.assertEqual([pc for pc, *_ in hits], [2])

    def test_documented_fields_not_reported(self):
        image = words(0x00080337)  # lui x6,0x80: field 16, the documented case
        self.assertEqual(demo_stuck.u_type_hits(image, U_TYPE, CLASSES), [])


DIS = """
zig-out/x.o:     file format elf32-littleriscv


Disassembly of section .text:

00000000 <START>:
   0:	4505                	li	x10,1
   2:	00ff05b7          	lui	x11,0xff0
"""


class Listing(unittest.TestCase):
    def test_lines_and_lookup(self):
        lines = demo_stuck.listing_lines(DIS)
        self.assertEqual(lines[0], "00000000 <START>:")
        self.assertEqual(len(lines), 3)
        self.assertEqual(demo_stuck.instruction_text(DIS, 2), "lui x11,0xff0")
        self.assertEqual(demo_stuck.instruction_text(DIS, 8), "?")


class Evaluate(unittest.TestCase):
    def builds(self, demo_hits, ctl_hits, demo_rise, ctl_rise, verify="PASS"):
        hit = [(0, 0, 30, "event")]
        return {
            "stuck": {"verify": verify, "hits": hit if demo_hits else [], "obs": obs(demo_rise)},
            "control": {"verify": "PASS", "hits": hit if ctl_hits else [], "obs": obs(ctl_rise)},
        }

    def test_expected_outcome(self):
        self.assertEqual(demo_stuck.evaluate(self.builds(True, False, repro.NONE, 80), "stuck", "control"), [])

    def test_each_deviation_is_reported(self):
        cases = [
            self.builds(False, False, repro.NONE, 80),
            self.builds(True, True, repro.NONE, 80),
            self.builds(True, False, 80, 80),
            self.builds(True, False, repro.NONE, repro.NONE),
            self.builds(True, False, repro.NONE, 80, verify="FAIL"),
        ]
        for b in cases:
            self.assertEqual(len(demo_stuck.evaluate(b, "stuck", "control")), 1, b)


class EvaluatePatched(unittest.TestCase):
    def builds(self, fixed_hits=False, fixed_rise=60, verify="PASS"):
        hit = [(0, 0, 30, "event")]
        return {
            "stuck": {"verify": "PASS", "hits": hit, "obs": obs(repro.NONE)},
            "control": {"verify": "PASS", "hits": [], "obs": obs(80)},
            "patched": {"verify": verify, "hits": hit if fixed_hits else [], "obs": obs(fixed_rise)},
        }

    def test_expected_outcome(self):
        self.assertEqual(demo_stuck.evaluate(self.builds(), "stuck", "control", "patched"), [])

    def test_each_deviation_is_reported(self):
        for b in (self.builds(fixed_hits=True), self.builds(fixed_rise=repro.NONE), self.builds(verify="FAIL")):
            self.assertEqual(len(demo_stuck.evaluate(b, "stuck", "control", "patched")), 1, b)


class BuildScript(unittest.TestCase):
    def test_each_module_in_its_tree(self):
        text = demo_stuck.build_script({"stuck": "sw", "patched": "sw-patched"}, ["-Dx=1"])
        self.assertIn("(cd /w/sw && python3 -m ziglang build -Dmodule=stuck -Dx=1)", text)
        self.assertIn("(cd /w/sw-patched && python3 -m ziglang build -Dmodule=patched -Dx=1)", text)


class SimConfig(unittest.TestCase):
    def test_shape(self):
        sim = {"fclk_mhz": 1, "core": 0, "max_cycles": 10, "monitor_signal": "gpio_out",
               "registers": [{"name": "sfr_config", "value": "0x000"}]}
        c = demo_stuck.sim_config(sim, "sw/a/a.bin", 16)
        self.assertEqual(c["firmware"], "sw/a/a.bin")
        self.assertEqual(c["monitor"], [{"signal": "gpio_out", "bit": 16}])
        self.assertEqual(c["run"]["max_cycles"], 10)


if __name__ == "__main__":
    unittest.main()


class MakeDemoFetches(unittest.TestCase):
    """`make demo` from a fresh clone must fetch the pinned sources itself (ADR 0028)."""

    def test_demo_target_depends_on_fetch(self):
        import re
        m = re.search(r"(?m)^demo:(.*)$", (REPO / "Makefile").read_text())
        self.assertIsNotNone(m, "Makefile has no demo target")
        self.assertIn("fetch", m.group(1).split())
