# Changelog

All notable changes to this repository. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/). Each entry points to the decision record that
explains it (`docs/decisions/`).

## [Unreleased]

### Added

- The repository link and the board readings are now in a comment on baochip-1x issue 28 (`docs/UPSTREAM.md`).
- `make legal-split` (`tools/legal_split.py`): the official check's misses split into legal and illegal words.

### Fixed

- The Pages job in CI tries the deploy a second time after 60 s: GitHub twice listed no artifact right after the
  upload and the run went red with every check green.

### Changed

- README, write-up and live demo: the legal-word figures, H2 on silicon first, the volunteer named, and the board
  logs' firmware version gate stated. Code and results are as in 1.0.2.

## [1.0.2] - 2026-12-15

The state of the repository at the hackathon submission: a new video cut and its links. The demo, the board kit and the Xous image sources are the same as in 1.0.0, so
the release carries the same files.

### Changed

- The narrated video, `video/demo.mp4`, is now 172.1 s. Its report scene gives both runs of the Bao ECU author on
  their board: 16 of 18 on bare metal (no log) and 18 of 18 under Xous, with the logs in `silicon/results/`. The
  README, the submission text and the browser checker link the new upload (`docs/MEASURED.md`).

## [1.0.1] - 2026-12-15

The demo, the board kit and the Xous image sources are
the same as in 1.0.0, so the release carries the same files; `SHA256SUMS` now lists the English kit too.

### Added

- `silicon/results/`: the Bao ECU author's two Xous board runs of 15 December, byte for byte (18 of 18 readings match
  the RTL; their board, not mine), with the "Board runs" rows in `docs/MEASURED.md`; "Tested on" is now Both.
- `docs/BIO-BOARDS.md` (`make bio-boards`, checked in `make check`): other teams' public BIO board records,
  linked at pinned commits and set against the FIFO map and the hackathon scan, one of three verdicts per row
  (ADR 0045).
- Files on the 1.0.0 release: the English and Malay board kit zips, the three Xous board image files built
  at the tag, the stuck, patched and control demo programs, `results/reproducible.json` and a `SHA256SUMS`
  file; the release notes list the SHA-256 of each (`docs/MEASURED.md`).

### Changed

- The hackathon scan covers seven more public entries (23 repositories, 27 distinct programs); the patched
  check reports 6 more words, all latent, and the official check none (`docs/HACKATHON-SCAN.md`, ADR 0025).
- The narrated video, `video/demo.mp4`, is now 170.8 s. After the post-link check it shows the other teams'
  board records against the RTL, the Bao ECU author's labelled report, the browser checker and the replay
  kit; the README, the submission text and the browser checker link its new upload (`docs/MEASURED.md`).
- The browser checker opens with the finding, the method, the evidence and three questions.

### Fixed

- The README, `docs/METHOD.md`, `docs/LIVE-DEMO.md` and the browser checker still said that no board run
  exists. They now name the Bao ECU author's runs, on their board, not mine.

## [1.0.0] - 2026-12-14

The first tagged release: the state of the repository at the hackathon submission. A copy of the tracked
files passes `make check` and `make repro` (26 cases, 26 match) on a machine with nothing fetched beforehand
(`docs/MEASURED.md`, M8).

### Added

- The board kit talks to a Dabao as its firmware expects (ADR 0043): commands end with CR, which both the boot
  loader `boot1` and the Xous console run, where the kit used to send LF only. The first probe of each port, with
  the bytes the board sent, is kept in the `.txt` file and the result; a board in `boot1` is sent `boot`, as the
  official VS Code extension does, and other USB ports are tried when `--port` does not answer. A port that is not
  a Xous console stops the run with exit 2 and says what was seen. Both kit zips are built again, and a test
  runs the unzipped kit against a fake board in `boot1` and a silent one.
- The modular product (`RSAMM`) of the public-key engine in `make pke-spike` and `docs/PKE-STALL.md`
  (ADR 0042): 4 products at 3 engine clock settings, each equal to Python's `x * y % n`, so the table has 17
  numbered operations. The product needs H = 2⁵¹² mod n; the harness now writes the start value of the H
  calculation after n, which it left at 0 before, so every product was 0.
- A manual run of CI (`workflow_dispatch`) that publishes the browser checker to GitHub Pages once the repository
  is public, and an icon and link preview tags on the page, with `make web-assets` copying both images from
  `docs/media/` (ADR 0041).
- A `crypto` step in `make live-demo` (`config/live_demo.toml`, `docs/LIVE-DEMO.md`): `make hash-check pke-check`,
  then the hash and public-key engine tables. A rehearsal ran 7 of 7 steps in 23.6 s of the 180 s budget.
- A table of the hash engine's Keccak core, `docs/HASH-MAP.md` (ADR 0040): what two other teams observed on their
  boards against the published RTL, and 258 states (256 random ones, up from 16) whose 25 lanes all equal the
  FIPS 202 specification. `make hash-map` writes it; `make hash-check`, part of `make check`, checks every state
  again without Docker. The submission text ticks the Crypto / Signing box for the two crypto engines.
- The submission text ticks the Xous (Rust OS) track with the other three, since `silicon/xous/` holds
  the Xous app.
- The submission text answers the form's required field "How did you use AI and for what?", and the
  copy-and-paste page marks it and the "Why" field as required (ADR 0038).
- A table of the public-key engine of the crypto block, `docs/PKE-STALL.md` (ADR 0037): what two other teams
  measured on their boards against the published RTL in simulation, and 13 numbered operations (GCD, modular add
  and subtract, J0), each checked against Python integers by `tools/pke_map.py`. `make pke-spike` now also runs
  modular add and subtract on two moduli; `make pke-map` writes the table and `make pke-check`, part of
  `make check`, checks it without Docker.
- `make pke-spike` runs the public-key engine RTL in Verilator with a harness of our own (ADR 0036).
- Four more scenes of the narrated video show real terminal recordings (ADR 0035): the generated errata map
  scrolled, the official and the patched post-link checks on the `stuck` binary with the rewritten listing
  (`tools/check_bin.py`), the `make repro` run, and the board kit against the fake console of the tests
  (`tools/fake_board.py`, labelled as such). `config/video_clip.toml` now has one `[[clip]]` per recorded scene.
- The narrated video `video/demo.mp4` now opens on a real recording of `make demo` (`config/video_clip.toml`,
  `make video-clip-record`, `make video-clip`): the three result lines appear beside the pin traces in the first
  five seconds, with the one long wait cut and said so on screen (ADR 0034).
- A `demo` job in `.github/workflows/ci.yml` runs `make demo` after the check job on every push, holds the run
  to the committed `demo/stuck/RESULTS.md` and keeps the table, the simulator logs and the three listings as the
  artifact `demo-run` (ADR 0033).
- `tools/form_page.py --private FILE`: the copy-and-paste form page now lists every field of the live form in
  its order. Fields that are not in `docs/submission/SUBMISSION.md` are fixed in `config/form_page.toml`
  (country, time zone, the fields left empty) or read from a file outside the repo (name, e-mail, Discord); an
  unconfirmed personal field shows a warning instead of a guess.
- `make fifo-sweep` and `make fifo-check`: the RTL sweep of the FIFOs (`tools/fifo_sweep.py`, driver
  `sweep/fifo_main.cpp`), 2,272 cases with every one explained (ADR 0032); `make fifo-map` writes
  `docs/FIFO-MAP.md` from the result files and `make fifo-map-check` (in `make check`) fails when it is stale.
- `spec/fifo_spec.py`: the specification of the four FIFOs between the host and the cores, written from the
  Baochip-1x documentation (priority on the enqueue side, shared dequeue, full and empty, SFR_FLEVEL, SFR_FIFO_CLR),
  with `config/fifo.toml` (documentation quotes, RTL anchors, sweep space) and `tests/test_fifo_spec.py` (ADR 0032).
- `make xous-emu`: builds the Xous app at the pinned xous-core commit and runs it as a Xous process under the
  kernel in hosted mode, with the stand-in BIO block; `tools/xous_emu.py` writes `results/xous-emu.json` with the
  runner named, and `make xous-emu-check` (in `make check`) checks it. No chip takes part (ADR 0031).
- A `pages` job in `.github/workflows/ci.yml` that publishes `web/` alone with GitHub Pages after the check job
  passes; it runs only on `main` of a public repository, so CI stays green while the repository is private (ADR 0030).
- The browser checker page (`web/index.html`, `make web-serve`): paste instruction words or `objdump -d` output and
  see each phantom field, the register, what the core does and whether the official check reports it; English and
  Malay text in `web/strings.json`, layout checked in WebKit and Chromium by `tools/web_shot.py` (ADR 0030).
- xous-core pull request 1035: the `lui`/`auipc` field 20 and 30 rule in the two xous-core copies of the check, with
  tests (`docs/UPSTREAM.md`).
- Six more public entries in the hackathon scan, and a per-repository `directives` setting for programs a
  repository assembles with other options (bao-ecu loads only 32-bit words; ADR 0025).
- `tools/absorb_board.py` also reads the Xous app's result files (dated from the capture time, worded as a
  test board, with the event register summary) and the header pin demo's files.
- Event register cases in the Xous app for a test board: the four cores write the event register in the same
  cycles and the app reads what is left, judged against the values the specification permits (ADR 0027).
- The C demo in the board kit: `silicon/pin_demo.py` loads its three builds through the stock console and names the
  Dabao header pin to watch, taken from the board's official pinout (`config/board_demo.toml`, `make board-demo`);
  `make board-demo-sim` watches every pin it claims in the RTL.
- A script for the 10-minute live demo (`docs/LIVE-DEMO.md`) and `make live-demo`, which runs its
  terminal steps with their times and fails when a step fails or the run is over its time budget.
- A narrated video, `video/demo.mp4` (143.1 s), whose numbers, data and timing come from the repository and are
  checked by `make test`; the README links it (ADR 0026)
- A plain-words write-up for readers who do not work on chips, with the two README figures
  (`docs/WRITEUP.md`); it is the link for the form's write-up field.
- A scan of the BIO programs in other public entries with the official and the patched check;
  their code is read and assembled, never built or run (`docs/HACKATHON-SCAN.md`, ADR 0025).
- Public CI on GitHub Actions: unit tests, documentation lint and the replay of the known
  cases on every push (ADR 0024).
- Community files: contributing guide, code of conduct, security policy, this changelog, issue
  and pull request templates, and a link preview card (`make social`).
- The BIO event register as a second block: specification (ADR 0021), RTL sweep (ADR 0022),
  map in `docs/EVENTS-MAP.md`, and a measurement of the Verilator `split_var` effect on event
  register writes (ADR 0023).
- A Xous app that runs the cases on every BIO core and FIFO, and its board image build for the
  Dabao (ADR 0019, ADR 0020), with a capture script for the serial console.
- Board kit read-me files and a test-board guide.
- Data-drawn README figures (`make figures`) and the header mark (`make logo`, ADR 0018).
- A history scan of every commit before the repository is public (ADR 0017).

### Changed

- The video link in the README header, README.ms.md and the submission text points to the upload of the
  current `video/demo.mp4` (five recorded scenes); a test checks that the upload row in `docs/MEASURED.md` for
  the linked URL names the sha256 of that file.
- The conclusion of `docs/PKE-STALL.md` (ADR 0044): a third team's SDK sets the engine clock before every
  operation and notes that the boot loader leaves it where the engine fails, so the two board stalls point to
  clock setup on the board, not to a difference between the chip and the published RTL. The README, its Malay
  version and the write-up say the same; the README silicon status records the volunteer's run in the boot loader.

### Earlier work (2026-11-13 to 2026-11-16)

- Scope, specification and its SystemVerilog mirror (ADR 0001 to ADR 0003).
- The sweep driver and verdicts, contexts for the 32-bit space, and the explanation of every
  mismatch (ADR 0004 to ADR 0006).
- Patches to the upstream errata tools and the scan of upstream programs (ADR 0007, ADR 0010).
- Bounded formal check and its two-way check against the sweep map (ADR 0008, ADR 0009).
- Board test programs, their RTL expectations and the board replay script (ADR 0011, ADR 0012).
- Wider contexts for the hit words, sweep retention, the demo video and the submission text
  (ADR 0013 to ADR 0016).

[Unreleased]: https://github.com/aimanmalib/bio-phantoms/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/aimanmalib/bio-phantoms/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/aimanmalib/bio-phantoms/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/aimanmalib/bio-phantoms/releases/tag/v1.0.0
