# 0040. The hash engine table and the larger state run

Status: accepted

## Context

ADR 0039 runs the Keccak core of the hash engine from the published RTL on 18 states, with no difference from the
specification, and leaves three things for a later change: more states, a table that sets the other teams'
observations next to the RTL, and a check in `make check`.

## Decision

- `config/hash.toml` `[states] count` goes from 16 to 256 random states (same seed), so the run covers 258 states.
  Each permutation takes 5,761 core cycles; the official run, image download included, took 327 s.
- `tools/hash_spike.py` records the SHA-256 of each state's 25 result lanes (`lanes_sha256`) next to lane 0, so the
  results file stays small and still pins every lane.
- `tools/hash_map.py` writes `docs/HASH-MAP.md` from `results/hash-spike.json`. It rebuilds every input state from
  the seed, permutes it with `spec/hash_spec.py` and compares the lane digest with the recorded one; results made with
  other settings count as stale. The board table takes the other teams' observations from `[[observation]]` in
  `config/hash.toml` (their observations, linked at a commit) and sets each against one reading of the RTL run: lane
  0 of the permuted all-zero state, the order of the 32-bit halves, the steps of the "SHA3" mode, and its state size.
- `make hash-map` writes the table; `make hash-check`, part of `make check`, fails on a state that differs, stale
  results or a stale table. It needs no Docker.

## Result

- 258 of 258 states give the specification's 25 lanes, each in 5,761 core cycles. All four observations are the same
  in the RTL. A difference would show as `different` in the table, or as an unexplained state; there are none.

## Consequences

- The README and the submission can name the hash engine's Keccak core as a fifth block run from the published RTL,
  with the table as the evidence. Nothing here is a claim about silicon.
- The other modes of the engine (SHA-256, SHA-512, HMAC, BLAKE2, BLAKE3, `RIPMD`) and its bus interface are not run.
- To undo: delete `tools/hash_map.py`, `docs/HASH-MAP.md`, `tests/test_hash_map.py`, the `[map]`, `[[team]]` and
  `[[observation]]` sections of `config/hash.toml`, the `hash-map` and `hash-check` targets, this file and its row in
  `docs/DECISIONS.md`; set `count` back to 16 and rerun `make hash-spike`.
