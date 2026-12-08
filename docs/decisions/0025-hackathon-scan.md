# 0025. Scan the BIO programs of other public entries as data

Status: accepted

## Context

The upstream scan ([ADR 0010](0010-upstream-scan.md)) checks the BIO programs of the pinned bio-sim and
xous-core sources. Other entries of the same event also write BIO programs, in Rust `bio_code!` macros, in
assembly files and in C. They are a second, independent set of real programs for the same core: a test of how
often the register-field errata show up in code that people write for the chip, and of how far the official
check covers them. Those repositories are someone else's work, some of them without a licence, and their
build scripts are not ours to run.

## Decision

- `tools/hackathon_scan.py` (`make hackathon-scan`) checks out each repository listed in
  `config/hackathon_scan.toml` at one pinned commit under `build/` (not tracked).
- Their code is read as text only: `bio_code!` programs with `tools/rust_bio_code.py`, assembly files line
  by line. Both are assembled with this repository's toolchain in a container without network
  (`tools/upstream_scan.py` `assemble`, shared with the upstream scan). No build script, program or test of
  another project is run. C sources are counted and not compiled; a program generated from them is scanned
  when it is committed. Files that are a build step (compiler output before clang2rustasm) are listed in the
  settings and shown with that reason.
- Both checks run: the official bio-sim check and the patched one. A word is live when it acts every time it
  runs, or waits on an event in a program that writes the event mask; latent when it can only wait on an event
  and the program never writes x27.
- Programs with the same bytes as an upstream program or an earlier program of the scan are counted once.
- `results/hackathon-scan.json` keeps the bytes of every instruction item and the instruction text of the
  reported items only, not the source files. `make hackathon-scan-check` (in `make check`) redoes both checks
  and `docs/HACKATHON-SCAN.md` from that file, with no network and no container.
- The page names projects by repository name; the addresses are in the settings file. Nothing is reported
  to the authors: no issue, pull request or comment in their repositories.

## Consequences

- The scan covers what can be read without building: C-only programs and programs loaded as binary words
  are not counted, and the page says so per repository.
- A new entry is one `[[repos]]` block and `make hackathon-scan`.
- To undo: delete `tools/hackathon_scan.py`, its template, settings, test, result and page, and the two
  Makefile targets.
