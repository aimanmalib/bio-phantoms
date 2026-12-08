# Contributing

Thank you for reading this. bio-phantoms maps the phantom register accesses of the Baochip
BIO cores from the published RTL and keeps every number reproducible. Contributions that keep
that property are welcome: new replay cases, fixes to the tools, corrections to the documents,
and board results.

## Before you start

- Needs Docker, `make`, `git` and Python `>= 3.11` (standard library only on the host side).
- Run `make check` before every commit. It runs the unit tests, the documentation lint and the
  quick replay. The longer targets (`make repro`, `make events-sweep`, `make formal-find`) are
  listed at the top of the `Makefile`.
- The upstream sources (bio-sim, the Baochip RTL, Xous) are fetched at build time into `build/`
  and pinned by hash in `config/upstream.toml`. Do not copy upstream RTL into this repository.

## How the repository is kept honest

- Settings live in `config/`, not in code. A tool reads its `.toml` file; change the value
  there and regenerate.
- Every number in `README.md`, `docs/METHOD.md` and `docs/submission/SUBMISSION.md` has a row in
  `docs/MEASURED.md` with the command that produced it. `make lint` fails otherwise.
- Generated files (`docs/ERRATA-MAP.md`, `docs/EVENTS-MAP.md`, the figures, the logo and the
  link card) have a `-check` target in `make check`. Edit the generator or its settings, never
  the output.
- A design decision gets a record in `docs/decisions/NNNN-slug.md` and one row in
  `docs/DECISIONS.md`. A new record that replaces an old one says so; the old record is not
  rewritten.
- A bug fix comes with a test that fails on the old code.

## Reporting a finding

A finding is a case where the BIO RTL, the simulator or a board does something the published
documents do not lead you to expect. Use the "Finding" issue template and include the
instruction word or program, the command you ran, and what you expected.

If the finding looks like a security problem (one core reaching another core's state, a way
past the DMA address filter, an access outside the documented range), do not open an issue:
follow [SECURITY.md](SECURITY.md).

## Board results

Board runs go into `silicon/results/` as the JSON file that `silicon/replay.py` or
`silicon/xous/capture.py` writes. A result from someone else's board is credited to the name
they give; it is never described as a run by the maintainer.

## Pull requests

Keep a pull request to one change, explain why in the description, and fill in the checklist
in the template. Commit messages are plain English in the imperative mood.

By contributing you agree that your contribution is licensed under the Apache License 2.0
(see [LICENSE](LICENSE)), and you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
