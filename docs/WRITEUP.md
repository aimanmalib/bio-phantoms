# A C constant that stops a Baochip BIO core

bio-phantoms for readers who do not work on chips. Commands and details: `docs/METHOD.md`; every number below has a
row in `docs/MEASURED.md`.

## The problem in two sentences

The Baochip-1x has four small RISC-V cores, the BIO, that drive pins in real time, and their registers x16 to x31 are
not plain storage but FIFOs, a timer, GPIO and an event line, so merely naming one of them in an instruction can pop
a FIFO or pause the core. The documentation lists two such cases and the official tools check for those two; I
wanted to know whether that list is complete. It is not.

## What goes wrong

A RISC-V instruction is a 32-bit word cut into fields. Some fields name registers, others hold a number. In the BIO,
a few bits that hold a number in one instruction are still read by the hardware as a register name, and the core
acts on that register.

<p align="center"><img src="media/bitfield.svg" width="720" alt="Bit diagram of the word lui x11,0xff0: the instruction reads no register, but the BIO core decodes bits 19 to 15 as register 30, halt to event, and waits"></p>

The C line `#define LED_PINS 0x00FF0000u`
compiles to `lui x11,0xff0`, which loads a constant and reads no register. Bits 19 to 15 of that word
are 30, the event register. Once the program has set an event mask, the core stops at
this instruction and waits for an event it never asked for. The official post-link check reports PASS.

<p align="center"><img src="media/waveform.svg" width="720" alt="LED pin traces from the demo: the control build rises at cycle 80, the patched build at cycle 110, the stuck build never rises in 120,000 cycles"></p>

The second figure is the LED pin from `make demo`, three builds of one C file in simulation. With another
constant it rises at cycle 80. The build above passes the official check and never rises. Built from the same source with the patched tools, it rises at cycle 110.

## What I found

The documented cases cover two register numbers in some instructions. The published RTL has more: other
instructions and 16-bit words that hit the same registers, register 30 (the case above), FIFO reads during a pause
that drain the FIFO, and multi-cycle or illegal instructions that pop a FIFO until it is empty and then stall. Over
the sweep the official check misses 288,632 of the 303,347 instruction words that hit a phantom register; most are
illegal encodings, and among legal instructions it misses 7,196 of 18,551 (`lui`, `auipc`, `fence`, `mul`). With my
patches to the official checker and to the C-to-assembly rewriter it misses 0. One row per class, with
examples: `docs/ERRATA-MAP.md`.

## How it was checked

1. **Write down what is allowed.** `spec/bio_spec.py` says, for any instruction word, which
   registers it may read and write by the RISC-V rules and the BIO register table.
2. **Run the real design.** The chip's published RTL, unmodified and fetched at a pinned commit, runs in Verilator:
   every 16-bit word and 1,048,576 structured 32-bit words, 1,310,224 cases in all.
3. **Explain every difference.** Each case where the hardware did more than the specification allows matches
   one written rule. 0 are left unexplained.
4. **Look past the sweep.** A bounded formal check with SymbiYosys finds no phantom access outside the map up to
   depth 25 from reset. It is bounded, not a full proof.
5. **Fix the tools and look at real programs.** The patches pass bio-sim's own tests and are filed upstream
   (bio-sim #9 and #11, xous-core #1035, baochip-1x #28). A scan of the upstream BIO programs found 11 words in 9 programs
   with a field of 30 on `lui`, none of them live, and a scan of 27 programs from 23 other public hackathon entries is
   in `docs/HACKATHON-SCAN.md`.

## More blocks: events, FIFOs, two crypto engines

The same method on two other BIO blocks, 0 cases unexplained in each. The event register: when two
writers hit it in one cycle, one set and one clear count (host, core 0, 1, 2, 3 in order); the rest are lost with
no error (4,440 of 22,100 cases, `docs/EVENTS-MAP.md`). The FIFOs: a contested core write, documented to halt,
carries on and its value is lost (1,184 writes in 2,272 cases); a FIFO documented as 8 deep takes a ninth entry
(`docs/FIFO-MAP.md`).

Two other teams' boards stop the crypto block's public-key engine in state `0x71`; the published RTL gives Python's
answer to all 17 operations unless its engine clock stops, which points to clock setup on the board
(`docs/PKE-STALL.md`). The hash engine's Keccak core gives FIPS 202 lanes for 258 states, and their board readings
agree with it (`docs/HASH-MAP.md`). Other teams' BIO board logs:
`docs/BIO-BOARDS.md`.

## The board

Not my board: [Armstrong Subero](https://github.com/ArmstrongSubero) (Bao ECU) ran the kit. Bare metal: 16 of 18,
no log; under Xous, 18 of 18 with logs (`silicon/results/`), the version gate skipped for a
self-built image (`firmware_note`). Two ways:

- A replay kit for a stock board (`silicon/run.sh`, `silicon/run.bat`). It loads short test programs through the
  console's `bio` commands, with no firmware change, and compares the reads with the RTL's.
- A Xous app for a test board (`silicon/xous/`) that runs the cases on all four cores and their FIFOs.

Both are tested against a fake console and a host build.

## Check it yourself

You need Docker, `make`, `git` and Python 3.11 or later.

```
git clone https://github.com/aimanmalib/bio-phantoms && cd bio-phantoms
make repro       # 26 known cases on the RTL in the pinned bio-sim image
make demo        # the three builds in the second figure
make test lint   # unit tests, and a check that every number has a source
```

Public CI runs them.

The files a board owner would load can be rebuilt byte for byte: two fresh machines built the three demo
binaries and the Xous board image from one commit and got the same SHA-256 for all six files. `make reproducible` records the hashes on your machine to compare with
`results/reproducible.json`. The Cargo folder path must match too.

## Limits

The sweep covers a structured part of the 32-bit space, one clock divider and single instructions; the formal check
is bounded. The results describe the published RTL; whether a chip matches it is what the board kit is for. Each
limit, with its step: `docs/METHOD.md`.

I am not a chip designer. The RTL is open, so I could check it from a laptop in Malaysia.
