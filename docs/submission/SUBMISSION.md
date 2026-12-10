# Submission text

The text for the Dabao Open Hardware Hackathon submission form, one section per form field, with the field label as
the heading. Every number in it has a row in `docs/MEASURED.md` (checked by `make lint`); the length limits are in
`config/form_page.toml` and checked by `tests/test_submission.py`. `tools/form_page.py` turns this file into a
copy-and-paste page.

## Project Name

bio-phantoms

## One-line pitch

A plain C constant can freeze a Baochip BIO core. I mapped every phantom register access in the RTL and patched the official checker.

## Track

BIO I/O engine, Verification, Tooling

## What does it do and how does it work?

The four BIO cores on the Baochip-1x map registers x16-x31 to FIFOs, a quantum timer, GPIO and event lines. The docs
list two errata: a register field that an instruction never reads can still pop a FIFO (BUG 1) or halt the core for a
quantum (BUG 2). The toolchain patches those two. I wanted to know if that list is complete.

It is not complete, and it shows up in plain C. `#define LED_PINS 0x00FF0000u` compiles to `lui x11,0xff0`. Bits
[19:15] of that word are 30, the event register. Once the program has set an event mask, the core stops there and
waits for an event it never asked for. The official post-link check says PASS. In simulation the LED pin never
rises in 120,000 cycles.

How I checked it: I wrote down, as code, which side effects each instruction is allowed to have, then ran 1,310,224
cases on the unmodified RTL in Verilator, every 16-bit word and 1,048,576 structured 32-bit words. Each mismatch is
explained by one rule and 0 are left unexplained. A bounded formal check with SymbiYosys, to depth 25 from reset,
finds no phantom strobe outside the map.

The official check misses 288,632 of the 303,347 words that hit. With my patches to bio_errata_check.py and
clang2rustasm.py it misses 0, and the same C program runs: the LED rises at cycle 110. The patches pass bio-sim's own
tests and are filed upstream as bio-sim pull request 9 and baochip-1x issue 28.

The same method on a second block, the event register that the host and the four cores set and clear: in 22,100
cases with up to three writers in one clock cycle, 4,440 writes are lost with no error, because only one set and one
clear count per cycle.

For the board there are two paths: a replay kit for a stock Dabao that uses only the console's bio commands, and a
Xous app for a test board that runs the board cases on all 4 cores and 4 FIFOs with a seed from the chip's TRNG.
Neither has run on a board yet. `make repro` replays 26 known cases in the pinned bio-sim image, and all 26 match.

I'm not a chip designer. The RTL is open, so I could check it from a laptop in Malaysia.

## Which parts of the Baochip silicon does it use?

BIO cores: the register file of all four cores, their FIFOs, the quantum timer and the event register, through the
published RTL. The Xous app for a test board also takes its seed from the TRNG and runs as its own Xous process. So
far this is simulation of the RTL; no board run yet.

## What did you build during the hackathon?

All of the code in the repo. It started on 13 November, ten days into the hackathon. Brought in and used unchanged:
bio-sim at a pinned commit and its Docker image, the RTL and the errata page from baochip-1x (fetched at pinned
commits and checked by hash, not copied), xous-core at a pinned commit, Verilator, SymbiYosys, and bio-loader's upload
format. New: the executable spec of the BIO register table, the sweep driver and classifier, the generated errata
map, the formal properties, the C demo, the patches to bio-sim's checker and rewriter with their tests, the same
method on the event register, the board replay kit, the Xous app, and the upstream issue and pull request.

## Public source repo

https://github.com/aimanmalib/bio-phantoms

## Demo video, 2-3min

The unlisted YouTube link of the demo video.

## Write-up or blog post

https://github.com/aimanmalib/bio-phantoms/blob/main/docs/WRITEUP.md

## Open-source license

Apache-2.0

## How to build & run

Needs Docker, make, git and Python 3.11 or later.

git clone https://github.com/aimanmalib/bio-phantoms
cd bio-phantoms
make repro
make demo
make test lint

make repro checks the RTL hashes, replays 26 known cases in the pinned bio-sim image and ends with "26 cases, 26 match".
make demo first runs make fetch, which checks out the pinned upstream sources, then builds one C file three ways and
runs each build in the simulator: the stuck build never raises the pin, the control build raises it at cycle 80, the
patched build at cycle 110. make test lint runs the unit tests and checks that every number in the docs has a source.
On a board: plug in a stock Dabao and run silicon/run.sh (Linux, macOS) or silicon/run.bat (Windows). Results go to
silicon/results/.

## Tested on

BIO simulator only
