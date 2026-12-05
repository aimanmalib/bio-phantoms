#!/usr/bin/env python3
"""Scan the whole git history before the repository is made public.

`make lint` checks the files as they are now. Text removed from a file is
still readable in an older commit once the repository is public, so this
tool checks, over every ref:

1. every path any commit tracked, against `forbidden_paths`
   (config/history.toml: agent notes, planning files, local settings);
2. every text blob, with the forbidden patterns and the internal word list
   of config/lint.toml (the same rules and skip list as `make lint`);
3. every commit message, with the same rules, except the commits listed in
   `allowed_messages` with a reason.

Exit status: 0 clean, 1 problems found, 2 usage or configuration error.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_docs  # noqa: E402

MESSAGE_END = "\x01"


def git(root: Path, args: list[str], stdin: str | None = None) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    res = subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                         env=env, input=stdin.encode() if stdin is not None else None)
    return res.stdout.decode("utf-8", "replace")


def load_config(root: Path, path: Path) -> dict:
    with open(root / path, "rb") as fh:
        cfg = tomllib.load(fh)
    cfg["lint"] = lint_docs.load_config(root, Path(cfg["lint_config"]))
    return cfg


def tracked_blobs(root: Path) -> dict[str, list[str]]:
    """Blob id -> every path it was tracked under, over all refs."""
    paths: dict[str, set[str]] = {}
    for line in git(root, ["rev-list", "--objects", "--all"]).splitlines():
        sha, _, path = line.partition(" ")
        if path:
            paths.setdefault(sha, set()).add(path)
    check = git(root, ["cat-file", "--batch-check=%(objectname) %(objecttype)"],
                stdin="\n".join(paths))
    blobs = {sha for sha, kind in (ln.split() for ln in check.splitlines()) if kind == "blob"}
    return {sha: sorted(p) for sha, p in paths.items() if sha in blobs}


def bad_path(path: str, patterns: list[str]) -> str | None:
    name = path.rsplit("/", 1)[-1]
    for pat in patterns:
        if fnmatch.fnmatchcase(path, pat) or fnmatch.fnmatchcase(name, pat):
            return pat
    return None


def check_paths(blobs: dict[str, list[str]], cfg: dict) -> list[str]:
    seen = sorted({p for ps in blobs.values() for p in ps})
    out = []
    for p in seen:
        pat = bad_path(p, cfg["forbidden_paths"])
        if pat:
            out.append(f"path {p}: tracked in history (matches {pat!r})")
    return out


def blob_text(root: Path, sha: str, limit: int) -> str | None:
    size = int(git(root, ["cat-file", "-s", sha]).strip())
    if size > limit:
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    data = subprocess.run(["git", "-C", str(root), "cat-file", "blob", sha], check=True,
                          capture_output=True, env=env).stdout
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def check_blobs(root: Path, blobs: dict[str, list[str]], cfg: dict) -> tuple[list[str], int]:
    lint, rules = cfg["lint"], lint_docs.text_rules(cfg["lint"])
    out, scanned = [], 0
    for sha, paths in sorted(blobs.items()):
        shown = [p for p in paths if not lint_docs.skipped(lint, p)]
        if not shown:
            continue
        text = blob_text(root, sha, cfg["max_blob_bytes"])
        if text is None:
            continue
        scanned += 1
        out += [f"{shown[0]}@{sha[:10]}:{n}: forbidden text {m!r}"
                for n, m in lint_docs.find_forbidden(text, rules)]
    return out, scanned


def check_messages(root: Path, cfg: dict) -> tuple[list[str], int]:
    rules = lint_docs.text_rules(cfg["lint"])
    allowed = cfg.get("allowed_messages", {})
    log = git(root, ["log", "--all", f"--format=%H%n%B{MESSAGE_END}"])
    out, count = [], 0
    for entry in log.split(MESSAGE_END):
        entry = entry.strip("\n")
        if not entry:
            continue
        count += 1
        sha, _, body = entry.partition("\n")
        if sha in allowed:
            continue
        out += [f"commit {sha[:10]}: message line {n}: forbidden text {m!r}"
                for n, m in lint_docs.find_forbidden(body, rules)]
    return out, count


def scan(root: Path, cfg: dict) -> tuple[list[str], dict]:
    blobs = tracked_blobs(root)
    problems = check_paths(blobs, cfg)
    blob_problems, scanned = check_blobs(root, blobs, cfg)
    msg_problems, commits = check_messages(root, cfg)
    stats = {"commits": commits, "blobs": len(blobs), "text_blobs": scanned}
    return problems + blob_problems + msg_problems, stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--config", type=Path, default=Path("config/history.toml"))
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.root, args.config)
        problems, stats = scan(args.root, cfg)
    except (OSError, KeyError, ValueError, tomllib.TOMLDecodeError, subprocess.CalledProcessError) as exc:
        print(f"history_scan: error: {exc}", file=sys.stderr)
        return 2
    for p in problems:
        print(p)
    print(f"history_scan: {stats['commits']} commits, {stats['blobs']} blobs, "
          f"{stats['text_blobs']} text blobs scanned, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
