#!/usr/bin/env python3
"""Turn a hosted-mode run of the Xous app into results/xous-emu.json, and check it.

silicon/xous/hosted/run-hosted.sh runs the app as a Xous process under the kernel
in hosted mode (ADR 0031) and saves the console text and a BUILD-INFO.txt. The
console text has the result file between the board build's marker lines, with
the log server's and the kernel's own lines mixed in; this script drops those,
checks the result against silicon/result.schema.json and writes it with the
runner named, so nobody reads it as a board run. It goes under results/, never
silicon/results/ (the folder tools/absorb_board.py reads), because no chip took
part: every BIO answer comes from the RTL table.

  python3 tools/xous_emu.py record --log OUT/hosted-run.txt --info OUT/BUILD-INFO.txt
  python3 tools/xous_emu.py check            exit 0 when results/xous-emu.json holds up
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "silicon" / "xous"))
import absorb_board  # noqa: E402
import capture  # noqa: E402

OUT = REPO / "results" / "xous-emu.json"
RUNNER = "xous-hosted"
NOTE = ("Xous kernel in hosted mode on a build machine; BIO answers come from the RTL table "
        "(silicon/xous/src/fake.rs), not from a chip")
# Lines other processes print into the same console while the result is printed:
# the log server's `LEVEL:target: text (file:line)`, its own `LOG: ...` and the kernel's.
NOISE_RE = re.compile(r"^(?:(?:ERROR|WARN|INFO|DEBUG|TRACE):[\w:]+: |LOG: |KERNEL[:(])")
SCORE_RE = re.compile(r"^Score: (\d+) of (\d+) readings match the RTL \(exit (\d+)\)$", re.M)
SCORE_FIELD_RE = re.compile(r"^(\d+) of (\d+) readings match the RTL$")


def result(text: str) -> dict | None:
    """The result file in a hosted console text, or None."""
    lines = [ln for ln in text.splitlines() if not NOISE_RE.match(ln)]
    return capture.extract(lines)


def build_info(text: str) -> dict:
    """BUILD-INFO.txt: `xous-core <sha>`, a rustc line, then `key value` lines."""
    info = {}
    for line in text.splitlines():
        key, _, value = line.partition(" ")
        if key == "xous-core":
            info["xous_core"] = value
        elif key == "rustc":
            info["rustc"] = line
        elif value.lstrip("-").isdigit():
            info[key] = int(value)
    return info


def problems(doc: dict, schema: dict) -> list:
    """Why `doc` is not a hosted result this repository can show; empty when it is."""
    errs = absorb_board.check(doc, schema)
    if errs:
        return errs
    if doc.get("runner") != RUNNER:
        errs.append(f"runner is {doc.get('runner')!r}, not {RUNNER!r}")
    if "hosted" not in str(doc.get("firmware")) or "stand-in" not in doc["host"]:
        errs.append("firmware and host must say hosted mode and the stand-in BIO block")
    if not absorb_board.is_xous(doc):
        errs.append("no app section: not a result of the Xous app")
    m = SCORE_FIELD_RE.match(doc["score"])
    matched = sum(1 for r in doc["results"] if r["verdict"] == "match")
    if not m or (int(m[1]), int(m[2])) != (matched, len(doc["results"])):
        errs.append(f"score {doc['score']!r} does not count the readings ({matched} of {len(doc['results'])} match)")
    if doc["exit"] != (0 if matched == len(doc["results"]) else 1) and doc["status"] == "finished":
        errs.append(f"exit {doc['exit']} does not follow from the readings")
    return errs


def dumps(doc: dict) -> str:
    """One top-level key per line and one reading or transcript line per line:
    diffs stay readable and the file stays small."""
    def one(v):
        if isinstance(v, list) and v:
            return "[\n  " + ",\n  ".join(json.dumps(x, separators=(", ", ": ")) for x in v) + "\n ]"
        return json.dumps(v, separators=(", ", ": "))
    return "{\n" + ",\n".join(f" {json.dumps(k)}: {one(v)}" for k, v in doc.items()) + "\n}\n"


def record(log: Path, info: Path, out: Path, schema: dict) -> int:
    text = log.read_text(errors="replace")
    doc = result(text)
    if doc is None:
        print(f"{log}: no whole result between the markers", file=sys.stderr)
        return 2
    score = SCORE_RE.search(text)
    if not score:
        print(f"{log}: no score line after the result", file=sys.stderr)
        return 2
    doc = dict(doc, runner=RUNNER, runner_note=NOTE, **build_info(info.read_text()))
    errs = problems(doc, schema)
    if errs:
        print("\n".join(errs[:20]), file=sys.stderr)
        return 1
    out.write_text(dumps(doc))
    print(f"wrote {out.relative_to(REPO) if out.is_relative_to(REPO) else out}: {doc['score']}, "
          f"seed {doc['app'].get('seed')}, runner {RUNNER}")
    return 0


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record", help="write results/xous-emu.json from a hosted run")
    rec.add_argument("--log", type=Path, required=True)
    rec.add_argument("--info", type=Path, required=True)
    rec.add_argument("--out", type=Path, default=OUT)
    chk = sub.add_parser("check", help="check results/xous-emu.json")
    chk.add_argument("file", type=Path, nargs="?", default=OUT)
    args = ap.parse_args(argv)
    schema = json.loads(absorb_board.SCHEMA_FILE.read_text())
    if args.cmd == "record":
        return record(args.log, args.info, args.out, schema)
    errs = problems(json.loads(args.file.read_text()), schema)
    print("\n".join(errs) if errs else f"{args.file.name}: hosted result holds up")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
