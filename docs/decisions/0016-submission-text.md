# 0016. Submission text

Status: accepted, amended by 0038

## Context

The submission form asks for a project direction, a link and a free-text description. The planned text had slots
for measured facts and two phrases with no measurement behind them: a constant (0x55AA55AA) said to halt the core
on the quantum, and a board run said to take two minutes.

## Decision

- The form text lives in `docs/submission/SUBMISSION.md`, with the same AI disclosure as the README.
- Its numbers are linted like the README's: `config/lint.toml` lists it in `number_docs`, so each number needs a
  row in `docs/MEASURED.md`, and an unfilled TBD slot (`tbd_marker` in `config/lint.toml`) fails after the freeze date.
- The quantum example is the replayed case `lui x6,0xA0` (`repro/cases.toml`, `h1-lui-*`), not an unmeasured
  constant. The board time is left out until a board has run the kit.
- Board and upstream status are stated as they are on the day: not run on a board, not filed upstream. When either
  changes, the README and this text change together, and the AI disclosure gains ", and I ran the board" only if
  the author ran it.

## Consequences

The text claims nothing the repository does not measure. It has to be re-read against `docs/MEASURED.md` after any
board run or upstream filing before it is submitted.
