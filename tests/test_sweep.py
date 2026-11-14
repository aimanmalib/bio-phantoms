"""Tests for tools/sweep.py that need no container. Run: python3 -m unittest discover -s tests

The driver itself runs in `make sweep-check`, part of `make check`. The rows in
tests/fixtures/sweep-rows.csv were produced by `tools/sweep.py run a m0q255`.
"""
from __future__ import annotations

import contextlib
import csv
import io
import sys
import unittest
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import sweep  # noqa: E402

CFG = sweep.load_cfg()
ROWS = {r["id"]: r for r in csv.DictReader((REPO / "tests/fixtures/sweep-rows.csv").open())}
CLASSES = {"ok", "phantom_fifo", "phantom_quantum", "phantom_event", "trap", "wander",
           "mismatch_unexplained"}


def classify(word: int) -> tuple[str, str]:
    base = sweep.baselines(ROWS, "m0q255", CFG)
    return sweep.classify(ROWS[sweep.case_id(word, "m0q255")], word, False, base, CFG)


class ProgramTest(unittest.TestCase):
    def test_layout(self):
        p = CFG["program"]
        words = sweep.program(0x00008337, False, CFG)
        self.assertEqual(words[sweep.w_pc(CFG) // 4], 0x00008337)
        self.assertEqual(words[sweep.spin_pc(CFG) // 4], p["spin"])
        self.assertEqual(words[sweep.w_pc(CFG) // 4 - 1], p["stamp"])
        self.assertEqual(words[sweep.w_pc(CFG) // 4 + 1], p["stamp"])
        self.assertIn(p["mask_off"], words)
        self.assertIn(p["mask_on"], sweep.program(0x00008337, True, CFG))

    def test_16bit_word_is_padded(self):
        words = sweep.program(0x0452, False, CFG)
        self.assertEqual(words[sweep.w_pc(CFG) // 4], (CFG["program"]["pad16"] << 16) | 0x0452)
        self.assertEqual(len(words), len(sweep.program(0x00008337, False, CFG)))

    def test_own_fifo_fill_carries_the_sentinels(self):
        own = CFG["sim"]["sentinels"][CFG["sim"]["core"]]
        fills = [w for w in sweep.layout(False, CFG) if w & 0xFFFFF == CFG["program"]["fill_own"]]
        self.assertEqual([w >> 20 for w in fills], own)

    def test_params_restart_and_sentinels(self):
        lines = sweep.params(CFG)
        self.assertIn(f"param restart {int(CFG['sim']['restart'])}", lines)
        self.assertIn(f"param spin_pc {sweep.spin_pc(CFG)}", lines)
        self.assertIn(f"param fresh_model {int(CFG['sim']['fresh_model'])}", lines)
        self.assertEqual(sum(ln.startswith("param sentinel") for ln in lines),
                         sum(len(v) for v in CFG["sim"]["sentinels"]))


class SpaceTest(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(sum(1 for _ in sweep.space_words("a", CFG)), 49152)
        self.assertEqual(sum(1 for _ in sweep.space_words("c", CFG)), 32 * len(CFG["space"]["c"]["bases"]))

    def test_struct32_shape(self):
        sp = CFG["space"]["b"]
        words = list(sweep.space_words("b", CFG))
        self.assertEqual(len(words), 32 * 8 * len(sp["funct7"]) * 32 * 32)
        self.assertEqual(len(set(words)), len(words))
        self.assertTrue(all(w & 3 == 3 and (w >> 7) & 31 == sp["rd"] for w in words[::997]))

    def test_field_subset(self):
        sub = list(sweep.space_words("b30", CFG))
        self.assertEqual(len(sub), 32 * 8 * len(CFG["space"]["b30"]["funct7"]) * (32 * 32 - 31 * 31))
        self.assertTrue(all(30 in ((w >> 15) & 31, (w >> 20) & 31) for w in sub))
        self.assertTrue(set(sub) <= set(sweep.space_words("b", CFG)))

    def _main(self, argv):
        """Run sweep.main with run/summary replaced, so no file or container is touched."""
        calls, err = [], io.StringIO()
        fake = lambda name: lambda *a: calls.append((name, *a)) or 0  # noqa: E731
        with mock.patch.object(sweep, "run", fake("run")), \
                mock.patch.object(sweep, "summary", fake("summary")), \
                contextlib.redirect_stderr(err):
            try:
                code = sweep.main(argv)
            except SystemExit as e:
                code = e.code
        return code, calls, err.getvalue()

    def test_space_contexts_are_enforced(self):
        for argv in (["run", "b", "m0q256", "--limit", "0"], ["summary", "b", "m0q256"],
                     ["run", "b30", "m1q255", "--limit", "0"]):
            with self.subTest(argv=argv):
                code, calls, err = self._main(argv)
                self.assertEqual(code, 2)
                self.assertEqual(calls, [])
                allowed = CFG["space"][argv[1]]["contexts"]
                self.assertIn(f"runs in {allowed} only", err)

    def test_space_without_contexts_runs_anywhere(self):
        self.assertNotIn("contexts", CFG["space"]["c"])
        code, calls, _ = self._main(["run", "c", "m0q256", "--limit", "0"])
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("run", CFG, "c", "m0q256", 0)])
        code, calls, _ = self._main(["run", "b", "m1q255", "--limit", "0"])
        self.assertEqual((code, calls), (0, [("run", CFG, "b", "m1q255", 0)]))

    def test_register_fields(self):
        self.assertEqual(sweep.fields(0x000f0293), (5, 30, 0))   # addi x5,x30,0
        self.assertEqual(sweep.fields(0x0f52), (30, 20))         # c.slli x30,20

    def test_case_ids_unique_per_context(self):
        ids = [sweep.case_id(w, "m0q255") for w in sweep.space_words("a", CFG)]
        self.assertEqual(len(set(ids)), len(ids))


class VerdictTest(unittest.TestCase):
    def test_control_is_ok(self):
        self.assertEqual(classify(0x00008337), ("ok", ""))

    def test_compressed_shift_amount_20_is_late(self):
        cls, _ = classify(0x0052)
        self.assertEqual(sweep.base_names(cls), {"phantom_quantum"})
        self.assertIn("late", cls)

    def test_illegal_word_traps(self):
        self.assertEqual(classify(0x0000)[0], "trap")

    def test_pop_then_push_of_the_same_word_is_seen(self):
        # c.addi x17,0 reads one sentinel and writes it back to FIFO1
        self.assertEqual(sweep.observe(ROWS["m0q255-0881"], CFG).pops[1], 1)
        self.assertEqual(classify(0x0881), ("ok", ""))

    def test_probe_disagreement_is_unexplained(self):
        cls, detail = classify(0x08d4)
        self.assertEqual(cls, "mismatch_unexplained")
        self.assertIn("probe", detail)

    def test_unfinished_late_row_is_permanent(self):
        r = dict(ROWS["m0q255-0052"], done="0", released="0", pc=str(sweep.w_pc(CFG)),
                 fifo0=ROWS["m0q255-0052"]["fifo0"].rsplit(":", 1)[0])
        self.assertEqual(sweep.classify(r, 0x0052, False, sweep.baselines(ROWS, "m0q255", CFG), CFG)[0],
                         "phantom_quantum(permanent)")

    def test_summary_counts_come_from_the_rows(self):
        lines = list(csv.reader((REPO / "tests/fixtures/sweep-rows.csv").open()))
        rows = {v[0]: v for v in lines[1:]}
        words = [int(k.split("-")[1], 16) for k in rows]
        cases = sweep.classified(CFG, "m0q255", words, lines[0], rows)
        self.assertEqual(len(cases), len(rows))
        counts = sweep.tally(cases)
        self.assertEqual(sum(counts.values()), len(rows))
        self.assertEqual(counts["mismatch_unexplained"], 1)
        self.assertEqual([c[0] for c in cases if c[2] == "mismatch_unexplained"], [0x08d4])

    def test_report_caps_the_unexplained_list(self):
        import contextlib
        import io
        cases = [(w, [], "mismatch_unexplained", "") for w in range(5)] + [(9, [], "ok", "")]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sweep.report(cases, 2)
        line = buf.getvalue().splitlines()[-1]
        self.assertEqual(line, "  mismatch_unexplained: 0x0 0x1 ... and 3 more")

    def test_check_list_uses_known_classes(self):
        self.assertTrue(all(c["class"] in CLASSES and c["ctx"] in CFG["contexts"] for c in CFG["check"]))

    def test_check_list_runs_a_case_after_a_permanent_halt(self):
        # the sweep-check batch must show that a case after an endless quantum
        # halt in the same context still finishes (fresh_model)
        seq = [(c["word"], c["ctx"]) for c in CFG["check"]]
        i = seq.index((0x0852, "m1q256"))
        self.assertIn((0x00008337, "m1q256"), seq[i + 1:])


if __name__ == "__main__":
    unittest.main()
