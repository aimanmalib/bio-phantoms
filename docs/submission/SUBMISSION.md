# Submission text

The text for the Dabao Open Hardware Hackathon submission form, one section per form field, with the field label as
the heading. Every number in it has a row in `docs/MEASURED.md` (checked by `make lint`); the length limits are in
`config/form_page.toml` and checked by `tests/test_submission.py`. `tools/form_page.py` turns this file into a
copy-and-paste page.

## Project Name

bio-phantoms

## One-line pitch

One C constant can freeze a Baochip BIO core, and the official check passes it. I mapped every case from the RTL and patched the check.

## Track

Verification, BIO I/O engine, Tooling, Xous (Rust OS)

## What does it do and how does it work?

The Baochip-1x has four BIO cores for real-time I/O. Their registers x16 to x31 are FIFOs, a quantum timer, GPIO and
event lines, not storage. The docs list two errata: a register field that an instruction never reads can still pop a
FIFO (BUG 1) or halt the core (BUG 2). The toolchain checks for those two. I wanted to know if that list is complete.

It is not, and plain C can hit it. `#define LED_PINS 0x00FF0000u` compiles to `lui x11,0xff0`. Bits 19 to 15 of that
word are 30, the event register. Once the program sets an event mask, the core stops on that line and waits for an
event it never asked for. The official post-link check says PASS. In simulation the LED pin never rises in 120,000
cycles. `li x9, 1000000` has the same field, and two BIO programs in another team's repo contain it. It is latent
there: they never set an event mask.

How I checked: I wrote down, as code, which side effects each instruction may have. Then I ran 1,310,224 cases on the
unmodified RTL in Verilator. Every mismatch matches one written rule; 0 are left over. A bounded SymbiYosys check,
depth 25 from reset, finds no phantom access outside the map.

What works today: the official check misses 288,632 of the 303,347 words that hit a phantom register. With my patches
to bio_errata_check.py and clang2rustasm.py it misses 0, and the same C file lights its pin at cycle 110. `make repro`
replays 26 known cases in the pinned bio-sim image and all 26 match. Public CI runs it on every push. The patches are
filed as bio-sim pull requests 9 and 11, xous-core pull request 1035 and baochip-1x issue 28.

The same method found lost writes in two more places: the event register (4,440 of 22,100 cases), and FIFO writes that
are documented to halt when contested (1,184 of 2,272). Two other teams saw the public-key engine hang on their
boards. The published RTL finishes the same jobs, so the likely cause is clock setup.

On a board: a volunteer ran my replay kit on 12 December, but the board sat in its boot loader and no test ran. The
kit now sends `boot` first. Every number above comes from the RTL, not from silicon.

Next: run the kit on a real Dabao, and get the patched check merged upstream.

## Which parts of the Baochip silicon does it use?

BIO cores, MMU / Xous, Crypto / Signing

## What did you build during the hackathon?

All of the code in the repo is new. I started on 13 November, ten days into the hackathon.

New: the executable spec of the BIO register table, the sweep driver and classifier, the generated errata map, the
formal properties, the C demo, the patches to bio-sim's check and rewriter with their tests, the event register and FIFO
sweeps with their maps, Verilator harnesses for two engines of the crypto block (public-key, and the Keccak core of the hash engine), each with a table of two other teams' board results against the published RTL, the board replay kit, the Xous app, the scan of other entries, the upstream issue, and the pull requests to bio-sim and
xous-core. The Xous app runs as a Xous process under the kernel in hosted mode (make xous-emu, 608 of 608 readings
match); its BIO answers come from the RTL table, not the chip.

Brought in and used unchanged, at pinned commits: bio-sim and its Docker image, the RTL and the errata page from
baochip-1x (fetched and checked by hash, not copied), xous-core, Verilator, SymbiYosys, and bio-loader's upload
format.

## Why did you build it and what problem does it solve?

Anyone who writes a BIO program can hit this with a normal constant, and the core stalls with no error message. Teams
in this hackathon already ship BIO code to real boards, and one team's repo has the latent word in two programs. The
patched check catches these words right after linking, before they reach a board. The full list also helps whoever
maintains bio-sim. I picked this because the RTL is published. On a closed chip I could not have checked any of it.

## How did you use AI and for what?

I used Claude Code (Anthropic) to write the code, tests and docs in this repo, and the video script. The narration is
my voice, cloned with ElevenLabs.

## Public source repo

https://github.com/aimanmalib/bio-phantoms

## Demo video, 2-3min

https://youtu.be/79bKEI8wahQ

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

## If shortlisted, 10-minute live demo on video call?

No, judge from the video
