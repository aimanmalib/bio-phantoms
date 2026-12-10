"""One suite count: README, README.ms.md and every page under docs/ that says
"N tests pass" or "N tests passing" gives the same N. Runs of a single module
or of the Rust crate say so ("tests in this module pass", "Rust tests pass"),
so a reader never sees two different totals for `make test lint`."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SUITE = re.compile(r"(?i)\b(\d[\d,]*)\s+(?:(?:unit|e2e|automated|integration)\s+)?tests?\s+(?:pass(?:ing|ed)?|green)\b")
SKIP = re.compile(r"(?i)(^|/)(CHANGELOG|arkib/)")


def suite_counts(root: Path) -> dict[int, list[str]]:
    pages = [root / "README.md", root / "README.ms.md", *sorted((root / "docs").rglob("*.md"))]
    found: dict[int, list[str]] = {}
    for page in pages:
        rel = page.relative_to(root).as_posix()
        if not page.is_file() or SKIP.search(rel):
            continue
        for m in SUITE.finditer(page.read_text(encoding="utf-8")):
            found.setdefault(int(m.group(1).replace(",", "")), []).append(rel)
    return found


class SuiteCount(unittest.TestCase):
    def test_one_count_across_pages(self):
        found = suite_counts(REPO)
        self.assertTrue(found, "no 'N tests pass' line in README or docs")
        self.assertEqual(len(found), 1, f"different suite counts: {found}")

    def test_readme_states_the_count(self):
        found = suite_counts(REPO)
        self.assertIn("README.md", [f for files in found.values() for f in files])

    def test_detects_a_second_count(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "README.md").write_text("`make test` gave 453 tests passing.\n")
            (root / "docs" / "MEASURED.md").write_text("| x | 23 tests pass |\n| y | 23 tests in this module pass |\n")
            self.assertEqual(sorted(suite_counts(root)), [23, 453])


if __name__ == "__main__":
    unittest.main()
