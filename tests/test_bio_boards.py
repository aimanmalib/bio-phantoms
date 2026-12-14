"""tools/bio_boards.py: other teams' BIO board records against the RTL maps. Every row
links a file at a 40-hex commit, gives one of three verdicts, quotes at most two lines,
and the page never grades another team; the tracked page is current."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bio_boards as bb  # noqa: E402

CHECKS_READY = (ROOT / "build/upstream/bio_sim/sw/bio_errata_check.py").exists()
VERDICTS = ["matches the published RTL", "differs from the published RTL", "cannot be judged from the log"]


def config():
    """A cut-down config of the same shape: one team, one FIFO row, one row with nothing to compare."""
    return {
        "page": {"out": "docs/BIO-BOARDS.md", "verdicts": list(VERDICTS),
                 "banned": ["our board", "on our Dabao", "bug", "mistake", "wrong"]},
        "team": [{"id": "t", "name": "T", "repo": "someone/t", "commit": "a" * 40}],
        "row": [
            {"team": "t", "file": "log.txt", "lines": [3, 4], "quote": ["one", "two"], "feature": "FIFO 0",
             "rtl": "fifo", "verdict": VERDICTS[0], "why": "one writer"},
            {"team": "t", "file": "README.md", "lines": [9, 9], "quote": ["a `code` | b"], "feature": "touch pad",
             "rtl": "none", "verdict": VERDICTS[2], "why": "no log"},
        ],
    }


class Rules(unittest.TestCase):
    def test_good_config_passes(self):
        self.assertEqual(bb.problems(config()), [])

    def test_short_commit_fails(self):
        cfg = config()
        cfg["team"][0]["commit"] = "a" * 12
        self.assertTrue(any("40 hex" in p for p in bb.problems(cfg)))

    def test_verdict_outside_the_three_fails(self):
        cfg = config()
        cfg["row"][0]["verdict"] = "works"
        self.assertTrue(any("verdict" in p for p in bb.problems(cfg)))

    def test_nothing_to_compare_needs_cannot_be_judged(self):
        cfg = config()
        cfg["row"][1]["verdict"] = VERDICTS[0]
        self.assertTrue(any("'none'" in p for p in bb.problems(cfg)))
        cfg = config()
        cfg["row"][0]["verdict"] = VERDICTS[2]
        self.assertTrue(any("'none'" in p for p in bb.problems(cfg)))

    def test_quote_of_three_lines_fails(self):
        cfg = config()
        cfg["row"][0]["quote"] = ["a", "b", "c"]
        self.assertTrue(any("quote" in p for p in bb.problems(cfg)))

    def test_link_pins_commit_and_lines(self):
        cfg = config()
        self.assertEqual(bb.link(cfg["team"][0], cfg["row"][0]),
                         "https://github.com/someone/t/blob/" + "a" * 40 + "/log.txt#L3-L4")
        self.assertTrue(bb.link(cfg["team"][0], cfg["row"][1]).endswith("/README.md#L9"))

    def test_quote_keeps_backticks_and_table(self):
        self.assertEqual(bb.code("a `code` | b"), "`` a `code` \\| b ``")


class Page(unittest.TestCase):
    def test_render_from_cut_down_config(self):
        text = bb.render(config(), ROOT)
        self.assertIn("No board of ours is involved.", text)
        self.assertIn("2 rows from 1 repositories", text)
        self.assertIn("/blob/" + "a" * 40 + "/log.txt#L3-L4", text)
        self.assertIn("nothing to compare", text)

    def test_tracked_config_rules(self):
        cfg = bb.load_cfg()
        self.assertEqual(bb.problems(cfg), [])
        self.assertGreaterEqual(len({r["team"] for r in cfg["row"]}), 3)
        self.assertEqual(cfg["page"]["verdicts"], VERDICTS)

    @unittest.skipUnless(CHECKS_READY, "needs the fetched bio-sim checkout (make fetch)")
    def test_tracked_page_is_current_and_clean(self):
        self.assertEqual(bb.run(check=True), 0)
        text = (ROOT / "docs/BIO-BOARDS.md").read_text().lower()
        for word in ("our board", "on our dabao", " bug", "mistake", "wrong"):
            self.assertNotIn(word, text)
        self.assertGreaterEqual(text.count("/blob/"), 3)

    @unittest.skipUnless(CHECKS_READY, "needs the fetched bio-sim checkout (make fetch)")
    def test_mutations_make_check_fail(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("config/bio_boards.toml", "docs/BIO-BOARDS.md", "results/fifo-classes.json",
                        "results/hackathon-scan.json"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / rel, root / rel)
            (root / "tools").symlink_to(ROOT / "tools")
            (root / "config/upstream.toml").write_bytes((ROOT / "config/upstream.toml").read_bytes())
            for rel in ("config/checker.toml",):
                shutil.copy(ROOT / rel, root / rel)
            (root / "build").mkdir()
            (root / "build/upstream").symlink_to(ROOT / "build/upstream")
            (root / "upstream").symlink_to(ROOT / "upstream")
            self.assertEqual(bb.run(check=True, root=root), 0)
            cfg_path = root / "config/bio_boards.toml"
            good = cfg_path.read_text()
            # One verdict changed: the page is stale.
            cfg_path.write_text(good.replace('verdict = "matches the published RTL"',
                                             'verdict = "differs from the published RTL"', 1))
            self.assertEqual(bb.run(check=True, root=root), 1)
            # A commit cut short: the rule fails.
            cfg_path.write_text(good.replace("2d6c526ea3c9cca00e3e9bd33159bccba97f2512", "2d6c526ea3c9", 1))
            self.assertEqual(bb.run(check=True, root=root), 1)


if __name__ == "__main__":
    unittest.main()
