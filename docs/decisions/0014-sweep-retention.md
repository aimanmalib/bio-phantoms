# 0014. Retention in the sweep work directory

Status: accepted

## Context

`tools/sweep.py build` caches the Verilator driver in `work_dir` (`build/sweep`, ignored by git) under
`obj-<hash>/`, where the hash covers the image, flags and driver sources (ADR 0004). Each change to any of them
compiles a new directory of about 140 MB, and nothing removed the old ones: they were most of the space used by the
work directory. The raw partial files of finished sweeps (`<space>-<ctx>.csv`) are the other large part; the
tracked output is `results/sweep-*.csv.gz`.

## Decision

- A small module, `tools/sweep_retain.py` (standard library only), holds the retention policy as plain functions
  over a directory, so it is tested with temporary directories and no container.
- Builds: after a build, and on a cache hit, `build()` marks the build in use as the newest (its modification time)
  and removes the other `obj-*` directories but the most recent ones, `[retain] keep_builds` in all, the build in
  use included. The build in use is always kept, whatever the times say. `keep_builds` below 1 is an error.
- Only directories named `obj-*` directly in `work_dir` are removed (names come from listing the directory, and
  symbolic links are not followed). Partial files, logs, pid files and the files kept by hand (`*.old.csv`,
  `*.polluted.csv`) are never touched.
- The number lives in `config/sweep.toml` `[retain]`; the code has no default for it, so a missing value is a clear
  error rather than a silent choice.
- Raw files: a sweep is finished when `results/sweep-<space>-<ctx>.csv.gz` exists and holds exactly the case ids
  of the raw `<space>-<ctx>.csv` (complete rows only). Then, with `[retain] compress_finished = true`, the raw file
  is replaced by `<space>-<ctx>.csv.gz`: the gzip file is written to a temporary name in the same directory and
  renamed into place, and only then is the `.csv` removed, so a failure leaves the raw file as it was. A raw file
  with ids the result lacks (a sweep resumed with more words) or without a result is never compressed. `run`
  compresses right after `finish()`, whose output does not change.
- `run` and `summary` read `<space>-<ctx>.csv.gz` when the `.csv` is absent, so `run` on a compressed finished
  sweep has no case left instead of starting over. A resumed run writes a new `.csv`, which is read first.
- `tools/sweep.py tidy` (`make sweep-tidy`) lists the builds it would remove, the raw files it would compress, the
  space it would free and the files it leaves alone; nothing changes without `--apply`.

## Consequences

The work directory holds at most `keep_builds` driver builds. Going back to the previous driver version is still a
cache hit with the default of 2. To keep every build, set `keep_builds` high; nothing else is removed by the build. The raw data of a finished sweep is never deleted, only compressed;
`compress_finished = false` turns that off, and `gunzip` restores a `.csv`.

## Measured

The first `tools/sweep.py tidy --apply` on the real work directory, with no sweep running, removed two of four
driver builds (146.1 MB and 6.0 MB; the build in use and the newest other one, 140 MB each, stayed) and compressed
the ten finished raw files (198.0 MB raw, the largest 158.2 MB to 3.1 MB). It reported 346.2 MB freed; `du -sh`
went from 625 MB to 295 MB, of which the two kept builds are 280 MB. `tools/sweep.py summary` printed the same
output for every space and context before and after, `results/` was byte for byte the same, and
`make sweep-check` passed on the kept build.
