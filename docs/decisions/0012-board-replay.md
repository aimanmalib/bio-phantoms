# 0012. Board replay script and its fake console

Status: accepted

## Context

`silicon/expected.json` (ADR 0011) says what FIFO0 should read on a Dabao for each test program. Someone with a board
needs to run the programs with nothing but the stock console, and the script has to be tested without a board.

## Decision

- `silicon/replay.py` needs Python 3.9+ and pyserial only. It reads every setting from `expected.json`: `gen.py`
  copies the `[console]` table of `config/silicon.toml` into it, so no TOML parser is needed and the kit is the
  script, `expected.json` and `bins/`.
- Per test and clock: `bio clear`, `bio clk`, upload (bio-loader chunk format: 2-byte index, 64 data bytes, CRC-32,
  base64), `bio pad`, `bio reload`, the test's steps, `bio clear`. A `finally` block sends one more `bio clear` after
  any error or Ctrl-C.
- The port is the first one that answers `ver xous`; `--port` overrides. The firmware check is `bio rx 0`: it reads
  nothing and answers OK on a console that has `bio rx`; older consoles answer ERR or list their commands.
- `bio rx` is asked for the expected number of words plus `rx_extra_reads`, so an extra word on the board shows.
  The console logs each read as a bare hex word; a read that waited too long is logged as `timeout` and then the
  empty register, which is not counted as a word. If the log does not show every read, the pair is `unread`
  rather than `differs`. The core number and the quantum frequency come from the `bio reload` log lines; a
  frequency other than the one the expectation used gives `other-clock`.
- Exit status: 0 all match, 1 finished with a difference (a result, not a script error), 2 no port or the port
  went away, 3 no `bio rx`, 130 interrupted. Results: `results/<UTC time>-<id>.json` and `.txt` (table and the
  full transcript).
- `tests/fake_console.py` is a pty following `cmds/bio.rs`; it answers `bio rx` with the RTL words of the program
  it was sent, found in `expected.json` by its bytes. Modes cover a differing board, a core that never resumes,
  old firmware, a port that closes and slow reads for the Ctrl-C test.

## Limits

- Whether the console's log lines reach the same serial port as its replies is not known without a board. If they
  do not, every pair is `unread` and the transcript shows it; the parser would then need a change, not the
  expectations.
- The fake is written from the console source, not recorded from a board.

## Consequences

- `tests/test_silicon_replay.py` runs in `make check` (skipped when pyserial is missing).
- Undo: delete `silicon/replay.py`, `silicon/run.*`, the two test files and the `[console]` table.
