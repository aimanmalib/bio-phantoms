"""tools/formal.py and formal/checker.patch: the parts that run without the RTL or the image."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import formal  # noqa: E402

VCD = """$scope module picorv32 $end
$var wire 32 ! fb_insn $end
$var wire 1 " quanta_halt $end
$scope module cpuregs $end
$var wire 1 # quanta_halt $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
bxxxx !
0"
1#
#5
#10
b10100000000000000110111 !
#15
#20
1"
#25
"""


class ModuleCut(unittest.TestCase):
    def test_extract_and_localparam(self):
        text = "x\nmodule a #(\n) ();\nendmodule\nmodule b ();\n  wire w;\nendmodule\n" \
               "    localparam MEM_SIZE_BYTES = 32'h1000;\n"
        first, last, body = formal.extract_module(text, "b")
        self.assertEqual((first, last), (5, 7))
        self.assertTrue(body.startswith("module b") and body.rstrip().endswith("endmodule"))
        self.assertEqual(formal.localparam(text, "MEM_SIZE_BYTES"), 4096)

    def test_core_params_resolve_expressions(self):
        p = formal.core_params({"A": 1, "PC_SIZE_BITS": "PC_SIZE_BITS", "STACKADDR": "MEM_SIZE_BYTES - 1"}, 4096)
        self.assertEqual(p, {"A": 1, "PC_SIZE_BITS": 12, "STACKADDR": 4095})
        with self.assertRaises(ValueError):
            formal.core_params({"B": "OTHER"}, 4096)

    def test_sby_reads_spec_with_slang_and_sets_every_param(self):
        cfg = formal.load_cfg()
        text = formal.sby_text(cfg, {"COMPRESSED_ISA": 1}, ["bio_spec_pkg.sv", "bio_spec.sv", "r.sv", "rtl/picorv32.v"])
        self.assertIn("read_slang bio_spec_pkg.sv bio_spec.sv --top bio_spec", text)
        self.assertIn("chparam -set COMPRESSED_ISA 1 picorv32", text)
        self.assertIn("-D FORMAL_BIO_QUANTUM=20", text)
        self.assertRegex(text, r"raw: read .* -D FORMAL_BIO_ASSERT ")
        self.assertNotRegex(text, r"find: read .*FORMAL_BIO_ASSERT")


class Logs(unittest.TestCase):
    def test_cover_log(self):
        log = "\n".join([
            "SBY [bio_find] engine_0: ##   0:00:03  Reached cover statement in step 4 at picorv32: fb_quantum_rs2",
            "SBY [bio_find] engine_0: ##   0:00:03  Reached cover statement in step 4 at picorv32: fb_fifo_rs1_u",
            "SBY [bio_find] engine_0: ##   0:00:03  Writing trace to VCD file: engine_0/trace0.vcd",
            "SBY [bio_find] engine_0: ##   0:00:09  Reached cover statement in step 6 at picorv32: fb_quantum_c",
            "SBY [bio_find] engine_0: ##   0:00:09  Writing trace to VCD file: engine_0/trace1.vcd",
            "SBY [bio_find] engine_0: ##   0:00:20  Unreached cover statement at picorv32: fb_pop_missing",
        ])
        reached, unreached = formal.parse_cover_log(log)
        self.assertEqual(reached["quantum_rs2"], {"step": 4, "vcd": "engine_0/trace0.vcd"})
        self.assertEqual(reached["fifo_rs1_u"]["vcd"], "engine_0/trace0.vcd")
        self.assertEqual(reached["quantum_c"], {"step": 6, "vcd": "engine_0/trace1.vcd"})
        self.assertEqual(unreached, ["pop_missing"])

    def test_summary(self):
        log = ("SBY  1:14:09 [bio_raw] summary: Elapsed clock time [H:MM:SS (secs)]: 0:00:07 (7)\n"
               "SBY  1:14:09 [bio_raw] summary:   failed assertion picorv32.fb_a2 at picorv32.v:2329.4-2329.30 step 4\n")
        self.assertEqual(formal.parse_summary(log), {"elapsed_s": 7, "failed": "a2", "step": 4})

    def test_vcd_one_row_per_step_top_scope_only(self):
        rows = formal.parse_vcd(VCD, "picorv32", ["fb_insn", "quanta_halt"])
        self.assertEqual(rows, [{"fb_insn": None, "quanta_halt": 0},
                                {"fb_insn": 0x500037, "quanta_halt": 0},
                                {"fb_insn": 0x500037, "quanta_halt": 1}])


class Witness(unittest.TestCase):
    def setUp(self):
        self.covers = formal.load_cfg()["covers"]

    def test_bug1_and_h1_words(self):
        # lui x5, 0x80 has [19:15] = 16 (BUG 1); lui x11, 0xa0 has 20 (H1).
        self.assertEqual(formal.check_witness(0x000802B7, self.covers["fifo_rs1_u"]), ("lui", []))
        self.assertEqual(formal.check_witness(0x000A05B7, self.covers["quantum_rs1_u"])[1], [])

    def test_legal_flag(self):
        # 0x8108501b (opcode 0x1b) is illegal in RV32.
        _, probs = formal.check_witness(0x8108501B, self.covers["fifo_rs1"])
        self.assertIn("the cover asks for a legal word", probs)

    def test_real_read_is_not_a_phantom(self):
        # addi x5, x16, 0 reads x16: no phantom.
        _, probs = formal.check_witness(0x00080293, self.covers["fifo_rs1"])
        self.assertTrue(probs and "reads x16" in probs[0])
        # c.slli x8, 20 (0x0452) has shift amount 20: H3 shape.
        self.assertEqual(formal.check_witness(0x0452, self.covers["quantum_c"]), ("c.slli", []))

    def test_bug2_reads_the_rs2_field(self):
        # lbu x15, 20(x21): [24:20] = 20 (BUG 2). One bit up, [24:20] = 21 is not the quantum register.
        self.assertEqual(formal.check_witness(0x014AC783, self.covers["quantum_rs2"]), ("lbu", []))
        _, probs = formal.check_witness(0x015AC783, self.covers["quantum_rs2"])
        self.assertTrue(probs and "holds no quantum register" in probs[0], probs)

    def test_read_class_needs_a_real_read(self):
        # lb x0, 1040(x16) reads x16: the pop class holds. lui x5, 0x80 has [19:15] = 16 but reads nothing.
        self.assertEqual(formal.check_witness(0x41080003, self.covers["pop_missing"]), ("lb", []))
        _, probs = formal.check_witness(0x000802B7, self.covers["pop_missing"])
        self.assertTrue(probs and "does not read x16" in probs[0], probs)

    def test_recorded_witnesses_match_the_spec(self):
        # results/formal-find.json is written by make formal-find; recheck every word without the image.
        cfg = formal.load_cfg()
        data = json.loads((ROOT / cfg["witnesses"]).read_text())
        self.assertEqual(data["find_status"], "PASS")
        self.assertEqual(data["unreached"], [])
        self.assertEqual(data["problems"], [])
        self.assertTrue(data["raw"].get("failed"), "the raw run records no failed assertion")
        self.assertEqual(set(data["covers"]), set(self.covers))
        for label, rec in data["covers"].items():
            self.assertTrue(rec["reached"], label)
            name, probs = formal.check_witness(int(rec["word"], 16), self.covers[label])
            self.assertEqual((name, probs), (rec["mnemonic"], []), label)

    def test_every_cover_in_config_is_in_the_patch(self):
        patch = (ROOT / "formal/checker.patch").read_text()
        labels = set(re.findall(r"\+\s*fb_(\w+):\s*cover", patch))
        self.assertEqual(labels, set(self.covers))
        for name, c in self.covers.items():
            line = re.search(rf"\+\s*fb_{name}:\s*cover \((.*)", patch).group(1)
            self.assertEqual("fb_dec_legal" in line, bool(c.get("legal")), name)
        mechanisms = json.loads((ROOT / "results/classes.json").read_text())["mechanisms"]
        for name, c in self.covers.items():
            self.assertIn(c["mechanism"], mechanisms, name)


class CheckerPatch(unittest.TestCase):
    def test_adds_lines_only_inside_ifdef(self):
        lines = (ROOT / "formal/checker.patch").read_text().splitlines()
        body = [ln for ln in lines if not ln.startswith(("---", "+++", "@@"))]
        self.assertFalse([ln for ln in body if ln.startswith("-")], "the patch removes lines")
        added = [ln[1:] for ln in body if ln.startswith("+")]
        self.assertEqual(added[0], "`ifdef FORMAL_BIO")
        self.assertEqual(added[-1], "`endif")
        depth = 0
        for ln in added:
            s = ln.strip()
            depth += s.startswith(("`ifdef", "`ifndef")) - (s == "`endif")
            self.assertGreaterEqual(depth, 0)
        self.assertEqual(depth, 0)


if __name__ == "__main__":
    unittest.main()
