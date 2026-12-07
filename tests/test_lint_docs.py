"""Tests for tools/lint_docs.py. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import lint_docs  # noqa: E402

BEFORE = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
AFTER = dt.datetime(2026, 12, 31, tzinfo=dt.timezone.utc)


class LintFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        for name in ("lint.toml", "lint-internal.txt"):
            shutil.copy(REPO / "config" / name, self.root / "config" / name)
        self.cfg = lint_docs.load_config(self.root, Path("config/lint.toml"))
        self.write(self.cfg["readme"], self.readme("We swept 49,152 words in 1.5 hours.\n"))
        self.write(self.cfg["measured"], "| M2 | 49152 words | 1.5 h | 2 runs |\n")

    def tearDown(self):
        self._tmp.cleanup()

    def readme(self, body: str) -> str:
        headings = "\n\n".join(self.cfg["headings"])
        return f"# demo\n\n{body}\n{headings}\n\nBuilt for the {self.cfg['event_name']}.\n"

    def write(self, rel: str, text: str | bytes) -> str:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
        return rel

    def run_lint(self, files=None, now=BEFORE):
        files = files if files is not None else [self.cfg["readme"], self.cfg["measured"]]
        return lint_docs.lint(self.root, self.cfg, files, now)


class ReadmeTests(LintFixture):
    def test_clean_fixture_passes(self):
        self.assertEqual(self.run_lint(), [])

    def test_missing_readme(self):
        (self.root / self.cfg["readme"]).unlink()
        self.assertTrue(any("missing" in p for p in self.run_lint(files=[])))

    def test_event_name_required(self):
        text = self.readme("text\n").replace(self.cfg["event_name"], "an event")
        self.write(self.cfg["readme"], text)
        self.assertTrue(any("event name" in p for p in self.run_lint()))

    def test_each_heading_must_be_a_whole_line(self):
        for heading in self.cfg["headings"]:
            text = self.readme("text\n").replace(heading, heading + " (draft)")
            self.write(self.cfg["readme"], text)
            self.assertEqual(self.run_lint(), [f"{self.cfg['readme']}: heading {heading!r} not found"])

    def test_number_without_measured_row_fails(self):
        self.write(self.cfg["readme"], self.readme("We found 7 classes.\n"))
        self.assertEqual(self.run_lint(), [f"{self.cfg['readme']}: number 7 has no row in {self.cfg['measured']}"])

    def test_all_numbers_fail_without_measured_file(self):
        (self.root / self.cfg["measured"]).unlink()
        self.assertEqual(len(self.run_lint()), 3)  # 49,152 and 1.5 in the body, 2 in "Judges in 2 minutes"

    def test_identifiers_code_and_urls_are_not_numbers(self):
        body = (
            "Writes to rs1 and x20, class M1, Apache-2.0, sha256.\n"
            "Run `make repro 42` or see [the issue](https://example.org/issues/99).\n"
            "```\nresult: 1234 cases\n```\n<!-- 77 -->\n"
        )
        self.write(self.cfg["readme"], self.readme(body))
        self.assertEqual(self.run_lint(), [])

    def test_html_attributes_are_not_numbers_but_text_between_tags_is(self):
        body = '<p align="center"><img src="logo.svg" width="112" alt="x"></p>\n<a href="v.mp4">Video, 7 s</a>\n'
        self.write(self.cfg["readme"], self.readme(body))
        self.assertEqual(self.run_lint(), [f"{self.cfg['readme']}: number 7 has no row in {self.cfg['measured']}"])

    def test_allowed_numbers(self):
        self.write(self.cfg["readme"], self.readme("Since 2026.\n"))
        self.assertEqual(len(self.run_lint()), 1)
        self.cfg["allowed_numbers"] = [2026]
        self.assertEqual(self.run_lint(), [])

    def test_allowed_phrases_only_cover_the_exact_name(self):
        self.cfg["allowed_phrases"] = ["BUG 1"]
        self.write(self.cfg["readme"], self.readme("See BUG 1. We saw 1 hang.\n"))
        self.assertEqual(self.run_lint(), [f"{self.cfg['readme']}: number 1 has no row in {self.cfg['measured']}"])


class NumberDocsTests(LintFixture):
    def test_method_numbers_need_a_measured_row(self):
        self.assertIn("docs/METHOD.md", self.cfg["number_docs"])
        self.write("docs/METHOD.md", "# Method\n\nWe swept 49,152 words at depth 25.\n")
        self.assertEqual(self.run_lint(), [f"docs/METHOD.md: number 25 has no row in {self.cfg['measured']}"])

    def test_decision_record_names_are_not_numbers(self):
        self.write("docs/METHOD.md", "See ADR 0004 and ADR 0013, not 0013 alone or ADR 13.\n")
        self.assertEqual(self.run_lint(), [
            f"docs/METHOD.md: number 0013 has no row in {self.cfg['measured']}",
            f"docs/METHOD.md: number 13 has no row in {self.cfg['measured']}",
        ])

    def test_missing_method_is_not_an_error(self):
        self.assertFalse((self.root / "docs/METHOD.md").exists())
        self.assertEqual(self.run_lint(), [])


class TbdTests(LintFixture):
    def test_tbd_allowed_before_freeze_and_rejected_after(self):
        marker = self.cfg["tbd_marker"]
        doc = self.write("docs/notes.md", f"slot {marker}x)\n")
        other = self.write("tools/x.txt", f"slot {marker}x)\n")
        files = [self.cfg["readme"], self.cfg["measured"], doc, other]
        self.assertEqual(self.run_lint(files, now=BEFORE), [])
        self.assertEqual(self.run_lint(files, now=AFTER), [f"{doc}: placeholder {marker!r} after freeze"])


class TextTests(LintFixture):
    def test_host_path_is_rejected(self):
        rel = self.write("tools/a.sh", "cd " + "/ho" + "me/someone/x\n")
        problems = self.run_lint([rel])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("tools/a.sh:1:"))

    def test_note_name_is_rejected(self):
        rel = self.write("docs/a.md", "see " + "PAS" + "TE-x.md\n")
        self.assertEqual(len(self.run_lint([rel])), 1)

    def test_internal_word_is_rejected_case_insensitive(self):
        word = self.cfg["internal_words"][0]
        rel = self.write("docs/a.md", f"line one\nThe {word.upper()} said\n")
        self.assertEqual(self.run_lint([rel]), [f"docs/a.md:2: forbidden text {word.upper()!r}"])

    def test_internal_word_inside_longer_word_is_allowed(self):
        word = self.cfg["internal_words"][0]
        rel = self.write("docs/a.md", f"x{word}x\n")
        self.assertEqual(self.run_lint([rel]), [])

    def test_skipped_paths_and_binary_files(self):
        word = self.cfg["internal_words"][0]
        a = self.write(".pagar/baseline.json", word)
        b = self.write("docs/media/x.bin", b"\0" + word.encode())
        c = self.write("config/lint-internal.txt", word)
        self.assertEqual(self.run_lint([a, b, c]), [])


class ListedFilesTests(unittest.TestCase):
    def test_lists_tracked_and_new_files_ignoring_git_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
            (root / ".gitignore").write_text("/build/\n")
            (root / "a.md").write_text("a\n")
            (root / "build").mkdir()
            (root / "build" / "b.md").write_text("b\n")
            bogus = {"GIT_DIR": str(root / "nope"), "GIT_INDEX_FILE": str(root / "nope.idx")}
            with mock.patch.dict(os.environ, bogus):
                self.assertEqual(lint_docs.listed_files(root), [".gitignore", "a.md"])


class RepositoryTests(unittest.TestCase):
    def test_repository_is_clean(self):
        self.assertEqual(lint_docs.main(["--root", str(REPO)]), 0)


if __name__ == "__main__":
    unittest.main()
