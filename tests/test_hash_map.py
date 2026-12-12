"""tools/hash_map.py: every state of the hash engine run is checked against the
specification, the results match the settings, and the map is current."""
import copy
import json
import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
import hash_map as hm  # noqa: E402
import hash_spec as hs  # noqa: E402
import hash_spike as hk  # noqa: E402


def small_cfg():
    cfg = tomllib.loads((ROOT / "config/hash.toml").read_text())
    cfg["states"] = {"seed": 7, "count": 2}
    return cfg


def results(cfg):
    """Shape of results/hash-spike.json for the states of `cfg`, with the specification's lanes."""
    rows = []
    for name, st in hk.states(cfg):
        lanes = hs.keccak_f(st)
        rows.append({"state": name, "result": "done", "cycles": 5761, "lane0": f"0x{lanes[0]:016x}",
                     "lanes_sha256": hk.lanes_digest(lanes), "lanes_differ": [], "ok": True})
    reading = {"tables_equal_core_testbench": True,
               "sha3_mode": {"file": "x/combohasha.sv", "line": 311, "pad_step": False,
                             "steps": ["MFSM_LD_MSG", "MFSM_HF", "MFSM_WB_HOUT", "MFSM_WB_SOB", "MFSM_DONE"]},
               "sha3_sizes": {"file": "x/combohasha.sv", "line": 533},
               "word_address": {"file": "x/hashcore.sv", "line": 180},
               "word_order": {"file": "x/hashcore.sv", "line": 183}}
    return {"rtl": {"commit": "750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5", "file": "x/hashcore_sha3.sv"},
            "simulator": "Verilator 5.020 2024-01-01 rev (Debian 5.020-1)", "states": rows,
            "zero_state": {"lane0_rtl": rows[0]["lane0"], "same": True, "words_high_first": ["f1258f79", "40e1dde7"]},
            "rtl_reading": reading, "wrong": []}


class States(unittest.TestCase):
    def setUp(self):
        self.cfg = small_cfg()
        self.doc = results(self.cfg)

    def test_specification_lanes_pass(self):
        self.assertEqual(hm.wrong_states(self.doc, self.cfg), [])

    def test_one_changed_lane_is_caught(self):
        doc = copy.deepcopy(self.doc)
        st = dict(hk.states(self.cfg))["random-1"]
        lanes = hs.keccak_f(st)
        lanes[24] ^= 1 << 63
        doc["states"][-1]["lanes_sha256"] = hk.lanes_digest(lanes)
        self.assertEqual(len(hm.wrong_states(doc, self.cfg)), 1)

    def test_changed_lane0_is_caught(self):
        doc = copy.deepcopy(self.doc)
        doc["states"][0]["lane0"] = "0xf1258f7940e1dde6"
        self.assertIn("zero", hm.wrong_states(doc, self.cfg)[0])

    def test_timeout_is_caught(self):
        doc = copy.deepcopy(self.doc)
        doc["states"][1]["result"] = "timeout"
        self.assertEqual(len(hm.wrong_states(doc, self.cfg)), 1)

    def test_results_from_other_settings_are_stale(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["states"]["count"] = 3
        self.assertIn("make hash-spike", hm.wrong_states(self.doc, cfg)[0])

    def test_recorded_problem_is_kept(self):
        doc = copy.deepcopy(self.doc)
        doc["wrong"] = ["lane 0 of the permuted zero state differs from their board"]
        self.assertEqual(len(hm.wrong_states(doc, self.cfg)), 1)


class Table(unittest.TestCase):
    def setUp(self):
        self.cfg = small_cfg()
        self.doc = results(self.cfg)

    def test_every_observation_is_same_when_the_rtl_agrees(self):
        table = hm.board_table(self.doc, self.cfg)
        rows = [r for r in table.splitlines()[2:]]
        self.assertEqual(len(rows), len(self.cfg["observation"]))
        self.assertTrue(all(r.endswith("| same |") for r in rows))

    def test_padding_step_makes_the_mode_different(self):
        doc = copy.deepcopy(self.doc)
        doc["rtl_reading"]["sha3_mode"]["pad_step"] = True
        row = [r for r in hm.board_table(doc, self.cfg).splitlines() if '"SHA3" mode does' in r][0]
        self.assertTrue(row.endswith("| different |"))

    def test_other_lane0_makes_the_zero_state_different(self):
        doc = copy.deepcopy(self.doc)
        doc["zero_state"]["same"] = False
        row = [r for r in hm.board_table(doc, self.cfg).splitlines() if "all-zero state" in r][0]
        self.assertTrue(row.endswith("| different |"))

    def test_teams_are_linked_at_a_commit(self):
        for t in self.cfg["team"]:
            self.assertRegex(t["url"], r"/blob/[0-9a-f]{40}/")
        self.assertEqual({t for o in self.cfg["observation"] for t in o["teams"]}, {t["id"] for t in self.cfg["team"]})

    def test_unknown_reading_stops(self):
        with self.assertRaises(SystemExit):
            hm.rtl_cell(self.doc, "nope")


class Map(unittest.TestCase):
    def test_tracked_map_is_current(self):
        self.assertEqual(hm.run(check=True), 0)

    def test_stale_map_fails_and_write_fixes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("config/hash.toml", hm.RESULT):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, root / rel)
            out = root / tomllib.loads((root / "config/hash.toml").read_text())["map"]["out"]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("old\n")
            self.assertEqual(hm.run(check=True, root=root), 1)
            self.assertEqual(hm.run(check=False, root=root), 0)
            self.assertEqual(hm.run(check=True, root=root), 0)

    def test_recorded_run_covers_the_configured_states(self):
        doc = json.loads((ROOT / hm.RESULT).read_text())
        cfg = hk.load_cfg()
        self.assertEqual(len(doc["states"]), cfg["states"]["count"] + 2)
        self.assertTrue(all(len(r["lanes_sha256"]) == 64 for r in doc["states"]))


if __name__ == "__main__":
    unittest.main()
