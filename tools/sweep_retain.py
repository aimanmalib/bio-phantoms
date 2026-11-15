"""Retention for the sweep scratch directory (`work_dir` in config/sweep.toml).

Every change to the driver sources, flags or image makes `tools/sweep.py build` compile a new
`obj-<hash>/` directory (about 140 MB each) next to the old ones. `prune_builds` keeps the
current build and the `keep` most recent ones and removes the other `obj-*` directories. Only
directories named `obj-*` directly inside `work` are touched; partial CSV files, logs and pid
files are left alone.

The raw file of a sweep, `<space>-<ctx>.csv`, is kept after the sweep finished (it is what
`run` resumes from and what `summary` reads). `compress_part` replaces it with
`<space>-<ctx>.csv.gz` once `finished` says the tracked result has the same case ids, and
`open_part` reads either form. Settings: the `[retain]` table (docs/decisions/0014-sweep-retention.md).
"""

from __future__ import annotations

import csv
import gzip
import os
import shutil
import tempfile
from pathlib import Path

BUILD_PREFIX = "obj-"
GZ = ".gz"


def retain_cfg(cfg: dict) -> dict:
    """The `[retain]` table, with a clear error when it or `keep_builds` is missing or wrong."""
    r = cfg.get("retain")
    if not isinstance(r, dict) or "keep_builds" not in r:
        raise ValueError("config/sweep.toml: [retain] keep_builds is missing")
    keep = r["keep_builds"]
    if not isinstance(keep, int) or isinstance(keep, bool) or keep < 1:
        raise ValueError(f"config/sweep.toml: [retain] keep_builds must be an integer >= 1, not {keep!r}")
    return r


def compress_finished(cfg: dict) -> bool:
    """`[retain] compress_finished`, with a clear error when it is missing or not a boolean."""
    v = (cfg.get("retain") or {}).get("compress_finished")
    if not isinstance(v, bool):
        raise ValueError(f"config/sweep.toml: [retain] compress_finished must be true or false, not {v!r}")
    return v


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


# ---------------------------------------------------------------- raw sweep files

def is_part(path: Path) -> bool:
    """A raw sweep file `<space>-<ctx>.csv` (not `*.old.csv`, `*.polluted.csv` or other names)."""
    return path.is_file() and path.suffix == ".csv" and "." not in path.stem and "-" in path.stem


def gz_of(part: Path) -> Path:
    return part.with_name(part.name + GZ)


def open_part(part: Path):
    """Open `part` (`<space>-<ctx>.csv`) for reading, or its `.csv.gz` when only that exists; None if neither."""
    if part.exists():
        return part.open(newline="")
    if gz_of(part).exists():
        return gzip.open(gz_of(part), "rt", newline="")
    return None


def read_rows(f) -> tuple[list[str] | None, dict[str, list[str]]]:
    """(header, complete rows by id) of an open CSV file: rows with as many fields as the header."""
    lines = list(csv.reader(f))
    header = lines[0] if lines else None
    return header, {v[0]: v for v in lines[1:] if header and len(v) == len(header)}


def ids(path: Path) -> set[str]:
    """The case ids (first column, complete rows) of a `.csv` or `.csv.gz` file."""
    opener = gzip.open if path.name.endswith(GZ) else open
    with opener(path, "rt", newline="") as f:
        return set(read_rows(f)[1])


def finished(part: Path, result: Path) -> bool:
    """True when the tracked `result` exists and holds exactly the case ids of the raw `part`."""
    if not part.is_file() or not result.is_file():
        return False
    raw = ids(part)
    return bool(raw) and raw == ids(result)


def compress_part(part: Path) -> Path:
    """Replace `part` with `part.gz`: write a temporary file in the same directory, rename it, then remove `part`."""
    dest = gz_of(part)
    fd, tmp = tempfile.mkstemp(dir=part.parent, prefix=f".{part.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz, \
                part.open("rb") as src:
            shutil.copyfileobj(src, gz)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    part.unlink()
    return dest


def result_of(part: Path, results: Path) -> Path:
    """The tracked result of a raw sweep file: `results/sweep-<space>-<ctx>.csv.gz`."""
    return results / f"sweep-{part.stem}.csv.gz"


def compressible(work: Path, results: Path) -> list[Path]:
    """The raw sweep files in `work` whose sweep is finished (see `finished`), by name."""
    if not work.is_dir():
        return []
    return sorted(p for p in work.iterdir() if is_part(p) and finished(p, result_of(p, results)))


def unmanaged(work: Path) -> list[Path]:
    """Entries in `work` that retention never touches: not a build, not a raw sweep file or its `.gz`."""
    if not work.is_dir():
        return []
    def managed(p: Path) -> bool:
        if p.name.startswith(BUILD_PREFIX) and p.is_dir() and not p.is_symlink():
            return True
        return is_part(p) or (p.name.endswith(".csv" + GZ) and "." not in p.name[:-len(".csv" + GZ)])
    return sorted(p for p in work.iterdir() if not managed(p))
