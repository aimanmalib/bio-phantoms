# 0045. Other teams' BIO board records, set against the RTL maps

Status: accepted

## Context

This repository has no board result of its own: "Tested on" says BIO simulator only. Other teams of the event did
run BIO programs on Dabao boards and published logs and readings in their repositories. The public-key engine page
(`docs/PKE-STALL.md`, ADR 0037) already sets two teams' board measurements against the published RTL; the BIO
maps (`docs/FIFO-MAP.md`, `docs/HACKATHON-SCAN.md`) had no such view.

## Decision

- `config/bio_boards.toml` lists one row per public board record: the team's repository at a pinned 40-hex commit,
  one file and its lines, a quote of at most two lines, the part of the BIO it used, the source of the RTL cell
  (`fifo`, `scan` or `none`) and a verdict with its reason.
- The verdict is one of three: "matches the published RTL", "differs from the published RTL", "cannot be judged
  from the log". A row with nothing in this repository to compare it to must say "cannot be judged from the log".
  The page compares records with the RTL model; it does not grade other teams' projects, and words such as "bug",
  "mistake" or "wrong" fail the check.
- `tools/bio_boards.py` writes `docs/BIO-BOARDS.md`; the RTL cells are computed from tracked results
  (`results/fifo-classes.json`, and the hackathon scan of the same repository at the same commit). `make
  bio-boards-check` is part of `make check`.
- Their repositories are read as data at the pinned commit (`gh api`), nothing of theirs is built or run, and no
  issue, pull request or comment is opened on them.

## Consequences

- The page states other teams' board results as theirs, linked at a commit; it adds no silicon claim of this
  repository.
- When a listed repository is added to the hackathon scan, its row can move from `none` to `scan`.
- A pinned commit cut short, a verdict outside the three or a stale page makes `make check` fail
  (`tests/test_bio_boards.py`).
