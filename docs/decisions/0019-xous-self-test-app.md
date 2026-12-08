# 0019. A Xous app for every BIO core and FIFO

Status: accepted

Amends: ADR 0012 (the stock-console replay kit stays the default way to run the board tests).

## Context

The replay kit drives the stock Dabao console, which reaches BIO core 0 and FIFO0 only. The error map says the
phantom fields name x16-x19, x20 and x30 on any core, so a board run that sees one core and one FIFO leaves most
of the block unchecked. Running more needs code on the chip that talks to the BIO block directly.

## Decision

- `silicon/xous/` is a Rust crate, `bio-phantoms-check`, with no dependencies. Its run logic reaches the chip
  through three traits: `Bio` (load, start, push, drain, stop, quantum divider and FIFO level triggers),
  `Entropy` (the run seed) and `Digest` (the transcript hash).
- The run plan is data: `tools/xous_plan.py` writes `silicon/xous/plan.txt` from `config/xous.toml`,
  `config/silicon.toml`, `silicon/expected.json` and the predicate clauses in `results/classes.json`.
  `make xous-plan-check` is part of `make check`. The crate copies no table by hand.
- Board tests are moved to FIFO k by rule (marker register, event mask bit, unread FIFO field) and keep the
  FIFO0 expectation; the generator refuses a word it has no rule for. Clause words are drawn from free bits the
  generator checks against `spec/bio_spec.py`; clauses no board test exercises are listed as skipped.
- The result file uses the replay kit's schema, with an `app` object for the seed, its source, the transcript
  digest and its engine.
- The chip side (bao1x-hal BIO, TRNG seed, hash engine digest, own Xous process) lives in the pinned xous-core
  tree and is a later step. It needs a developer image, which replaces the stock firmware, so it is for a
  dedicated test board only; the stock-console kit stays the default.

## Limits

- The host build answers with the plan's own RTL words. Its tests cover the run logic, clause words, seed
  handling and the result file; they say nothing about the chip.
- The other FIFOs and cores are expected to behave like FIFO0 and core 0 in the RTL. No simulation of the other
  FIFOs backs that; a difference on the chip would be a finding, not an error in the expectation.
- Only clauses a board test exercises are run. More clauses need more simulated board tests.

## Consequences

- Undo: remove `silicon/xous/`, `tools/xous_plan.py`, `config/xous.toml`, `tests/test_xous_plan.py` and the
  `xous-*` Makefile targets.
