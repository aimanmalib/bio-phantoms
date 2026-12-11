# 0031. Running the Xous app without a board

Status: accepted

## Context

`silicon/xous/` builds on any host as a plain program (`src/fake.rs` answers for the BIO block), and `board/`
builds into a Dabao image at the pinned xous-core commit (ADR 0020). Without a board, nothing showed the app
running as a Xous process: under the kernel, with the log server, the name server and a seed from the kernel's
random pool. Three ways to get there were open:

- **A.** Xous hosted mode: the kernel runs as a host program and starts each service and app as a host process
  that talks to it over a local socket. The BIO block is still the stand-in from `src/fake.rs`.
- **B.** Renode: an emulated SoC running the real RISC-V image.
- **C.** Neither within a one-hour time box; drop the step.

A time-boxed spike (one hour allowed, nine minutes used) looked at the tree at the pinned commit
(`99bbfcc1`, `config/upstream.toml`) and tried A.

## What the spike found

- `cargo xtask` has hosted tasks (`run`, `hosted-ci`, `baosec-emu`, `hosted-bao1x-ci`). In hosted mode
  `bao1x-hal` leaves out its hardware modules, `bio` among them (`#[cfg(not(feature = "hosted-baosec"))]` in
  `libs/bao1x-hal/src/lib.rs`), and no service stands in for the BIO server. The board crate's `ChipBio` cannot
  build there; the library's `FakeBio` can.
- The tree's Renode files (`emulation/*.repl`, `*.resc`) describe the Precursor SoC only. There is no bao1x or
  BIO platform to run a Dabao image on, so B means writing one: outside the time box.
- A works. A small app crate (the library, `FakeBio`, and the seed from `xous::create_server_id`, the same call
  the board build uses) was added to the tree's workspace next to `apps-dabao/helloworld` and built with
  `cargo build --release --features hosted -p xous-log -p xous-names -p bio-phantoms-hosted`. The kernel was
  started with `cargo run --release -- <log> <names> <app>` in `kernel/`. The app ran as PID 5 (the spike also started the tick timer server), logged through
  the log server, printed the result file between the board build's marker lines, and its score line read
  `608 of 608 readings match the RTL (exit 0)` with `48 merged, 0 one-writer, 0 outside` for the event cases.
  Toolchain: rustc 1.100.1. Build and both runs took under two minutes on a four-core machine.
- Two runs gave the same seed (`0x69d6f4c4633eeeb0`). The hosted kernel's random pool is a ChaCha8 generator
  seeded in `kernel/src/arch/hosted/`, not a hardware source, so a hosted run repeats its clause words.
- After the app calls `terminate_process`, the hosted kernel at this commit panics in
  `kernel/src/arch/hosted/process.rs` and exits with status 134. The result is already printed by then.
- `xous-ticktimer` does not build with a plain `cargo build` (it reads a version file that `xtask` writes). The app
  does not need it; the spike ran without it.

## Decision

Option A. A hosted build of the app runs the plan inside the Xous kernel in hosted mode, with the stand-in BIO
block. The run is pinned to the same xous-core commit as the board build, and the harness judges it by the marker
lines and the score line, not by the kernel's exit status. Its result file names a hosted runner and goes under
`results/`, never `silicon/results/`, because no chip took part.

What a hosted run shows: the app starts as a Xous process, reaches the log server, takes its seed through a
kernel call, runs every case and clause of the plan and writes a result file the replay kit's schema accepts.
What it does not show: anything about the chip. Every BIO answer comes from the RTL table, so `match` there is a
test of the app, not of silicon.

## Consequences

- The README may say the app runs as a Xous process in hosted mode, and must say that its BIO answers come from
  the RTL table. It may not say the app ran on the chip or on a Dabao.
- The seed of a hosted run is fixed by the hosted kernel, so the clause words repeat from run to run; the result
  file records the seed as for any other run.
- A newer xous-core commit can fix the shutdown panic or move the hosted APIs; the pin keeps the run reproducible
  until someone moves it on purpose.
- Renode stays open: a bao1x platform with a BIO model would let the real board image run, but that is a model
  of its own and would need its own check against the RTL.

Rollback: remove the hosted app crate and its make target, the hosted result file under `results/`, the README
sentence, and this record's row in `docs/DECISIONS.md`.
