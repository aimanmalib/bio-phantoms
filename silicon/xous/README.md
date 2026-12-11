# bio-phantoms-check: the board cases on every BIO core and FIFO

The stock Dabao console reaches BIO core 0 and FIFO0 only, so the replay kit (`silicon/replay.py`) runs each
board test there. This crate runs the same tests, and random words of the same kinds, on all four cores and all
four FIFOs, and writes a result file in the replay kit's schema (`silicon/result.schema.json`).

Status: the library builds and tests on any host; the board build (`board/`) builds into a Dabao image at the
xous-core commit pinned in `config/upstream.toml` (ADR 0020). There are no chip results from this app yet.

## What it runs

`plan.txt` is written by `tools/xous_plan.py` (`make xous-plan`, settings in `config/xous.toml`); the app reads
nothing else. `make xous-plan-check` (part of `make check`) fails when it is stale.

- `case`: a board test from `config/silicon.toml`, moved to FIFO k. The marker pushes write x16+k, the event
  mask names FIFO k's level event (event bit 24 + 2k + slot, from `bio_bdma.sv`), and a FIFO field the word
  does not read names x16+k. The expected words are the ones the RTL gives for FIFO0 in `silicon/expected.json`;
  using them for the other FIFOs assumes the four FIFOs behave alike, which a run on the chip checks.
- `clause`: a phantom clause of the error map (`results/classes.json`, `formal_predicate`) that one of the cases
  exercises. The app draws words from the clause's fixed and free bits and runs each in that case's program. A
  bit is free only if every word it can give keeps the clause's kind, keeps the phantom field as its only
  phantom field, and has no effect the specification (`spec/bio_spec.py`) permits; the generator checks every
  combination up to 2^14 and a fixed sample above that.
- `skip`: clauses no board test exercises yet, so there are no simulated words to compare with.
- `event`: an event register case (`[[event]]` in `config/xous.toml`, ADR 0027). The host clears event bits
  [23:0], sets the case's start value, loads one two-word program per core (core k writes its mask once to x28
  to set bits or to x29 to clear them, then spins) and starts the four cores with one write of SFR_CTRL, so
  the four writes land in the same cycles. It then reads SFR_EVENT_STATUS. The plan holds the bits
  `spec/events_spec.py` permits when concurrent writes merge and when any one writer's mask may take effect;
  a reading is `merged`, `one-writer` or `outside` (neither: a finding, exit status 1). The event sweep found
  that in the RTL only the lowest-numbered writer's mask applies in such a cycle, which would read
  `one-writer` for the distinct-bit cases; the board decides.

Each case and clause word runs on every core, FIFO and clock of the plan. Each event case runs `event_repeats` times on every clock; the readings
are in `app.events` of the result file, with a one-line summary in `app.events_summary`. A reading is `match` when the FIFO
words equal the RTL's, `differs` when they do not, and `other-clock` when the chip reports a quantum frequency
other than the plan's.

## Seed and transcript

The run takes one 64-bit seed and draws every clause word from SplitMix64 on that seed, so a host can draw the
same words again with `--seed`. On the board the seed comes from the kernel's TRNG pool. Each reading is one
transcript line; the result file has the SHA-256 of the transcript and names the engine that computed it (the
library's software SHA-256 on the board too: the chip's hash engine has no driver for a Xous process at the
pinned commit, see ADR 0020).

## Host build

    cd silicon/xous
    cargo test --offline --locked
    cargo run --offline -- --seed 0x2a --out run.json

The host build answers every program with the plan's own RTL words and every event case with the merged
value (`src/fake.rs`): it tests the run logic, the clause words and the result file, not the chip.

## Board build

`board/` is the crate `bio-phantoms-board`. It implements `Bio` with bao1x-hal (all four cores and FIFOs
claimed through the BIO server, programs loaded with `init_core` and the plan's quantum divider, one FIFO
handle each), takes the seed from the kernel TRNG pool and runs as its own Xous process. It builds only inside
the xous-core tree:

    silicon/xous/board/build-image.sh OUT_DIR

writes `loader.uf2`, `xous.uf2`, `apps.uf2`, `SHA256SUMS` and `BUILD-INFO.txt`. The app waits
`start_delay_s` seconds after boot, runs the plan once and then prints the result file between marker lines
every `print_every_s` seconds; `capture.py` saves one copy. The image is a developer image: read `FLASH.md`
before putting it on a board.

## Hosted build

`hosted/` is the crate `bio-phantoms-hosted`: the same run with `FakeBio`, as a Xous process under the
xous-core kernel in hosted mode (ADR 0031), with the log server and the seed from the kernel's pool.

    make xous-emu

builds it in the pinned tree (`hosted/run-hosted.sh`), runs it and writes `results/xous-emu.json` with
`"runner": "xous-hosted"`. Every BIO answer there comes from the RTL table, so it tests the app, not the chip.

## Layout

| File | What it holds |
|---|---|
| `src/plan.rs` | reader for `plan.txt` |
| `src/run.rs` | the `Bio` trait (what the app needs from the BIO block) and the run |
| `src/rng.rs` | the `Entropy` trait (seed source) and SplitMix64 |
| `src/sha256.rs` | the `Digest` trait and a software SHA-256 |
| `src/json.rs` | the result file |
| `src/fake.rs` | the host stand-in for the BIO block |
| `src/main.rs` | the host command |
| `board/src/main.rs` | the chip side: BIO block, TRNG seed, serial output |
| `board/build-image.sh` | builds the Dabao image in the pinned xous-core tree |
| `hosted/src/main.rs` | the hosted-mode app: stand-in BIO block, kernel seed, console output |
| `hosted/run-hosted.sh` | builds and runs it under the hosted kernel in the pinned tree |
| `capture.py` | saves the result file from the USB serial console |
| `FLASH.md` | putting the image on a dedicated test board, and going back |
