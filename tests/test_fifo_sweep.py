"""Tests for the FIFO sweep (tools/fifo_plan.py, fifo_verdict.py, fifo_sweep.py)
that need no simulator. Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import csv
import gzip
import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import fifo_plan as fp  # noqa: E402
import fifo_sweep as fs  # noqa: E402
import fifo_verdict as fv  # noqa: E402

CFG = fs.load_cfg()
# A frozen calibration (the shape tools/fifo_sweep.py measures), so the plan
# tests do not depend on a simulator run.
CAL = {"c0": {"p": 611, "q": 609}, "cpi": 4, "phase": 7, "w": {"p": {"p": 4, "q": 2}, "q": {"p": 6, "q": 4}},
       "h0": {"p": 50, "q": 50, "c": 50}, "hgap": 64}
P = [f"{v:08x}" for v in fp.preload(8)]


def row(trace: str, level: int, drain: list[str], hostreads: str = "") -> dict:
    return {"trace": trace, "level": str(level), "drain": ":".join(drain), "hostreads": hostreads}


def cycles_of(words: list[int], cal: dict, phase: int) -> int:
    return sum(cal["cpi"] if w == fp.NOP else cal["phase"] for w in words if w in (fp.NOP, phase))


class Ids(unittest.TestCase):
    def test_round_trip(self):
        for cid in ("f0/L8/hp", "f3/L1/0q+1q+hc", "f0/L0/0p/1q"):
            self.assertEqual(fp.case_id(*fp.parse_id(cid)), cid)

    def test_values_name_their_writer(self):
        vals = {fp.pushed(s, i) for s in "h0123" for i in (0, 1)} | set(fp.preload(8))
        self.assertEqual(len(vals), 18)

    def test_step_rules(self):
        for bad in ([("h", "p"), ("h", "q")], [("0", "p"), ("0", "q")], [("1", "c")]):
            with self.assertRaises(ValueError):
                fp.check_step(bad)


class Plan(unittest.TestCase):
    def test_bne_back(self):
        self.assertEqual(fp.bne_back(8, 1), 0xFE041EE3)   # bne x8,x0,-4

    def test_fill_takes_the_cycles_asked(self):
        for n in [0, 4, 7, 8, 11] + list(range(18, 60)):
            words = fp.fill(n, CAL)
            self.assertIsNotNone(words, n)
            self.assertEqual(sum(CAL["cpi"] if w == fp.NOP else CAL["phase"] for w in words), n)
        for n in (1, 2, 3, 5, 6, 9, 10, 13, 17):
            self.assertIsNone(fp.fill(n, CAL), n)

    def test_steps_line_up(self):
        for steps in ([[("0", "p"), ("1", "p"), ("h", "q")]], [[("2", "q")], [("2", "p"), ("h", "c")]],
                      [[("h", "p")], [("3", "q")]]):
            times = fp.step_times(steps, CAL, CFG["pclk_div"])
            host, progs = fp.plan(0, steps, CAL, CFG)
            for (pclk, _op, _v), t in zip(host, [t for s, t in zip(steps, times) if any(x == "h" for x, _ in s)]):
                self.assertEqual(CAL["h0"]["p"] + pclk * CFG["pclk_div"], t)
            self.assertGreaterEqual(times[-1] - times[0], CAL["hgap"] * (len(steps) - 1))

    def test_core_op_cycle(self):
        steps = [[("0", "p"), ("h", "c")], [("0", "q")]]
        times = fp.step_times(steps, CAL, CFG["pclk_div"])
        prog = fp.plan(3, steps, CAL, CFG)[1][0]
        phase = CFG["program"]["phase"]
        push = fp.addi(16 + 3, 6, 0)
        pop = fp.addi(fp.POP_RD, 16 + 3, 0)
        i, j = prog.index(push), prog.index(pop)
        body = prog[len(fp.delay(CFG["program"]["delay_loops"])) + 4:]
        self.assertEqual(CAL["c0"]["p"] + cycles_of(body[:body.index(push)], CAL, phase), times[0])
        self.assertEqual(times[0] + CAL["w"]["p"]["q"] + cycles_of(prog[i + 1:j], CAL, phase), times[1])
        self.assertEqual(prog[-1], fp.SPIN)

    def test_space_sizes(self):
        one = list(fp.space_cases("one", CFG))
        two = list(fp.space_cases("two", CFG))
        per = len(CFG["fifos"]) * len(CFG["start_levels"])
        self.assertEqual(len(two), per * (len(CFG["writers"]) + len(CFG["readers"]) + 1) ** 2)
        self.assertEqual(len(one) % per, 0)
        self.assertEqual(len({fp.case_id(*c) for c in one}), len(one))
        for _f, _l, steps in one:
            fp.check_step(steps[0])


class Verdict(unittest.TestCase):
    def test_plain_push(self):
        self.assertEqual(fv.judge(0, row("50:hp=b000000f/W=b000000f", 1, ["b000000f"])), ("ok", ""))

    def test_start_values_before_cycle_0_are_skipped(self):
        r = row("-500:hp=50000000/W=50000000;611:0p=b0000000/W=b0000000", 2, ["50000000", "b0000000"])
        self.assertEqual(fv.judge(1, r)[0], "ok")

    def test_lost_write(self):
        r = row("611:0p=b0000000/1p=b0000001/W=b0000000", 1, ["b0000000"])
        self.assertEqual(fv.judge(0, r), ("lost_write", "lost_write@611"))

    def test_halted_contested_write_is_what_the_document_says(self):
        r = row("611:0p=b0000000/1ps=b0000001/W=b0000000;612:1p=b0000001/W=b0000001", 2, ["b0000000", "b0000001"])
        self.assertEqual(fv.judge(0, r)[0], "ok")

    def test_ninth_entry(self):
        r = row("50:hp=b000000f/W=b000000f", 9, P + ["b000000f"])
        self.assertEqual(fv.judge(8, r), ("ninth_entry", "ninth_entry@50"))

    def test_host_write_to_nine_entries_is_dropped(self):
        r = row("50:hp=b000000f/W=b000000f;114:hp=b000010f", 9, P + ["b000000f"])
        self.assertEqual(fv.judge(8, r)[0], "ninth_entry")

    def test_ninth_write_then_cleared(self):
        # the clear wins over the write of the same cycle; only a 9-deep FIFO took the write
        r = row("626:hc/0p=b0000000/W=b0000000", 0, [])
        self.assertEqual(fv.judge(8, r)[0], "ninth_entry")
        self.assertEqual(fv.judge(3, r)[0], "ok")

    def test_late_read(self):
        r = row("642:hp=b000000f/0qs/W=b000000f;643:0qs;644:0q=b000000f/D", 0, [])
        self.assertEqual(fv.judge(0, r), ("late_read", "late_read@643"))

    def test_halted_read_forever(self):
        self.assertEqual(fv.judge(0, row("609*2456:0qs", 0, []))[0], "ok")

    def test_shared_read_and_stale_host_read(self):
        self.assertEqual(fv.judge(1, row("609:0q=50000000/1q=50000000/D", 0, []))[0], "ok")
        r = row("50:hc;114:hq", 0, [], "50000000")
        self.assertEqual(fv.judge(2, r)[0], "ok")

    def test_wrong_value_is_unexplained(self):
        r = row("609:0q=50000001/D", 0, [])
        self.assertEqual(fv.judge(1, r)[0], "mismatch_unexplained")
        r = row("50:hp=b000000f/W=b000000f", 1, ["b0000000"])
        self.assertEqual(fv.judge(0, r)[0], "mismatch_unexplained")


class Results(unittest.TestCase):
    def rows(self, space):
        with gzip.open(REPO / f"results/fifo-{space}.csv.gz", "rt", newline="") as f:
            return list(csv.DictReader(f))

    def test_files_cover_the_spaces(self):
        for space in ("one", "two"):
            want = [fp.case_id(*c) for c in fp.space_cases(space, CFG)]
            self.assertEqual([r["id"] for r in self.rows(space)], want)

    def test_classes_json_follows(self):
        data = json.loads((REPO / fs.CLASSES_JSON).read_text())
        spaces = {s: self.rows(s) for s in ("one", "two")}
        self.assertEqual(data, fv.summarize(spaces))
        self.assertEqual(data["rules"]["mismatch_unexplained"]["cases"], 0)

    def test_not_lined_up_only_when_a_core_halts_for_good(self):
        for r in self.rows("two"):
            if r["aligned"] == "0":
                self.assertEqual(r["done"], "0", r["id"])


if __name__ == "__main__":
    unittest.main()
