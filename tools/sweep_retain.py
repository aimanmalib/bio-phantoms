"""Retention for the sweep scratch directory (`work_dir` in config/sweep.toml).

Every change to the driver sources, flags or image makes `tools/sweep.py build` compile a new
`obj-<hash>/` directory (about 140 MB each) next to the old ones. `prune_builds` keeps the
current build and the `keep` most recent ones and removes the other `obj-*` directories. Only
directories named `obj-*` directly inside `work` are touched; partial CSV files, logs and pid
files are left alone. The number comes from the `[retain]` table (docs/decisions/0014-sweep-retention.md).
"""

from __future__ import annotations

import shutil
from pathlib import Path

BUILD_PREFIX = "obj-"


def retain_cfg(cfg: dict) -> dict:
    """The `[retain]` table, with a clear error when it or `keep_builds` is missing or wrong."""
    r = cfg.get("retain")
    if not isinstance(r, dict) or "keep_builds" not in r:
        raise ValueError("config/sweep.toml: [retain] keep_builds is missing")
    keep = r["keep_builds"]
    if not isinstance(keep, int) or isinstance(keep, bool) or keep < 1:
        raise ValueError(f"config/sweep.toml: [retain] keep_builds must be an integer >= 1, not {keep!r}")
    return r


def builds(work: Path) -> list[Path]:
    """The build directories in `work`, newest first (by modification time, then name)."""
    if not work.is_dir():
        return []
    found = [p for p in work.iterdir()
             if p.name.startswith(BUILD_PREFIX) and p.is_dir() and not p.is_symlink()]
    return sorted(found, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)


def stale_builds(work: Path, current: Path, keep: int) -> list[Path]:
    """The build directories that `prune_builds` would remove: all but `current` and the `keep` newest.

    `current` counts as one of the `keep`, and it is kept even when it is the oldest.
    """
    if keep < 1:
        raise ValueError(f"keep must be >= 1, not {keep}")
    others = [p for p in builds(work) if p.name != current.name]
    return others[keep - 1:]


def prune_builds(work: Path, current: Path, keep: int, dry_run: bool = False) -> list[Path]:
    """Remove the stale build directories (see `stale_builds`) and return them."""
    stale = stale_builds(work, current, keep)
    if not dry_run:
        for p in stale:
            shutil.rmtree(p)
    return stale


def size(path: Path) -> int:
    """Bytes used by the files under `path` (symbolic links not followed)."""
    if path.is_file():
        return path.stat().st_size
    return sum(f.lstat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())
