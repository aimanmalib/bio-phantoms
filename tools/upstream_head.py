#!/usr/bin/env python3
"""Compare the pinned upstream sources with the current upstream heads.

For every source in config/upstream.toml with `repo` and `commit`, ask the
remote for the head of its branch (`branch`, else HEAD). When the head moved,
fetch both commits as trees only (no file contents) into
build/upstream-head/<name> and list the files under the source's paths that
differ. For the bio-sim image, compare the digest of `image_tag` with the
pinned digest.

The RTL is what `make repro` tests. If the RTL files are unchanged at the head
and the image tag still points at the pinned digest, the pinned results hold
for the head too. Otherwise exit 3: re-run `make repro` after moving the pin.

Usage: tools/upstream_head.py [--json FILE]
Needs: git, network access; docker buildx for the image digest (optional).
Exit status: 0 RTL and image unchanged, 3 RTL or image moved, 2 error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIGEST_RE = re.compile(r"^Digest:\s*(sha256:[0-9a-f]{64})\s*$", re.M)
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def git_env() -> dict:
    """Environment for git without variables an outer hook may have set."""
    return {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROP}


def sources(cfg: dict) -> dict[str, dict]:
    return {n: t for n, t in cfg.items()
            if isinstance(t, dict) and "repo" in t and "commit" in t}


def head_ref(t: dict) -> str:
    return f"refs/heads/{t['branch']}" if t.get("branch") else "HEAD"


def watched_paths(t: dict, rtl_files) -> list[str]:
    """The paths of a source that this repository uses (empty = whole tree)."""
    paths = list(t.get("paths", []))
    if t.get("errata_doc"):
        paths.append(t["errata_doc"])
    if "rtl_prefix" in t:
        paths += [t["rtl_prefix"] + rel for rel in rtl_files]
    if not t.get("sparse") and not t.get("paths"):
        return []
    return paths


def rtl_paths(t: dict, rtl_files) -> list[str]:
    return [t["rtl_prefix"] + rel for rel in rtl_files] if "rtl_prefix" in t else []


def parse_ls_remote(text: str) -> str | None:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line.split()[0] if line else None


def parse_ls_tree(text: str) -> dict[str, str]:
    """`git ls-tree -r` output -> {path: object id} for blobs."""
    out = {}
    for line in text.splitlines():
        meta, _, path = line.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob":
            out[path] = parts[2]
    return out


def diff_trees(old: dict[str, str], new: dict[str, str]) -> dict[str, list[str]]:
    return {
        "changed": sorted(p for p in old.keys() & new.keys() if old[p] != new[p]),
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
    }


def parse_digest(text: str) -> str | None:
    m = DIGEST_RE.search(text)
    return m.group(1) if m else None


def pinned_digest(image: str) -> str | None:
    return image.split("@", 1)[1] if "@" in image else None


def git(args, cwd=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=git_env(), check=True,
                          capture_output=True, text=True).stdout


def tree_diff(name: str, t: dict, head: str, paths: list[str], dest: Path) -> dict:
    d = dest / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    git(["init", "-q"], cwd=d)
    git(["fetch", "-q", "--depth", "1", "--filter=blob:none", t["repo"], t["commit"], head], cwd=d)
    trees = [parse_ls_tree(git(["ls-tree", "-r", c, "--", *paths], cwd=d)) for c in (t["commit"], head)]
    return diff_trees(*trees)


def image_digest(ref: str) -> str | None:
    if not shutil.which("docker"):
        return None
    r = subprocess.run(["docker", "buildx", "imagetools", "inspect", ref],
                       capture_output=True, text=True, timeout=120)
    return parse_digest(r.stdout) if r.returncode == 0 else None


def check(cfg: dict, dest: Path) -> tuple[list[dict], bool]:
    rtl_files = list(cfg.get("rtl_sha256", {}))
    rows, moved = [], False
    for name, t in sources(cfg).items():
        ref = head_ref(t)
        head = parse_ls_remote(git(["ls-remote", t["repo"], ref]))
        row = {"source": name, "ref": ref, "pinned": t["commit"], "head": head}
        if head and head != t["commit"]:
            paths = watched_paths(t, rtl_files)
            row["files"] = tree_diff(name, t, head, paths, dest)
            touched = set().union(*row["files"].values())
            row["rtl_moved"] = bool(touched & set(rtl_paths(t, rtl_files)))
            moved |= row["rtl_moved"]
        if t.get("image") and t.get("image_tag"):
            base = t["image"].split("@", 1)[0]
            row["image_tag"] = f"{base}:{t['image_tag']}"
            row["image_tag_digest"] = image_digest(row["image_tag"])
            row["image_moved"] = row["image_tag_digest"] not in (None, pinned_digest(t["image"]))
            moved |= row["image_moved"]
        rows.append(row)
    return rows, moved


def report(rows: list[dict]) -> str:
    out = []
    for r in rows:
        state = "at the pin" if r["head"] == r["pinned"] else f"moved to {(r['head'] or '?')[:12]}"
        out.append(f"upstream-head: {r['source']} {r['ref']} {state} (pin {r['pinned'][:12]})")
        if "files" in r:
            f = r["files"]
            n = sum(len(v) for v in f.values())
            out.append(f"  watched files: {len(f['changed'])} changed, {len(f['added'])} added, "
                       f"{len(f['removed'])} removed; RTL {'moved' if r['rtl_moved'] else 'unchanged'}")
            for kind, paths in f.items():
                out += [f"    {kind}: {p}" for p in paths]
            if n == 0:
                out.append("    (no watched file differs)")
        if "image_tag" in r:
            dg = r["image_tag_digest"] or "unknown (docker buildx not available)"
            same = "" if r["image_tag_digest"] is None else (" = pinned" if not r["image_moved"] else " != pinned")
            out.append(f"  image {r['image_tag']}: {dg}{same}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="config/upstream.toml")
    ap.add_argument("--json", help="also write the rows as JSON to this file")
    a = ap.parse_args(argv)
    with open(ROOT / a.config, "rb") as fh:
        cfg = tomllib.load(fh)
    try:
        rows, moved = check(cfg, ROOT / "build" / "upstream-head")
    except subprocess.CalledProcessError as e:
        print(f"upstream-head: {' '.join(e.cmd)}: {e.stderr.strip()}", file=sys.stderr)
        return 2
    print(report(rows))
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=2) + "\n")
    print("upstream-head: RTL or image moved; move the pin and run make repro" if moved
          else "upstream-head: RTL and image unchanged at the heads; the pinned make repro result applies")
    return 3 if moved else 0


if __name__ == "__main__":
    sys.exit(main())
