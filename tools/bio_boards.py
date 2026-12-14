#!/usr/bin/env python3
"""Write docs/BIO-BOARDS.md from config/bio_boards.toml (ADR 0045).

Sets public board records of other teams that ran a BIO program on a Dabao
against the BIO maps of this repository: the FIFO sweep and the hackathon scan
of the same repository. Their board, their log; nothing of theirs is built or
run, and no board of ours is involved. Each row links one file at a pinned
commit, quotes at most two of its lines and gives one of three verdicts.

Usage:
    tools/bio_boards.py            write the page
    tools/bio_boards.py --check    exit 1 when a row breaks a rule or the page is stale
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEX40 = re.compile(r"[0-9a-f]{40}")
MAX_QUOTE_LINES = 2


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/bio_boards.toml").read_text())


def code(text: str) -> str:
    """One quoted line as a Markdown code span that keeps its backticks and the table intact."""
    text = text.replace("|", "\\|")
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def link(team: dict, row: dict) -> str:
    a, b = row["lines"]
    span = f"#L{a}" if a == b else f"#L{a}-L{b}"
    return f"https://github.com/{team['repo']}/blob/{team['commit']}/{row['file']}{span}"


def problems(cfg: dict) -> list[str]:
    """Every rule a row breaks: pinned commit, verdict set, quote length, RTL source."""
    bad = []
    teams = {t["id"]: t for t in cfg["team"]}
    verdicts = cfg["page"]["verdicts"]
    for t in cfg["team"]:
        if not HEX40.fullmatch(t["commit"]):
            bad.append(f"{t['id']}: commit {t['commit']!r} is not 40 hex digits")
    for i, r in enumerate(cfg["row"], 1):
        where = f"row {i} ({r['team']})"
        if r["team"] not in teams:
            bad.append(f"{where}: no [[team]] {r['team']!r}")
        if r["verdict"] not in verdicts:
            bad.append(f"{where}: verdict {r['verdict']!r} is not one of {verdicts}")
        if not 1 <= len(r["quote"]) <= MAX_QUOTE_LINES:
            bad.append(f"{where}: quote has {len(r['quote'])} lines (1 to {MAX_QUOTE_LINES})")
        a, b = r["lines"]
        if not 1 <= a <= b:
            bad.append(f"{where}: lines {a}-{b}")
        if r["rtl"] not in ("fifo", "scan", "none"):
            bad.append(f"{where}: rtl {r['rtl']!r}")
        if (r["rtl"] == "none") != (r["verdict"] == verdicts[2]):
            bad.append(f"{where}: rtl 'none' goes with {verdicts[2]!r} and only with it")
        if not r.get("why"):
            bad.append(f"{where}: no reason")
    return bad


def fifo_fact(root: Path) -> str:
    doc = json.loads((root / "results/fifo-classes.json").read_text())
    cases = sum(s["cases"] for s in doc["spaces"].values())
    unexplained = sum(s["classes"].get("mismatch_unexplained", 0) for s in doc["spaces"].values())
    return (f"a core read of an empty FIFO waits for the value, one writer at a time is stored in order "
            f"([FIFO map](FIFO-MAP.md): {cases:,} cases, {unexplained} unexplained)")


def scan_fact(root: Path, team: dict) -> str:
    """Programs, instructions and reported words of the team's repository in the hackathon scan."""
    sys.path.insert(0, str(root / "tools"))
    import hackathon_scan as hs
    result = json.loads((root / "results/hackathon-scan.json").read_text())
    repo = next(r for r in result["repos"] if r["url"].endswith("/" + team["repo"]))
    if repo["commit"] != team["commit"]:
        raise ValueError(f"{team['id']}: the scan read {repo['commit'][:12]}, this page {team['commit'][:12]}")
    official, patched = hs.load_checks(root)
    s = hs.summary(repo, hs.findings(result, official, patched))
    return (f"[hackathon scan](HACKATHON-SCAN.md) of the same commit: {s['distinct']} programs, "
            f"{s['instructions']} instructions; words the official check reports: {s['official']}, "
            f"the patched check: {s['patched']}")


def rtl_cell(root: Path, team: dict, row: dict) -> str:
    if row["rtl"] == "fifo":
        return fifo_fact(root)
    if row["rtl"] == "scan":
        return scan_fact(root, team)
    return "nothing to compare"


def table(root: Path, cfg: dict) -> str:
    teams = {t["id"]: t for t in cfg["team"]}
    out = ["| Team (their board) | What ran on the BIO | Their record | The published RTL (this repository) | Verdict |",
           "|---|---|---|---|---|"]
    for r in cfg["row"]:
        t = teams[r["team"]]
        quote = "<br>".join(code(q) for q in r["quote"])
        a, b = r["lines"]
        lines = f"L{a}" if a == b else f"L{a}–L{b}"
        out.append(f"| [{t['name']}](https://github.com/{t['repo']}) `{t['commit'][:12]}` | {r['feature']} | "
                   f"[`{r['file']}` {lines}]({link(t, r)}): {quote} | {rtl_cell(root, t, r)} | "
                   f"**{r['verdict']}**: {r['why']} |")
    return "\n".join(out)


def counts(cfg: dict) -> str:
    v = cfg["page"]["verdicts"]
    n = [sum(1 for r in cfg["row"] if r["verdict"] == x) for x in v]
    return (f"{len(cfg['row'])} rows from {len({r['team'] for r in cfg['row']})} repositories: "
            + ", ".join(f'{k} "{x}"' for k, x in zip(n, v)) + ".")


def render(cfg: dict, root: Path = ROOT) -> str:
    v = cfg["page"]["verdicts"]
    return "\n".join([
        "# BIO on other teams' boards, against the published RTL",
        "",
        "Generated by `tools/bio_boards.py` from `config/bio_boards.toml`; do not edit. `make bio-boards` writes",
        "this page, `make bio-boards-check` checks it. Method in [ADR 0045](decisions/0045-bio-boards.md).",
        "",
        "Their board, their log; we compare it to the published RTL. No board of ours is involved.",
        "",
        "Other teams of the event ran BIO programs on their Dabao boards and published what happened. Each row below",
        "links one of their files at a pinned commit, quotes at most two lines of it, names the part of the BIO it",
        "used and sets it against the part of this repository that models the same thing in the published RTL. The",
        f"verdict is one of three: \"{v[0]}\", \"{v[1]}\" or \"{v[2]}\". It says",
        "whether the record and the RTL model agree, not whether a project works; their projects are theirs to",
        "describe. Their files were read as data: nothing of theirs was built or run here.",
        "",
        counts(cfg),
        "",
        table(root, cfg),
        "",
        "The FIFO cell names what the RTL does with one writer and with an empty FIFO. The two hazards the [FIFO map](FIFO-MAP.md) lists (a write lost when two writers share a cycle, a",
        "ninth entry stored) are reached only by the access patterns it describes. The scan cell is the hackathon scan",
        "of the same repository at the same commit: a word either check reports is a place where the BIO core does",
        "more than the RISC-V instruction says.",
        "",
    ])


def run(check: bool, root: Path = ROOT) -> int:
    cfg = load_cfg(root)
    bad = problems(cfg)
    text = render(cfg, root)
    bad += [f"the page contains {w!r}" for w in cfg["page"]["banned"]
            if re.search(rf"\b{re.escape(w)}\b", text, re.I)]
    for b in bad:
        print(f"bio_boards: {b}", file=sys.stderr)
    path = root / cfg["page"]["out"]
    if check:
        stale = not path.exists() or path.read_text() != text
        if stale:
            print(f"bio_boards: {cfg['page']['out']} is stale; run make bio-boards", file=sys.stderr)
        return 1 if bad or stale else 0
    path.write_text(text)
    print(f"bio_boards: wrote {cfg['page']['out']} ({counts(cfg)})")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    return run(ap.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())
