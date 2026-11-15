"""tools/rust_bio_code.py and tools/upstream_scan.py (M5) without the toolchain container."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rust_bio_code as rbc  # noqa: E402
import upstream_scan as us  # noqa: E402

MACROS = ["bio_code", "bio_code_aligned"]
CFG = us.load_cfg(ROOT)

SOURCE = r'''
/// Doc example that is not code: bio_code!(doc_fn, A, B, "lui x1, 0x80");
macro_rules! bio_code { ($a:ident) => {}; }
const C: char = '"';
fn f<'a>(x: &'a str) {}
bio_code!(first, FIRST_START, FIRST_END,
    "li x1, 1", // comment with "quotes"
"10:",
    /* block "comment" */ "mv x16, x1",
    concat!("j ", "10b")
);
x::bio_code_aligned!(second, S, E, r"addi x2, x2, 1", "a\tb\x21",
    SOME_CONST
);
'''


class Parser(unittest.TestCase):
    def setUp(self):
        self.progs = rbc.programs(SOURCE, MACROS)

    def test_finds_invocations_only(self):
        self.assertEqual([(p.macro, p.name) for p in self.progs],
                         [("bio_code", "first"), ("bio_code_aligned", "second")])

    def test_items_and_lines(self):
        first = self.progs[0]
        self.assertEqual([i.text for i in first.items], ["li x1, 1", "10:", "mv x16, x1", "j 10b"])
        self.assertEqual([i.line for i in first.items], [7, 8, 9, 10])
        self.assertEqual(first.line, 6)
        self.assertEqual(first.unsupported, [])

    def test_raw_escapes_and_unsupported(self):
        second = self.progs[1]
        self.assertEqual([i.text for i in second.items], ["addi x2, x2, 1", "a\tb!"])
        self.assertEqual(second.unsupported, ["SOME_CONST"])

    def test_missing_comma_is_unsupported(self):
        p = rbc.programs('bio_code!(f, A, B, "li x1, 1" "j 1b");', MACROS)[0]
        self.assertEqual(p.items, [])
        self.assertEqual(p.unsupported, ["li x1, 1 j 1b"])


class Items(unittest.TestCase):
    def test_is_data(self):
        d = CFG["data_directives"]
        self.assertTrue(us.is_data("20:", d))
        self.assertTrue(us.is_data(".word 0x12345678 # table", d))
        self.assertTrue(us.is_data("1: .p2align 2", d))
        self.assertFalse(us.is_data("lui x1, 0xf0", d))
        self.assertFalse(us.is_data("30: mv x8, x17", d))

    def test_writes_reg(self):
        names = CFG["event_mask_names"]
        item = rbc.Item
        self.assertTrue(us.writes_reg([item(1, "mv x27, a2")], names))
        self.assertTrue(us.writes_reg([item(1, "li\ts11, 1")], names))
        self.assertFalse(us.writes_reg([item(1, "sw x27, 0(sp)"), item(2, "bne x27, x0, 1f")], names))
        self.assertFalse(us.writes_reg([item(1, "mv a0, x27")], names))

    def test_asm_text_header_and_labels(self):
        text = us.asm_text([rbc.Item(3, "li x1, 1"), rbc.Item(4, "10:")], 4)
        self.assertIn(".zero 4", text)
        self.assertLess(text.index(us.LABEL.format(0)), text.index("li x1, 1"))
        self.assertTrue(text.rstrip().endswith(us.END + ":"))


class FakeCheck:
    """Stands in for bio_errata_check: reports every 32-bit word with bits [19:15] = 30."""
    @staticmethod
    def scan_linked_code(image, end):
        out, pc = [], 0
        while pc < end:
            half = int.from_bytes(image[pc:pc + 2], "little")
            if half & 3 != 3:
                pc += 2
                continue
            word = int.from_bytes(image[pc:pc + 4], "little")
            if (word >> 15) & 31 == 30:
                out.append((pc, word, "phantom-rs1-event"))
            pc += 4
        return out


class CheckProgram(unittest.TestCase):
    def test_items_checked_on_their_own_bytes(self):
        lui30 = (0xFFFF0137).to_bytes(4, "little")       # lui x2, 0xffff0: field 30
        cnop = (0x0001).to_bytes(2, "little")
        items = [rbc.Item(10, "c.nop"), rbc.Item(11, ".word 0xffff0137"), rbc.Item(12, "1:"),
                 rbc.Item(13, "li x2, 0xFFFF0000")]
        image = bytes(4) + cnop + lui30 + lui30
        syms = {us.LABEL.format(0): 4, us.LABEL.format(1): 6, us.LABEL.format(2): 10,
                us.LABEL.format(3): 10, us.END: 14}
        checked, hits = us.check_program(FakeCheck, items, image, syms, {12}, 4, CFG["data_directives"])
        self.assertEqual(checked, 2)                       # c.nop and li; the .word and the label skipped
        self.assertEqual([(h["line"], h["pc"], h["word"], h["address_dependent"]) for h in hits],
                         [(13, 6, "0xffff0137", True)])


def result(hits):
    prog = {"source": "s", "file": "a.rs", "line": 1, "macro": "bio_code", "name": "f", "items": 2,
            "status": "scanned", "instructions": 2, "bytes": 8, "relocated": 0, "writes_event_mask": False,
            "hits": hits}
    bad = {"source": "s", "file": "b.rs", "line": 5, "macro": "bio_code", "name": "g", "items": 1,
           "status": "not assembled", "reason": "error: x"}
    return {"commits": {"s": "0123456789abcdef"}, "assembler": {"mcpu": "m", "image": "i"},
            "programs": [prog, bad], "notes": []}


class Render(unittest.TestCase):
    def test_none_found(self):
        text = us.render(result([]))
        self.assertIn("None found in 1 programs.", text)
        self.assertIn("not assembled: error: x", text)
        self.assertEqual(us.summary(result([]))["not_assembled"], 1)

    def test_hit_row(self):
        hit = {"line": 3, "asm": "lui x2, 0xffff0", "pc": 0, "word": "0xffff0137", "kind": "phantom-rs1-event",
               "address_dependent": False}
        text = us.render(result([hit]))
        self.assertIn("| `s/a.rs` | 3 | `f` | `lui x2, 0xffff0` | `0xffff0137` | `phantom-rs1-event` | no | no |", text)
        self.assertNotIn("None found", text)


class Outputs(unittest.TestCase):
    def test_read_outputs_text_relocations_only(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            (w / "p.bin").write_bytes(bytes(8))
            (w / "p.sym").write_text(f"00000004 t {us.LABEL.format(0)}\n00000008 t {us.END}\n")
            (w / "p.rel").write_text(
                "Relocation section '.rela.text' at offset 0x1 contains 1 entry:\n"
                " Offset     Info    Type                Sym. Value  Symbol's Name + Addend\n"
                "00000004  00000119 R_RISCV_HI20           00000010   .L0  + 0\n"
                "Relocation section '.rela.debug_info' at offset 0x2 contains 1 entry:\n"
                "00000006  00002601 R_RISCV_32             00000000   .L0  + 0\n")
            image, syms, relocs, err = us.read_outputs(w, "p")
            self.assertEqual((len(image), syms[us.END], relocs, err), (8, 8, {4}, ""))
            (w / "q.err").write_text("q.s:33:13: error: directional label undefined\n")
            self.assertEqual(us.read_outputs(w, "q")[3], "33:13: error: directional label undefined")


if __name__ == "__main__":
    unittest.main()
