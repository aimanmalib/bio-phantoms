# 0017. History scan before the repository is public

Status: accepted

## Context

`make lint` checks the files as they are at the head. Once the repository is public, every older commit is
readable too: a host path, a private note file or an internal word that was removed later would still be
published. A scan of the whole history before the visibility change found one such hit: the message of the
repository setup commit (`e0dc0ac`), written by the hosting tool, uses a word from the internal list. That
commit only adds `.pagar/`.

## Decision

- `make history-scan` (`tools/history_scan.py`, settings in `config/history.toml`) checks every path ever
  tracked against a list of private file names, every text blob in every commit with the rules and skip list
  of `make lint`, and every commit message with the same rules.
- It runs before the repository is made public and passes with 0 problems.
- The setup commit message is accepted by its full commit id in `config/history.toml`, with the reason.
  Rewriting it would change the id of every later commit, and the docs, the measured rows and the upstream
  filing cite those ids.

## Consequences

- A new hit in history fails the scan; the fix is a new commit only if the hit is at the head, otherwise a
  history rewrite before the repository is public, recorded in a decision.
- The allow list is exact commit ids, never patterns.
