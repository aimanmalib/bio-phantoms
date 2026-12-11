"""Tests for the Pages job in .github/workflows/ci.yml (ADR 0030).

The browser checker in web/ is published with GitHub Pages once the
repository is public. These tests check the shape of that job: it waits for
the check job, it is skipped on a private repository and off main, it asks
for the Pages permissions only at job level, every action is pinned to a
commit, and the artifact is the web/ folder alone. They read the YAML text
with the standard library (no YAML package) and need no network.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
PINNED = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")


def jobs(text: str) -> dict[str, str]:
    """Split the workflow into its jobs: name -> the job's indented text."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def value(block: str, key: str, indent: int) -> str | None:
    """The scalar after `key:` at exactly `indent` spaces, or None."""
    m = re.search(rf"^ {{{indent}}}{re.escape(key)}: *(.+?) *$", block, flags=re.M)
    return m.group(1).strip("'\"") if m else None


class PagesJobTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = CI.read_text(encoding="utf-8")
        cls.jobs = jobs(cls.text)
        cls.job = cls.jobs.get("pages", "")

    def test_job_exists_and_waits_for_check(self) -> None:
        self.assertIn("pages", self.jobs, "ci.yml has no pages job")
        self.assertEqual(value(self.job, "needs", 4), "check")

    def test_skipped_when_private_or_off_main(self) -> None:
        cond = value(self.job, "if", 4) or ""
        self.assertIn("github.ref == 'refs/heads/main'", cond)
        self.assertIn("!github.event.repository.private", cond)
        self.assertIn("github.event_name == 'push'", cond)

    def test_pages_permissions_only_at_job_level(self) -> None:
        top = self.text.split("\njobs:\n", 1)[0]
        self.assertRegex(top, r"\npermissions:\n  contents: read\n")
        self.assertNotIn("pages: write", top)
        self.assertNotIn("id-token: write", top)
        self.assertEqual(value(self.job, "pages", 6), "write")
        self.assertEqual(value(self.job, "id-token", 6), "write")
        for name, block in self.jobs.items():
            if name != "pages":
                self.assertNotIn("pages: write", block, name)

    def test_every_action_in_the_workflow_is_pinned(self) -> None:
        uses = re.findall(r"^\s+(?:- )?uses: *(\S+)", self.text, flags=re.M)
        self.assertGreaterEqual(len(uses), 4)
        for ref in uses:
            self.assertRegex(ref, PINNED)

    def test_artifact_is_the_web_folder_alone(self) -> None:
        self.assertEqual(len(re.findall(r"uses: actions/upload-pages-artifact@", self.job)), 1)
        self.assertEqual(len(re.findall(r"uses: actions/deploy-pages@", self.job)), 1)
        upload = self.job.split("actions/upload-pages-artifact@", 1)[1].split("\n      - ", 1)[0]
        self.assertEqual(value(upload, "path", 10), "web")
        self.assertTrue((ROOT / "web" / "index.html").is_file())


if __name__ == "__main__":
    unittest.main()
