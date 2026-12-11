#!/usr/bin/env python3
"""Screenshots and layout checks for the browser checker (web/).

Serves a copy of web/ on a local port, opens it in WebKit (iPhone 13), in
WebKit at 320 px wide and in Chromium at 1440 px, presses "Load example",
switches the language, and writes one PNG per view plus report.json:

    python3 tools/web_shot.py --web web --out build/web-shot

Each view records scrollWidth and clientWidth of the page (no sideways
scroll means scrollWidth <= clientWidth), the summary line, and the number
of rows. Exit status 0 when every view loads, shows the field 30 / x30 row
of the example, has no sideways scroll and no
cell content outside its row, and the example text follows the language; 1 otherwise. Needs Playwright
with its WebKit and Chromium browsers.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import sys
import threading
from pathlib import Path

VIEWS = [
    {"name": "iphone13-webkit", "browser": "webkit", "device": "iPhone 13"},
    {"name": "w320-webkit", "browser": "webkit", "viewport": {"width": 320, "height": 760}, "mobile": True},
    {"name": "w1440-chromium", "browser": "chromium", "viewport": {"width": 1440, "height": 1000}},
]


def serve(root: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # noqa: D102 - keep the output to the report lines
            pass

    handler = functools.partial(Quiet, directory=str(root))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def widths(page) -> dict:
    """Page widths, and the number of row cells whose content sticks out of the row."""
    return page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth,"
        " clientWidth: document.documentElement.clientWidth,"
        " outside: [...document.querySelectorAll('#rows td > span, #rows .badge')].filter((s) =>"
        " s.getBoundingClientRect().right > s.closest('tr').getBoundingClientRect().right + 0.5).length})")


def shoot(p, view: dict, url: str, out: Path) -> dict:
    browser = getattr(p, view["browser"]).launch()
    if "device" in view:
        ctx = browser.new_context(**p.devices[view["device"]])
    else:
        ctx = browser.new_context(viewport=view["viewport"], is_mobile=view.get("mobile", False),
                                  has_touch=view.get("mobile", False))
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "?lang=en")
    page.wait_for_selector("body.ready")
    page.click("#example")
    page.wait_for_selector("#rows tr")
    rec = {"view": view["name"], "steps": {}}
    en = widths(page)
    rows = page.locator("#rows tr")
    rec["rows"] = rows.count()
    rec["summary"] = page.inner_text("#summary")
    rec["field30"] = page.locator("#rows td", has_text="[19:15] = 30").count() > 0 and \
        page.locator("#rows td", has_text="x30").count() > 0
    page.screenshot(path=str(out / f"{view['name']}-en.png"), full_page=True)
    rec["steps"]["en"] = en
    page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
    page.click("[data-lang=ms]")
    page.wait_for_function("() => document.documentElement.lang === 'ms'")
    rec["steps"]["ms"] = widths(page)
    rec["summary_ms"] = page.inner_text("#summary")
    rec["example_follows_language"] = page.input_value("#input").startswith(
        page.evaluate("() => fetch('strings.json').then((r) => r.json()).then((s) => s.languages.ms.example_text)"))
    page.screenshot(path=str(out / f"{view['name']}-ms.png"), full_page=True)
    rec["errors"] = errors
    rec["ok"] = (not errors and rec["field30"] and rec["example_follows_language"]
                 and all(s["scrollWidth"] <= s["clientWidth"] and s["outside"] == 0 for s in rec["steps"].values()))
    browser.close()
    return rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--web", type=Path, default=Path("web"))
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    from playwright.sync_api import sync_playwright

    args.out.mkdir(parents=True, exist_ok=True)
    httpd, port = serve(args.web.resolve())
    try:
        with sync_playwright() as p:
            report = [shoot(p, v, f"http://127.0.0.1:{port}/index.html", args.out) for v in VIEWS]
    finally:
        httpd.shutdown()
    (args.out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    for r in report:
        print(r["view"], "ok" if r["ok"] else "FAIL", r["rows"], "rows", r["steps"], r["errors"] or "")
    return 0 if all(r["ok"] for r in report) else 1


if __name__ == "__main__":
    sys.exit(main())
