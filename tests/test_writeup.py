"""docs/WRITEUP.md: length, figures, links, and the number check (settings in config/lint.toml [writeup])."""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FENCE_RE = re.compile(r"```.*?```", re.S)
TAG_RE = re.compile(r"<[^>]+>")
CODE_RE = re.compile(r"`[^`]*`")


def word_count(text: str) -> int:
    """Words of prose: fenced code and HTML tags dropped, each inline code span counted as one word."""
    text = FENCE_RE.sub(" ", text)
    text = TAG_RE.sub(" ", text)
    text = CODE_RE.sub(" x ", text)
    return len(text.split())


class Writeup(unittest.TestCase):
    def setUp(self):
        with open(ROOT / "config/lint.toml", "rb") as fh:
            self.lint = tomllib.load(fh)
        self.cfg = self.lint["writeup"]
        self.path = ROOT / self.cfg["path"]
        self.text = self.path.read_text(encoding="utf-8")

    def test_word_count_in_range(self):
        n = word_count(self.text)
        self.assertGreaterEqual(n, self.cfg["min_words"])
        self.assertLessEqual(n, self.cfg["max_words"])

    def test_figures_shown_and_present(self):
        for fig in self.cfg["figures"]:
            self.assertIn(f'src="{fig}"', self.text)
            self.assertTrue((self.path.parent / fig).is_file(), fig)

    def test_linked_from(self):
        for rel in self.cfg["linked_from"]:
            self.assertIn(self.cfg["path"], (ROOT / rel).read_text(encoding="utf-8"), rel)

    def test_numbers_are_checked(self):
        self.assertIn(self.cfg["path"], self.lint["number_docs"])

    def test_word_count_rules(self):
        self.assertEqual(word_count("one two\n```\nmake a b c\n```\n<p>three</p> `x y z`"), 4)


if __name__ == "__main__":
    unittest.main()
