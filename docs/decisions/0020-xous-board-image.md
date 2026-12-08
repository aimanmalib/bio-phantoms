# 0020. Board build of the Xous app: developer image, kernel TRNG seed, software digest

Status: accepted

Amends: ADR 0019 (its chip side is now built; the hash engine part is dropped).

## Context

ADR 0019 left the chip side of `bio-phantoms-check` for later: the BIO block through bao1x-hal, a TRNG seed,
the hash engine for the transcript digest, and the app as its own Xous process. That code only compiles inside
the xous-core tree, and the board takes a signed image, not a crate.

## Decision

- `silicon/xous/board/` is a second crate, `bio-phantoms-board`, that implements the library's three traits on
  the chip and has the plan compiled in. `silicon/xous/board/build-image.sh` checks out the xous-core commit
  pinned in `config/upstream.toml`, adds the app under `apps-dabao/` and builds it with the tree's own
  `cargo xtask dabao bio-phantoms-board`. The output is the three UF2 files the board takes, with SHA-256 sums.
- BIO: the app claims all four cores and all four FIFOs through the BIO server, loads each program with
  `init_core` and the plan's `sfr_qdiv` value as a fixed divider, and reads and writes the FIFOs through one
  handle per FIFO. The quantum frequency the server reports goes into each reading, so a chip clock other than
  the plan's shows up as `other-clock`, not as a difference.
- Seed: 64 bits from the kernel's TRNG pool (`xous::create_server_id`), which is where the Dabao TRNG service
  takes its own seed from at the pinned commit.
- Digest: the library's software SHA-256. At the pinned commit the hash engine driver
  (`bao1x-boot/sha2-bao1x`) is for code without virtual memory or concurrency, and no Dabao service offers it
  to a process, so the app does not use it. The result file names the engine it used.
- Output: the app prints the result file between two marker lines on the USB serial console, again every
  `print_every_s` seconds, and `silicon/xous/capture.py` (pyserial only) saves one copy into `results/`.
  The start delay and the print interval are plan values from `config/xous.toml`.
- The image is signed with the public developer key, which marks the chip as a developer device and erases its
  factory secrets. `silicon/xous/FLASH.md` and the Malay guide in the kit say so first; the kit carries the
  image only when `make kit XOUS_IMAGE=<folder>` is given one, and nothing in this repository writes to a board.

## Limits

- No result from a chip yet. The image builds; it has not run on a board here.
- The cargo of newer Rust puts build-script output one folder deeper, so the tree's xtask misses utralib's
  `SVD_PATH` on the first pass; the build script copies the file and builds again.

## Consequences

- Undo: remove `silicon/xous/board/`, `silicon/xous/capture.py`, `silicon/xous/FLASH.md`,
  `silicon/ms/PASANG-PAPAN-UJIAN.txt`, the `image_dir` and `xous/` entries in `config/kit.toml`, and the two
  plan keys.
