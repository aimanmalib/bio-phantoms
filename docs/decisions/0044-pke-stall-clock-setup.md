# 0044. PKE stall: clock setup, not a chip–RTL difference

Status: accepted

## Context

ADR 0036 ran the public-key engine from the published RTL and found class B: every job finishes with Python's
answer whenever the engine clock runs, and the modulus setup stops in control state `0x71` only with that clock
stopped. Two other teams' boards stop in `0x71` while one of them measured the engine clock net running, so ADR 0036
and `docs/PKE-STALL.md` concluded that the chip and the published RTL differ in a part this simulation
does not model.

A third team's SDK (`ArmstrongSubero/dabao-sdk` at `fcf8a388`, `src/bao1x/hardware_pke/pke.c`, lines 86 and 87)
sets PLL1 to VCO / 12 and the PKE divider to 0xFF before every engine operation, with the note that boot1 leaves
PLL1 at the raw VCO, "where the PKE fails". Their entry reports P-256 signatures, X25519 and Ed25519 on the board
with that driver. This is their measurement, not ours.

## Decision

- The conclusion of `docs/PKE-STALL.md` (written by `tools/pke_map.py`) names clock setup on the board as the
  likely cause of the two stalls, links the SDK lines at a pinned commit (`config/pke.toml` `[clock_source]`), and
  says that this simulation drives the engine clock directly and cannot confirm it.
- The README, its Malay version and the write-up say the same in one clause each; none of them says the chip
  differs from the RTL.
- The simulation, its results and the class (B) do not change.

## Consequences

- A test in `tests/test_pke_map.py` checks that the map links the pinned SDK lines and names clock setup on the
  board as the likely cause.
- ADR 0036, 0037 and 0042 are amended by this record; their text is kept as written.
- If a board run with the engine clock set as in that SDK still stops in `0x71`, this record is replaced.
