# Demo: plain C that stops a BIO core

`main.c` is a short C program in the style of the bio-sim examples: it sets an event mask,
drives eight LEDs on GPIO 16-23 (`LED_PINS = 0x00FF0000`), and then waits for events.
It has no inline assembly beyond the helpers in bio-sim's `bio.h`.

`make demo` (after `make fetch`) does the following, with no change to any upstream file:

1. Copies bio-sim's `sw/` tree at the pinned commit into `build/demo/sw` and adds `main.c` as a module.
2. Builds it with bio-sim's own flow (`python3 -m ziglang build -Dmodule=stuck -Demit-listing=true`):
   clang, `clang2rustasm.py` with its errata patches, the post-link errata check, and an objdump listing.
   The toolchain image comes from `Dockerfile` here (zig from PyPI with a pinned hash, Ubuntu's RISC-V objdump).
3. Builds a control: the same source with one line added first, `#define LED_PINS 0x00F00000u`
   (LEDs on GPIO 20-23 instead).
4. Runs both binaries in the pinned bio-sim image and watches the lowest LED pin.
5. Builds the demo with the patched tools (below) and runs it too.
6. Writes `RESULTS.md` and exits 1 if the outcome below changes.

## What it shows

See `RESULTS.md` for the generated table and listing.

- The compiler loads the LED constant with `lui x11,0xff0`. Bits [19:15] of that instruction are
  `11110` = 30, the event register, and the instruction runs after the event mask is set.
- The official post-link check passes for both builds; it looks for fields 16-19 in this position, not 30.
- In simulation the control LED pin rises; the demo LED pin never rises within the cycle limit.
  The core stops at the `lui`, waiting for an event the program never asked for.

## Patched build

`make demo` also builds the unchanged `main.c` a third time, with a second copy of bio-sim's `sw/` to which
the patches in `upstream/patches/` are applied (decision record 0007).

- The patched `clang2rustasm.py` replaces `lui x11,0xff0` with `lui x11,0xf00` plus a short sequence that adds
  the cleared bits through `x5` (saved and restored on the stack), the same technique it already uses for BUG 1.
- No U-type word with a phantom rs1 field is left, the patched post-link check passes, and the LED pin rises.
- The patched check reports the original `lui x11,0xff0` as `phantom-rs1-event`; a test added by patch 0001
  uses this word.
