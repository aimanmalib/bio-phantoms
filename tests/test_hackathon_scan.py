"""tools/hackathon_scan.py (S1) without network or the toolchain container."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hackathon_scan as hs  # noqa: E402

CFG = hs.load_cfg(ROOT)
MACROS = ["bio_code", "bio_code_aligned"]
CHECKS_READY = (ROOT / "build/upstream/bio_sim/sw/bio_errata_check.py").exists()

ASM = """/* header comment
   over two lines */
.section .text
.global _start
_start:
    li x9, 1000000   # a word with bits [19:15] = 30
.section .text.main,"ax",@progbits
    mv x10, x21
.section ".note.GNU-stack","",@progbits
    .word 0
"""

# lui x9, 0xf4 has bits [19:15] = 30 (an event wait); addi x5, x5, 0x254 has
# bits [24:20] = 20 (BUG 2, a quantum halt); add x5, x5, x6 reports nothing.
LUI_EVENT = (0xF4 << 12 | 9 << 7 | 0x37).to_bytes(4, "little").hex()
ADDI_QUANTUM = (0x254 << 20 | 5 << 15 | 5 << 7 | 0x13).to_bytes(4, "little").hex()
ADD_PLAIN = (6 << 20 | 5 << 15 | 5 << 7 | 0x33).to_bytes(4, "little").hex()


def program(name, items, writes_mask=False, same_as=None, asm=None):
    return {"kind": "rust", "file": f"src/{name}.rs", "line": 1, "name": name, "status": "scanned", "bytes": 12,
            "same_as": same_as, "writes_event_mask": writes_mask, "items": items, "asm": asm or {}}


RESULT = {
    "assembler": {"mcpu": "generic_rv32+m+a+c", "image": "fixture"},
    "upstream": {"bio_sim": "a" * 40},
    "repos": [
        {"name": "one", "url": "https://example.invalid/one", "commit": "b" * 40, "license": "MIT", "c_sources": ["x.c"],
         "programs": [
             program("masked", [[3, LUI_EVENT, 0], [4, ADD_PLAIN, 0]], writes_mask=True,
                     asm={"3": "lui x9, 0xf4"}),
             program("unmasked", [[7, LUI_EVENT, 0]], asm={"7": "lui x9, 0xf4"}),
             program("copy", [[2, ADDI_QUANTUM, 0]], same_as="upstream bio_sim `sw/a.rs` `a`"),
         ]},
        {"name": "two", "url": "https://example.invalid/two", "commit": "c" * 40, "license": "none stated",
         "c_sources": [],
         "programs": [
             program("halt", [[9, ADDI_QUANTUM, 1]], asm={"9": "addi x5, x5, 596"}),
             {"kind": "asm", "file": "a.s", "line": 1, "name": "a.s", "status": "not checked",
              "reason": CFG["intermediate_reason"]},
         ]},
    ],
}


class Reading(unittest.TestCase):
    def test_asm_lines_comments_and_sections(self):
        p = hs.asm_program("f.S", ASM, CFG["preprocessor"])
        self.assertEqual([(i.line, i.text) for i in p["items"]],
                         [(4, ".global _start"), (5, "_start:"), (6, "li x9, 1000000   # a word with bits [19:15] = 30"),
                          (8, "mv x10, x21")])
        self.assertEqual(p["unsupported"], [])
        self.assertEqual(p["header"], 0)

    def test_preprocessor_is_not_assembled(self):
        p = hs.asm_program("f.S", '#include "x.h"\nli x1, 1\n', CFG["preprocessor"])
        self.assertTrue(p["unsupported"][0].startswith("needs the C preprocessor"))
        q = hs.asm_program("f.s", "# fn: comment\nli x1, 1\n", CFG["preprocessor"])
        self.assertEqual(q["unsupported"], [])

    def test_collect_repo(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "src").mkdir()
            (base / "src/a.rs").write_text('bio_code!(f, S, E, "li x1, 1", "mv x16, x1");\n')
            (base / "src/no_macro.rs").write_text('fn main() { let s = "unterminated;\n')
            (base / "src/broken.rs").write_text('bio_code!(g, S, E, "li x1, 1");\nlet s = "open\n')
            (base / "skipped").mkdir()
            (base / "skipped/b.rs").write_text('bio_code!(h, S, E, "nop");\n')
            (base / "mid.s").write_text("addi a3, a3, 596\n")
            (base / "main.c").write_text("int main(void) { return 0; }\n")
            repo = {"name": "t", "skip": ["skipped/"], "intermediate": ["mid.s"]}
            progs, c = hs.collect_repo(base, repo, CFG, MACROS, 4)
        self.assertEqual(c, ["main.c"])
        by_file = {p["file"]: p for p in progs}
        self.assertEqual(sorted(by_file), ["mid.s", "src/a.rs", "src/broken.rs"])
        self.assertEqual([i.text for i in by_file["src/a.rs"]["items"]], ["li x1, 1", "mv x16, x1"])
        self.assertTrue(by_file["src/broken.rs"]["unsupported"][0].startswith("the file could not be read"))
        self.assertEqual(hs.unsupported_reason(by_file["src/broken.rs"]), by_file["src/broken.rs"]["unsupported"][0])
        self.assertEqual(by_file["mid.s"]["unsupported"], [CFG["intermediate_reason"]])

    def test_repo_asm_globs_override_default(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "crt0.S").write_text("addi sp, sp, -16\n")
            (base / "a.rs").write_text('bio_code!(f, S, E, "li x1, 1");\n')
            progs, _c = hs.collect_repo(base, {"name": "t", "asm": []}, CFG, MACROS, 4)
            default, _c = hs.collect_repo(base, {"name": "t"}, CFG, MACROS, 4)
        self.assertEqual([p["file"] for p in progs], ["a.rs"])
        self.assertEqual(sorted(p["file"] for p in default), ["a.rs", "crt0.S"])

    def test_repo_directives_lead_every_program(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "a.s").write_text("li x1, 1\n")
            (base / "b.rs").write_text('bio_code!(f, S, E, "li x1, 1");\n')
            progs, _c = hs.collect_repo(base, {"name": "t", "directives": [".option norvc"]}, CFG, MACROS, 4)
        for p in progs:
            self.assertEqual([(i.line, i.text) for i in p["items"]], [(0, ".option norvc"), (1, "li x1, 1")])
        self.assertTrue(any(r.get("directives") for r in CFG["repos"]))

    def test_effect_keys(self):
        self.assertEqual(hs.effect_keys(["phantom-rs1-event", "BUG2 phantom-rs2", "fence-writes-rd",
                                         "phantom-rs2-fifo", "phantom-rs1-event"]), ["event", "BUG2", "fence", "fifo"])


@unittest.skipUnless(CHECKS_READY, "needs the fetched bio-sim checkout (make fetch)")
class Findings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.official, cls.patched = hs.load_checks(ROOT)
        cls.hits = hs.findings(RESULT, cls.official, cls.patched)

    def test_live_and_latent(self):
        got = [(h["repo"], h["program"], h["line"], h["live"]) for h in self.hits]
        # The copy of an upstream program is not counted; the plain add reports nothing.
        self.assertEqual(got, [("one", "masked", 3, True), ("one", "unmasked", 7, False), ("two", "halt", 9, True)])
        halt = self.hits[2]
        self.assertEqual(halt["official"], ["BUG2 phantom-rs2"])
        self.assertTrue(halt["absolute"])
        self.assertEqual(self.hits[1]["official"], [])
        self.assertEqual(self.hits[1]["patched"], ["phantom-rs1-event"])

    def test_summary(self):
        s = hs.summary(RESULT["repos"][0], self.hits)
        self.assertEqual((s["found"], s["upstream_copies"], s["distinct"], s["instructions"]), (3, 1, 2, 3))
        self.assertEqual((s["official"], s["patched"], s["live"], s["latent"], s["c_sources"]), (0, 2, 1, 1, 1))
        t = hs.totals(RESULT, self.hits)
        self.assertEqual((t["repos"], t["not_checked"], t["official"], t["patched"]), (2, 1, 1, 3))

    def test_refused_bytes_are_neither_live_nor_latent(self):
        res = copy.deepcopy(RESULT)
        res["repos"][1]["programs"][0]["items"] = [[9, "1300", 0]]   # half of a 32-bit word
        hits = [h for h in hs.findings(res, self.official, self.patched) if h["repo"] == "two"]
        self.assertEqual(len(hits), 1)
        self.assertIsNone(hits[0]["live"])
        self.assertTrue(hits[0]["effects"][0].startswith("refused"))

    def test_render_has_every_reported_word(self):
        doc = hs.render(RESULT, self.hits, CFG)
        self.assertIn("| two | `src/halt.rs` | 9 | `halt` | `addi x5, x5, 596` |", doc)
        self.assertIn("latent |", doc)
        self.assertIn(f"not checked: {CFG['intermediate_reason']}", doc)
        self.assertNotIn("example.invalid", doc)       # addresses stay in the settings file

    def test_tracked_page_follows_from_tracked_result(self):
        result = json.loads((ROOT / CFG["result"]).read_text())
        hits = hs.findings(result, self.official, self.patched)
        self.assertTrue(all(h["asm"] for h in hits), "every reported word has its instruction text")
        self.assertEqual(hs.render(result, hits, CFG), (ROOT / CFG["doc"]).read_text())


class Tracked(unittest.TestCase):
    def test_result_shape(self):
        result = json.loads((ROOT / CFG["result"]).read_text())
        names = [r["name"] for r in CFG["repos"]]
        self.assertEqual([r["name"] for r in result["repos"]], names)
        for repo, want in zip(result["repos"], CFG["repos"]):
            self.assertEqual(repo["commit"], want["commit"])
            for p in repo["programs"]:
                self.assertIn(p["status"], {"scanned", "not assembled", "not checked"})
                for line, hx, absolute in p.get("items", []):
                    self.assertIsInstance(line, int)
                    self.assertEqual(len(bytes.fromhex(hx)) % 2, 0)
                    self.assertIn(absolute, (0, 1))

    def test_pins_are_full_commits(self):
        for repo in CFG["repos"]:
            self.assertRegex(repo["commit"], r"^[0-9a-f]{40}$")
            self.assertTrue(repo["url"].startswith("https://github.com/"))


if __name__ == "__main__":
    unittest.main()
