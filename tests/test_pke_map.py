"""tools/pke_map.py and the modular jobs of tools/pke_spike.py: every answer in the
public-key engine results is checked against Python integers, and the map is current."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import pke_map as pm  # noqa: E402
import pke_spike as ps  # noqa: E402

P256 = "0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff"


def job(name, result="done", cycles=100, last="0x00", **kw):
    return {"job": name, "result": result, "cycles": cycles, "states": [{"state": last, "cycle": cycles}], **kw}


def results():
    """Shape of results/pke-spike.json, cut down: one running and one stopped scenario."""
    run = [job("invinit", cycles=56), job("rsainit", cycles=1325),
           job("gcd", cycles=226, a="0xc", b="0x12", want="0x6", got="0x6", ok=True),
           job("rsainit-n", cycles=1343, n=P256),
           job("add", x="0xc", y="0x12", n=P256, want="0x1e", got="0x1e", ok=True),
           job("sub", x="0xc", y="0x12", n=P256, want=hex(int(P256, 16) - 6), got=hex(int(P256, 16) - 6), ok=True)]
    stop = [job("invinit", cycles=56), job("rsainit", "timeout", 400000, "0x71"), job("rsainit-after-restart", cycles=1295)]
    return {"rtl": {"commit": "750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5"},
            "simulator": "Verilator 5.020 2024-01-01 rev (Debian 5.020-1)", "verdict": "B",
            "scenarios": [{"name": "same", "pke_period": 4, "pke_en": 1, "jobs": run},
                          {"name": "stopped", "pke_period": 0, "pke_en": 1, "jobs": stop}],
            "core_j0": [{"n": "0x17", "result": "done", "cycles": 1281, "got": hex(pm.j0_reference(0x17))}],
            "wrong": []}


class Answers(unittest.TestCase):
    def test_right_answers_pass(self):
        self.assertEqual(pm.wrong_answers(results()), [])

    def test_a_wrong_sum_is_caught(self):
        doc = results()
        doc["scenarios"][0]["jobs"][4]["got"] = "0x1f"
        self.assertEqual(len(pm.wrong_answers(doc)), 1)

    def test_the_run_written_want_is_not_trusted(self):
        doc = results()
        doc["scenarios"][0]["jobs"][2].update(want="0x5", got="0x5")   # both changed: gcd(12, 18) is still 6
        self.assertIn("want 0x6", pm.wrong_answers(doc)[0])

    def test_subtract_wraps_by_n(self):
        self.assertEqual(pm.reference(job("sub", x="0x5", y="0x7", n="0xb")), 9)
        self.assertEqual(ps.modular_ref("sub", 5, 7, 11), 9)
        self.assertEqual(ps.modular_ref("add", 7, 7, 11), 3)

    def test_wrong_j0_and_running_stall_are_caught(self):
        doc = results()
        doc["core_j0"][0]["got"] = "0x1"
        doc["scenarios"][0]["jobs"][1].update(result="timeout")
        self.assertEqual(len(pm.wrong_answers(doc)), 2)

    def test_product_reference_and_a_wrong_product(self):
        self.assertEqual(pm.reference(job("mul", x="0x3", y="0x5", n="0xb")), 4)
        self.assertEqual(ps.modular_ref("mul", 3, 5, 11), 4)
        doc = results()
        doc["scenarios"][0]["jobs"].append(job("mul", x="0x3", y="0x5", n="0xb", want="0x4", got="0x0", ok=False))
        self.assertEqual(len(pm.wrong_answers(doc)), 1)

    def test_a_stall_with_the_clock_stopped_is_not_wrong(self):
        self.assertFalse([b for b in pm.wrong_answers(results()) if "stopped" in b])


class Table(unittest.TestCase):
    def setUp(self):
        self.cfg = pm.load_cfg()
        self.text = pm.render(results(), self.cfg)

    def test_board_rows_compare_outcomes(self):
        rows = {line.split(" | ")[0]: line for line in self.text.splitlines() if line.startswith("| Load")}
        self.assertTrue(rows["| Load operands only (`INVINIT`, 0xfe)"].endswith("| same |"))
        self.assertTrue(rows["| Load a modulus and compute J0 (`RSAINIT`, 0x11)"].endswith("| different |"))
        self.assertIn("stays at `0x71`", self.text)

    def test_team_links_are_pinned_to_commits(self):
        for t in self.cfg["team"]:
            self.assertRegex(t["url"], r"^https://github\.com/[^/]+/[^/]+/blob/[0-9a-f]{40}/")
            self.assertIn(t["url"], self.text)

    def test_conclusion_points_to_clock_setup(self):
        url = self.cfg["clock_source"]["url"]
        self.assertRegex(url, r"^https://github\.com/ArmstrongSubero/dabao-sdk/blob/fcf8a388[0-9a-f]{32}/")
        self.assertIn(url, self.text)
        self.assertIn("clock setup on the board", self.text)
        self.assertNotIn("differently from the published RTL", self.text)

    def test_operations_are_numbered(self):
        nums = [line.split(" | ")[0] for line in self.text.splitlines() if line[:3] in ("| 1", "| 2", "| 3", "| 4")]
        self.assertEqual(nums, ["| 1", "| 2", "| 3", "| 4"])
        self.assertNotIn("DIFFERENT", self.text)


class Plan(unittest.TestCase):
    def test_modular_jobs_load_n_with_nt(self):
        cfg = ps.load_cfg()
        lines = [c for c, _ in ps.modular_lines(cfg)]
        self.assertEqual(lines[0], f"apbw 20 {cfg['engine']['opt_mask_modular']:x}")
        self.assertIn(f"mem {cfg['engine']['pcon_addr']:x} ffffffff", lines)
        ops = sum(len(m["ops"]) for m in cfg["modular"])
        self.assertEqual(sum(1 for c in lines if c.startswith("dump")), ops)
        self.assertFalse(cfg["engine"]["opt_mask_modular"] & 2)   # NT is loaded

    def test_hcal_block_writes_the_start_value(self):
        """A product block runs RSAINIT with the H calculation on and 2^nw_bits mod n after n (ADR 0042)."""
        n = 0xfffffffb
        cfg = {"engine": {"nw_bits": 64, "pcon_addr": 0x200, "gcd_a_addr": 0x300, "gcd_b_addr": 0x340,
                          "out_addr": 0x500, "max_cycles": 10, "opt_mask_modular": 1, "opt_mask_hcal": 0,
                          "func_rsainit": 0x11, "func_add": 0x19, "func_mul": 0x12},
               "modular": [{"n": "0xb", "ops": [{"op": "add", "x": 1, "y": 2}]},
                           {"n": hex(n), "hcal": True, "ops": [{"op": "mul", "x": 3, "y": 5}]}]}
        lines = [c for c, _ in ps.modular_lines(cfg)]
        seed = (1 << 64) % n
        first, second = lines[:lines.index("run 11 10")], lines[lines.index("apbw 20 0"):]
        self.assertEqual(first[0], "apbw 20 1")
        self.assertNotIn("mem 202 0", first)
        self.assertIn(f"mem 202 {seed & 0xffffffff:x}", second)
        self.assertIn(f"mem 203 {seed >> 32:x}", second)
        self.assertLess(second.index("mem 203 0"), second.index("run 11 10"))
        self.assertIn("run 12 10", second)

    def test_committed_results_have_right_products(self):
        doc = json.loads((ROOT / pm.RESULT).read_text())
        for sc in pm.running(doc):
            muls = [j for j in sc["jobs"] if j["job"] == "mul"]
            self.assertTrue(muls, sc["name"])
            for j in muls:
                self.assertEqual(int(j["got"], 16), int(j["x"], 16) * int(j["y"], 16) % int(j["n"], 16))

    def test_judge_reads_a_modular_answer(self):
        cmds = [("run 19 10", {"job": "add"}), ("dump 500 8", {"answer": "add", "x": 7, "y": 7, "n": 11})]
        jobs, wrong = ps.judge_scenario(cmds, ["done 5 rd 300 wr 500 trace 0@0 10@1 0@5", "00000004 0 0 0 0 0 0 0"])
        self.assertFalse(jobs[0]["ok"])
        self.assertEqual(len(wrong), 1)


class Current(unittest.TestCase):
    def test_committed_map_is_current(self):
        self.assertEqual(pm.run(check=True), 0)

    def test_stale_map_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel in ("config/pke.toml", pm.RESULT, "docs/PKE-STALL.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, root / rel)
            self.assertEqual(pm.run(check=True, root=root), 0)
            doc = json.loads((root / pm.RESULT).read_text())
            bad = copy.deepcopy(doc)
            bad["scenarios"][0]["jobs"][2]["got"] = "0x7"
            (root / pm.RESULT).write_text(json.dumps(bad))
            self.assertEqual(pm.run(check=True, root=root), 1)


if __name__ == "__main__":
    unittest.main()
