# 0039. Simulating the Keccak core of the hash engine

Status: accepted

## Context

The Baochip-1x crypto block has a hash engine (`combohasha.sv`, `hashcore.sv`) whose "SHA3" mode runs the Keccak core
`crypto_hash/rtl/hashcore_sha3.sv`. Two other teams use that mode on their Dabao boards, and these are their
observations, not ours:

- [Light client signer](https://github.com/Fishbiscuit/light-client-signer/blob/15f6321f041916c74762c179daf87a29ebc7f778/findings.md)
  (finding 116, their board measurement): Keccak-f[1600] of the all-zero state gives lane 0 = `f1258f7940e1dde7`,
  with no byte swap and the high 32-bit word of each lane first.
- [Trust Issues](https://github.com/debjit-bw/dabao-hardware-experiments/blob/87e57a75903aafb9e2ee4d6e803b2b0a9254d791/docs/hash-engine.md)
  (section "Keccak hiding behind SHA3"): from reading the RTL, the mode loads the 200-byte state, runs the 24
  rounds and writes the state back, with no padding; their driver pads in software and runs every permutation on
  the engine.

Neither team ran the core's RTL. The public-key engine of the same block already runs here in Verilator (ADR 0036).

## Decision

- Write an executable specification first: `spec/hash_spec.py` (standard library only) computes the round
  constants and rotation offsets from their definitions in NIST FIPS 202, not from typed tables. Its SHA3-256 must
  equal `hashlib.sha3_256` at every padding boundary, which shows the permutation is the standard one
  (`tests/test_hash_spec.py`, which also turns red when one rotation offset is changed).
- The core takes its rotation offsets, pi destinations and round constants from a parameter area of its RAM.
  `hash_spec.rtl_tables` derives those 29 words from the specification. At build time `tools/hash_spike.py` checks
  them against the words the core's own testbench (`tb_sha3`, in the same RTL file) loads.
- Simulate the published core at baochip-1x `750f0e84` in Verilator 5.020 (the pinned bio-sim image), with the core
  as the top module and a harness of our own, `sweep/hash_main.cpp`, playing what surrounds it in the chip: a RAM
  with a registered read and one more register stage, and the five lane registers. Inputs: the all-zero state, its
  permutation, and 16 random states from a fixed seed (`config/hash.toml`). Every lane of every result is compared
  with the specification.
- Two things the core alone does not show are read from the RTL with line numbers and checked by the tool on every
  run: the steps of the SHA3 mode in `combohasha.sv`, and the order of the two 32-bit halves of each lane in
  `hashcore.sv`.
- The RTL files are fetched at build time, checked against `config/hash-rtl.sha256` and never copied here.

## Result

- All 18 states give the same 25 lanes in the RTL as in the specification, each in 5,761 core cycles. The all-zero
  state gives lane 0 = `f1258f7940e1dde7`, the value their board read.
- Control: with one round constant changed in the harness's tables, all 18 states differ, so the comparison does
  depend on the RTL run.
- The parameter words derived from FIPS 202 are equal to the core testbench's.
- `combohasha.sv` line 311: the SHA3 mode goes from loading the message to the permutation (`MFSM_HF`) to writing
  the state back, with no padding step; line 533 sets the message and state sizes to 50 32-bit words (1600 bits).
  `hashcore.sv` lines 180 and 183: a 64-bit lane takes two consecutive 32-bit addresses, and the high half is written
  first. That agrees with both teams' observations.

## Consequences

- The hash engine's Keccak core is a fifth block this repository runs in the RTL, with no difference found. A table
  of their observations against the RTL, a larger set of states, `make hash-check` and the README line come in a
  later change; until then no README claim is made.
- Nothing here is a claim about silicon: "their board" is their measurement, linked at a commit; the simulation is
  "the published RTL".
- `make hash-spike` needs Docker and the network, like the other RTL targets.
- To undo: delete `spec/hash_spec.py`, `tools/hash_spike.py`, `sweep/hash_main.cpp`, `config/hash.toml`,
  `config/hash-rtl.sha256`, `results/hash-spike.json`, `tests/test_hash_spec.py`, the `hash-spike` target of the
  `Makefile`, this file and its row in `docs/DECISIONS.md`.
