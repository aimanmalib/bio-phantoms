#!/usr/bin/env python3
"""Turn docs/submission/SUBMISSION.md into a copy-and-paste page for the submission form.

    python3 tools/form_page.py --check            # fields, order and length limits only
    python3 tools/form_page.py --out PAGE.html    # the same checks, then write the page
    python3 tools/form_page.py --out PAGE.html --private DETAILS.toml   # also fill the personal fields

Each "## " heading of SUBMISSION.md is one form field. The labels, their order, the length limits and
the page text come from config/form_page.toml. Fields that are not in SUBMISSION.md are either fixed in
the config or personal (name, e-mail, Discord): those come from a TOML file outside the repo, and are
left empty with a warning on the page when the file or the key is missing. The page is one self-contained HTML file: no storage,
no script other than the copy buttons (document.execCommand, which also works from a file:// URL).
"""
import argparse
import html
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = "config/form_page.toml"
HEADING_RE = re.compile(r"^## (.+)$", re.M)


def load_config(root: Path = ROOT) -> dict:
    with open(root / CONFIG, "rb") as fh:
        return tomllib.load(fh)


def sections(md: str) -> list:
    """[(heading, body)] for every "## " heading, in file order."""
    parts = HEADING_RE.split(md)
    return [(parts[i].strip(), parts[i + 1].strip()) for i in range(1, len(parts), 2)]


def unwrap(body: str, wrap_min: int) -> str:
    """Join hard-wrapped lines: a line of at least wrap_min characters continues on the next one.
    Shorter lines (commands, the last line of a paragraph) keep their line break."""
    out = []
    for line in body.splitlines():
        t = line.strip()
        if out and out[-1] and t and len(out[-1].rsplit("\n", 1)[-1]) >= wrap_min:
            out[-1] += " " + t
        elif out and out[-1] and t:
            out[-1] += "\n" + t
        else:
            out.append(t)
    return "\n".join(out)


def measure(text: str) -> tuple:
    return len(text), len(text.split())


def source(f: dict) -> str:
    return f.get("from", "submission")


def field_text(f: dict, found: dict, private: dict, wrap_min: int) -> str:
    kind = source(f)
    if kind == "fixed":
        return f["value"]
    if kind == "private":
        return str(private.get(f["key"], "")).strip()
    return unwrap(found.get(f["label"], ""), wrap_min)


def form_fields(cfg: dict, md: str, private: dict | None = None) -> list:
    """[(field config, pasted text)] for the configured fields, in config order."""
    found = dict(sections(md))
    return [(f, field_text(f, found, private or {}, cfg["wrap_min"])) for f in cfg["field"]]


def problems(cfg: dict, md: str) -> list:
    """Checks on the SUBMISSION.md fields; fixed and personal fields are not in that file."""
    msgs = []
    heads = [h for h, _ in sections(md)]
    labels = [f["label"] for f in cfg["field"] if source(f) == "submission"]
    missing = [label for label in labels if label not in heads]
    msgs += ["missing field: %s" % label for label in missing]
    present = [h for h in heads if h in labels]
    if not missing and present != labels:
        msgs.append("fields out of order: %s" % ", ".join(present))
    for f, text in form_fields(cfg, md):
        if source(f) != "submission" or f["label"] in missing:
            continue
        n_chars, n_words = measure(text)
        if not text:
            msgs.append("%s: empty" % f["label"])
        if "max_chars" in f and n_chars > f["max_chars"]:
            msgs.append("%s: %d characters, limit %d" % (f["label"], n_chars, f["max_chars"]))
        if "max_words" in f and n_words > f["max_words"]:
            msgs.append("%s: %d words, limit %d" % (f["label"], n_words, f["max_words"]))
        if "min_words" in f and n_words < f["min_words"]:
            msgs.append("%s: %d words, at least %d" % (f["label"], n_words, f["min_words"]))
    return msgs


def meter(f: dict, text: str, p: dict) -> str:
    """Count line: the measure the form limits (characters or words) with its limit, else both counts."""
    n_chars, n_words = measure(text)
    if "max_chars" in f:
        used, unit, lo, hi = n_chars, p["chars"], 0, f["max_chars"]
    elif "max_words" in f:
        used, unit, lo, hi = n_words, p["words"], f.get("min_words", 0), f["max_words"]
    else:
        return '<p class="count">%s %s · %s %s</p>' % (f"{n_chars:,}", p["chars"], f"{n_words:,}", p["words"])
    span = "%s–%s" % (f"{lo:,}", f"{hi:,}") if lo else f"{hi:,}"
    state = p["over"] if used > hi else p["under"] if used < lo else ""
    pct = min(100, round(100 * used / hi))
    band = round(100 * lo / hi)
    return (f'<div class="limit{" bad" if state else ""}"><p class="count">{used:,} {unit} · {p["limit"]} {span}'
            f'{" · " + state if state else ""}</p><div class="bar" aria-hidden="true" style="--used:{pct}%;--band:{band}%">'
            '<span></span></div></div>')


def note(f: dict, p: dict) -> str:
    """The line under an empty field: left blank on purpose, or a personal detail not yet confirmed."""
    missing = source(f) == "private"
    return '<p class="count%s">%s</p>' % (" bad" if missing else "", html.escape(p["missing" if missing else "blank"]))


def field_html(n: int, f: dict, text: str, p: dict) -> str:
    fid = "f%d" % n
    rows = max(1, min(30, text.count("\n") + 1 + len(text) // 95))
    copy = f.get("copy", True) and bool(text)
    button = (f'<button type="button" data-for="{fid}">{html.escape(p["copy"])}</button>' if copy else "")
    status = meter(f, text, p) if text else note(f, p)
    return f"""<section class="field" aria-labelledby="{fid}-l">
<div class="label"><h2 id="{fid}-l">{html.escape(f["label"])}</h2><p>{html.escape(f["hint"])}</p></div>
<div class="value"><textarea id="{fid}" rows="{rows}" readonly aria-labelledby="{fid}-l">{html.escape(text)}</textarea>
<div class="act">{button}{status}</div></div></section>"""


CSS = """
:root{--paper:#fffcf6;--ink:#181818;--rule:#e3e1db;--soft:#ffdfd4;--accent:#ff2f00;--muted:#56534d;
--sans:Figtree,system-ui,sans-serif;--mono:"Geist Mono",ui-monospace,monospace;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--paper:#0b1010;--ink:#fafafa;--rule:#282c2c;--soft:#2d140e;--muted:#a9aeae}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%;background:var(--paper)}
body{margin:0;color:var(--ink);font:400 1rem/1.55 var(--sans)}
::selection{background:var(--accent);color:#181818}
main{max-width:1280px;margin:0 auto;padding:40px 24px 80px}
header{display:flex;gap:16px;align-items:center;margin-bottom:40px}
header svg{width:48px;height:48px;flex:none}header p{margin:0;font-weight:600;font-size:1.05rem}
h1{font-weight:800;font-size:clamp(2.25rem,7vw,4.5rem);line-height:1.02;letter-spacing:-.03em;margin:0 0 16px;max-width:14ch;text-wrap:balance}
.lead{font-size:1.1rem;max-width:60ch;margin:0 0 32px}
ol.steps{margin:0 0 64px;padding:0 0 0 1.4em;max-width:68ch}ol.steps li{margin:8px 0;padding-left:4px}
ol.steps li::marker{font:500 .9rem var(--mono);color:var(--accent)}
.field{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;padding:32px 0;border-top:1px solid var(--rule)}
@media (min-width:860px){.field{grid-template-columns:minmax(0,22rem) minmax(0,1fr);gap:48px}}
.label h2{font-size:1.375rem;line-height:1.25;font-weight:600;margin:0 0 8px;letter-spacing:-.01em}
.label p{margin:0;color:var(--muted);max-width:40ch}
textarea{display:block;width:100%;max-width:100%;margin:0;padding:12px 14px;border:1px solid var(--rule);border-radius:4px;
font:400 1rem/1.55 var(--sans);color:var(--ink);background:transparent;resize:vertical;caret-color:var(--accent)}
textarea:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.act{display:flex;flex-wrap:wrap;gap:16px;align-items:center;margin-top:12px}
button{font:600 1rem var(--sans);color:#181818;background:var(--accent);border:0;border-radius:4px;padding:10px 22px;min-height:44px;cursor:pointer}
button:hover{filter:brightness(1.08)}button.done{background:var(--soft);color:var(--ink)}
.limit{flex:1;min-width:12rem}.count{margin:0;font:500 .8rem/1.4 var(--mono);color:var(--muted)}
.limit .count{margin-bottom:6px}.bad .count,.count.bad{color:var(--accent)}
.bar{position:relative;height:4px;background:var(--rule);max-width:20rem}
.bar::before{content:"";position:absolute;inset:0 0 0 var(--band);background:var(--soft)}
.bar span{position:absolute;left:0;top:0;bottom:0;width:var(--used);background:var(--ink)}
.bad .bar span{background:var(--accent)}
footer{border-top:1px solid var(--rule);padding-top:24px;color:var(--muted);font-size:.875rem}
@media (prefers-reduced-motion:no-preference){button{transition:background-color .2s ease-out}}
"""

JS = """
document.querySelectorAll('button[data-for]').forEach(function(b){
  var label=b.textContent;
  b.addEventListener('click',function(){
    var t=document.getElementById(b.dataset.for);t.focus();t.select();
    try{t.setSelectionRange(0,t.value.length)}catch(e){}
    var ok=false;try{ok=document.execCommand('copy')}catch(e){}
    b.textContent=ok?COPIED:FAILED;b.classList.add('done');
    setTimeout(function(){b.textContent=label;b.classList.remove('done')},2500);
  });
});
"""


def logo_svg(svg: str) -> str:
    """The repo logo, inline and decorative (the page title names the project)."""
    svg = re.sub(r"<title>.*?</title>", "", svg, flags=re.S)
    return re.sub(r'role="img" aria-label="[^"]*"', 'aria-hidden="true" focusable="false"', svg, count=1)


def render(cfg: dict, md: str, svg: str, private: dict | None = None) -> str:
    p = cfg["page"]
    body = "\n".join(field_html(n, f, t, p) for n, (f, t) in enumerate(form_fields(cfg, md, private)))
    steps = "".join("<li>%s</li>" % html.escape(s) for s in p["steps"])
    js = JS.replace("COPIED", repr(p["copied"])).replace("FAILED", repr(p["copy_failed"]))
    return f"""<!doctype html>
<html lang="{cfg["lang"]}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(p["title"])}</title>
<link rel="stylesheet" href="{html.escape(cfg["fonts_css"])}"><style>{CSS}</style></head><body><main>
<header>{logo_svg(svg)}<p>{html.escape(p["brand"])}</p></header>
<h1>{html.escape(p["heading"])}</h1><p class="lead">{html.escape(p["lead"])}</p>
<ol class="steps">{steps}</ol>
{body}
<footer>{html.escape(p["footer"])}</footer>
</main><script>{js}</script></body></html>
"""


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, help="write the page here")
    ap.add_argument("--check", action="store_true", help="check the fields only")
    ap.add_argument("--private", type=Path, help="TOML file with the personal fields (kept outside the repo)")
    args = ap.parse_args(argv)
    private = {}
    if args.private:
        with open(args.private, "rb") as fh:
            private = tomllib.load(fh)
    cfg = load_config()
    md = (ROOT / cfg["source"]).read_text(encoding="utf-8")
    bad = problems(cfg, md)
    for msg in bad:
        print("form_page: " + msg, file=sys.stderr)
    if bad:
        return 1
    if args.out:
        args.out.write_text(render(cfg, md, (ROOT / cfg["logo"]).read_text(encoding="utf-8"), private), encoding="utf-8")
        print(args.out)
    elif not args.check:
        ap.error("give --out PAGE.html or --check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
