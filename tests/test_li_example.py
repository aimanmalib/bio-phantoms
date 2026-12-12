"""The README's second plain example: `li x9, 1000000` becomes one `lui` whose bits
[19:15] are 30, the event register. The word is derived here from the standard
`li` split (upper 20 bits rounded, low 12 bits signed), decoded with the
executable specification, checked against the official rule, and matched with
the README row and the hackathon scan table. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "spec"))
sys.path.insert(0, str(REPO / "tools"))
import bio_spec  # noqa: E402
import explain  # noqa: E402

VALUE, RD = 1_000_000, 9
LUI = 0x37


def li_upper(value: int) -> int:
    """Upper immediate of `li rd, value` when the value needs lui + addi."""
    return ((value + 0x800) >> 12) & 0xFFFFF


def lui_word(rd: int, imm20: int) -> int:
    return (imm20 << 12) | (rd << 7) | LUI


class LiExample(unittest.TestCase):
    word = lui_word(RD, li_upper(VALUE))

    def test_word_and_field(self):
        self.assertEqual(li_upper(VALUE), 0xF4)
        self.assertEqual((li_upper(VALUE) << 12) + (VALUE - (li_upper(VALUE) << 12)), VALUE)
        self.assertEqual(self.word, 0x000F44B7)
        self.assertEqual(explain.fields(self.word)[0], bio_spec.EVENT_WAIT_REG)

    def test_spec_permits_no_read_and_official_rule_passes(self):
        insn = bio_spec.decode(self.word)
        self.assertEqual((insn.name, insn.reads, insn.writes), ("lui", frozenset(), frozenset({RD})))
        self.assertFalse(bio_spec.effects(insn).event_wait)
        self.assertFalse(explain.official_flags(self.word, explain.load_ecfg()))

    def test_readme_and_scan_table_name_this_word(self):
        hexword = f"0x{self.word:08x}"
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"`li x{RD}, {VALUE}` assembles to `lui x{RD},0x{li_upper(VALUE):x}` ({hexword})", readme)
        scan = (REPO / "docs/HACKATHON-SCAN.md").read_text(encoding="utf-8")
        rows = [r for r in scan.splitlines() if f"`{hexword}`" in r]
        self.assertTrue(rows)
        self.assertTrue(all("phantom-rs1-event" in r for r in rows))
        self.assertIn(f"`{hexword}`", (REPO / "README.ms.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
