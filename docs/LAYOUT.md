# Layout

What each folder holds. How the results are produced: `docs/METHOD.md`.

| Path | Contents |
|---|---|
| `config/` | pinned upstream commits and hashes, tool settings |
| `spec/` | executable specification: instruction decoding and the side effects the BIO register table permits (`bio_spec.py`); core parameters read from the RTL (`make params`); the event register of the second block (`events_spec.py`, ADR 0021) |
| `formal/` | SystemVerilog mirror of the specification (`bio_spec.sv`, with a package generated from `spec/`), compared with the Python version on random words (`make spec-sv`); the bounded formal check of the core (`make formal-find`, `make crosscheck`, see `formal/README.md`) |
| `sweep/` | batch driver that runs many instruction words through the RTL in one Verilator process, with read-only probes chosen by `sweep.vlt` (`tools/sweep.py`, `make sweep-check`); `split.vlt` is the extra Verilator file of `make split-check` |
| `results/` | finished sweep files (`sweep-<space>-<context>.csv.gz`) and `classes.json`, which `make errata-map` builds with `tools/explain.py` and renders as `docs/ERRATA-MAP.md`; the event register sweep files (`events-<space>.csv.gz`, `events-classes.json`), which `make events-map` renders as `docs/EVENTS-MAP.md`; `split-check.json` from `make split-check` |
| `repro/` | replay vectors for the known cases and the generated result table (`make repro`) |
| `silicon/` | board replay kit: `gen.py` builds the test programs (`bins/`) from `config/silicon.toml` and records what the RTL reads from FIFO0 for each one (`expected.json`, `make silicon`); `replay.py` (Python and pyserial only, started by `run.bat` or `run.sh`) runs them on a stock Dabao through the console's `bio` commands and writes `results/`; `pin_demo.py` loads the three builds of the C demo (`demo/`, copied there with a `demo.json` of pins and probe points by `tools/board_demo.py` from `config/board_demo.toml`, `make board-demo`) and records what a named header pin showed; tested against a fake console (`tests/fake_console.py`) |
| `demo/stuck/` | a plain C program that the official toolchain accepts and that stops the core (`make demo`) |
| `tools/` | helper scripts (`fetch-upstream.sh`, `repro.py`, `demo_stuck.py`, `issue_draft.py` for the upstream issue text, `spec_sv.py` for the mirror check, `upstream_head.py` to compare the pins with the upstream heads, `history_scan.py` to check every commit before the repository is public, `logo.py` for the README header mark, `social_card.py` for the link preview card, `events_sweep.py` and `events_map.py` for the event register, `split_check.py` for the Verilator `split_var` check (ADR 0023), `board_demo.py` for the C demo in the board kit, documentation lint) |
| `tests/` | unit tests (`make check`) |
| `docs/media/` | the demo video and README GIF, rendered by `tools/video.py` (`make video`, `make gif`) from the terminal recordings in `casts/` (`make video-record`, ADR 0015), the header mark `logo.svg` (`make logo`, ADR 0018), the link preview card `social.png` (`make social`), and the README figures `bitfield.svg` and `waveform.svg`, drawn by `tools/figures.py` from the demo results and `spec/bio_spec.py` (`make figures`) |
| `video/` | the narrated video `demo.mp4` (170.8 s), built from the narration `skrip.json`, the template `index.tmpl`, the fonts in `assets/` and the film values `filem.json`, which `tools/video_film.py` writes from `config/video_film.toml` and repository files (`make video-film`, ADR 0026) |
| `docs/decisions/` | design decisions |
| `docs/submission/` | the text for the submission form (`SUBMISSION.md`) |
| `docs/LIVE-DEMO.md` | the script for the 10-minute live demo; its terminal part is `make live-demo` (`tools/live_demo.py`, `config/live_demo.toml`) |
| `docs/WRITEUP.md` | the project in plain words for readers who do not work on chips, with the two README figures |
| `docs/METHOD.md` | how each result is produced, and what it does not show |
| `docs/MEASURED.md` | every measured number, with the command that produced it |
| `docs/UPSTREAM.md` | the issue and the pull request sent upstream, and their state |
| `docs/HACKATHON-SCAN.md` | the official and the patched check over the BIO programs of other public entries, generated from `results/hackathon-scan.json` (`make hackathon-scan`, ADR 0025) |
| `.github/` | issue and pull request templates; `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md` and `CHANGELOG.md` are at the top level |

Upstream RTL is not copied here. It is fetched at build time from the commits in `config/upstream.toml` and checked
against the SHA-256 hashes there. To test a newer upstream, change `commit` in that file, run `make repro`, and update
the hashes only if the new RTL is the one you mean to test.
