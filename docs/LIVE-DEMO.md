# Live demo (10 minutes)

The script for the 10-minute live demo, minute by minute. Minutes 0 to 4 are one command, `make live-demo`
(`tools/live_demo.py`, steps in `config/live_demo.toml`). It runs the steps below in order, prints each
step's time, and ends with a table. It exits 1 when a step fails, when the whole run takes longer than
the budget in `config/live_demo.toml`, or when a step changed a tracked file. Minutes 4 to 10 are the
browser checker, other teams' board logs and the board kit. Every number below has a line in `docs/MEASURED.md`.

## Before the call

1. `make fetch`, then `make live-demo` once. The first run builds the toolchain image and pulls the
   pinned bio-sim image. After that the steps need no network: every container runs with `--network none`.
2. Check the last line: `live demo: 7 of 7 steps ok, ... s of a 180 s budget`. The latest rehearsal time
   is in `docs/MEASURED.md`, section "Live demo".
3. In a second terminal, `make web-serve`, and open `http://127.0.0.1:8000` in the browser.
4. Open `docs/media/waveform.svg`, `docs/EVENTS-MAP.md`, `docs/HASH-MAP.md`, `docs/PKE-STALL.md`,
   `docs/BIO-BOARDS.md`, `silicon/README_BOARD.txt` and the narrated video `video/demo.mp4` in tabs.
   If a step fails live, the same results are committed in `demo/stuck/RESULTS.md` and `repro/RESULTS.md`.
5. For a slower pace on screen: `make live-demo PAUSE=1` waits for Enter between steps. Use it: the talk
   needs about three minutes for the terminal part, the run alone well under one.

## Plan

| Minutes | Part | On screen |
|---|---|---|
| 0–1 | the problem | step `problem`: the `LED_PINS` line of `demo/stuck/main.c`, `lui x11,0xff0` |
| 1–4 | `make live-demo`, step by step | steps `build`, `wave`, `repro`, `board`, `events`, `crypto` |
| 4–6 | the browser checker | `make web-serve`: paste the words, the official check "misses it" |
| 6–8 | other teams' boards | `docs/BIO-BOARDS.md` (2 match, 0 differ) and the Bao ECU report, with its label |
| 8–10 | the kit, then questions | `silicon/README_BOARD.txt`, `silicon/run.sh` |

## 0–1 · The problem

### One line of C · `problem`

Say: "This is one line of plain C. The official BIO checker accepts the program. On the BIO core it
stops the program for good, and nothing reports why." The constant `0x00FF0000` becomes the instruction
`lui x11,0xff0`. Bits 19 to 15 of that word are 30, and on this core register 30 is the event wait
register, so the core waits for an event that never comes.

## 1–4 · `make live-demo`, step by step

About 30 seconds a step. With `PAUSE=1`, talk while the screen holds and press Enter for the next one.

### Building it three ways · `build`

`stuck` is the file as written; `control` changes only the constant; `patched` is the same file built
with our patched upstream tools. All three pass the official check. The output ends with the first rise
of the watched pin for each build.

### The pins · `wave`

The text lines are drawn from `demo/stuck/RESULTS.md`, which the step before has just rewritten. The
control pin rises at cycle 80, the patched build at cycle 110, and the stuck build never rises in
120,000 cycles. Then show `docs/media/waveform.svg`, the same data as a figure.

### Every known case · `repro`

`make repro` checks the RTL hashes inside the pinned image and replays the known cases. Expected last
line: `repro (full): 26 cases, 26 match`. The same command runs in the public CI on every push, and any
difference exits 1.

### The board kit · `board`

The step prints the kit steps from `silicon/README_BOARD.txt` and lists the board result files in
`silicon/results/`. They are the Bao ECU author's, from 15 December: say plainly that I have no
board, and that minutes 6 to 8 are about other people's boards. The kit compares what a board reads with
what the RTL reads, test by test.

### The second block · `events`

`make events-check` replays the known event register cases through the driver; `docs/EVENTS-MAP.md` is
the same method applied to a second block. When several writers set or clear it in the same cycle, only
one set and one clear count, in the order host, core 0, 1, 2, 3; the rest are lost with no error.

### The crypto engines · `crypto`

`make hash-check pke-check` rebuilds both tables from the committed simulation results and exits 1 on
any difference. `docs/HASH-MAP.md`: in the published RTL the hash engine's "SHA3" mode is the raw
Keccak permutation, and each board observation in its table matches the RTL. `docs/PKE-STALL.md`: two
teams measured the public-key engine stuck on their boards; in the published RTL the same jobs finish
with the right answers whenever the engine clock runs. The board columns are their measurements, not
ours, and the simulation does not tell which part of the chip differs.

## 4–6 · The browser checker

Switch to the browser tab from `make web-serve`. Press "Load example": four words, among them
`0x00ff05b7`, the `lui x11,0xff0` of minute 0. The summary reads "4 words checked. 3 have a phantom
field; the official check reports 1 and misses 2." The row of `0x00ff05b7` names field 30, register x30,
and in the last column "misses it". Then press "Clear" and paste lines from any `objdump -d` the
judges have, or ask them for a word. Nothing leaves the page: it runs in the browser from the same
tables as the Python reference, and a test compares the two on every word of the sweep. Over the whole
sweep the official check misses 288,632 of the 303,347 words with a hit; the patched tools miss 0.

## 6–8 · Other teams' boards

Open `docs/BIO-BOARDS.md`. Other teams ran BIO programs on their Dabao boards and published logs. Each
row quotes their file at a pinned commit and sets it against the RTL: 2 match the published RTL, 0
differ, 3 cannot be judged from the log. Say that these are their boards and their logs, read as data.

Then the Bao ECU runs. Say them with their label, and nothing more: the author of the Bao ECU entry
ran the kit's nine tests on their Dabao at both dividers. On 14 December, bare metal from their own C
SDK, they reported 16 of 18 readings matching the RTL, the two misses being test t3 (H2); no log was
shared for that run ([message](https://discord.com/channels/1443919088572432526/1562706331184402494/1581936804020621403),
log requested). On 15 December they ran it again under Xous, through a dabao-console they built, and
shared the logs, now in `silicon/results/`: 18 of 18 readings match the RTL across 2 runs, t3 (H2) at
both dividers ([message](https://discord.com/channels/1443919088572432526/1562706331184402494/1582259177546580011)).
Label: "reported by the Bao ECU author on their board; not my board". A board reading that differs from
the RTL, as t3 did on 14 December, is a finding to report, not an error to hide; `silicon/expected.json` stays the RTL value.

## 8–10 · The kit, then questions

Open `silicon/README_BOARD.txt`. On a Dabao, `silicon/run.sh` (or `silicon/run.bat`) runs 9 short test
programs at two `bio clk` values over the stock USB console, with no flashing, and writes a `.txt` and a
`.json` file to `silicon/results/`; its last line is "N of M readings match the RTL". It takes two to
five minutes, the time the kit's read-me plans for (55.8 s on the fake console). The kit is also one
zip, `bio-phantoms-KIT-EN.zip`, on the 1.0.2 release. Then take questions.

## Questions

Likely questions, with where the answer is:

- "Is this a security problem?" The sweep and the formal check look at side effects inside one core's
  register file; they do not test isolation between cores or the host (`docs/METHOD.md`, "What this does not cover").
- "Does the chip behave like the RTL?" I have no board. Other teams' logs agree wherever they can be
  judged (`docs/BIO-BOARDS.md`); the Bao ECU author's Xous logs above match in 18 of 18 readings. The kit
  is how anyone with a board checks it; results go to `silicon/results/`.
- "Why did t3 differ on 14 December?" Not known: that run shared no log. In the Xous run of 15 December t3
  matches at both dividers, and its author wrote "the stuck code in the earlier run was something else".
  The kit's `.txt` file has the full console transcript, so one file answers it for any new run.
- "Most of the missed words are illegal encodings, aren't they?" Yes: 281,436 of the 288,632. Among legal
  instructions the official check misses 7,196 of 18,551, led by `lui`, `auipc`, `fence` and `mul`
  (`make legal-split`, `docs/MEASURED.md`). The case in the demo is one of those `lui` words, from a plain C constant.
- "The board logs show firmware v0.9.38 under the kit's v0.10.2 floor?" The volunteer's image is self-built from
  xous-core and its version string is not the real tag, so their copy of `silicon/replay.py` skipped the gate and
  checked the console with the `bio rx 0` probe (`firmware_note` in each log; `docs/MEASURED.md`, "Board log
  provenance"). The logs are as they shared them.
- "How do I know the map is complete?" `docs/METHOD.md`: the specification, the sweep, the bounded
  formal check, and what each of them does not show.
- "Was it fixed upstream?" `docs/UPSTREAM.md` has the issue, the pull request and their state.
