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
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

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
        keys = set(re.findall(r'data-i18n(?:-aria)?="([a-z_]+)"', html))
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


if __name__ == "__main__":
    unittest.main()
