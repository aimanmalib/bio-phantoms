"""docs/submission/SUBMISSION.md and the copy-and-paste page made from it (tools/form_page.py)."""
import html
import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import form_page  # noqa: E402

PATH = "docs/submission/SUBMISSION.md"
# A small form for the fixture tests, so they do not depend on the committed text.
FIXTURE_CFG = {
    "wrap_min": 20,
    "field": [
        {"label": "Pitch", "hint": "h", "max_chars": 30},
        {"label": "About", "hint": "h", "min_words": 3, "max_words": 6},
        {"label": "Run", "hint": "h", "copy": False},
    ],
    "page": {"chars": "c", "words": "w", "limit": "l", "over": "over", "under": "under", "copy": "Copy",
             "copied": "ok", "copy_failed": "no", "title": "t", "heading": "h", "lead": "l", "steps": ["s"],
             "footer": "f", "brand": "b"},
    "lang": "en",
    "fonts_css": "fonts.css",
}
FIXTURE_MD = "# x\n\n## Pitch\n\nshort line\n\n## About\n\none two three four\n\n## Run\n\nmake repro\nmake check\n"


class Submission(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / PATH).read_text()
        self.cfg = form_page.load_config()
        with open(ROOT / "config/lint.toml", "rb") as fh:
            self.lint = tomllib.load(fh)

    def test_fields_order_and_limits(self):
        self.assertEqual(form_page.problems(self.cfg, self.text), [])

    def test_limits_are_the_form_limits(self):
        f = {x["label"]: x for x in self.cfg["field"]}
        self.assertEqual(f["One-line pitch"]["max_chars"], 140)
        about = f["What does it do and how does it work?"]
        self.assertEqual((about["min_words"], about["max_words"]), (150, 400))

    def test_tested_on_follows_board_results(self):
        board = sorted((ROOT / "silicon/results").glob("*.json")) if (ROOT / "silicon/results").is_dir() else []
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        self.assertEqual(fields["Tested on"], "Both" if board else "BIO simulator only")

    def test_form_asks_for_next_and_brought_in(self):
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        self.assertRegex(fields["What does it do and how does it work?"], r"(?m)^Next: ")
        built = fields["What did you build during the hackathon?"]
        self.assertRegex(built, r"(?m)^New: ")
        self.assertRegex(built, r"(?m)^Brought in ")
        self.assertIn("Why did you build it and what problem does it solve?", fields)

    def test_silicon_boxes_and_live_demo(self):
        board = sorted((ROOT / "silicon/results").glob("*.json")) if (ROOT / "silicon/results").is_dir() else []
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        boxes = {b.strip() for b in fields["Which parts of the Baochip silicon does it use?"].split(",")}
        allowed = {"BIO cores", "Xous"} | ({"MMU", "Crypto", "Signing", "IRIS"} if board else set())
        self.assertLessEqual(boxes, allowed)
        self.assertIn("BIO cores", boxes)
        # Yes needs the owner on the call; the repo cannot know that, so the text keeps the default.
        self.assertEqual(fields["If shortlisted, 10-minute live demo on video call?"], "No, judge from the video")

    def test_no_tool_disclosure(self):
        pattern = r"AI disclosure|Claude|ChatGPT|LLM|generated with AI|AI[- ]assisted|language model"
        self.assertIsNone(re.search(pattern, self.text, re.I))

    def test_numbers_linted(self):
        self.assertIn(PATH, self.lint["number_docs"])

    def test_page_has_every_field(self):
        svg = (ROOT / self.cfg["logo"]).read_text()
        page = form_page.render(self.cfg, self.text, svg)
        self.assertNotIn("localStorage", page)
        for f, text in form_page.form_fields(self.cfg, self.text):
            self.assertIn(html.escape(f["label"]), page)
            self.assertIn(html.escape(text), page)
        copyable = sum(1 for f in self.cfg["field"] if f.get("copy", True))
        self.assertEqual(page.count("data-for="), copyable)


class Fixture(unittest.TestCase):
    def test_clean_fixture(self):
        self.assertEqual(form_page.problems(FIXTURE_CFG, FIXTURE_MD), [])

    def test_over_and_under_limits(self):
        md = FIXTURE_MD.replace("short line", "a pitch that is longer than thirty characters")
        md = md.replace("one two three four", "one two")
        msgs = form_page.problems(FIXTURE_CFG, md)
        self.assertEqual(len(msgs), 2, msgs)
        self.assertIn("Pitch: 45 characters, limit 30", msgs)
        self.assertIn("About: 2 words, at least 3", msgs)

    def test_missing_and_order(self):
        self.assertEqual(form_page.problems(FIXTURE_CFG, FIXTURE_MD.replace("## Run", "## Other")),
                         ["missing field: Run"])
        swapped = "## About\n\none two three\n\n## Pitch\n\np\n\n## Run\n\nr\n"
        self.assertEqual(form_page.problems(FIXTURE_CFG, swapped), ["fields out of order: About, Pitch, Run"])

    def test_unwrap_joins_long_lines_only(self):
        body = "a line that is long enough\nto be wrapped\n\nmake repro\nmake check"
        self.assertEqual(form_page.unwrap(body, 20),
                         "a line that is long enough to be wrapped\n\nmake repro\nmake check")

    def test_meter_marks_over_limit(self):
        page = form_page.render(FIXTURE_CFG, FIXTURE_MD.replace("one two three four", "1 2 3 4 5 6 7"), "<svg></svg>")
        self.assertIn("7 w · l 3–6 · over", page)
        self.assertEqual(page.count("data-for="), 2)


if __name__ == "__main__":
    unittest.main()
