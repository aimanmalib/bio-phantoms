# Live demo (10 minutes)

The script for the 10-minute live demo. The terminal part is one command, `make live-demo`
(`tools/live_demo.py`, steps in `config/live_demo.toml`). It runs the steps below in order, prints each
step's time, and ends with a table. It exits 1 when a step fails, when the whole run takes longer than
the budget in `config/live_demo.toml`, or when a step changed a tracked file.

## Before the call

1. `make fetch`, then `make live-demo` once. The first run builds the toolchain image and pulls the
   pinned bio-sim image. After that the steps need no network: every container runs with `--network none`.
2. Check the last line: `live demo: 7 of 7 steps ok, ... s of a 180 s budget`. The latest rehearsal time
   is in `docs/MEASURED.md`, section "Live demo".
3. Open `docs/media/waveform.svg`, `docs/EVENTS-MAP.md`, `docs/HASH-MAP.md`, `docs/PKE-STALL.md` and the
   narrated video `video/demo.mp4` in tabs.
   If a step fails live, the same results are committed in `demo/stuck/RESULTS.md` and `repro/RESULTS.md`.
4. For a slower pace on screen: `make live-demo PAUSE=1` waits for Enter between steps.

## Plan

| Minutes | Step | On screen |
|---|---|---|
| 0–1 | `problem` | the `LED_PINS` line of `demo/stuck/main.c` |
| 1–3 | `build` | `make demo`: the same C file built three ways and run in the RTL |
| 3–4 | `wave` | the pin of each build as text, then `docs/media/waveform.svg` |
| 4–5 | `repro` | `make repro`: every known case replayed in the pinned simulator |
| 5–6 | `board` | the board kit and its result files |
| 6–7 | `events` | the second block: `make events-check`, then `docs/EVENTS-MAP.md` |
| 7–8 | `crypto` | `make hash-check pke-check`, then `docs/HASH-MAP.md` and `docs/PKE-STALL.md` |
| 8–10 | questions | |

### The problem · `problem`

Say: "This is one line of plain C. The official BIO checker accepts the program. On the BIO core it
stops the program for good, and nothing reports why." The constant `0x00FF0000` becomes the instruction
`lui x11,0xff0`. Bits 19 to 15 of that word are 30, and on this core register 30 is the event wait
register, so the core waits for an event that never comes.

### Building it three ways · `build`

While `make demo` runs, say what the three builds are: `stuck` is the file as written; `control` changes
only the constant; `patched` is the same file built with our patched upstream tools. All three pass the
official check. The output ends with the first rise of the watched pin for each build.

### The pins · `wave`

The text lines are drawn from `demo/stuck/RESULTS.md`, which the step before has just rewritten. The
control pin rises at cycle 80, the patched build at cycle 110, and the stuck build never rises in
120,000 cycles. Then show `docs/media/waveform.svg`, the same data as a figure.

### Every known case · `repro`

`make repro` checks the RTL hashes inside the pinned image and replays the known cases. Expected last
line: `repro (full): 26 cases, 26 match`. Say that the same command runs in the public CI on every push,
and that any difference exits 1.

### The board kit · `board`

The step prints the kit steps from `silicon/README_BOARD.txt` and lists the board result files in
`silicon/results/`. While there are none it says so: say plainly that the kit has not run on a board
yet, and that it compares what the board reads with what the RTL reads, test by test. Mention the
Xous self-test app in `silicon/xous/`, which uses all four cores and the chip's random number source,
and that it is meant for a test board only.

### The second block · `events`

`make events-check` replays the known event register cases through the driver. Then open
`docs/EVENTS-MAP.md`: the same method, a specification and a sweep of the RTL, applied to a second
block. When several writers set or clear it in the same cycle, only one set and one clear count, in the
order host, core 0, 1, 2, 3; the rest are lost with no error. A bit set and cleared in one cycle keeps its value.

### The crypto engines · `crypto`

`make hash-check pke-check` rebuilds both tables from the committed simulation results and exits 1 on
any difference. Then open `docs/HASH-MAP.md`: in the published RTL the hash engine's "SHA3" mode is the
raw Keccak permutation, and each board observation in its table matches the RTL. Then
`docs/PKE-STALL.md`: two teams measured the public-key engine stuck on their boards; in the published RTL
the same jobs finish with the right answers whenever the engine clock runs. Say plainly that the board
columns are their measurements, not ours, and that the simulation does not tell which part of the chip differs.

## Questions

Likely questions, with where the answer is:

- "Is this a security problem?" The sweep and the formal check look at side effects inside one core's
  register file; they do not test isolation between cores or the host (`docs/METHOD.md`, "What this does not cover").
- "Does the chip behave like the RTL?" That is what the board kit checks; results go to `silicon/results/`.
- "How do I know the map is complete?" `docs/METHOD.md`: the specification, the sweep, the bounded
  formal check, and what each of them does not show.
- "Was it fixed upstream?" `docs/UPSTREAM.md` has the issue, the pull request and their state.
