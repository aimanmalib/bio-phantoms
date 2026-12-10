# 0028. `make demo` fetches the pinned sources itself

Status: accepted

## Context

The README asks a judge to run three commands from a fresh clone: `make repro`, `make demo`, `make test lint`.
`make demo` builds the C demo with the tools in the pinned bio-sim checkout under `build/upstream/`, which only
`make fetch` creates. From a fresh clone the second command therefore stopped with "run `make fetch`" and exit
status 2. The fix can sit in the Makefile or in `tools/demo_stuck.py`.

## Decision

- The Makefile gives `demo` the normal prerequisite `fetch` (GNU make prerequisite types: a normal prerequisite
  runs before the recipe). `fetch` has no file target, so it runs on every `make demo`.
- `tools/fetch-upstream.sh` already skips a source whose checkout is at the pinned commit, so a second run does no
  network fetch; it still checks the RTL hashes.
- `tools/demo_stuck.py` keeps its own check of the bio-sim commit, so running the script by hand still gives a
  clear message.
- A unit test in `tests/test_demo_stuck.py` reads the Makefile and fails if `demo` loses the prerequisite.

## Consequences

- The three commands in the README work in order from a fresh clone, with network access for the first
  `make demo`.
- Every `make demo` reruns the fetch script; with all sources pinned and present this is a few `git rev-parse`
  calls and the hash check.

Rollback: remove `fetch` from the `demo:` line, delete the test, and put `make fetch` back in the README steps.
