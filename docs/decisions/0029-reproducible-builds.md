# 0029. Same bytes from clean builds on two machines

Status: accepted

## Context

The C demo binaries in `silicon/demo/` and the Xous board image are what a board owner would load. A reader who
cannot run the board can still ask whether the files we publish are the files the source gives. Earlier rows in
`docs/MEASURED.md` showed two builds of the Xous image on one build machine giving the same hashes, and
`make board-demo-check` compares a local `make demo` with the tracked binaries, but no record put builds from
different machines side by side.

The Reproducible Builds project defines a build as reproducible when, given the same source, build environment
and build instructions, any party can recreate bit-for-bit identical copies of the specified artifacts
(https://reproducible-builds.org/docs/definition/).

## Decision

- `tools/reproducible.py record` hashes the files listed in `config/reproducible.toml` (the three demo binaries
  and, when given the image folder, `loader.uf2`, `xous.uf2` and `apps.uf2`) and stores the SHA-256, the size, the
  source commit and what tells the machine apart: kernel, processor, processor count and boot id. `make
  reproducible` runs it after `make demo`.
- `tools/reproducible.py compare` exits 1 when a file has more than one hash, was built fewer than twice, or when
  two records share a boot id.
- The environment is the one the repository already pins: the firmware toolchain image (base image digest and
  ziglang wheel hash in `config/demo.toml`), the bio-sim and xous-core commits in `config/upstream.toml`, and
  rustc 1.100.1 for the Xous image. The image build already passes `--no-timestamp`.
- Each build starts from `git archive` of one commit on a fresh virtual machine, so nothing from an earlier build
  is reused. The comparison is kept in `results/reproducible.json`; a unit test checks that file against the
  tracked demo binaries.

## Consequences

- A reader can repeat the check: `make demo`, `make reproducible`, then compare the record with
  `results/reproducible.json`.
- The Xous image keeps the absolute path of the Cargo registry in panic messages, so the Cargo home folder is part
  of the build environment. Builds on 8 December with Cargo under `/cache/cargo` gave other hashes for all three
  UF2 files than the builds kept here (Cargo in the build user's home folder). The demo binaries carry no such path.
- The claim covers the listed files at the recorded commit only. A change to the Xous app moves `apps.uf2`
  (panic messages carry line numbers), so the comparison has to be run again after such a change.

Rollback: remove the `reproducible` target, `tools/reproducible.py`, `config/reproducible.toml`, the test and
`results/reproducible.json`, and the lines in the README and the write-up that point to them.
