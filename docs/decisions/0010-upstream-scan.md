# 0010. Upstream scan (M5)

Status: accepted

## Context

The patched post-link check (ADR 0007) reports the register-field cases of the errata map. M5 asks whether any
BIO program in the pinned upstream sources has such a word. The programs are Rust macro invocations
(`bio_code!`, `bio_code_aligned!`) whose string items go to `global_asm!`; some are hand-written, some generated
from C by `clang2rustasm.py`. Building the Rust crates is out of reach (Xous toolchain, many dependencies).

## Decision

- Programs: every invocation of the two macros in the pinned bio-sim `sw/` and in every `.rs` file of xous-core at
  the pinned commit (not only the three fetched paths), found by a small Rust lexer (`tools/rust_bio_code.py`:
  comments, char literals, raw strings, `concat!`). The scan adds `*.rs` to the xous-core sparse checkout.
- Assembly: as the macros do it (a 4-byte header word the loader skips, then the items), with zig's LLVM
  assembler (the one rustc uses) for `generic_rv32+m+a+c`: the macros set no `.option rvc`, and Xous builds for
  riscv32imac. Linker relaxation is off; local branches are resolved by the assembler. Toolchain image and
  container rules of `make demo` (no network, one CPU).
- Check: each instruction item on its own bytes (`scan_linked_code` of the patched `bio_errata_check.py`), so data
  directives and alignment never shift the decoding. Words with a `.text` relocation hold an absolute address;
  they are checked as linked at 0 and counted.
- A program that does not assemble (not valid Rust, or an assembler error) is listed with the reason, not
  repaired.
- The event case needs a mask that is not 0, which a static scan cannot know. The report says whether each hit
  program writes x27, and `config/scan.toml` `[[notes]]` holds what was read from the sources by hand.

## Consequences

- `make upstream-scan` rewrites `results/upstream-scan.json` and `docs/UPSTREAM-SCAN.md`; `make
  upstream-scan-check` fails when they are stale. Not part of `make check` (needs the container).
- Undo: delete the two outputs and the tool; nothing else reads them.
