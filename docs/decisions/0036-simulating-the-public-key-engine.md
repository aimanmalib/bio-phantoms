# 0036. Simulating the public-key engine

Status: accepted, amended by 0044

## Context

The Baochip-1x crypto block has a public-key engine (`pke.sv`, with its compute core in `crypto_pke/rtl/`). Two
other teams ran it on their Dabao boards, and these are their board measurements, not ours:

- [Trust Issues](https://github.com/debjit-bw/dabao-hardware-experiments/blob/87e57a75903aafb9e2ee4d6e803b2b0a9254d791/docs/pke.md)
  (A0 board, 28 Nov): setting up the BLS12-381 prime and a plain GCD(12, 18) both hang in the compute core; the
  inputs load. Their frequency counter measured the engine clock running at 41 MHz.
- [Light client signer](https://github.com/Fishbiscuit/light-client-signer/blob/15f6321f041916c74762c179daf87a29ebc7f778/findings.md)
  (findings 128, 134, 137 and 143): a job that only loads operands (`INVINIT`) finishes; every job that needs the
  compute core times out in control state `0x71` (J0, the Montgomery constant); a write of `0x5A` to the crypto
  block's reset register returns the engine to idle. Both teams wrote that the next step would be simulating the RTL.

The chip vendor's own Verilator build leaves the engine out: `sce.sv` instantiates `pke` only under `FULL_CHIP`,
with the comment "the verilator simulation doesn't include this". This repository already builds RTL in the pinned
bio-sim image for the BIO blocks.

## Decision

- Simulate the published engine RTL at baochip-1x `750f0e84` in Verilator 5.020 (the version in the pinned bio-sim
  image). `tools/pke_spike.py` fetches the 22 files it compiles at build time, checks each against
  `config/pke-rtl.sha256` and never copies them here; `make pke-spike` builds, runs and writes
  `results/pke-spike.json`.
- The harness is ours: `sweep/pke_top.sv.in` (the whole engine, with APB as plain ports and the two DMA channel ports
  answered by `sweep/pke_main.cpp`, which plays the crypto RAM segments) and `sweep/pke_core_top.sv.in` (the compute
  core alone). `sweep/pke_models.sv.in` holds plain models of the cells the published RTL instantiates but does not
  publish: clock gate and buffer, the RAM test muxes, the two RAM macros, and the AHB debug bridge (never selected).
  The flags in `config/pke.toml` let Verilator 5.020 accept the RTL: delays in the RAM wrappers are ignored, and
  the one unsupported construct waived (`mac_cell.sv`) is in the alternative multiplier, which these runs do not
  select. The SystemVerilog harness files are kept as `.sv.in` and copied to `.sv` only in the build folder, so the
  repository tracks no `.sv` file other than the formal spec.
- The bus clock and the engine clock are separate inputs. Four scenarios: engine clock at the bus clock rate, at a
  third of it, at twice it, and stopped (then started again). Each runs `INVINIT`, then `RSAINIT` (operand load, J0),
  then four GCDs whose answers are compared with Python's `math.gcd`. The compute core alone computes J0 for three
  moduli; the answer is compared with -n⁻¹ mod 2²⁵⁶.
- The result is judged by the control state machine and the answers: A = stuck in `0x71` with the engine clock
  running; B = right answers whenever the engine clock runs, and the board's signature (`INVINIT` finishes, `RSAINIT`
  stops in `0x71`) only with the engine clock stopped; C = anything else.

## Result (verdict B)

- With the engine clock running, at all three ratios, every job finishes and every answer is right: `INVINIT` in 56 bus
  cycles; `RSAINIT` passes through `0x71` and finishes (1,325 bus cycles at the same rate); GCD(12, 18) = 6 and the
  three larger GCDs are right; the core alone finishes J0 in 1,281 engine cycles with the right constant.
- With the engine clock stopped, the run matches the boards: `INVINIT` finishes, `RSAINIT` stops in `0x71`. When the
  clock starts again, the job finishes.
- So in the published RTL, the only scenario here that stops in `0x71` is an engine clock that does not reach the
  core, while Trust Issues measured that clock net (`clkpke`, the net the frequency counter in `sysctrl.sv` samples)
  running. In the RTL that net passes through `soc_top.sv`, `soc_coresub.sv`, `sce.sv` and `pke.sv` to the core with
  no gate on the way; J0 uses only registers (`QRegCal.sv`, no RAM, no clock gate), and the start and done pulses
  cross with toggle synchronisers. The two "tapeout deviation" notes in the files touch the masking LFSR and a package
  constant, not this path. The chip therefore behaves differently from the published RTL in a part this simulation
  does not model, for example the netlist, timing in the engine clock domain, or its clock or reset tree. This
  simulation does not tell which.

## Consequences

- The engine is a fourth block this repository runs in the RTL. A table of the boards' observations against the
  RTL, `make pke-check` and the README line come in a later change; until then no README claim is made.
- Nothing here is a claim about silicon: "their board" is their measurement, linked at a commit; the simulation is
  "the published RTL".
- `make pke-spike` needs Docker and the network, like the other RTL targets.
- To undo: delete `tools/pke_spike.py`, `sweep/pke_*`, `config/pke.toml`, `config/pke-rtl.sha256`,
  `results/pke-spike.json`, the `pke-spike` target of the `Makefile`, this file and its row in `docs/DECISIONS.md`.
