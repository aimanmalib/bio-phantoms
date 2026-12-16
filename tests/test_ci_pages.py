"""Tests for the Pages job in .github/workflows/ci.yml (ADR 0030).

The browser checker in web/ is published with GitHub Pages once the
repository is public. These tests check the shape of that job: it waits for
the check job, it is skipped on a private repository and off main, it asks
for the Pages permissions only at job level, every action is pinned to a
commit, and the artifact is the web/ folder alone. A manual run publishes
the page once the repository is public, and the page names an icon and a
link preview (ADR 0041). They read the YAML and HTML text with the standard
library (no YAML package) and need no network.
"""
from __future__ import annotations

import re
import tomllib
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
PINNED = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
PAGE = ROOT / "web" / "index.html"
MAKEFILE = ROOT / "Makefile"
SOCIAL = ROOT / "config" / "social.toml"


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
        self.assertIn("github.event_name == 'workflow_dispatch'", cond)

    def test_a_manual_run_is_possible(self) -> None:
        on = self.text.split("\non:\n", 1)[1].split("\n\n", 1)[0]
        self.assertRegex(on, r"(?m)^  workflow_dispatch:")
        self.assertRegex(on, r"(?m)^  push:")

    def test_images_are_copied_in_before_the_upload(self) -> None:
        copy = self.job.find("run: make web-assets")
        upload = self.job.find("uses: actions/upload-pages-artifact@")
        self.assertGreater(copy, 0, "pages job does not run make web-assets")
        self.assertLess(copy, upload)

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
        # The first deploy may fail while GitHub does not list the artifact yet;
        # the second runs only then, and its result decides the job.
        deploys = re.findall(r"uses: (actions/deploy-pages@\S+)", self.job)
        self.assertEqual(len(deploys), 2)
        self.assertEqual(len(set(deploys)), 1, "both tries use the same pinned action")
        first, again = self.job.split("id: deploy\n", 1)[1].split("id: deploy_again\n", 1)
        self.assertIn("continue-on-error: true", first)
        self.assertNotIn("continue-on-error", again)
        self.assertIn("if: steps.deploy.outcome == 'failure'\n", again)
        upload = self.job.split("actions/upload-pages-artifact@", 1)[1].split("\n      - ", 1)[0]
        self.assertEqual(value(upload, "path", 10), "web")
        self.assertTrue((ROOT / "web" / "index.html").is_file())


def web_assets() -> dict[str, str]:
    """WEB_ASSETS in the Makefile: name in web/ -> source file."""
    m = re.search(r"^WEB_ASSETS := (.+)$", MAKEFILE.read_text(encoding="utf-8"), flags=re.M)
    assert m, "Makefile has no WEB_ASSETS"
    pairs = [item.split("=", 1) for item in m.group(1).split()]
    return {dest: src for src, dest in pairs}


class Head(HTMLParser):
    """The <title>, <meta> and <link rel> values of a page."""

    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.links: dict[str, str] = {}
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "meta" and ("property" in a or "name" in a):
            self.meta[a.get("property") or a["name"]] = a.get("content", "")
        elif tag == "link" and "rel" in a:
            self.links[a["rel"]] = a.get("href", "")
        self._in_title = tag == "title"

    def handle_endtag(self, tag: str) -> None:
        self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data


class PagePreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.head = Head()
        cls.head.feed(PAGE.read_text(encoding="utf-8"))
        cls.assets = web_assets()

    def test_every_copied_image_has_a_tracked_source(self) -> None:
        self.assertGreaterEqual(len(self.assets), 2)
        for dest, src in self.assets.items():
            self.assertTrue((ROOT / src).is_file(), src)
            self.assertEqual(Path(dest).name, dest)

    def test_icon_is_a_copied_image(self) -> None:
        self.assertIn(self.head.links.get("icon"), self.assets)

    def test_preview_text_repeats_the_page(self) -> None:
        meta = self.head.meta
        self.assertEqual(meta.get("og:title"), self.head.title.strip())
        self.assertEqual(meta.get("og:description"), meta.get("description"))
        self.assertTrue(meta.get("description"))
        self.assertEqual(meta.get("og:type"), "website")
        self.assertEqual(meta.get("twitter:card"), "summary_large_image")

    def test_preview_image_is_the_card_at_an_absolute_url(self) -> None:
        meta = self.head.meta
        base = meta.get("og:url", "")
        self.assertRegex(base, r"^https://[\w.-]+\.github\.io/[\w.-]+/$")
        image = meta.get("og:image", "")
        self.assertTrue(image.startswith(base), image)
        name = image[len(base):]
        self.assertIn(name, self.assets)
        cfg = tomllib.loads(SOCIAL.read_text(encoding="utf-8"))
        self.assertEqual(self.assets[name], cfg["out"])
        self.assertEqual(meta.get("og:image:width"), str(cfg["width"]))
        self.assertEqual(meta.get("og:image:height"), str(cfg["height"]))
        self.assertLessEqual((ROOT / cfg["out"]).stat().st_size, cfg["max_bytes"])

    def test_page_is_not_hidden_from_search(self) -> None:
        self.assertNotIn("robots", self.head.meta)


if __name__ == "__main__":
    unittest.main()
