# 0043. The board kit ends commands with CR and says what a silent board sent

Status: accepted

## Context

The first run of the board kit on a real Dabao (a participant, macOS, 2026-12-12) printed "no answer to
ver xous", then "The console stopped answering: bio rx 0", then "Score: 0 of 0". The kit wrote each command
with LF only, split what it read on LF only, kept nothing from the first command, and went on to `bio rx 0`
after the board had not answered.

The official sources at tags v0.10.1 and v0.10.2 of `betrusted-io/xous-core` show why one board can stay
silent to such a kit:

- The boot loader `boot1` (`bao1x-boot/boot1/src/repl.rs`) runs a line only on CR. v0.10.2 drops other
  non-printable bytes, LF among them; v0.10.1 keeps LF in the line. It echoes what it gets, with no line end.
- A board can stay in `boot1` after it is plugged in ("boot-wait mode", `bao1x-boot/BOOTCHAIN.md`). The
  official VS Code extension (`baochip/bao-vscode-ext`, `bootService.ts`) keeps a boot loader port and a run
  port, sends `boot` to the first, and waits for the port to go away.
- The Xous shell (`apps-dabao/dabao-console/src/shell.rs`) runs a line on CR or LF.

So CR alone works on both; CR LF would give the Xous shell a second, empty command.

## Decision

- Commands end with CR. The line end, the wait after opening a port, the drain time, the wake-up line, the
  number of raw bytes shown and the markers that tell `boot1` from Xous are keys in `config/silicon.toml
  [console]`, copied to `silicon/expected.json` by `make silicon`. `silicon/board_console.py` reads them.
- The first probe of a port is kept: its class (`xous`, `boot1`, `xous-no-ver`, `echo-only`, `silent`,
  `busy`, `garbage`), the bytes received and the line states go in the `.txt` file and in `probe` of the
  result. A port that is not a Xous console stops the run with exit 2 and a paragraph that says what was seen.
- A board in `boot1` is sent `boot`, as the extension does, up to `boot_attempts` times, and every USB port
  is probed again. `boot` is the only boot loader command the kit sends; a test checks the list. `--no-boot`
  only reports. When `--port` does not answer, the other USB ports are tried and each one is reported.
- The kit zips are built again from the commit with these changes. A test unzips the English kit and runs
  `run.sh` against a fake board in `boot1` (18 of 18 readings after `boot`) and a silent one (exit 2, the
  silent class in the `.txt` file).

## Consequences

- A board in its boot loader no longer needs the user to know `boot`. A board that runs an image without the
  USB console still gives no readings, but the `.txt` file now says so, with the bytes that came back.
- The kit never flashes and never sends any other boot loader command (`bootwait`, `reset`, `lockdown`…).
- Undo: revert the commits and rebuild the kit; the earlier zips can be built again from their commit with
  `tools/kit_zip.py --ref`.
