# 0011. Board test programs and their RTL expectations

Status: accepted

## Context

The stock dabao-console (`apps-dabao/dabao-console/src/cmds/bio.rs`) is the only way to run code on a Dabao without
flashing firmware. It loads one program on one core, sets the quantum divider from `bio clk <hz>`, and lets the host
push to and read from FIFO0 (`bio tx`, `bio rx`). Nothing else on the core is visible. The board result has to be
compared with something, and that something must come from the RTL, not from hand.

## Decision

- Programs are lists of instruction words in `config/silicon.toml`; `silicon/gen.py` writes them little-endian to
  `silicon/bins/<id>.bin`. A unit test decodes each word with `spec/bio_spec.py` and checks it against its `asm`
  text. No assembler or toolchain is involved.
- Observation is through FIFO0 only: programs push marker words with `addi x16,x0,<n>`. A phantom that stops the
  core shows as a missing marker; a phantom FIFO0 pop shows as a missing host word.
- Each program runs in the pinned bio-sim image with the console's setup: the two FIFO0 level triggers that
  `BioLoader::new` programs (event bit 24 = level 0, bit 25 = level at least 1), the integer divider that bao1x-hal
  `compute_dividers` picks for the configured `bio clk` value (ported in `gen.py`, unit-tested), core 0, then the
  test's `rx`/`tx` steps. Each `rx` step runs `phase_cycles` fast-clock cycles and drains FIFO0.
- Two clocks: 700 MHz / 255 and 700 MHz / 256. `repro/RESULTS.md` shows the phantom quantum wait ending with the
  odd divider and not with the even one, so both are needed.
- The event case (H2) masks bit 25, so the core waits until the host pushes a word; the BUG 1 case starts with an
  empty FIFO0, so the phantom pop takes the host's word.

## Limits

- The board's fast clock is assumed to be 700 MHz. The console logs the frequency it set ("Actual quantum
  frequency"); `silicon/replay.py` has to record it, and a different divider means a different expectation.
- A word missing after `phase_cycles` cycles is recorded as absent; the board waits seconds. A wait that ends between
  the two would differ, and that is a finding, not an error in the expectation.
- The console claims any free core (`CoreRequirement::Any`) and logs which one. The expectations are for core 0;
  the replay records the core the board reports.

## Consequences

- `make silicon` rewrites `silicon/bins/` and `silicon/expected.json`; `make silicon-check` (part of `make check`)
  fails when they are stale.
- Undo: delete `silicon/` and `config/silicon.toml`; nothing else reads them.
