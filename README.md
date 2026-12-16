<p align="center"><img src="docs/media/logo.svg" width="112" height="112" alt="bio-phantoms logo: a pixel ghost"></p>

<h1 align="center">bio-phantoms</h1>

<p align="center"><a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-0b1010" alt="License: Apache-2.0"></a> <a href="https://github.com/aimanmalib/bio-phantoms/actions/workflows/ci.yml"><img src="https://github.com/aimanmalib/bio-phantoms/actions/workflows/ci.yml/badge.svg" alt="CI: tests, lint and replay"></a> <img src="https://img.shields.io/badge/Dabao%20Open%20Hardware%20Hackathon-entry-ff2f00" alt="Entry for the Dabao Open Hardware Hackathon"></p>

<p align="center"><b>Every phantom register access in the Baochip BIO, mapped from the published RTL, with a replay kit for a stock Dabao</b> · <i>Setiap capaian daftar hantu dalam BIO Baochip, dipetakan daripada RTL yang diterbitkan</i><br>
<a href="https://youtu.be/3dqI3_gtPzY">▶ Video, 172.1 s</a> · <a href="#judges-in-2-minutes">Judges in 2 minutes</a> · <a href="docs/WRITEUP.md">Write-up</a> · <a href="docs/METHOD.md">Method</a> · <a href="https://aimanmalib.github.io/bio-phantoms/">Browser checker</a> · <a href="README.ms.md">Bahasa Melayu</a><br>
Built in Malaysia by Aiman Malib · <a href="https://aimanmalib.com">aimanmalib.com</a> · <a href="https://sasateguh.com">Sasa Teguh</a></p>

Over 1,310,224 simulated cases, the official post-link check misses 288,632 of the 303,347 instruction words that hit a phantom register; with the patched tools it misses 0.

Most of those misses are illegal encodings a compiler does not emit. Among legal instructions the official check still misses 7,196 of 18,551. `lui` and `auipc` lead (1,984 each), then `fence` (1,269) and the `mul` family (960).

On silicon, H2 reproduces on a real Dabao: with an event mask set, a `lui` whose immediate puts 30 in bits 19:15 stops the core until an event. [ArmstrongSubero](https://github.com/ArmstrongSubero), author of the [Bao ECU](https://github.com/ArmstrongSubero/bao-ecu) entry, ran the kit on their board under Xous. 18 of 18 readings match the RTL ([`silicon/results/`](silicon/results/)). BUG 1, BUG 2, H1 and H2 all show on the chip, BUG 2 and H1 at the even divider only. Thank you, Armstrong.

Other teams' public board logs agree with these RTL maps wherever a log can be judged: 2 BIO records match and 0 differ, and two teams' hash-engine observations match in 4 of 4 rows ([`docs/BIO-BOARDS.md`](docs/BIO-BOARDS.md), [`docs/HASH-MAP.md`](docs/HASH-MAP.md)). No board of mine was used.

<p align="center"><img src="docs/media/bitfield.svg" width="720" alt="Bit diagram of the word lui x11,0xff0: the instruction reads no register, but the BIO core decodes bits 19 to 15 as register 30, halt to event, and waits"><br><img src="docs/media/waveform.svg" width="720" alt="LED pin traces from the demo: the control build rises at cycle 80, the patched build at cycle 110, the stuck build never rises in 120,000 cycles"></p>

Silicon status: I have no board. [ArmstrongSubero](https://github.com/ArmstrongSubero), author of the [Bao ECU](https://github.com/ArmstrongSubero/bao-ecu) entry, ran the nine kit tests in `silicon/` on their Dabao at both dividers. On 14 December, bare metal, 16 of 18 readings matched the RTL and t3 (H2) stuck. No log came for that run ([message](https://discord.com/channels/1443919088572432526/1562706331184402494/1581936804020621403), log requested).
On 15 December, under Xous, they shared the logs, now in `silicon/results/`: 18 of 18 readings match the RTL across 2 runs, t3 included. The console stopped after 8 readings, so the other 10 came from a second run. BUG 1, BUG 2, H1 and H2 reproduce (BUG 2 and H1 at the even divider only; [message](https://discord.com/channels/1443919088572432526/1562706331184402494/1582259177546580011)). "Reported by the Bao ECU author on their board; not my board." Their image is self-built from xous-core and reports `v0.9.38`, below the kit's `v0.10.2` floor. So their copy of `silicon/replay.py` skipped the version gate and checked the console with the `bio rx 0` probe instead (the `firmware_note` line of each log). The logs are kept byte for byte as they shared them. The Xous app runs as a
Xous process in hosted mode (`make xous-emu`); its BIO answers come from the RTL table, not the chip. Every number here has a row in `docs/MEASURED.md` with the command behind it.

## Judges in 2 minutes

Needs Docker, `make`, `git` and Python `>= 3.11`. Three commands:

```
git clone https://github.com/aimanmalib/bio-phantoms && cd bio-phantoms
make repro       # replay the known cases on the RTL inside the pinned bio-sim image
make demo        # build one C file three ways and run each build in the simulator
make test lint   # unit tests and a check that every number in the docs has a source: OK, 0 problems
```

What to expect:
- `make repro` checks the RTL in the image against the hashes in `config/upstream.toml`, runs the 26 known cases and
  ends with `repro (full): 26 cases, 26 match, container wall time ... s`. Any difference exits 1. On our host: 24.5 s; from a fresh clone with the image pulled: 26.9 s.
- `make test` also prints a few error lines (a stale map, a patch that does not apply): they come from tests of the failure paths, and the run ends with `OK`.
- To reproduce the submitted release: download the `v1.0.2` release (`sha256sum -c SHA256SUMS`) or `git checkout v1.0.2 && make repro`.
- `make demo` first runs `make fetch` (pinned upstream sources into `build/upstream/`; a second run reuses them), then
  writes `demo/stuck/RESULTS.md`: the `stuck` build passes the official check and its pin never rises in
  120,000 cycles; the `control` build rises at cycle 80; the `patched` build (same source, patched tools) at cycle 110.
- The same four targets run in the public CI, which keeps the demo's result table and simulator logs (ADR 0024, 0033).
- Try it in the browser, no Docker: `make web-serve`, open the address it prints, press "Load example" or paste
  `objdump -d` output (`web/`, [screenshot](docs/media/web-checker.png)). It runs the same tables as the Python reference.
- If you have a Dabao, [`silicon/run.sh`](#run-it-on-a-dabao) checks it in two to five minutes over the stock console, the time the kit's read-me plans for (55.8 s on the fake console, which waits out each read timeout like a board). Nothing is flashed, and a board in its boot loader is handled.

## What I found

The BIO cores of the Baochip-1x map x16-x31 to FIFOs, a quantum timer, GPIO and event lines. Bit fields of an instruction that are not register reads still reach the register file, and the core acts on them. The upstream documentation names two cases (BUG 1, BUG 2). The published RTL has more:

| Pattern | Documented? | Official check | Effect |
|---|---|---|---|
| A field of 16-19 the instruction does not read (`lui`, `auipc`, `fence`, ...) | BUG 1 names [19:15] on `lui`, `auipc`, `jal` | [19:15] of 32-bit words only | one FIFO entry is popped and lost |
| A field of 20 the instruction does not read, in 32-bit and 16-bit words (`c.slli` shift amount 20) | BUG 2 names [24:20] = 20 | [24:20] = 20 of 32-bit words only | the core halts for a quantum; at an even divider it can halt for good |
| A field of 30 the instruction does not read (`lui x11,0xff0`, which C emits for `0x00FF0000`; `li x9, 1000000` assembles to `lui x9,0xf4` (0x000f44b7)) | no | no rule | the core waits for an event when the event mask is not 0 |
| A FIFO register read while the core is halted for a quantum or an event | no | no rule | the FIFO is popped on every cycle until it is empty |
| A FIFO register read by a multi-cycle (`mul` family) or illegal instruction | no | no rule | repeated pops until the FIFO is empty, then a stall for good |
| An illegal word with a field of 16-19, 20 or 30 | no | no rule | it stalls before the trap, so the trap never comes (field 30: see Limits) |
| Both register fields name the same FIFO, the instruction reads only rs1 | no | no rule | the value is read but not popped |
| `fence` with rd not 0 | no | no rule | rd 16-19 pushes that FIFO, rd 20 halts for a quantum |

Over the sweep, the official post-link check misses 288,632 of the 303,347 words with a hit. With the patches in `upstream/patches/` it misses 0 (a jump whose effect shows only at its target is counted at the target). Full table, one row per class with examples: `docs/ERRATA-MAP.md`.

A plain C program that the official toolchain accepts stops the core (`demo/stuck/`): `LED_PINS = 0x00FF0000` becomes `lui x11,0xff0`, the post-link check reports PASS, and the output pin never rises in 120,000 cycles. Built with the patched tools, the same source runs.

<p align="center"><img src="docs/media/demo.gif" width="720" alt="Terminal recording: the official post-link check passes the C demo, and the core never raises its pin"></p>

## More blocks: the event register, the FIFOs and two crypto engines

Two BIO blocks by the same method, 0 cases unexplained in each (`spec/events_spec.py`, `spec/fifo_spec.py`), and two engines of the crypto block run from their published RTL (ADR 0036, ADR 0037, ADR 0039, ADR 0040):

| Block | Cases | Found in the RTL | Map |
|---|---|---|---|
| Event register (host and cores set and clear) | 22,100 in one cycle, 5,000 over two | two writers in one cycle: one set and one clear count (host, core 0, 1, 2, 3), the rest are lost with no error, in 4,440 cases; a bit set and cleared in one cycle keeps its value | `docs/EVENTS-MAP.md` |
| FIFOs between host and cores | 2,272 | a contested core write is documented to halt; it carries on and its value is lost (1,184 writes). A FIFO documented as 8-deep takes a ninth entry (150 cases) | `docs/FIFO-MAP.md` |
| Public-key engine of the crypto block (not the BIO) | 17 operations (GCD, modular add, subtract and product, J0) at 3 engine clock settings | two other teams' boards stop in control state `0x71`; the published RTL gives Python's answer to every job whenever its engine clock runs and stops there only with that clock stopped; clock setup on the board is the likely cause (a third team's SDK) | `docs/PKE-STALL.md` |
| Keccak core of the hash engine (crypto block) | 258 states: all-zero, its permutation, 256 random | all 25 lanes equal the FIPS 202 specification in every state, 5,761 cycles each; two other teams' observations from their boards (lane 0 `f1258f7940e1dde7`, high word first, a "SHA3" mode with no padding, 200-byte state) agree with the RTL | `docs/HASH-MAP.md` |

## Run it on a Dabao

No firmware change and no flashing: the kit talks to the stock console over USB serial with its `bio` commands. The same kit as one zip, with the Xous board image, is `bio-phantoms-KIT-EN.zip` on the [1.0.2 release](https://github.com/aimanmalib/bio-phantoms/releases/tag/v1.0.2).

1. Plug in a stock Dabao.
2. Run `silicon/run.sh` (Linux, macOS) or `silicon/run.bat` (Windows). It needs Python `>= 3.9`
   and installs `pyserial` for your user if it is missing.
3. It runs 9 short test programs at two `bio clk` values and writes a `.txt` and a `.json` file to
   `silicon/results/`: per run, what the board read from FIFO0, what the RTL read (`silicon/expected.json`), the
   host time of each reading in ms and the full console transcript. The last line is the score card
   ("N of M readings match the RTL"); a console older than the version in `silicon/README_BOARD.txt` stops it first.
4. Optional, with one LED: `silicon/pin_demo.py` loads the three builds of the C demo the same way and names the
   header pin to watch: PC0 stays dark with the unchanged tools and lights with the patched tools (control: PC7).

Status: tested against a fake console (`tests/fake_console.py`) and run by the Bao ECU author on their Dabao.
A board result that differs from the RTL is a finding; please open an issue with the files from `silicon/results/`.

## How it maps to the judging criteria

- **Works.** In simulation of the published RTL: the replay, the sweep, the C demo that stops and then runs
  with the patched tools. On the board: the Bao ECU author ran the kit on theirs, not mine. Under Xous, 18 of 18 readings match the RTL (`silicon/results/`).
- **New.** The BIO is specific to this chip. This is a machine-checked map of what its register file does with
  every instruction word swept, and a patch that makes the official tools catch all of it.
- **Open.** Apache-2.0. Upstream sources are fetched at pinned commits and checked by hash; every result has a
  `make` target and a row in `docs/MEASURED.md`. Clean builds on two machines give the same bytes for the three demo
  binaries and the Xous board image (`results/reproducible.json`, ADR 0029).
- **Uses the silicon.** Three BIO blocks (register file, event register, FIFOs) and two crypto engines, all from the published RTL; the
  board kit uses one core and FIFO0 through the stock console. Other teams' public BIO board logs, set against our RTL maps: `docs/BIO-BOARDS.md` (their boards, not ours). A published IR image of the BIO memory macro shows the single port and 32 data bits of the RTL: `docs/IRIS-CHECK.md` (their image, not ours).

## Tests

`make check` runs the unit tests, the number check and a fast check of each result: the executable specification, a
sample of the sweep, the quick replay, the patched tools against the sweep, the board kit against a fake console, the
contexts and the header mark. `make test lint` gives 688 tests passing (14 skip before `make fetch`) and 0 lint
problems; M8 in `docs/MEASURED.md` times all three from a fresh copy, `docs/METHOD.md` lists the rebuild targets.

## Method

1. An executable specification of the side effects the BIO register table permits (`spec/`).
2. An RTL sweep in Verilator: all 16-bit words and 1,048,576 structured 32-bit words, 1,310,224 cases (`sweep/`).
3. Every mismatch explained by one rule; 0 left unexplained (`docs/ERRATA-MAP.md`).
4. The words that hit, in 18 more contexts, and the even-divider halt traced (`docs/CONTEXTS.md`).
5. A bounded formal check with SymbiYosys: outside the map, no phantom strobe up to depth 25 from reset (`formal/`).
6. Patched upstream tools and a scan of upstream BIO programs (`upstream/`, `docs/UPSTREAM-SCAN.md`), and of 27 programs in 23 other public entries (`docs/HACKATHON-SCAN.md`).

Each step and its limits: `docs/METHOD.md`. Folder by folder: `docs/LAYOUT.md`. Decisions: `docs/DECISIONS.md`.

## Upstream

Filed on 2026-11-23: issue [baochip-1x#28](https://github.com/baochip/baochip-1x/issues/28) and pull request
[bio-sim#9](https://github.com/baochip/bio-sim/pull/9), both open (`docs/UPSTREAM.md`); on 2026-12-10, pull request
[xous-core#1035](https://github.com/betrusted-io/xous-core/pull/1035) for the two xous-core copies of the check; on 2026-12-11, pull request
[bio-sim#11](https://github.com/baochip/bio-sim/pull/11) with the post-link check rule for fields 20 and 30 alone. The patches for bio-sim's post-link check and
C-to-assembly rewriter are in `upstream/patches/` and pass bio-sim's own tests at the pinned commit. The scan found 11 words in 9 upstream programs with a field
of 30 on `lui`; 8 of the 9 never write the event mask and the ninth writes 0.

## Limits

- The formal result is bounded: depth 25 from reset, one core, no induction. It is not an unbounded proof.
- Not swept: 32-bit words outside the structured space, other dividers, longer instruction sequences, several cores at once. The formal check covers every word, but only to that depth and for three properties.
- The first sweep driver, like the bio-sim harness as published, was built in a way that loses every write to the
  event register (a Verilator build effect, not the RTL; ADR 0023, `make split-check`). With that fixed, 224 of 258
  sampled illegal words that wait on an event do trap once an event is written. The sweep was not run again.
- The board kit drives one core and FIFO0 only; classes that need another FIFO or core are RTL only.
- The board runs above are the Bao ECU author's, on their board, not mine; "Tested on" says Both because their Xous logs are in `silicon/results/`. Their copy of the kit skipped its firmware version gate (self-built image); see the `firmware_note` line in each log. The RTL is the published RTL at the pinned commits.

## License

Built for the Dabao Open Hardware Hackathon (CrossBar × Baochip, Devcon 8). Apache-2.0 (`LICENSE`); upstream credits in `NOTICE`.
