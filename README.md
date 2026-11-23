# bio-phantoms

Every phantom register access in the Baochip BIO: derived from the published RTL, checked two independent ways,
replayed on a stock Dabao.

![Terminal recording: the official post-link check passes the C demo, and the core never raises its pin](docs/media/demo.gif)

Video with captions, no audio: [docs/media/demo.mp4](docs/media/demo.mp4) (rendered from terminal recordings, ADR 0015).

Silicon status: RTL only so far. The board replay kit in `silicon/` has not been run on a board yet, so nothing
below is a claim about silicon. Every number here has a row in `docs/MEASURED.md` with the command that produced it.

## What I found

The BIO cores of the Baochip-1x map x16-x31 to FIFOs, a quantum timer, GPIO and event lines. Bit fields of an
instruction that are not register reads still reach the register file, and the core acts on them. The upstream
documentation names two cases (BUG 1, BUG 2). The published RTL has more:

| Pattern | Documented? | Official check | Effect |
|---|---|---|---|
| A field of 16-19 the instruction does not read (`lui`, `auipc`, `fence`, ...) | partly: BUG 1 names [19:15] on `lui`, `auipc`, `jal` | partly: [19:15] of 32-bit words only | one FIFO entry is popped and lost |
| A field of 20 the instruction does not read, in 32-bit and 16-bit words (`c.slli` shift amount 20) | partly: BUG 2 names [24:20] = 20 | partly: [24:20] = 20 of 32-bit words only | the core halts for a quantum; at an even divider it can halt for good |
| A field of 30 the instruction does not read (`lui x11,0xff0`, which C emits for `0x00FF0000`) | no | no rule | the core waits for an event when the event mask is not 0 |
| A FIFO register read while the core is halted for a quantum or an event | no | no rule | the FIFO is popped on every cycle until it is empty |
| A FIFO register read by a multi-cycle (`mul` family) or illegal instruction | no | no rule | repeated pops until the FIFO is empty, then a stall for good |
| An illegal word with a field of 16-19, 20 or 30 | no | no rule | it stalls before the trap, so the trap never comes |
| Both register fields name the same FIFO, the instruction reads only rs1 | no | no rule | the value is read but not popped |
| `fence` with rd not 0 | no | no rule | rd 16-19 pushes that FIFO, rd 20 halts for a quantum |

Over the sweep, the official post-link check misses 288,632 of the 303,347 words with a hit. With the patches in
`upstream/patches/` it misses 0 (a jump whose effect shows only at its target is counted at the target). Full table, one row per class with examples: `docs/ERRATA-MAP.md`.

A plain C program that the official toolchain accepts stops the core (`demo/stuck/`): `LED_PINS = 0x00FF0000`
becomes `lui x11,0xff0`, the post-link check reports PASS, and the output pin never rises in 120,000 cycles. Built
with the patched tools, the same source runs.

## Reproduce it

Needs Docker, `make`, `git` and Python `>= 3.11`.

```
git clone https://github.com/aimanmalib/bio-phantoms
cd bio-phantoms
make repro
```

`make repro` pulls the bio-sim image pinned by digest, checks the RTL inside it against the hashes in
`config/upstream.toml`, runs the 26 known cases and compares every cycle count with `repro/cases.toml`.
Expected last line:

```
repro (full): 26 cases, 26 match, container wall time ... s
```

Any difference exits 1. On our host it took 24.5 s; from a fresh clone, with the image already pulled,
26.9 s. `make check` runs the fast checks; `docs/METHOD.md` lists
the targets that rebuild each result.

## Run it on a Dabao

No firmware change and no flashing: the kit talks to the stock console over USB serial with its `bio` commands.

1. Plug in a stock Dabao.
2. Run `silicon/run.sh` (Linux, macOS) or `silicon/run.bat` (Windows). It needs Python `>= 3.9`
   and installs `pyserial` for your user if it is missing.
3. It runs 9 short test programs at two `bio clk` values and writes a `.txt` and a `.json` file to
   `silicon/results/`: per run, what the board read from FIFO0, what the RTL read (`silicon/expected.json`) and
   the full console transcript.

Status: tested against a fake console only (`tests/fake_console.py`). A board result that differs from the RTL
is a finding; please open an issue with the files from `silicon/results/`.

## How it maps to the judging criteria

- **Works.** In simulation of the published RTL: the replay, the sweep, the C demo that stops and then runs
  with the patched tools. On the board: not run yet; the kit is ready and tested against a fake console.
- **New.** The BIO is specific to this chip. This is a machine-checked map of what its register file does with
  every instruction word swept, and a patch that makes the official tools catch all of it.
- **Open.** Apache-2.0. Upstream sources are fetched at pinned commits and checked by hash; every result has a
  `make` target and a row in `docs/MEASURED.md`.
- **Uses the silicon.** The BIO block only. The board kit uses one core and FIFO0 through the stock console.

## Method

1. An executable specification of the side effects the BIO register table permits (`spec/`).
2. An RTL sweep in Verilator: all 16-bit words and 1,048,576 structured 32-bit words, 1,310,224 cases (`sweep/`).
3. Every mismatch explained by one rule; 0 left unexplained (`docs/ERRATA-MAP.md`).
4. The words that hit, in 18 more contexts, and the even-divider halt traced (`docs/CONTEXTS.md`).
5. A bounded formal check with SymbiYosys: outside the map, no phantom strobe up to depth 25 from reset (`formal/`).
6. Patched upstream tools and a scan of upstream BIO programs (`upstream/`, `docs/UPSTREAM-SCAN.md`).

Each step and its limits: `docs/METHOD.md`. Folder by folder: `docs/LAYOUT.md`. Decisions: `docs/DECISIONS.md`.

## Upstream

Filed on 2026-11-23: issue [baochip-1x#28](https://github.com/baochip/baochip-1x/issues/28) and pull request
[bio-sim#9](https://github.com/baochip/bio-sim/pull/9), both open (`docs/UPSTREAM.md`). The patches for bio-sim's post-link check and
C-to-assembly rewriter are in `upstream/patches/` and pass bio-sim's own tests at the pinned commit. The scan found 11 words in 9 upstream programs with a field
of 30 on `lui`; 8 of the 9 never write the event mask and the ninth writes 0.

## Limits

- The formal result is bounded: depth 25 from reset, one core, no induction. It is not an unbounded proof.
- Not swept: 32-bit words outside the structured space, other dividers, longer instruction sequences, several
  cores at once. The formal check covers every word, but only to that depth and for three properties.
- In the model, writing `sfr_event_set` does not release an event wait, so event release is not tested.
- The board kit drives one core and FIFO0 only; classes that need another FIFO or core are RTL only.
- The RTL is the published RTL at the pinned commits. Whether a given chip matches it is what the board kit checks.

## AI disclosure

I directed an AI coding agent (Claude Code, Anthropic) to build this. I am not a chip designer. The agent read the RTL and
wrote the test bench, the properties, the checker patch and this text. I chose what to build and what to claim.
Nothing here depends on trusting me or the agent: each result comes from the published RTL, Verilator and SymbiYosys, and
each one has a command that reproduces it.

## License

Built for the Dabao Open Hardware Hackathon (CrossBar × Baochip, Devcon 8). Apache-2.0 (`LICENSE`); upstream
credits in `NOTICE`.
