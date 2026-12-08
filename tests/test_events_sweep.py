"""Tests for the event register sweep (tools/events_plan.py, events_verdict.py,
events_sweep.py) that need no simulator. Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import csv
import gzip
import itertools
import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import events_plan as ep  # noqa: E402
import events_sweep as es  # noqa: E402
import events_verdict as ev  # noqa: E402

CFG = es.load_cfg()
# A frozen calibration (the shape tools/events_sweep.py measures), so the plan
# tests do not depend on a simulator run.
CAL = {"c0": 58, "cpi": 4, "w": 4, "fill_w": 4, "phase": 7, "h0": 51, "hgap": 64}


def A(text: str) -> list[ev.Arrival]:
    return ev.parse_arrivals(text)


def run_rv(words: list[int]) -> dict[int, int]:
    """Registers after straight-line lui/addi words (enough to check `load`)."""
    regs = {i: 0 for i in range(32)}
    for w in words:
        rd, op = (w >> 7) & 31, w & 0x7F
        if op == 0x37:
            regs[rd] = w & 0xFFFFF000
        elif op == 0x13:
            imm = w >> 20
            imm = imm - 0x1000 if imm & 0x800 else imm
            regs[rd] = (regs[(w >> 15) & 31] + imm) & 0xFFFFFFFF
        regs[0] = 0
    return regs


class Programs(unittest.TestCase):
    def test_load_puts_every_mask_in_the_register(self):
        for v in CFG["masks"] + CFG["starts"] + [0x800, 0xFFF, 0x7FF801]:
            self.assertEqual(run_rv(ep.load(6, v))[6], v, hex(v))

    def test_write_words(self):
        prog = ep.core_program([("s", 1), ("c", 2)], [0, 0], CFG)
        self.assertEqual(prog[4], 0x00030E13)   # addi x28,x6,0
        self.assertEqual(prog[5], 0x00038E93)   # addi x29,x7,0
        self.assertEqual(prog[-1], ep.SPIN)
        filler = ep.core_program([None, ("s", 2)], [0, 0], CFG)
        self.assertEqual(filler[4], 0x00030293)  # addi x5,x6,0: no event write

    def test_every_program_has_the_same_shape(self):
        a = ep.core_program([("s", 1), None], [3, 15], CFG, phase=3)
        b = ep.core_program([None, ("c", 0xFFFFFF)], [3, 15], CFG, phase=3)
        self.assertEqual(len(a), len(b))
        self.assertEqual(a.count(CFG["program"]["phase"]), 3)


class Plan(unittest.TestCase):
    def test_slot_times_reachable_by_core_and_host(self):
        c0, t0, gap = ep.slot_times(CAL, CFG)
        self.assertEqual(ep.phase_words(CAL, CFG), 3)
        self.assertEqual((c0, t0, gap), (79, 83, 64))
        self.assertEqual((t0 - c0) % CAL["cpi"], 0)
        self.assertEqual((t0 - CAL["h0"]) % CFG["pclk_div"], 0)
        self.assertGreaterEqual(gap, CAL["hgap"])

    def test_plan_places_host_and_cores_on_the_slot(self):
        host, progs = ep.plan(0, [[("h", "s", 1), ("2", "c", 3)], [("h", "c", 1)]], CAL, CFG)
        self.assertEqual(host, [(2, "s", 1), (6, "c", 1)])   # (83 - 51) / 16, (147 - 51) / 16
        self.assertEqual([len(p) for p in progs].count(1), 3)   # idle cores only spin
        self.assertEqual(progs[2].count(ep.NOP), 1 + 15)        # (83 - 79) / 4, (64 - 4) / 4

    def test_no_phase_count_fits(self):
        with self.assertRaises(ValueError):
            ep.phase_words({**CAL, "phase": 8}, CFG)

    def test_ids_round_trip(self):
        for start, slots in [(0, [[("h", "s", 1)]]), (0xFFFFFF, [[("0", "c", 3), ("3", "s", 0x800000)], [("h", "c", 1)]])]:
            self.assertEqual(ep.parse_id(ep.case_id(start, slots)), (start, slots))

    def test_space_sizes_follow_the_config(self):
        n, m, s = len(CFG["sources"]), len(CFG["masks"]), len(CFG["starts"])
        per = sum(len(list(itertools.combinations(range(n), k))) * (2 * m) ** k
                  for k in range(1, CFG["max_writes_per_step"] + 1))
        self.assertEqual(len(list(ep.space_cases("one", CFG))), s * per)
        self.assertEqual(len(list(ep.space_cases("two", CFG))), s * (n * 2 * m) ** 2)


class Verdict(unittest.TestCase):
    def test_single_write(self):
        self.assertEqual(ev.classify(0x1, True, 0, A("83:h:s:000001")), ("ok", ""))

    def test_same_cycle_sets_lose_the_lower_priority(self):
        arr = A("83:1:s:000001;83:3:s:000002;83:0:s:000004")
        self.assertEqual(ev.priority_model(arr)[0], 0x4)
        cls, detail = ev.classify(0x4, True, 0, arr)
        self.assertEqual(cls, "dropped_write")
        self.assertIn("core1 set", detail)
        self.assertIn("core3 set", detail)
        self.assertTrue(ev.spec_permits(arr, merge=False).allows(0x4))

    def test_merged_value_is_ok(self):
        self.assertEqual(ev.classify(0x3, True, 0, A("83:0:s:000001;83:1:s:000002"))[0], "ok")

    def test_set_and_clear_of_one_bit_hold(self):
        arr = A("-77:h:s:ffffff;83:0:s:000001;83:1:c:000001")
        self.assertEqual(ev.priority_model(arr), (0xFFFFFF, []))
        self.assertEqual(ev.classify(0xFFFFFF, True, 0, arr)[0], "ok")

    def test_steps_in_order(self):
        arr = A("83:0:s:000003;147:1:c:000001")
        self.assertEqual(ev.classify(0x2, True, 0, arr)[0], "ok")
        self.assertEqual(ev.classify(0x3, True, 0, arr)[0], "mismatch_unexplained")

    def test_unexplained(self):
        self.assertEqual(ev.classify(0x5, True, 0, A("83:0:s:000001"))[0], "mismatch_unexplained")
        self.assertEqual(ev.classify(0x1, False, 0, A("83:0:s:000001"))[0], "mismatch_unexplained")
        self.assertEqual(ev.classify(0x1, True, 2, A("83:0:s:000001"))[0], "mismatch_unexplained")
        self.assertEqual(ev.classify(0x01000001, True, 0, A("83:0:s:000001"))[0], "mismatch_unexplained")

    def test_aligned(self):
        slots = [[("0", "s", 1), ("h", "s", 2)]]
        self.assertTrue(ev.aligned(A("-77:h:s:ffffff;83:0:s:000001;83:h:s:000002"), slots))
        self.assertFalse(ev.aligned(A("83:0:s:000001;99:h:s:000002"), slots))

    def test_aligned_same_writer_in_both_slots(self):
        # regression: the first version matched each writer over all cycles
        self.assertTrue(ev.aligned(A("83:h:s:000001;147:h:s:000002"), [[("h", "s", 1)], [("h", "s", 2)]]))


class Results(unittest.TestCase):
    def test_classes_json_follows_from_the_csv(self):
        spaces = {}
        for path in sorted((REPO / "results").glob("events-*.csv.gz")):
            with gzip.open(path, "rt", newline="") as f:
                spaces[path.name[len("events-"):-len(".csv.gz")]] = list(csv.DictReader(f))
        if not spaces:
            self.skipTest("no results/events-*.csv.gz")
        want = json.loads((REPO / es.CLASSES_JSON).read_text())
        self.assertEqual(ev.summarize(spaces), want)

    def test_driver_columns(self):
        src = (REPO / "sweep/events_main.cpp").read_text()
        cols = re.search(r'COLUMNS = "([^"]+)"', src).group(1).split(",")
        self.assertEqual(cols, es.COLUMNS[:len(cols)])


if __name__ == "__main__":
    unittest.main()
