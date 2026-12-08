#!/usr/bin/env python3
"""Build the two board kit zips from the committed tree (config/kit.toml).

  KIT-EN.zip  silicon/ files for anyone with a Dabao (English only)
  KIT.zip     the same plus the Malay launcher, read-me and recording guide
              from silicon/ms/ at the top level

The files come from `git archive <ref> silicon`, so an untracked or changed
file in the working folder never ends up in a kit. Every text file in both
zips is checked with the text rules of `make lint` (config/lint.toml: host
paths, private note words); a hit stops the build with exit 1.

  python3 tools/kit_zip.py --out-dir build/kit          (ref HEAD)
  python3 tools/kit_zip.py --ref v1.0.0 --out-dir dist
"""
from __future__ import annotations

import argparse
import io
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import lint_docs  # noqa: E402

TEXT_SUFFIXES = {".txt", ".py", ".json", ".bat", ".sh", ".md"}
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # zip entry time, so the same ref gives the same bytes


def silicon_files(repo: Path, ref: str) -> dict:
    """{path under silicon/: bytes} at `ref`."""
    tar = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref, "silicon"],
                         check=True, capture_output=True).stdout
    out = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        for m in tf.getmembers():
            if m.isfile():
                out[m.name.removeprefix("silicon/")] = tf.extractfile(m).read()
    return out


def pick(files: dict, wanted: list) -> dict:
    """The listed files and every file under the listed folders; a missing entry is an error."""
    out = {}
    for w in wanted:
        hits = {k: v for k, v in files.items() if k == w or k.startswith(w + "/")}
        if not hits:
            raise SystemExit(f"kit: {w} is not in silicon/ at this ref")
        out.update(hits)
    return out


def members(files: dict, cfg: dict) -> tuple:
    """(English members, Malay members) as {name in zip: bytes}."""
    root = cfg["root"]
    en = {f"{root}/{k}": v for k, v in sorted(pick(files, cfg["files"]).items())}
    ms_prefix = cfg["ms_dir"] + "/"
    ms_only = {f"{root}/{k.removeprefix(ms_prefix)}": v
               for k, v in sorted(files.items()) if k.startswith(ms_prefix)}
    if not ms_only:
        raise SystemExit(f"kit: silicon/{ms_prefix} is empty at this ref")
    return en, {**en, **ms_only}


def problems(found: dict, rules: list) -> list:
    out = []
    for name, data in found.items():
        if Path(name).suffix in TEXT_SUFFIXES:
            for lineno, hit in lint_docs.find_forbidden(data.decode("utf-8", "replace"), rules):
                out.append(f"{name}:{lineno}: {hit!r}")
    return out


def write_zip(path: Path, found: dict) -> None:
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in found.items():
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            z.writestr(info, data)
    tmp.replace(path)


def build(repo: Path, ref: str, out_dir: Path, cfg: dict, rules: list) -> dict:
    en, ms = members(silicon_files(repo, ref), cfg)
    bad = problems(ms, rules)
    if bad:
        raise SystemExit("kit: text rules hit:\n  " + "\n  ".join(bad))
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"en": out_dir / cfg["en_zip"], "ms": out_dir / cfg["ms_zip"]}
    write_zip(paths["en"], en)
    write_zip(paths["ms"], ms)
    return paths


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ref", default="HEAD")
    ap.add_argument("--out-dir", default=str(REPO / "build" / "kit"))
    ap.add_argument("--config", default="config/kit.toml")
    args = ap.parse_args(argv)
    cfg = tomllib.loads((REPO / args.config).read_text())
    rules = lint_docs.text_rules(lint_docs.load_config(REPO, Path("config/lint.toml")))
    for lang, path in build(REPO, args.ref, Path(args.out_dir), cfg, rules).items():
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
        print(f"{path} ({lang}): {path.stat().st_size} bytes, {len(names)} files")
        for n in names:
            print(f"  {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
