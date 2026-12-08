#!/usr/bin/env python3
"""Turn board runs (silicon/results/*.json) into the rows and sentences the
documents use.

Three kinds of file land there: silicon/replay.py on a stock Dabao, the Xous
app on a Dabao test board (silicon/xous/capture.py, `*-xous.json`: same schema
plus an `app` object with the event register readings) and the header pin
demo (silicon/pin_demo.py, `*-pins.json`, what a person saw on a pin).

Each file is checked against silicon/result.schema.json first; a file that
does not follow it is reported and skipped, never guessed at. The output is
JSON on stdout:

  rows         one docs/MEASURED.md table row per valid file (any status)
  tested_on    "Both" when at least one run finished, else "BIO simulator only"
  readme       the README sentence for the latest finished stock replay, or null
  readme_xous  the sentence for the latest finished Xous app run, or null
  events       event register summary and readings outside the specification
               of that Xous run, or null
  pins         the header pin demo summary of the latest finished pin run, or null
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
PIN_SCHEMA = "bio-phantoms.pin-demo.v1"
OTHER_SCHEMAS = (PIN_SCHEMA,)
# The board has no wall clock; silicon/xous/capture.py stamps the file name.
STAMP_RE = re.compile(r"^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z")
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
            runs.append(dict(doc, file=f.name, when=when(doc, f.name)))
    return sorted(runs, key=lambda d: d["when"]), bad


def is_xous(run: dict) -> bool:
    """A result file from the Xous app (it alone carries `app`)."""
    return isinstance(run.get("app"), dict)


def when(doc: dict, name: str) -> str:
    """ISO UTC start of a run: `started`, or the capture time in the file name
    when the board could not tell the time."""
    started = str(doc.get("started", ""))
    if re.match(r"\d{4}-\d\d-\d\dT", started):
        return started
    m = STAMP_RE.match(name)
    return "{}-{}-{}T{}:{}:{}Z".format(*m.groups()) if m else started


def load_pins(results_dir: Path) -> list:
    """Header pin demo files (silicon/pin_demo.py), oldest first."""
    pins = []
    for f in sorted(results_dir.glob("*.json")):
        try:
            doc = json.loads(f.read_text())
        except (OSError, ValueError):
            continue  # load() reports it
        if isinstance(doc, dict) and doc.get("schema") == PIN_SCHEMA and isinstance(doc.get("results"), list):
            pins.append(dict(doc, file=f.name, when=when(doc, f.name)))
    return sorted(pins, key=lambda d: d["when"])


def board_name(board: str, credit: str | None) -> str:
    return "the author's Dabao" if board == "own" else f"a volunteer's Dabao (run by {credit})"


def event_counts(run: dict) -> str:
    return run["app"].get("events_summary") or "no event readings"


def row(run: dict, board: str, credit: str | None) -> str:
    res = run["results"]
    differ = [f"{r['test']}/{r['clock']} {r['verdict']}" for r in res if r["verdict"] != "match"]
    times = [r["elapsed_ms"] for r in res]
    quanta = sorted({r["quantum_hz"] for r in res if r["quantum_hz"] is not None})
    parts = [run["score"] if res else "no reading",
             f"status {run['status']}, exit {run['exit']}"]
    clock = "board clock" if is_xous(run) else "host clock"
    if times:
        parts.append(f"median {statistics.median(times):g} ms per test x clock, "
                     f"{sum(times) / 1000:.1f} s in total ({clock})")
    if quanta:
        parts.append("quantum Hz reported: " + ", ".join(str(q) for q in quanta))
    parts.append("not matching: " + ("; ".join(differ) if differ else "none"))
    if is_xous(run):
        parts.append("event register: " + event_counts(run))
        cmd = (f"Xous app (`silicon/xous/`) on {board_name(board, credit)} as a test board, "
               f"{run['firmware']} (`silicon/results/{run['file']}`)")
    else:
        cmd = (f"`python3 silicon/replay.py` on {board_name(board, credit)}, firmware "
               f"`{run['firmware']}`, {run['host']} (`silicon/results/{run['file']}`)")
    return f"| {run['when'][:10]} | {cmd} | {'; '.join(parts)} |"


def pin_summary(pin: dict) -> str:
    seen = [r for r in pin["results"] if r.get("observed")]
    agree = sum(1 for r in seen if r["observed"] == r["expected"])
    return f"{agree} of {len(seen)} pins seen as the RTL predicts"


def pin_row(pin: dict, board: str, credit: str | None) -> str:
    each = [f"{r['build']} {r['probe']['name']} (pin {r['probe']['header_pin']}): RTL {r['expected']}, "
            f"seen {r.get('observed') or 'not answered'}" for r in pin["results"]]
    cmd = (f"`python3 silicon/pin_demo.py` on {board_name(board, credit)}, firmware "
           f"`{pin.get('firmware')}` (`silicon/results/{pin['file']}`)")
    parts = [pin_summary(pin), f"status {pin.get('status')}, exit {pin.get('exit')}", *each]
    return f"| {pin['when'][:10]} | {cmd} | {'; '.join(parts)} |"


def absorb(runs: list, board: str, credit: str | None, pins: list = ()) -> dict:
    finished = [r for r in runs if r["status"] == "finished"]
    stock = [r for r in finished if not is_xous(r)]
    xous = [r for r in finished if is_xous(r)]
    pins_done = [p for p in pins if p.get("status") == "finished"
                 and any(r.get("observed") for r in p["results"])]
    latest, latest_x = (stock[-1] if stock else None), (xous[-1] if xous else None)
    where = "a stock Dabao" if board == "own" else f"a volunteer's Dabao (credited: {credit})"
    where_x = ("a Dabao test board running the Xous app" if board == "own"
               else f"a volunteer's Dabao test board running the Xous app (credited: {credit})")
    ran = bool(finished or pins_done)
    return {
        "rows": [row(r, board, credit) for r in runs] + [pin_row(p, board, credit) for p in pins],
        "tested_on": "Both" if ran else "BIO simulator only",
        "readme": f"Replayed on {where}: {latest['score']}." if latest else None,
        "readme_xous": (f"Run on {where_x}: {latest_x['score']}; event register: {event_counts(latest_x)}."
                        if latest_x else None),
        "events": ({"summary": event_counts(latest_x),
                    "outside": [f"{e['test']}/{e['clock']} #{e['repeat']} status {e['status']}"
                                for e in latest_x["app"].get("events", []) if e.get("verdict") == "outside"]}
                   if latest_x else None),
        "pins": pin_summary(pins_done[-1]) if pins_done else None,
        "credit": (f"Board run by {credit}, who ran the bio-phantoms kit on their own Dabao."
                   if board == "volunteer" and ran else None),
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
    pins = load_pins(Path(args.results))
    out = absorb(runs, args.board, args.credit, pins)
    out["skipped"] = bad
    if args.write and (runs or pins):
        out["measured_changed"] = write_measured(Path(args.measured), out["rows"])
    print(json.dumps(out, indent=2))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
