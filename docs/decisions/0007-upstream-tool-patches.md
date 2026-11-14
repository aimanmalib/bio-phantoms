# 0007. Patches to the upstream errata tools

Status: accepted

## Context

The errata map (`docs/ERRATA-MAP.md`) shows register-field effects that bio-sim's post-link check
(`sw/bio_errata_check.py`) does not report: bits [19:15] equal to 20 or 30, 16-bit shifts with a shift amount
of 20, fields on `fence` and on illegal words, a FIFO read during a halt, a FIFO read by the multiplier, and the
lost pop when both fields name the same FIFO. Its compile-time patcher (`sw/clang2rustasm.py`) rewrites
`lui`/`auipc` only for BUG 1 and BUG 2, so the demo in `demo/stuck/` builds, passes the check and stops.

## Decision

- The changes are kept as plain `git diff` patches against the pinned bio-sim commit in `upstream/patches/`
  (no author lines). `upstream/patched.py` applies them to a fresh copy under `build/` (its own git directory,
  so `git apply` does not resolve paths against this repository), and checks that every hunk landed.
- `bio_errata_check.py` decodes each word (16-bit words too) into the two register numbers the core presents and
  whether the instruction reads them, following `picorv32.v` (decoded_rs1/rs2, ren1/ren2) and `bio_bdma.sv`.
  BUG 1 and BUG 2 keep their names and output; the new reports have neutral names (`phantom-rs1-quantum`,
  `phantom-rs1-event`, `phantom-rs2-fifo`, `fifo-read-without-pop`, `fifo-pop-during-halt`,
  `fifo-pop-multicycle`, ...). Illegal words are treated as reading nothing with both ports enabled.
- `clang2rustasm.py` treats [19:15] = 20 or 30 on `lui`/`auipc` like BUG 1 and reuses
  `_build_constant_in_reg`. Field 30 is always patched, because the event mask is not known when compiling.
  The comment of such a patch names the field, not BUG 1.
- M4 (`upstream/check_against_sweep.py`, `results/checker.json`): every word of the sweep is scanned alone. A word
  must be reported when one of its cases has a class part in `hit_parts` (`config/checker.toml`). Cases of a jump
  or branch whose effect shows after it left the word (it ends at another pc, or the halt is late) belong to the
  code at the target and are counted apart. False positives are listed by reported kind and sweep class.
- `make check` runs the upstream tests on the patched copy and the M4 comparison against the committed sweep
  files. Both need the pinned bio-sim checkout; `upstream/patched.py` fetches it when it is missing (network).
  The word classes take about two minutes to read and are cached in `build/`.
- `make demo` adds a third build: the demo source built with the patched copy.

## Rollback

Remove the files in `upstream/patches/` that are not wanted (the remaining ones apply in name order), or drop
`upstream-test` and `check-against-sweep-check` from `check` in the `Makefile`; the errata map then needs
`tools/errata_map.py` without the patched column.
