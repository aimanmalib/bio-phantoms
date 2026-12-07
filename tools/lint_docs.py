#!/usr/bin/env python3
"""Documentation lint for bio-phantoms (`make lint`).

Checks, with settings from config/lint.toml:

1. The root README names the event and has each heading in `headings`.
2. Every number in the prose of the README and docs/METHOD.md
   (`number_docs`) also appears in docs/MEASURED.md (or in the allow
   list), so each published figure has a source.
3. No "(TBD-" placeholder in README.md or docs/ after the freeze date.
4. No tracked text file matches a forbidden pattern or contains a word from
   the internal word list.

Exit status: 0 clean, 1 problems found, 2 usage or configuration error.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

# A number not glued to a preceding identifier: "49,152" and "1.5" count,
# "rs1", "x20", "M1", "Apache-2.0" and "sha256" do not.
NUMBER_RE = re.compile(r"(?<![\w.\-/#])\d+(?:,\d{3})*(?:\.\d+)?")
FENCE_RE = re.compile(r"^```.*?^```", re.M | re.S)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
LINK_TARGET_RE = re.compile(r"\]\([^)]*\)")
URL_RE = re.compile(r"https?://\S+")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
# An HTML tag with its attributes (image sizes, colours in badge links); the text between tags is kept.
HTML_TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")


def load_config(root: Path, path: Path) -> dict:
    with open(root / path, "rb") as fh:
        cfg = tomllib.load(fh)
    words_path = root / cfg["internal_words_file"]
    words = []
    for line in words_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            words.append(line)
    cfg["internal_words"] = words
    return cfg


def prose(text: str) -> str:
    """Markdown with code, link targets, URLs, comments and HTML tags removed."""
    for rx in (FENCE_RE, COMMENT_RE, HTML_TAG_RE, INLINE_CODE_RE, LINK_TARGET_RE, URL_RE):
        text = rx.sub(" ", text)
    return text


def numbers(text: str) -> list[str]:
    return [m.group(0).replace(",", "") for m in NUMBER_RE.finditer(text)]


def check_readme(root: Path, cfg: dict) -> list[str]:
    readme = root / cfg["readme"]
    if not readme.is_file():
        return [f"{cfg['readme']}: missing"]
    text = readme.read_text(encoding="utf-8")
    out = []
    if cfg["event_name"] not in text:
        out.append(f"{cfg['readme']}: event name {cfg['event_name']!r} not found")
    lines = text.splitlines()
    for heading in cfg["headings"]:
        if heading not in lines:
            out.append(f"{cfg['readme']}: heading {heading!r} not found")
    return out


def check_numbers(root: Path, cfg: dict) -> list[str]:
    """Every number in the prose of each `number_docs` file is in MEASURED.md."""
    measured_path = root / cfg["measured"]
    measured = set()
    if measured_path.is_file():
        measured = set(numbers(measured_path.read_text(encoding="utf-8")))
    allowed = {str(n).replace(",", "") for n in cfg.get("allowed_numbers", [])}
    out = []
    for rel in cfg["number_docs"]:
        path = root / rel
        if not path.is_file():
            continue  # a missing README is reported by check_readme
        body = prose(path.read_text(encoding="utf-8"))
        for phrase in cfg.get("allowed_phrases", []):
            body = body.replace(phrase, " ")
        for pattern in cfg.get("allowed_name_patterns", []):
            body = re.sub(pattern, " ", body)
        for n in dict.fromkeys(numbers(body)):
            if n not in measured and n not in allowed:
                out.append(f"{rel}: number {n} has no row in {cfg['measured']}")
    return out


def check_tbd(root: Path, cfg: dict, files: list[str], now: dt.datetime) -> list[str]:
    if now < dt.datetime.fromisoformat(cfg["tbd_forbidden_after"]):
        return []
    out = []
    for f in files:
        if f == cfg["readme"] or (f.startswith("docs/") and f.endswith(".md")):
            text = read_text(root / f)
            if text is not None and cfg["tbd_marker"] in text:
                out.append(f"{f}: placeholder {cfg['tbd_marker']!r} after freeze")
    return out


def read_text(path: Path) -> str | None:
    """File contents as text, or None for binary or unreadable files."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def text_rules(cfg: dict) -> list[re.Pattern]:
    """Forbidden patterns plus the internal words, as compiled expressions."""
    patterns = [re.compile(p) for p in cfg["forbidden_patterns"]]
    words = [re.compile(rf"\b{re.escape(w)}\b", re.I) for w in cfg["internal_words"]]
    return patterns + words


def skipped(cfg: dict, path: str) -> bool:
    """True for paths the text checks leave out (config/lint.toml)."""
    prefixes = tuple(cfg.get("skip_prefixes", []))
    return path in set(cfg.get("skip_files", [])) or bool(prefixes and path.startswith(prefixes))


def find_forbidden(text: str, rules: list[re.Pattern]) -> list[tuple[int, str]]:
    """(line number, matched text) for every rule hit in `text`."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for rx in rules:
            m = rx.search(line)
            if m:
                out.append((lineno, m.group(0)))
    return out


def check_text(root: Path, cfg: dict, files: list[str]) -> list[str]:
    rules = text_rules(cfg)
    out = []
    for f in files:
        if skipped(cfg, f):
            continue
        text = read_text(root / f)
        if text is None:
            continue
        out += [f"{f}:{n}: forbidden text {m!r}" for n, m in find_forbidden(text, rules)]
    return out


def listed_files(root: Path) -> list[str]:
    """Tracked and new (not ignored) files, as git sees them in `root`."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    res = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True, capture_output=True, env=env,
    )
    names = [n for n in res.stdout.decode("utf-8").split("\0") if n]
    return sorted(n for n in set(names) if (root / n).is_file())


def lint(root: Path, cfg: dict, files: list[str], now: dt.datetime) -> list[str]:
    return check_readme(root, cfg) + check_numbers(root, cfg) + check_tbd(root, cfg, files, now) + check_text(root, cfg, files)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--config", type=Path, default=Path("config/lint.toml"))
    ap.add_argument("--now", help="ISO time to use instead of the clock (tests)")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.root, args.config)
        now = dt.datetime.fromisoformat(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
        files = listed_files(args.root)
    except (OSError, KeyError, ValueError, tomllib.TOMLDecodeError, subprocess.CalledProcessError) as exc:
        print(f"lint_docs: configuration error: {exc}", file=sys.stderr)
        return 2
    problems = lint(args.root, cfg, files, now)
    for p in problems:
        print(p)
    print(f"lint_docs: {len(files)} files, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
