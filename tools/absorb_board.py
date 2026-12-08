#!/usr/bin/env python3
"""Turn board runs (silicon/results/*.json from silicon/replay.py) into the
rows and sentences the documents use.

Each file is checked against silicon/result.schema.json first; a file that
does not follow it is reported and skipped, never guessed at. The output is
JSON on stdout:

  rows         one docs/MEASURED.md table row per valid file (any status)
  tested_on    "Both" when at least one run finished, else "BIO simulator only"
  readme       the README sentence for the latest finished run, or null
  credit       the credit line for a volunteer's board, or null

`--board own` is the author's own Dabao; `--board volunteer --credit NAME`
is a board someone else ran, credited by the name they gave. With `--write`
the "Board runs" section of docs/MEASURED.md is rewritten from the files
(between the two marker comments; appended once when missing).

  python3 tools/absorb_board.py --board own
  python3 tools/absorb_board.py --board volunteer --credit "A. Name" --write
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCHEMA_FILE = REPO / "silicon" / "result.schema.json"
# Files in the same folder that are not replay runs: silicon/pin_demo.py
# records what a person saw on a header pin, not FIFO words.
OTHER_SCHEMAS = ("bio-phantoms.pin-demo.v1",)
BEGIN, END = "<!-- board-runs:begin -->", "<!-- board-runs:end -->"
HEADING = "## Board runs (`silicon/replay.py`, `tools/absorb_board.py`)"
TABLE_HEAD = "| Date (UTC) | Command | Result |\n|---|---|---|"
TYPES = {"string": str, "integer": int, "object": dict, "array": list, "null": type(None)}
SECTION_RE = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)


def check(value, schema: dict, where: str = "$") -> list:
    """Problems of `value` against the subset of JSON Schema the result file
    uses: type, const, enum, required, properties, items."""
    errs = []
    if "const" in schema and value != schema["const"]:
        return [f"{where}: expected {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{where}: {value!r} not one of {schema['enum']}"]
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        ok = any(isinstance(value, TYPES[n]) and not (n == "integer" and isinstance(value, bool)) for n in names)
        if not ok:
            return [f"{where}: not {'/'.join(names)}"]
    if isinstance(value, dict):
        errs += [f"{where}: missing {k}" for k in schema.get("required", []) if k not in value]
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                errs += check(value[k], sub, f"{where}.{k}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            errs += check(item, schema["items"], f"{where}[{i}]")
    return errs


def load(results_dir: Path, schema: dict) -> tuple:
    """(valid runs sorted by start time, {file name: problems})."""
    runs, bad = [], {}
    for f in sorted(results_dir.glob("*.json")):
        try:
            doc = json.loads(f.read_text())
        except (OSError, ValueError) as e:
            bad[f.name] = [str(e)]
            continue
        if isinstance(doc, dict) and doc.get("schema") in OTHER_SCHEMAS:
            continue
        problems = check(doc, schema)
        if problems:
            bad[f.name] = problems
        else:
            runs.append(dict(doc, file=f.name))
    return sorted(runs, key=lambda d: d["started"]), bad


def board_name(board: str, credit: str | None) -> str:
    return "the author's Dabao" if board == "own" else f"a volunteer's Dabao (run by {credit})"


def row(run: dict, board: str, credit: str | None) -> str:
    res = run["results"]
    differ = [f"{r['test']}/{r['clock']} {r['verdict']}" for r in res if r["verdict"] != "match"]
    times = [r["elapsed_ms"] for r in res]
    quanta = sorted({r["quantum_hz"] for r in res if r["quantum_hz"] is not None})
    parts = [run["score"] if res else "no reading",
             f"status {run['status']}, exit {run['exit']}"]
    if times:
        parts.append(f"median {statistics.median(times):g} ms per test x clock, "
                     f"{sum(times) / 1000:.1f} s in total (host clock)")
    if quanta:
        parts.append("quantum Hz reported: " + ", ".join(str(q) for q in quanta))
    parts.append("not matching: " + ("; ".join(differ) if differ else "none"))
    cmd = (f"`python3 silicon/replay.py` on {board_name(board, credit)}, firmware "
           f"`{run['firmware']}`, {run['host']} (`silicon/results/{run['file']}`)")
    return f"| {run['started'][:10]} | {cmd} | {'; '.join(parts)} |"


def absorb(runs: list, board: str, credit: str | None) -> dict:
    finished = [r for r in runs if r["status"] == "finished"]
    latest = finished[-1] if finished else None
    where = "a stock Dabao" if board == "own" else f"a volunteer's Dabao (credited: {credit})"
    return {
        "rows": [row(r, board, credit) for r in runs],
        "tested_on": "Both" if finished else "BIO simulator only",
        "readme": f"Replayed on {where}: {latest['score']}." if latest else None,
        "credit": (f"Board run by {credit}, who ran the replay kit on their own Dabao."
                   if board == "volunteer" and finished else None),
    }


def section(rows: list) -> str:
    return "\n".join([BEGIN, HEADING, "", TABLE_HEAD, *rows, END])


def write_measured(path: Path, rows: list) -> bool:
    """Rewrite the board section; True when the file changed."""
    text = path.read_text()
    new = SECTION_RE.sub(lambda _m: section(rows), text) if BEGIN in text \
        else text.rstrip("\n") + "\n\n" + section(rows) + "\n"
    if new != text:
        path.write_text(new)
    return new != text


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--results", default=str(REPO / "silicon" / "results"))
    ap.add_argument("--measured", default=str(REPO / "docs" / "MEASURED.md"))
    ap.add_argument("--board", choices=("own", "volunteer"), required=True)
    ap.add_argument("--credit", help="name the volunteer gave (needed with --board volunteer)")
    ap.add_argument("--write", action="store_true", help="rewrite the Board runs section of MEASURED")
    args = ap.parse_args(argv)
    if args.board == "volunteer" and not args.credit:
        ap.error("--board volunteer needs --credit")
    runs, bad = load(Path(args.results), json.loads(SCHEMA_FILE.read_text()))
    out = absorb(runs, args.board, args.credit)
    out["skipped"] = bad
    if args.write and runs:
        out["measured_changed"] = write_measured(Path(args.measured), out["rows"])
    print(json.dumps(out, indent=2))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
