# 0033. The C demo in the public CI

Status: accepted

## Context

The public CI (ADR 0024) ran `make test`, `make lint` and `make repro`, but not `make demo`, the second of the three
commands in "Judges in 2 minutes". A reader could see the replay pass on a clean runner, but not the three firmware
builds: the `stuck` build that passes the official post-link check and never raises its pin, the `control` build and
the `patched` build. The demo needs network access once (the pinned upstream sources and the zig wheel for the
toolchain image) and Docker; a hosted runner has both.

## Decision

- A `demo` job in `.github/workflows/ci.yml` (no new workflow file) runs after `check`: `make demo`, then
  `git diff --exit-code -- demo/stuck/RESULTS.md`. `tools/demo_stuck.py` already exits 1 when the outcome is wrong;
  the diff also holds the exact cycles (no rise in 120,000, 80 and 110) to the committed table, so the workflow does
  not repeat those numbers.
- The job keeps `demo/stuck/RESULTS.md`, the simulator and build logs in `build/demo/out/` and the three `objdump`
  listings as the artifact `demo-run` for 30 days, also when a step fails. `actions/upload-artifact` is pinned to a
  commit like the other actions.
- No Docker layer cache: the toolchain image is one `pip install` of a hashed wheel on a pinned base image, and a cache
  would add a write permission and a second source of the image for a saving of well under a minute.

## Consequences

- Every push shows the demo outcome on a clean runner, with the logs to download.
- CI takes a few minutes longer per push; the job runs in parallel with nothing else after `check`.
- To undo: remove the `demo` job from `ci.yml` and this row from `docs/DECISIONS.md`.
