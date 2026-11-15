"""Tests for tools/contexts.py and the program layout it adds to tools/sweep.py (no container).

The simulations run in `tools/contexts.py run|h4`; `make contexts-check` checks
that the committed json files and docs/CONTEXTS.md follow from the csv files.
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import contexts  # noqa: E402
import sweep  # noqa: E402

CFG, CC = contexts.load()


def ctx(**kw) -> dict:
    c = dict(mask=False, div=255, prefix="", core=0)
    c.update(kw)
    c["name"] = contexts.ctx_name(c["mask"], c["div"], c["prefix"], c["core"])
    return c


def trace_line(cycle, qhalt, quantum, valid, ready, pc=20, stall=None):
    stall = int(qhalt and not quantum) if stall is None else stall
    return [str(x) for x in (cycle, pc, qhalt, 0, quantum, stall, valid, ready, 0)]


class Layout(unittest.TestCase):
    def test_no_prefix_keeps_the_sweep_program(self):
        # The layout before the prefix existed: W (with c.nop after a 16-bit W), stamp, spin.
        p = CFG["program"]
        for w in (0x000a0337, 0x0452):
            want = sweep.layout(False, CFG) + [w if w & 3 == 3 else p["pad16"] << 16 | w, p["stamp"], p["spin"]]
            self.assertEqual(sweep.program(w, False, CFG), want)
        self.assertEqual(sweep.spin_pc(CFG), sweep.w_pc(CFG) + 8)

    def test_prefix_moves_w_and_keeps_the_slot(self):
        for key, n in (("c", 1), ("i", 2)):
            cfg = contexts.ctx_cfg(CFG, CC, ctx(prefix=key))
            base = 4 * len(sweep.layout(False, cfg))
            self.assertEqual(sweep.w_pc(cfg), base + 2 * n)
            self.assertEqual(sweep.spin_pc(cfg), base + 12)
            for w in (0x000a0337, 0x0452):
                prog = sweep.program(w, False, cfg)
                self.assertEqual(4 * (len(prog) - 1), sweep.spin_pc(cfg))
                halves = [h for word in prog for h in (word & 0xFFFF, word >> 16)]
                at = sweep.w_pc(cfg) // 2
                self.assertEqual(halves[at - n:at], CC["matrix"]["prefix"][key])
                got = halves[at] | (halves[at + 1] << 16 if w & 3 == 3 else 0)
                self.assertEqual(got, w)

    def test_core_fills_its_own_fifo(self):
        cfg = contexts.ctx_cfg(CFG, CC, ctx(core=3))
        fills = sweep.layout(False, cfg)[2:4]
        self.assertTrue(all((f >> 7) & 31 == 19 for f in fills))
        self.assertEqual([f >> 20 for f in fills], sweep.own_sentinels(cfg))

    def test_run_cycles_cover_the_quanta(self):
        cfg = contexts.ctx_cfg(CFG, CC, ctx(div=4096))
        self.assertGreaterEqual(cfg["sim"]["run_cycles"], CC["matrix"]["run_quanta"] * 4096)
        self.assertEqual(contexts.ctx_cfg(CFG, CC, ctx(div=1))["sim"]["run_cycles"], CFG["sim"]["run_cycles"])

    def test_matrix_is_one_factor_at_a_time(self):
        names = [c["name"] for c in contexts.contexts(CC)]
        self.assertEqual(len(names), len(set(names)))
        m = CC["matrix"]
        per_mask = len(m["dividers"]) + len(m["prefix"]) + len(m["cores"])
        self.assertEqual(len(names), len(m["masks"]) * per_mask)
        self.assertIn("m0q255", names)

    def test_config_is_not_changed(self):
        before = copy.deepcopy(CFG)
        contexts.ctx_cfg(CFG, CC, ctx(core=3, prefix="i", div=4096))
        self.assertEqual(CFG, before)


class Traces(unittest.TestCase):
    def test_pulses_record_the_handshake(self):
        t = [trace_line(1, 1, 0, 1, 1), trace_line(2, 1, 1, 1, 0), trace_line(3, 1, 0, 1, 1),
             trace_line(4, 1, 1, 1, 1), trace_line(5, 0, 0, 0, 0, pc=24)]
        ps = contexts.pulses(t)
        self.assertEqual([(p["cycle"], p["ready"], p["ends_halt"]) for p in ps], [(2, 0, 0), (4, 1, 1)])
        self.assertEqual(ps[-1]["pc_next"], 24)

    def test_toggles_count_pending_cycles_only(self):
        t = [trace_line(1, 1, 0, 1, 1), trace_line(2, 1, 0, 1, 0), trace_line(3, 1, 0, 1, 0),
             trace_line(4, 1, 0, 0, 0), trace_line(5, 0, 0, 1, 1)]
        self.assertEqual(contexts.toggles(t), (2, 1))

    def test_summary_counts_the_rule(self):
        head = {"word": "0xa0337", "divider": "256", "prefix": "", "class": "phantom_quantum(permanent)",
                "pending_cycles": "10", "pending_toggles": "10", "pc": "20", "pc_next": "20"}
        rows = [dict(head, case="a", cycle="5", fetch="1", ready="0", ends_halt="0"),
                dict(head, case="a", cycle="7", fetch="1", ready="1", ends_halt="1"),
                dict(head, case="b", cycle="", fetch="", ready="", ends_halt="")]
        s = contexts.h4_summary(CC, rows)
        self.assertEqual(s["pulses"]["fetch_wait"], {"pulses": 1, "ending_the_halt": 0})
        self.assertEqual(s["pulses"]["fetch_ready"], {"pulses": 1, "ending_the_halt": 1})
        self.assertEqual([c["ended_by_pulse"] for c in s["cases"]], [2, None])


if __name__ == "__main__":
    unittest.main()
