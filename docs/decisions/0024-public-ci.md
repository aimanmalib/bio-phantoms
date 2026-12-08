# 0024. Public CI on GitHub Actions

Status: accepted

## Context

Until now every check ran on the author's machine or on a private build service, so a reader of the
repository could not see that the commands in "Judges in 2 minutes" pass on a clean checkout. A
reviewer of an earlier version noted the missing public CI. The heavy jobs (the full RTL sweeps, the
formal checks, the board image build) take from minutes to hours and need images that are built
locally; they do not fit a free hosted runner.

## Decision

- `.github/workflows/ci.yml` runs on every push and pull request on `ubuntu-24.04`, with
  `permissions: contents: read`, no secrets and `timeout-minutes: 30`.
- Steps: `make test`, `make lint`, `make repro` (pulls the bio-sim image by the digest pinned in
  `config/upstream.toml` and replays every known case), then `git diff --exit-code`, so a replay that
  changes `repro/RESULTS.md` fails the run.
- The checkout action is pinned by commit, and the checkout does not keep the token.
- The heavy targets stay local and are listed in the `Makefile` header; their results are committed
  and checked by `make test` and the `*-check` targets.
- The README header shows the workflow badge.

## Consequences

- Anyone can see the result of the same three commands for every commit.
- A change of the pinned image digest, or a change of behaviour in the image, shows up as a failed run.
- To undo: delete `.github/workflows/ci.yml` and the badge.
