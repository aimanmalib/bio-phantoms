"""docs/submission/SUBMISSION.md: the form fields are there and its numbers are linted."""
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = "docs/submission/SUBMISSION.md"
FIELDS = ["## Project Direction", "## Link", "## Tell us about your project", "## AI disclosure"]


class Submission(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / PATH).read_text()
        with open(ROOT / "config/lint.toml", "rb") as fh:
            self.lint = tomllib.load(fh)

    def test_fields_in_order(self):
        at = [self.text.find(h + "\n") for h in FIELDS]
        self.assertNotIn(-1, at)
        self.assertEqual(at, sorted(at))

    def test_numbers_linted(self):
        self.assertIn(PATH, self.lint["number_docs"])

    def test_same_ai_disclosure_as_readme(self):
        def section(text):
            body = text.split(self.lint["ai_heading"] + "\n", 1)[1]
            return " ".join(body.split("\n## ", 1)[0].split())
        self.assertEqual(section(self.text), section((ROOT / "README.md").read_text()))


if __name__ == "__main__":
    unittest.main()
