"""tools/explain.py and tools/errata_map.py: rules on frozen sweep rows, the map files."""
import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import explain  # noqa: E402
import sweep  # noqa: E402
from errata_md import render  # noqa: E402

ROWS = json.loads((ROOT / "tests/fixtures/explain-rows.json").read_text())


class Rules(unittest.TestCase):
    def setUp(self):
        self.cfg, self.ecfg = sweep.load_cfg(), explain.load_ecfg()

    def run_row(self, row, word, ctx):
        return explain.explain_row(row, word, self.cfg["contexts"][ctx]["mask"], self.cfg, self.ecfg)

    def fixture(self, word):
        return next(r for r in ROWS if r["word"] == word)

    def test_frozen_rows(self):
        """Rows copied from the sweep files get the class and mechanisms recorded with them."""
        mechs = set()
        for r in ROWS:
            got = self.run_row(r["row"], int(r["word"], 16), r["ctx"])
            self.assertEqual(got, (r["class"], r["mechanisms"]), r["word"])
            mechs.update(r["mechanisms"])
        self.assertLessEqual(mechs, set(self.ecfg["mechanism"]))
        for rule in ("repeated_pop", "pop_while_stalled", "missing_pop", "trap_masked",
                     "control_transfer", "store_into_program"):
            self.assertIn(rule, mechs)

    def test_missing_pop_needs_both_fields(self):
        """addi x5,x16,16 loses its pop; with immediate 17 the same row stays unexplained."""
        r = self.fixture("0x1080293")
        self.assertEqual(self.run_row(r["row"], 0x1180293, r["ctx"])[0], explain.UNEXPLAINED)

    def test_held_needs_whole_run_stall(self):
        r = copy.deepcopy(self.fixture("0x30002b3"))
        r["row"]["wb_stall"] = str(int(r["row"]["cycles"]) - self.ecfg["stall_slack"] - 1)
        self.assertEqual(self.run_row(r["row"], 0x30002b3, r["ctx"])[0], explain.UNEXPLAINED)

    def test_held_needs_an_empty_fifo(self):
        r = copy.deepcopy(self.fixture("0x30002b3"))
        r["row"]["lvl0"] = "1"
        self.assertEqual(self.run_row(r["row"], 0x30002b3, r["ctx"])[0], explain.UNEXPLAINED)

    def test_wander_needs_a_control_transfer(self):
        """The c.jal row read as c.addi (no control transfer) is not explained."""
        r = self.fixture("0x2005")
        self.assertEqual(self.run_row(r["row"], 0x0005, r["ctx"])[0], explain.UNEXPLAINED)

    def test_unasked_halt_is_added_to_the_class(self):
        """jal x5 with [24:20] = 20 halts for a quantum, then jumps away: the
        wander class alone hid the halt (formal clean counterexample)."""
        r = self.fixture("0x14f02ef")
        cls, mech = self.run_row(r["row"], 0x14F02EF, r["ctx"])
        got = explain.with_unasked_halts(cls, mech, r["row"], 0x14F02EF, False, self.cfg, self.ecfg)
        self.assertEqual(got, ("wander+phantom_quantum", ["control_transfer", "quantum_field"]))
        quiet = dict(r["row"], wb_qhalt="0")
        self.assertEqual(explain.with_unasked_halts(cls, mech, quiet, 0x14F02EF, False, self.cfg, self.ecfg),
                         (cls, mech))
        # The same halt for a word without field 20 came from code after the jump.
        self.assertEqual(explain.with_unasked_halts("ok", [], r["row"], 0x00F802EF, False, self.cfg, self.ecfg),
                         ("ok", []))

    def test_fence_rd_push_needs_the_rd_field(self):
        """fence with rd = x16 pushes FIFO0; the same row for rd = x5 stays unexplained."""
        r = self.fixture("0x80f")
        self.assertEqual(self.run_row(r["row"], 0x28F, r["ctx"])[0], explain.UNEXPLAINED)

    def test_rd_mechanism(self):
        e = self.ecfg
        self.assertEqual(explain.rd_mechanisms(0x00000A0F, ["quantum_field"], e), ["rd_write"])  # fence rd = x20
        self.assertEqual(explain.rd_mechanisms(0x00000A13, ["quantum_field"], e), ["quantum_field"])  # addi x20
        self.assertEqual(explain.rd_mechanisms(0x01400A0F, ["quantum_field"], e), ["quantum_field"])  # [24:20] = 20

    def test_official_rule(self):
        e = self.ecfg
        self.assertTrue(explain.official_flags(0x000805B7, e))       # lui x11 with [19:15] = 16
        self.assertTrue(explain.official_flags(0x0008006F, e))       # jal x0 with [19:15] = 16
        self.assertTrue(explain.official_flags(0x01400293, e))       # addi x5,x0,20: [24:20] = 20
        self.assertFalse(explain.official_flags(0x000A05B7, e))      # lui with [19:15] = 20
        self.assertFalse(explain.official_flags(0x0852, e))          # c.slli: 16-bit, skipped
        self.assertFalse(explain.official_flags(0x014802B3, e))      # add: R-type

    def test_sweep_mechanisms(self):
        self.assertEqual(explain.sweep_mechanisms("phantom_fifo(1)+phantom_quantum(late 9)"),
                         ["fifo_field", "quantum_field"])
        self.assertEqual(explain.sweep_mechanisms("ok"), [])


class MapFiles(unittest.TestCase):
    def setUp(self):
        self.ecfg = explain.load_ecfg()
        self.data = json.loads((ROOT / self.ecfg["classes_json"]).read_text())

    def test_inputs_are_current(self):
        """classes.json was generated from the sweep files now in results/."""
        for f in self.data["inputs"]:
            h = hashlib.sha256((ROOT / f["file"]).read_bytes()).hexdigest()
            self.assertEqual(h, f["sha256"], f"{f['file']} changed: run `make errata-map`")

    def test_no_unexplained(self):
        self.assertEqual(sum(self.data["mismatch_unexplained"].values()), 0)

    def test_map_is_rendered_from_json(self):
        """docs/ERRATA-MAP.md is exactly what the renderer makes of classes.json, under 200 lines."""
        text = render(self.data, self.ecfg)
        self.assertEqual(text, (ROOT / self.ecfg["map_md"]).read_text())
        self.assertLess(len(text.splitlines()), 200)


if __name__ == "__main__":
    unittest.main()
