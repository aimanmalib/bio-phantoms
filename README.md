# bio-phantoms

Every phantom register access in the Baochip BIO: derived from the published RTL, checked two independent ways,
replayed on a stock Dabao.

**Status: work in progress.** Nothing below is a result yet. Each claim this repository makes will have a row in
`docs/MEASURED.md` with the command that produced it.

Silicon: RTL only so far. The board replay kit in `silicon/` has not been run on a board yet. How each
result is produced, and its limits: `docs/METHOD.md`.

## What this is

The BIO block of the Baochip-1x has small RISC-V cores whose upper registers are FIFOs, a quantum timer, GPIO and
event lines. The upstream documentation lists two "phantom register" errata (BUG 1, BUG 2): instruction bit fields
that are not register numbers still reach the register file and trigger FIFO reads or waits. This repository will:

- state the expected register-file side effects as an executable specification (`spec/`);
- sweep the published RTL in Verilator against that specification (`sweep/`);
- check the same property with bounded model checking (`formal/`);
- patch the upstream BIO tools so they catch every pattern found (`upstream/`);
- give a small replay kit for a stock Dabao board, with no firmware change (`silicon/`).

## Layout

| Path | Contents |
|---|---|
| `config/` | pinned upstream commits and hashes, tool settings |
| `spec/` | executable specification: instruction decoding and the side effects the BIO register table permits (`bio_spec.py`); core parameters read from the RTL (`make params`) |
| `formal/` | SystemVerilog mirror of the specification (`bio_spec.sv`, with a package generated from `spec/`), compared with the Python version on random words (`make spec-sv`); the bounded formal check of the core (`make formal-find`, `make crosscheck`, see `formal/README.md`) |
| `sweep/` | batch driver that runs many instruction words through the RTL in one Verilator process, with read-only probes chosen by `sweep.vlt` (`tools/sweep.py`, `make sweep-check`) |
| `results/` | finished sweep files (`sweep-<space>-<context>.csv.gz`) and `classes.json`, which `make errata-map` builds with `tools/explain.py` and renders as `docs/ERRATA-MAP.md` |
| `repro/` | replay vectors for the known cases and the generated result table (`make repro`) |
| `silicon/` | board replay kit: `gen.py` builds the test programs (`bins/`) from `config/silicon.toml` and records what the RTL reads from FIFO0 for each one (`expected.json`, `make silicon`); `replay.py` (Python and pyserial only, started by `run.bat` or `run.sh`) runs them on a stock Dabao through the console's `bio` commands and writes `results/`; tested against a fake console (`tests/fake_console.py`) |
| `demo/stuck/` | a plain C program that the official toolchain accepts and that stops the core (`make demo`) |
| `tools/` | helper scripts (`fetch-upstream.sh`, `repro.py`, `demo_stuck.py`, `issue_draft.py` for the upstream issue text, `spec_sv.py` for the mirror check, documentation lint) |
| `tests/` | unit tests (`make check`) |
| `docs/decisions/` | design decisions |
| `docs/METHOD.md` | how each result is produced, and what it does not show |
| `docs/MEASURED.md` | every measured number, with the command that produced it |

Upstream RTL is not copied here. It is fetched at build time from the commits in `config/upstream.toml` and checked
against the SHA-256 hashes there. To test a newer upstream, change `commit` in that file, run `make repro`, and update
the hashes only if the new RTL is the one you mean to test.

## AI disclosure

I directed an AI coding agent (Claude Code, Anthropic) to build this. I am not a chip designer. The agent read the RTL and
wrote the harness, the properties, the checker patch and this text. I chose what to build and what to claim(TBD-board-clause).
Nothing here depends on trusting me or the agent: each result comes from the published RTL, Verilator and SymbiYosys, and
each one has a command that reproduces it.

## License

Built for the Dabao Open Hardware Hackathon (CrossBar × Baochip, Devcon 8). Apache-2.0 (`LICENSE`); upstream
credits in `NOTICE`.
