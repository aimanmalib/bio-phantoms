"""spec/hash_spec.py and tools/hash_spike.py: the Keccak specification is the
standard one, the RTL parameter words derive from it, and the recorded RTL run
agrees with it (ADR 0039)."""
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
import hash_spec as hs  # noqa: E402
import hash_spike as hk  # noqa: E402

# Lengths around the SHA3-256 rate of 136 bytes, where padding changes shape.
LENGTHS = [0, 1, 3, 135, 136, 137, 271, 272, 273, 500]


def message(n):
    return bytes((7 * i + 3) % 256 for i in range(n))


class SpecIsTheStandard(unittest.TestCase):
    def test_sha3_256_equals_hashlib(self):
        for n in LENGTHS:
            with self.subTest(length=n):
                self.assertEqual(hs.sha3_256(message(n)), hashlib.sha3_256(message(n)).digest())

    def test_zero_state_known_answers(self):
        once = hs.keccak_f([0] * 25)
        self.assertEqual(once[0], 0xF1258F7940E1DDE7)
        self.assertEqual(hs.keccak_f(once)[0], 0x2D5C954DF96ECB3C)
        self.assertEqual(hs.words32_high_first(once)[:2], [0xF1258F79, 0x40E1DDE7])

    def test_round_constants_from_the_lfsr(self):
        self.assertEqual(hs.RC[:3], [0x1, 0x8082, 0x800000000000808A])
        self.assertEqual(hs.RC[-1], 0x8000000080008008)
        self.assertEqual(len(hs.RC), 24)
        self.assertEqual(hs.RC[6], hs.RC[20])  # 0x8000000080008081 appears twice in FIPS 202

    def test_a_wrong_rotation_offset_is_caught(self):
        bad = list(hs.RHO)
        bad[1] = (bad[1] + 1) % 64
        with mock.patch.object(hs, "RHO", bad):
            self.assertNotEqual(hs.sha3_256(b"abc"), hashlib.sha3_256(b"abc").digest())

    def test_state_has_25_lanes(self):
        with self.assertRaises(ValueError):
            hs.keccak_f([0] * 24)


class RtlTables(unittest.TestCase):
    def test_parameter_words_decode_to_the_standard(self):
        words = hs.rtl_tables()
        self.assertEqual(len(words), 29)
        self.assertEqual(words[5:], hs.RC)
        dests = []
        for x, w in enumerate(words[:5]):
            self.assertEqual(w >> 60, 0)
            for y in range(5):
                self.assertEqual((w >> (24 - 6 * y)) & 63, hs.RHO[x + 5 * y])
                dests.append((w >> (54 - 6 * y)) & 63)
        self.assertEqual(sorted(dests), list(range(25)))

    def test_testbench_tables_parse(self):
        p0 = "".join(f"    initial ramdat[{50 + x}] = {{ 4'h0, " + ", ".join(
            f"6'd{(w >> (54 - 6 * i)) & 63}" for i in range(10)) + " };\n" for x, w in enumerate(hs.rtl_tables()[:5]))
        p1 = "    initial ramdat[55:78] = {\n" + ", ".join(f"64'h{v:016x}" for v in hs.RC) + "\n    };\n"
        self.assertEqual(hk.testbench_tables(p0 + p1), hs.rtl_tables())


class Judge(unittest.TestCase):
    CFG = {"states": {"seed": 1, "count": 2}, "sim": {"max_cycles": 100}}

    def replies(self, flip=None):
        out = []
        for name, st in hk.states(self.CFG):
            lanes = hs.keccak_f(st)
            if name == flip:
                lanes[3] ^= 1
            out.append("done 5761 " + " ".join(f"{v:016x}" for v in lanes))
        return ["ok"] * 30 + out

    def test_commands(self):
        cmds = hk.commands(self.CFG)
        self.assertEqual(len(cmds), 1 + 29 + 4)
        self.assertTrue(cmds[-1].startswith("perm 100 "))

    def test_right_answers_pass(self):
        rows, wrong = hk.judge_lines(self.CFG, self.replies())
        self.assertEqual(wrong, [])
        self.assertTrue(all(r["ok"] for r in rows))

    def test_one_wrong_lane_is_reported(self):
        rows, wrong = hk.judge_lines(self.CFG, self.replies(flip="random-1"))
        self.assertEqual(len(wrong), 1)
        self.assertEqual(rows[-1]["lanes_differ"], [3])

    def test_sha3_steps(self):
        seq = "            HF_SHA3:\n                case( mfsm )\n  mfsmnext = MFSM_LD_MSG;\n  mfsmnext = MFSM_HF;\n  endcase\n"
        self.assertEqual(hk.sha3_steps(seq), (1, ["MFSM_LD_MSG", "MFSM_HF"]))
        padded = seq.replace("MFSM_HF;", "MFSM_LD_PAD;")
        self.assertIn("MFSM_LD_PAD", hk.sha3_steps(padded)[1])


class RecordedRun(unittest.TestCase):
    def test_results_agree_with_spec_and_config(self):
        doc = json.loads((ROOT / hk.RESULT).read_text())
        cfg = hk.load_cfg()
        self.assertEqual(doc["wrong"], [])
        self.assertTrue(doc["zero_state"]["same"])
        self.assertFalse(doc["rtl_reading"]["sha3_mode"]["pad_step"])
        named = hk.states(cfg)
        self.assertEqual([r["state"] for r in doc["states"]], [n for n, _ in named])
        for row, (_, st) in zip(doc["states"], named):
            self.assertEqual(int(row["lane0"], 16), hs.keccak_f(st)[0])
            self.assertTrue(row["ok"])


if __name__ == "__main__":
    unittest.main()
