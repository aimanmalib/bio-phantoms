"""docs/submission/SUBMISSION.md: the form fields are there and its numbers are linted."""
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = "docs/submission/SUBMISSION.md"
FIELDS = ["## Project Direction", "## Link", "## Tell us about your project"]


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


if __name__ == "__main__":
    unittest.main()
