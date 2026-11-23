# Submission text

The text for the fields of the Dabao Open Hardware Hackathon submission form. Every number in it has a row in
`docs/MEASURED.md` (checked by `make lint`).

## Project Direction

Verification, Tooling.

## Link

https://github.com/aimanmalib/bio-phantoms

## Tell us about your project

I checked the BIO against its own source.

The Baochip-1x docs list two errata in the BIO cores: phantom rs1 and phantom rs2. The toolchain patches them for you.
I wanted to know if that list is complete. So I wrote down, as code, which hardware registers each instruction is allowed
to touch, and compared it with what the published RTL really does. I did it two ways: a bounded proof with SymbiYosys
over every possible instruction word, to depth 25 from reset, and a Verilator sweep of 1,310,224 cases on the
unmodified RTL.

The list is not complete. The README table has eight patterns: the docs name parts of two of them, and the official
checker has no rule for the other six. Over the sweep it misses 288,632 of the 303,347 words with a hit. Loading the
constant 0x00FF0000 while an event mask is set stalls the core until an event arrives. `lui x6,0xA0`, which loads
0x000A0000, halts it for a quantum; with an even quantum divider it did not resume within 120,000 cycles.

In the repo:
- the errata map, generated, with a one-command reproduction;
- a fix for bio_errata_check.py and clang2rustasm.py, with tests. With it the check misses 0 of those words. Filed
  upstream as baochip-1x issue 28 and bio-sim pull request 9 (both open).
- a replay kit for a stock Dabao: no wires, no firmware change. I have not been able to run it on a board yet; the kit
  is ready and tested against a fake console, and the RTL results are in the repo.

Chip parts used: the BIO block (its cores, FIFOs, events and quantum clock) through its published RTL. The board kit
uses one core and FIFO0 through the stock console.

I am not a chip designer. I built this with an AI coding agent and I say so in the README. That is the point: the RTL is
open, so an outsider with a PC can check the chip instead of trusting it. You do not have to trust me either. Every number
comes from a command you can run.

## AI disclosure

I directed an AI coding agent (Claude Code, Anthropic) to build this. I am not a chip designer. The agent read the RTL and
wrote the test bench, the properties, the checker patch and this text. I chose what to build and what to claim.
Nothing here depends on trusting me or the agent: each result comes from the published RTL, Verilator and SymbiYosys, and
each one has a command that reproduces it.
