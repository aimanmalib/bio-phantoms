#!/usr/bin/env python3
"""Same source, same bytes: compare clean builds made on different machines (ADR 0029).

`record --label NAME` (make reproducible, after make demo) hashes the files
listed in config/reproducible.toml on this machine and writes
build/reproducible/NAME.json: SHA-256 and size of each file, the source
commit (--source, or `git rev-parse HEAD`), and what tells machines apart
(kernel, processor model, processor count, boot id). `--image-dir DIR` adds
the Xous board image files that silicon/xous/board/build-image.sh wrote to DIR.

`compare RECORD...` reads two or more records and writes the comparison
(--out, results/reproducible.json in the repository). Exit status 1 when any
file has more than one hash, when a file was built fewer than `min_builds`
times, or when two records share a boot id (the same machine without a
restart is not a second machine).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "reproducible.toml"


def load(path: Path = CONFIG) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def file_entry(path: Path) -> dict:
    data = path.read_bytes()
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def cpu_model(cpuinfo: str) -> str:
    for line in cpuinfo.splitlines():
        if line.split(":")[0].strip() in ("model name", "uarch", "isa"):
            return line.split(":", 1)[1].strip()
    return platform.processor() or "unknown"


def read_text(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def machine() -> dict:
    return {"kernel": platform.release(),
            "cpu": cpu_model(read_text("/proc/cpuinfo")),
            "cpus": os.cpu_count(),
            "boot_id": read_text("/proc/sys/kernel/random/boot_id").strip() or "unknown"}


def source_commit(root: Path) -> str:
    out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else "unknown"


def record(cfg: dict, root: Path, label: str, image_dir: Path | None, source: str | None,
           host: dict | None = None) -> dict:
    """The record of this machine; a listed file that is missing is an error."""
    files = {}
    for art in cfg["artifact"]:
        if "path" in art:
            path = root / art["path"]
        elif image_dir is not None:
            path = image_dir / art["image"]
        else:
            continue
        if not path.is_file():
            raise FileNotFoundError(f"{art['id']}: {path} not found (run {art['made_by']} first)")
        files[art["id"]] = file_entry(path)
    return {"schema": cfg["schema"], "label": label, "source": source or source_commit(root),
            "machine": host or machine(), "files": files}


def compare(cfg: dict, records: list[dict]) -> tuple[dict, list[str]]:
    """The comparison of several records and the list of problems (empty = reproducible)."""
    problems = []
    for r in records:
        if r.get("schema") != cfg["schema"]:
            problems.append(f"{r.get('label')}: schema {r.get('schema')!r}, expected {cfg['schema']!r}")
    labels = [r["label"] for r in records]
    if len(set(labels)) != len(labels):
        problems.append("two records have the same label")
    boots: dict[str, str] = {}
    for r in records:
        boot = r["machine"].get("boot_id", "unknown")
        if boot == "unknown":
            problems.append(f"{r['label']}: no boot id, so it cannot count as a separate machine")
        elif boot in boots:
            problems.append(f"{r['label']} and {boots[boot]} ran in the same boot of one machine")
        else:
            boots[boot] = r["label"]
    files = []
    for art in cfg["artifact"]:
        builds = [(r["label"], r["files"][art["id"]]) for r in records if art["id"] in r["files"]]
        if not builds:
            continue
        hashes = sorted({b["sha256"] for _, b in builds})
        same = len(hashes) == 1 and len({b["bytes"] for _, b in builds}) == 1
        if not same:
            problems.append(f"{art['id']}: {len(hashes)} different hashes over {len(builds)} builds")
        if len(builds) < cfg["min_builds"]:
            problems.append(f"{art['id']}: built {len(builds)} time(s), fewer than {cfg['min_builds']}")
        files.append({"id": art["id"], "made_by": art["made_by"], "identical": same,
                      "sha256": hashes[0] if same else hashes, "bytes": builds[0][1]["bytes"],
                      "builds": [label for label, _ in builds]})
    if not files:
        problems.append("no files to compare")
    result = {"schema": cfg["schema"], "identical": not problems, "files": files,
              "records": [{k: r[k] for k in ("label", "source", "machine")} for r in records]}
    return result, problems


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record", help="hash this machine's build outputs")
    rec.add_argument("--label", required=True)
    rec.add_argument("--image-dir", type=Path)
    rec.add_argument("--source", help="source commit (default: git rev-parse HEAD)")
    rec.add_argument("--out", type=Path, help="record file (default: <record_dir>/<label>.json)")
    cmp_ = sub.add_parser("compare", help="compare records from several machines")
    cmp_.add_argument("records", nargs="+", type=Path)
    cmp_.add_argument("--out", type=Path)
    ap.add_argument("--config", type=Path, default=CONFIG)
    args = ap.parse_args(argv)
    cfg = load(args.config)
    if args.cmd == "record":
        try:
            data = record(cfg, ROOT, args.label, args.image_dir, args.source)
        except FileNotFoundError as e:
            print(f"reproducible: {e}", file=sys.stderr)
            return 2
        out = args.out or ROOT / cfg["record_dir"] / f"{args.label}.json"
        write_json(out, data)
        for fid, f in data["files"].items():
            print(f"{f['sha256']}  {fid}")
        print(f"reproducible: {len(data['files'])} files recorded in {out}")
        return 0
    records = [json.loads(p.read_text()) for p in args.records]
    result, problems = compare(cfg, records)
    if args.out:
        write_json(args.out, result)
    for f in result["files"]:
        print(f"{'same' if f['identical'] else 'DIFFERENT'}  {f['id']}  {len(f['builds'])} builds")
    for p in problems:
        print(f"reproducible: {p}", file=sys.stderr)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
