"""Tests for tools/split_check.py (ADR 0023) that need no simulator.
Run: python3 -m unittest discover -s tests
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import split_check as sc  # noqa: E402
import sweep  # noqa: E402

CFG = sc.load_cfg()
# A frozen bio-sim block (the shape of config/split.toml), so the tests do not
# follow edits of the settings.
B = {"host_set": 0x00FF00, "host_clr": 0x000F00, "core_set": 0x010, "core_push": 0x055,
     "host_cycles": 200, "core_cycles": 2000}


class Program(unittest.TestCase):
    def test_addi_encoding(self):
        self.assertEqual(sc.i_type(28, 0, 0x10), 0x01000E13)   # addi x28,x0,16
        self.assertEqual(sc.i_type(16, 0, 0x55), 0x05500813)   # addi x16,x0,85
        self.assertEqual(sc.i_type(5, 0, -1), 0xFFF00293)      # addi x5,x0,-1
        with self.assertRaises(ValueError):
            sc.i_type(28, 0, 4096)

    def test_core_program(self):
        self.assertEqual(sc.core_program(B), [0x01000E13, 0x05500813, 0x0000006F])

    def test_script_reads_status_four_times(self):
        cmds = sc.biosim_script(B, "core.bin")["commands"]
        self.assertEqual(sum(c.get("name") == "sfr_event_status" for c in cmds), 4)
        self.assertEqual([c["cmd"] for c in cmds if c["cmd"] in ("poke", "load", "start")],
                         ["poke", "poke", "load", "start"])
        self.assertEqual(cmds[-1], {"cmd": "fifo_read", "bank": 0, "count": 1})

    def test_rtl_expect(self):
        self.assertEqual(sc.rtl_expect(B), [0, 0xFF00, 0xF000, 0xF010])


class Log(unittest.TestCase):
    LOG = ("[selftest] sfr_cfginfo @0x04 = 0x10000408 (expect 0x10000408) -> PASS\n"
           "[peek] sfr @0x040 = 0x00000000\n[poke] sfr @0x038 <= 0x0000ff00\n"
           "[peek] sfr @0x040 = 0x0000ff00\n[peek] sfr @0x040 = 0x0000f000\n"
           "[peek] sfr @0x040 = 0x0000f010\n[fifo_read] bank 0 via sfr @0x020 (1 words)\n"
           "[fifo_read]   [0] = 0x00000055\n")

    def test_parse(self):
        self.assertEqual(sc.parse_log(self.LOG), {"status": [0, 0xFF00, 0xF000, 0xF010], "fifo0": 0x55})
        self.assertEqual(sc.parse_log("nothing"), {"status": [], "fifo0": None})

    def test_label(self):
        self.assertEqual(sc.label([0, 0xFF00, 0xF000, 0xF010], 0x55, B), "as the RTL")
        self.assertEqual(sc.label([0, 0, 0, 0], 0x55, B), "sets lost")
        self.assertEqual(sc.label([0, 0xFF00, 0xF000, 0xF010], None, B), "core did not run")


class Builds(unittest.TestCase):
    def test_split_vlt_splits_and_exposes_nothing(self):
        text = (REPO / sc.SPLIT_VLT).read_text()
        self.assertRegex(text, r'split_var -module "bio_bdma" -var "aggregated_events"')
        self.assertNotIn("public", re.sub(r"//.*", "", text))

    def test_probes_vlt_drops_only_the_aggregated_events_probe(self):
        text = (REPO / "sweep/sweep.vlt").read_text()
        out = sc.probes_vlt(text)
        self.assertEqual(len(text.splitlines()) - len(out.splitlines()), 1)
        self.assertNotIn('"aggregated_events"', out)
        self.assertIn('-var "stalling_for_event"', out)
        with self.assertRaises(SystemExit):
            sc.probes_vlt(out)

    def test_variant_cfg(self):
        base = sweep.load_cfg()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(CFG, work_dir=tmp)
            split = sc.variant_cfg(cfg, base, True)
            plain = sc.variant_cfg(cfg, base, False)
            self.assertIn(sc.SPLIT_VLT, split["build"]["sources"])
            self.assertNotIn("sweep/sweep.vlt", split["build"]["sources"])
            self.assertTrue(split["build"]["cflags"].endswith("-DSWEEP_SPLIT_EVENTS"))
            self.assertEqual(plain["build"], base["build"])
            self.assertNotEqual(split["work_dir"], base["work_dir"])
            self.assertNotEqual(plain["work_dir"], base["work_dir"])
            self.assertTrue((Path(split["work_dir"]) / "probes.vlt").exists())

    def test_driver_reports_status_in_split_build(self):
        src = (REPO / "sweep/sweep_main.cpp").read_text()
        block = src[src.index("#ifdef SWEEP_SPLIT_EVENTS"):src.index("#endif")]
        self.assertIn("read(sfr_, SFR_EVENT_STATUS)", block)
        self.assertIn("PROBE(aggregated_events)", block.split("#else")[1])

    def test_armed_flag_lives_for_the_whole_case(self):
        """Regression: a core freed during the sfr_event_set write reached spin_pc before the second
        run() call, which then never counted it as finished (a local flag reset per call)."""
        src = (REPO / "sweep/sweep_main.cpp").read_text()
        run = src[src.index("int run(uint64_t n"):]
        run = run[:run.index("\n    }\n")]
        self.assertNotIn("bool armed", run)
        self.assertIn("armed_ |= !at_spin", run)
        one = src[src.index("std::string run_one("):src.index("int state = run(")]
        self.assertIn("armed_ = false;", one)


class Selection(unittest.TestCase):
    ROWS = [{"id": f"x-{i}", "released": "-1" if i % 3 == 0 else "0"} for i in range(30)]

    def test_pick_only_release_attempts(self):
        got = sc.pick(self.ROWS, None)
        self.assertEqual(len(got), 20)
        self.assertTrue(all(r["released"] != "-1" for r in got))

    def test_pick_fixed_step(self):
        got = sc.pick(self.ROWS, 7)
        self.assertLessEqual(len(got), 7)
        self.assertEqual(got, sc.pick(self.ROWS, None)[::3])

    def test_compare_and_verdict_row(self):
        a = {"cycles": "6000", "done": "0", "wb_events": "00000000"}
        b = {"cycles": "3064", "done": "0", "wb_events": "00ffffff"}
        self.assertEqual(sc.compare_rows(a, b, ["cycles", "done"]), ["cycles"])
        self.assertNotIn("wb_events", sc.verdict_row(b))


class Result(unittest.TestCase):
    """results/split-check.json: the shape the tool writes and the control that must hold."""

    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((REPO / CFG["result"]).read_text())

    def test_biosim(self):
        b = self.data["biosim"]
        self.assertEqual(b["rtl_expect"], sc.rtl_expect(CFG["biosim"]))
        self.assertEqual(b["split_var"]["status"], b["rtl_expect"])
        for name in ("published", "split_var"):
            self.assertEqual(b[name]["verdict"],
                             sc.label(b[name]["status"], b[name]["fifo0"], CFG["biosim"]))

    def test_committed_build_matches_results(self):
        """The driver as committed (with the armed_ fix) gives the published rows."""
        files = self.data["sweep"]["sweep.vlt"]["files"]
        self.assertTrue(files)
        for f in files:
            self.assertEqual((f["host_differ"], f["class_changed"]), (0, 0), f"{f['space']} {f['ctx']}")

    def test_same_cases_in_both_builds(self):
        s = self.data["sweep"]
        key = lambda f: (f["space"], f["ctx"], f["cases"])  # noqa: E731
        self.assertEqual([key(f) for f in s["sweep.vlt"]["files"]], [key(f) for f in s["split_var"]["files"]])
        for f in s["split_var"]["files"]:
            self.assertEqual(sum(f["released_new"].values()), f["cases"])
            self.assertEqual(sum(f["class_moves"].values()), f["class_changed"])


if __name__ == "__main__":
    unittest.main()
