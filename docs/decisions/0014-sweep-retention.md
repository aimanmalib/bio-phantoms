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
- Compressing the raw files of finished sweeps is the next step and will be added to this record.

## Consequences

The work directory holds at most `keep_builds` driver builds. Going back to the previous driver version is still a
cache hit with the default of 2. To keep every build, set `keep_builds` high; nothing else is removed by the build.
