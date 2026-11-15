"""The errata predicate (tools/formal_predicate.py) and `make crosscheck`
(tools/formal_cross.py): the parts that run without the RTL or the image."""
import json
import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "spec"))
import bio_spec  # noqa: E402
import formal  # noqa: E402
import formal_cross  # noqa: E402
import formal_predicate as fp  # noqa: E402

ECFG = tomllib.loads((ROOT / "config/errata.toml").read_text())
LUI_F1_16 = 0x000802B7    # lui x5, 0x80: [19:15] = 16, reads nothing
LB_F1_16 = 0x41080003     # lb x0, 1040(x16): reads x16
LUI_BOTH_16 = 0x010802B7  # lui x5, 0x1080: [19:15] = [24:20] = 16
C_SLLI_20 = 0x0052        # c.slli x0, 20: [6:2] = 20 is the shift amount


class Kinds(unittest.TestCase):
    def test_kind_and_label(self):
        self.assertEqual(fp.label("fifo", "f1", fp.kind(LUI_F1_16, True)), "fifo_f1_op37_l")
        self.assertEqual(fp.label("quantum", "f2", fp.kind(C_SLLI_20, True)), "quantum_f2_c20_l")
        self.assertEqual(fp.kind_tag(fp.kind(0xFFFFFFFF, False)), "op7f_u")

    def test_candidates_are_untouched_fields_of_the_group(self):
        lui = bio_spec.decode(LUI_F1_16)
        self.assertEqual(fp.candidates(LUI_F1_16, lui, "fifo", ECFG), ["f1"])
        self.assertEqual(fp.candidates(LB_F1_16, bio_spec.decode(LB_F1_16), "fifo", ECFG), [])
        self.assertEqual(fp.candidates(C_SLLI_20, bio_spec.decode(C_SLLI_20), "quantum", ECFG), ["f2"])
        # fence with rd = x20 writes nothing in the spec: the rd field is a candidate.
        self.assertEqual(fp.candidates(0x00000A0F, bio_spec.decode(0x00000A0F), "quantum", ECFG), ["rd"])
        self.assertEqual(fp.candidates(0x0000080F, bio_spec.decode(0x0000080F), "fifo", ECFG), [])
        # lui x20 writes x20: A2 allows it, so no quantum candidate.
        lui20 = 0x00000A37
        self.assertEqual(fp.candidates(lui20, bio_spec.decode(lui20), "quantum", ECFG), [])


class Collect(unittest.TestCase):
    def collect(self, words):
        c = fp.Collector(ECFG)
        for w, classes in words:
            c.add(w, bio_spec.decode(w), classes)
        return c.result()

    def test_one_field_gives_a_clause(self):
        r = self.collect([(LUI_F1_16, {"phantom_fifo"}), (LUI_F1_16, {"ok"})])
        self.assertEqual([c["label"] for c in r["clauses"]], ["fifo_f1_op37_l"])
        self.assertEqual((r["rows"], r["clauses"][0]["rows"], r["clauses"][0]["names"]), (1, 1, "lui"))

    def test_two_fields_covered_by_another_row(self):
        r = self.collect([(LUI_BOTH_16, {"phantom_fifo"}), (LUI_F1_16, {"phantom_fifo"})])
        self.assertEqual([c["label"] for c in r["clauses"]], ["fifo_f1_op37_l"])
        self.assertEqual((r["rows_two_fields"], r["rows_two_fields_widened"]), (1, 0))

    def test_two_fields_alone_widen_to_both(self):
        r = self.collect([(LUI_BOTH_16, {"phantom_fifo"})])
        self.assertEqual([c["label"] for c in r["clauses"]], ["fifo_f1_op37_l", "fifo_f2_op37_l"])
        self.assertEqual(r["rows_two_fields_widened"], 1)

    def test_no_field(self):
        r = self.collect([(LB_F1_16, {"phantom_fifo"})])
        self.assertEqual((r["clauses"], r["rows_no_field"]), ([], 1))


class Module(unittest.TestCase):
    def test_clause_wires_outputs_and_exclusive_covers(self):
        pred = {"clauses": [dict(fp.kind(LUI_F1_16, True), group="fifo", field="f1", label="fifo_f1_op37_l"),
                            dict(fp.kind(0x3F, False), group="fifo", field="f2", label="fifo_f2_op3f_u"),
                            dict(fp.kind(C_SLLI_20, True), group="quantum", field="f2", label="quantum_f2_c20_l")]}
        sv = fp.sv_module(pred, ECFG)
        self.assertIn("wire [3:0] c_fifo_f1_op37_l = (len4 && op == 7'h37 && legal) ? f1_fifo : 4'b0;", sv)
        self.assertIn("wire c_quantum_f2_c20_l = !len4 && quad == 2'd2 && f3 == 3'd0 && legal && f2 == 5'd20;", sv)
        self.assertIn("assign fifo = c_fifo_f1_op37_l | c_fifo_f2_op3f_u;", sv)
        self.assertIn("assign event_wait = 1'b0;", sv)
        self.assertIn("fe_fifo_f1_op37_l: cover (|(a1_bad & c_fifo_f1_op37_l & ~(c_fifo_f2_op3f_u)));", sv)
        self.assertIn("fe_quantum_f2_c20_l: cover (|(a2_bad & c_quantum_f2_c20_l));", sv)
        self.assertLess(sv.index("`ifdef FORMAL_BIO_CROSS"), sv.index("fe_"))

    def test_rd_clause_is_about_the_executed_word(self):
        clause = dict(fp.kind(0x00000A0F, True), group="quantum", field="rd", label="quantum_rd_op0f_l")
        sv = fp.sv_module({"clauses": [clause]}, ECFG)
        self.assertIn("wire c_quantum_rd_op0f_l = exec_len4 && exec_op == 7'h0f && exec_legal && rd == 5'd20;", sv)
        self.assertIn("wire [4:0] rd        = exec[11:7];", sv)
        self.assertEqual(formal_cross.clause_signal(clause), "fb_exec")
        self.assertEqual(formal_cross.check_clause(0x00000A0F, clause, ECFG), [])
        patch = (ROOT / "formal/checker.patch").read_text()
        self.assertIn(".exec(fb_exec), .exec_legal(fb_exe_legal)", patch)

    def test_patch_uses_the_module_only_for_errata_tasks(self):
        patch = (ROOT / "formal/checker.patch").read_text()
        block = patch[patch.index("+`ifdef FORMAL_BIO_ERRATA"):]
        self.assertIn("bio_errata fb_err", block)
        for n in (1, 2, 3):
            self.assertRegex(block, rf"fb_c{n}: assert")
        self.assertLess(block.index("`ifdef FORMAL_BIO_CLEAN"), block.index("fb_c1"))
        text = formal.sby_text(formal.load_cfg(), {}, ["a.sv"])
        self.assertRegex(text, r"clean: read .* -D FORMAL_BIO_ERRATA -D FORMAL_BIO_CLEAN ")
        self.assertRegex(text, r"cross: read .* -D FORMAL_BIO_ERRATA -D FORMAL_BIO_CROSS ")
        self.assertNotRegex(text, r"(find|raw): read .*FORMAL_BIO_ERRATA")


class Cross(unittest.TestCase):
    def test_cross_log_prefix(self):
        log = "\n".join([
            "SBY engine_0: ##   0:00:03  Reached cover statement in step 4 at picorv32.fb_err: fe_fifo_f1_op37_l",
            "SBY engine_0: ##   0:00:03  Reached cover statement in step 4 at picorv32: fb_quantum_rs2",
            "SBY engine_0: ##   0:00:03  Writing trace to VCD file: engine_0/trace0.vcd",
            "SBY engine_0: ##   0:00:20  Unreached cover statement at picorv32.fb_err: fe_event_f1_op6f_l",
        ])
        reached, unreached = formal.parse_cover_log(log, formal_cross.CROSS_PREFIX)
        self.assertEqual(reached, {"fifo_f1_op37_l": {"step": 4, "vcd": "engine_0/trace0.vcd"}})
        self.assertEqual(unreached, ["event_f1_op6f_l"])

    def test_check_clause(self):
        clause = dict(fp.kind(LUI_F1_16, True), group="fifo", field="f1")
        self.assertEqual(formal_cross.check_clause(LUI_F1_16, clause, ECFG), [])
        self.assertTrue(formal_cross.check_clause(LB_F1_16, clause, ECFG))
        self.assertTrue(formal_cross.check_clause(LUI_F1_16, dict(clause, field="f2"), ECFG))


class Recorded(unittest.TestCase):
    """results/formal-clean.json against results/classes.json, without docker."""

    def setUp(self):
        self.pred = json.loads((ROOT / "results/classes.json").read_text())["formal_predicate"]
        self.result = json.loads((ROOT / "results/formal-clean.json").read_text())

    def test_same_clauses_as_the_map(self):
        self.assertEqual(set(self.result["cross"]["clauses"]), {c["label"] for c in self.pred["clauses"]})
        self.assertEqual(self.result["predicate"]["clauses"], len(self.pred["clauses"]))

    def test_every_reached_witness_matches_its_clause(self):
        for c in self.pred["clauses"]:
            r = self.result["cross"]["clauses"][c["label"]]
            if r["reached"]:
                self.assertEqual(formal_cross.check_clause(int(r["word"], 16), c, ECFG), [], c["label"])

    def test_labels_are_identifiers(self):
        for c in self.pred["clauses"]:
            self.assertRegex(c["label"], r"^(fifo|quantum|event)_(f[12]|rd)_(op[0-9a-f]{2}|c[0-3][0-7])_[lu]$")
            self.assertTrue(re.fullmatch(r"0x[0-9a-f]+", c["example"]))


if __name__ == "__main__":
    unittest.main()
