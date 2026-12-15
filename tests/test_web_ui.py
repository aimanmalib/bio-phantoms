"""Tests for the browser checker page (web/index.html, web/app.js, web/view.js,
web/strings.json; ADR 0030).

The page text lives in strings.json in English and Malay; these tests check
that both languages have the same keys, that every key the page names exists,
that the page loads nothing from another site and keeps nothing in storage,
and (under node) that the built-in example lists the field 30 / x30 word as
missed by the official check. node is required, as for the parity test.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT / "tools"))
import lint_docs  # noqa: E402

LANDING = ("hero_", "how_", "proof_", "faq_")

VIEW_RUN = """
const dir = process.argv[1];
const S = JSON.parse(require("fs").readFileSync(dir + "/strings.json", "utf8"));
(async () => {
  const c = await import(dir + "/bio_check.js");
  const v = await import(dir + "/view.js");
  const out = {};
  for (const [code, lang] of Object.entries(S.languages)) {
    const rows = v.viewRows(c.checkText(lang.example_text), lang, c.TABLES);
    out[code] = {rows, summary: v.summarize(rows), mechanisms: Object.keys(c.TABLES.mechanisms),
                 registers: Object.fromEntries(Object.entries(c.TABLES.registers).map(([n, r]) => [n, r.name])),
                 regNames: Object.fromEntries(Object.keys(c.TABLES.registers).map((n) => [n, v.registerName(Number(n), lang, c.TABLES)]))};
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


def node() -> str:
    path = shutil.which("node")
    if not path:
        raise AssertionError("node is required for the browser checker tests (they are not skipped)")
    return path


def strings() -> dict:
    return json.loads((WEB / "strings.json").read_text())


def run_view(web: Path = WEB) -> dict:
    out = subprocess.run([node(), "-e", VIEW_RUN, str(web)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


class StringsTest(unittest.TestCase):
    def test_languages_have_the_same_keys(self):
        langs = strings()["languages"]
        self.assertEqual(set(langs), {"en", "ms"})
        self.assertEqual(set(langs["en"]), set(langs["ms"]))

    def test_every_key_the_page_names_exists(self):
        html = (WEB / "index.html").read_text()
        keys = set(re.findall(r'data-i18n(?:-aria|-alt)?="([a-z0-9_]+)"', html))
        app = (WEB / "app.js").read_text()
        keys |= set(re.findall(r"lang\.([a-z_]+)", app)) - {"mechanisms"}
        keys |= {f"official_{s}" for s in ("reports", "misses", "none")}
        self.assertTrue(keys)
        for code, lang in strings()["languages"].items():
            self.assertEqual(sorted(keys - set(lang)), [], code)

    def test_default_language_exists(self):
        s = strings()
        self.assertIn(s["settings"]["default_language"], s["languages"])
        self.assertGreater(s["settings"]["max_rows"], 0)


class PageTest(unittest.TestCase):
    def test_no_other_site_is_loaded(self):
        html = (WEB / "index.html").read_text()
        for attr in re.findall(r'(?:src|href)="([^"]*)"', html):
            self.assertFalse(re.match(r"(https?:)?//", attr), attr)
        self.assertIn("default-src 'self'", html)

    def test_no_storage_and_no_lookbehind(self):
        for f in WEB.glob("*.js"):
            text = f.read_text()
            for word in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
                self.assertNotIn(word, text, f.name)
            # Safari before 16.4 rejects regular expression lookbehind.
            self.assertNotRegex(text, r"\(\?<[=!]", f.name)


class ViewTest(unittest.TestCase):
    def test_example_shows_the_missed_field_30_word(self):
        out = run_view()
        for code in ("en", "ms"):
            rows = out[code]["rows"]
            r30 = [r for r in rows if any(p["reg"] == "x30" for p in r["phantoms"])]
            self.assertEqual(len(r30), 1, code)
            self.assertEqual(r30[0]["word"], "0x00ff05b7")
            self.assertEqual(r30[0]["phantoms"][0]["field"], "[19:15] = 30")
            self.assertEqual(r30[0]["official"], "misses")
            self.assertEqual(out[code]["summary"], {"words": 4, "hit": 3, "reports": 1, "misses": 2})

    def test_malay_has_a_title_for_every_mechanism(self):
        out = run_view()
        ms = strings()["languages"]["ms"]["mechanisms"]
        self.assertEqual(sorted(set(out["ms"]["mechanisms"]) - set(ms)), [])
        titles = {p["mechanism"] for r in out["ms"]["rows"] for p in r["phantoms"]}
        self.assertTrue(titles <= set(ms.values()), titles)

    def test_malay_has_a_name_for_every_register(self):
        out = run_view()
        ms = strings()["languages"]["ms"]["registers"]
        english = set(out["en"]["registers"].values())
        self.assertEqual(sorted(set(out["ms"]["registers"]) - set(ms)), [])
        self.assertEqual(out["en"]["regNames"], out["en"]["registers"])
        self.assertFalse(set(out["ms"]["regNames"].values()) & english, out["ms"]["regNames"])
        names = {p["regName"] for r in out["ms"]["rows"] for p in r["phantoms"]}
        self.assertTrue(names, "the example has no register rows")
        self.assertFalse(names & english, names)
        self.assertTrue(names <= set(ms.values()), names)


class LandingTest(unittest.TestCase):
    """The landing part of the page (finding, steps, evidence, questions) states only measured numbers."""

    def landing(self, code: str) -> dict:
        return {k: v for k, v in strings()["languages"][code].items() if k.startswith(LANDING)}

    def test_every_number_has_a_measured_row(self):
        measured = set(lint_docs.numbers((ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8")))
        for k, v in self.landing("en").items():
            self.assertEqual([n for n in lint_docs.numbers(v) if n not in measured], [], k)

    def test_malay_states_the_same_numbers(self):
        en, ms = self.landing("en"), self.landing("ms")
        for k in en:
            self.assertEqual(lint_docs.numbers(ms[k]), lint_docs.numbers(en[k]), k)

    def test_counts_are_the_readme_and_board_page(self):
        en = self.landing("en")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"gives {en['proof_tests_n']} tests passing", readme)
        boards = (ROOT / "docs" / "BIO-BOARDS.md").read_text(encoding="utf-8")
        match, differ = re.search(r'(\d+) "matches the published RTL", (\d+) "differs from the published RTL"', boards).groups()
        self.assertEqual(lint_docs.numbers(en["proof_boards_n"]), [match, differ])

    def test_video_is_the_readme_video(self):
        st = strings()["settings"]
        head = "\n".join((ROOT / "README.md").read_text(encoding="utf-8").splitlines()[:12])
        self.assertIn(f'href="{st["video_url"]}">▶ Video, {st["video_seconds"]} s', head)
        self.assertTrue(st["kit_url"].startswith(st["repo_url"] + "#"))
        anchor = st["kit_url"].split("#", 1)[1]
        self.assertIn("## " + anchor.replace("-", " "), (ROOT / "README.md").read_text(encoding="utf-8").lower())

    def test_thumbnail_is_small_and_local(self):
        self.assertLessEqual((WEB / "video.png").stat().st_size, 150_000)
        self.assertIn('src="video.png"', (WEB / "index.html").read_text())


class StyleTest(unittest.TestCase):
    def test_hover_only_for_pointers_that_hover(self):
        css = (WEB / "style.css").read_text()
        blocks = re.findall(r"@media \(hover: hover\) \{(.*?)\n\}", css, re.S)
        outside = css
        for b in blocks:
            outside = outside.replace(b, "")
        self.assertTrue(blocks)
        self.assertNotIn(":hover", outside)

    def test_no_blur_filters(self):
        css = (WEB / "style.css").read_text()
        self.assertNotIn("backdrop-filter", css)
        self.assertNotRegex(css, r"filter:\s*blur")


if __name__ == "__main__":
    unittest.main()
