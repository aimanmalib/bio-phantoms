# 0037. The public-key engine table and its modular operations

Status: accepted, amended by 0042 and 0044

## Context

ADR 0036 runs the published public-key engine RTL and finds every job finishing with the right answer whenever the
engine clock runs. Two numbers kinds were checked there: GCDs and J0. A reader comparing the boards with the RTL
also needs the plain modular operations that an RSA or elliptic-curve job is built from, and one table that sets
each board observation next to the RTL result.

## Decision

- After the GCDs, every scenario with a running engine clock loads a modulus n with `RSAINIT` and runs modular add
  (`0x19`) and subtract (`0x1a`) on it, for two moduli (`[[modular]]` in `config/pke.toml`). For these, `RSAINIT`
  runs with option mask 1: the H calculation stays skipped, but the second copy of n (`NT`, written to the other RAM
  bank) is loaded. With mask 3 the add and subtract results were not reduced by n, as if n were 0; the jobs earlier
  in each scenario keep mask 3, so their cycle counts in ADR 0036 do not change.
- `tools/pke_map.py` writes `docs/PKE-STALL.md` from `results/pke-spike.json`: the boards' observations
  (`[[board]]`, their measurements, linked at a commit) against the RTL outcome read from the results, and every
  numbered operation with its answer. It checks each answer again against Python integers from the recorded
  inputs. `make pke-check`, part of `make check`, fails on a wrong answer or a stale file; it needs no Docker.
- The Montgomery product (`RSAMM`, `0x12`) is left out. In this harness it returns 0 for every input tried,
  including 1 × 1, with the H calculation on or off and with or without `NT`. The default multiplier
  (`mgmr_mul.v`, selected by `mimmcr[8] = 0`) reads n from RAM word `0x100` in RSA mode. Whether the zero comes from
  the harness (for example the RAM models in `sweep/pke_models.sv.in`) or from the RTL is not traced, so no claim is
  made about it.

## Consequences

- The README and the submission can name a fourth block, with the table as the evidence: same where the boards
  finish, different where they stop.
- Tracing the Montgomery product is open work; until then the table says it is not run.
- To undo: delete `tools/pke_map.py`, `docs/PKE-STALL.md`, the `[[modular]]`, `[map]`, `[[team]]` and `[[board]]`
  sections of `config/pke.toml`, the modular lines in `tools/pke_spike.py`, the `pke-map` and `pke-check` targets,
  this file and its row in `docs/DECISIONS.md`.
