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

    def test_board_status_and_brought_in(self):
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        about = fields["What does it do and how does it work?"]
        # The board paragraph reports another team's runs as theirs: the bare-metal run of 14 December
        # (16 of 18, no log) and the Xous run of 15 December whose logs are in silicon/results/.
        self.assertRegex(about, r"(?m)^I have no board\. ")
        self.assertIn("16 of 18", about)
        self.assertIn("18 of 18", about)
        self.assertIn("Xous", about)
        self.assertIn("not my board", about)
        self.assertNotIn("not yet public", about)
        self.assertNotIn("on my board", about.lower())
        # The form asks what comes next; "Next" is its own closing paragraph.
        self.assertRegex(about, r"(?m)^Next: ")
        why = fields["Why did you build it and what problem does it solve?"]
        self.assertIn("On a closed chip I could not have checked any of it.", why)
        built = fields["What did you build during the hackathon?"]
        self.assertRegex(built, r"(?m)^New: ")
        self.assertRegex(built, r"(?m)^Brought in and used unchanged")
        self.assertIn("Why did you build it and what problem does it solve?", fields)

    def test_track_ticks_the_four_tracks_the_repo_covers(self):
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        boxes = [b.strip() for b in fields["Track"].split(",")]
        # silicon/xous/ holds the Xous app, so the Xous track is ticked with the other three.
        self.assertEqual(boxes, ["Verification", "BIO I/O engine", "Tooling", "Xous (Rust OS)"])
        self.assertTrue((ROOT / "silicon/xous/Cargo.toml").is_file())
        hint = {f["label"]: f for f in self.cfg["field"]}["Track"]["hint"]
        self.assertIn("keempat-empat", hint)

    def test_silicon_boxes_and_live_demo(self):
        board = sorted((ROOT / "silicon/results").glob("*.json")) if (ROOT / "silicon/results").is_dir() else []
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        boxes = {b.strip() for b in fields["Which parts of the Baochip silicon does it use?"].split(",")}
        # The form's boxes; "MMU / Xous" and "Crypto / Signing" are one box each. The crypto box rests on
        # the two crypto engines run from the published RTL, like the BIO box; IRIS needs a board run first.
        crypto = all((ROOT / f).is_file() for f in ("docs/PKE-STALL.md", "docs/HASH-MAP.md"))
        allowed = {"BIO cores", "MMU / Xous"} | ({"Crypto / Signing"} if crypto else set()) | ({"IRIS"} if board else set())
        self.assertLessEqual(boxes, allowed)
        self.assertIn("BIO cores", boxes)
        self.assertEqual("Crypto / Signing" in boxes, crypto)
        # Yes needs the owner on the call; the repo cannot know that, so the text keeps the default.
        self.assertEqual(fields["If shortlisted, 10-minute live demo on video call?"], "No, judge from the video")

    def test_ai_answer_only_in_its_field(self):
        # The live form requires this field ("Be specific."); the tools are named there and nowhere else.
        label = "How did you use AI and for what?"
        heads = dict(form_page.sections(self.text))
        self.assertIn(label, heads)
        fields = {f["label"]: t for f, t in form_page.form_fields(self.cfg, self.text)}
        answer = fields[label]
        self.assertTrue(answer)
        self.assertLessEqual(len(answer.split()), 60)
        pattern = r"AI disclosure|Claude|ChatGPT|LLM|generated with AI|AI[- ]assisted|language model|ElevenLabs"
        self.assertRegex(answer, pattern)
        # One plain sentence that names both tools the form asks about: the code and the video's voice.
        self.assertEqual(answer.count(". "), 0)
        self.assertIn("Claude Code", answer)
        self.assertIn("ElevenLabs", answer)
        rest = "\n".join(t for h, t in form_page.sections(self.text) if h != label)
        self.assertIsNone(re.search(pattern, rest, re.I))

    def test_required_fields_marked(self):
        f = {x["label"]: x for x in self.cfg["field"]}
        for label in ("How did you use AI and for what?", "Why did you build it and what problem does it solve?"):
            self.assertIn("WAJIB", f[label]["hint"], label)
            self.assertNotIn("pilihan", f[label]["hint"].lower(), label)

    def test_numbers_linted(self):
        self.assertIn(PATH, self.lint["number_docs"])

    def test_page_has_every_field(self):
        svg = (ROOT / self.cfg["logo"]).read_text()
        page = form_page.render(self.cfg, self.text, svg)
        self.assertNotIn("localStorage", page)
        for f, text in form_page.form_fields(self.cfg, self.text):
            self.assertIn(html.escape(f["label"]), page)
            self.assertIn(html.escape(text), page)
        copyable = sum(1 for f, text in form_page.form_fields(self.cfg, self.text) if f.get("copy", True) and text)
        self.assertEqual(page.count("data-for="), copyable)

    def test_form_fields_outside_submission(self):
        fields = {f["label"]: (f, t) for f, t in form_page.form_fields(self.cfg, self.text)}
        labels = [f["label"] for f in self.cfg["field"]]
        self.assertEqual(labels[:7], ["Full Name", "Email", "Discord handle", "Country", "Time Zone", "Team name",
                                      "Teammates"])
        self.assertEqual(fields["Time Zone"][1], "UTC+08:00: Beijing, Singapore, Taipei, Perth")
        self.assertEqual(fields["Country"][1], "Malaysia")
        # Left empty on purpose: solo entry, no live-demo time while the answer is No.
        for label in ("Team name", "Teammates", "Best time window on Dec 16-17"):
            self.assertEqual(fields[label][1], "", label)

    def test_personal_fields_stay_outside_the_repo(self):
        personal = [f for f in self.cfg["field"] if f.get("from") == "private"]
        self.assertEqual([f["label"] for f in personal], ["Full Name", "Email", "Discord handle"])
        self.assertTrue(all("value" not in f for f in personal))
        heads = {h for h, _ in form_page.sections(self.text)}
        self.assertFalse(heads & {f["label"] for f in personal})
        page = form_page.render(self.cfg, self.text, "<svg></svg>")
        self.assertEqual(page.count(html.escape(self.cfg["page"]["missing"])), 3)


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

    def test_fixed_and_private_fields(self):
        cfg = dict(FIXTURE_CFG, page=dict(FIXTURE_CFG["page"], blank="leave blank", missing="not confirmed"))
        cfg["field"] = [{"label": "Name", "hint": "h", "from": "private", "key": "name"},
                        {"label": "Mail", "hint": "h", "from": "private", "key": "mail"},
                        {"label": "Zone", "hint": "h", "from": "fixed", "value": "UTC+08:00"},
                        {"label": "Team", "hint": "h", "from": "fixed", "value": ""}] + FIXTURE_CFG["field"]
        self.assertEqual(form_page.problems(cfg, FIXTURE_MD), [])
        fields = dict((f["label"], t) for f, t in form_page.form_fields(cfg, FIXTURE_MD, {"name": " Ana Lee "}))
        self.assertEqual((fields["Name"], fields["Mail"], fields["Zone"], fields["Team"]), ("Ana Lee", "", "UTC+08:00", ""))
        page = form_page.render(cfg, FIXTURE_MD, "<svg></svg>", {"name": "Ana Lee"})
        # Copy buttons only where there is text: Name, Zone, Pitch, About.
        self.assertEqual(page.count("data-for="), 4)
        self.assertEqual((page.count("not confirmed"), page.count("leave blank")), (1, 1))
        self.assertNotIn("Ana Lee", form_page.render(cfg, FIXTURE_MD, "<svg></svg>"))

    def test_private_file_from_the_command_line(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            details, out = Path(tmp) / "d.toml", Path(tmp) / "page.html"
            details.write_text('full_name = "Ana Lee"\ndiscord = "ana"\n')
            self.assertEqual(form_page.main(["--out", str(out), "--private", str(details)]), 0)
            page = out.read_text()
        self.assertIn(">Ana Lee</textarea>", page)
        self.assertIn(">ana</textarea>", page)
        self.assertIn("UTC+08:00", page)

    def test_meter_marks_over_limit(self):
        page = form_page.render(FIXTURE_CFG, FIXTURE_MD.replace("one two three four", "1 2 3 4 5 6 7"), "<svg></svg>")
        self.assertIn("7 w · l 3–6 · over", page)
        self.assertEqual(page.count("data-for="), 2)


if __name__ == "__main__":
    unittest.main()
