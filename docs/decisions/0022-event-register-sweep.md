# 0022. Event register sweep: lined-up writes, a verdict per cycle, the dropped-write class

Status: accepted

## Context

ADR 0021 wrote the specification of the event register. The next step is the black-box sweep of the RTL that
the first block had: drive the writers the documents name, read what a host can read, and explain every
difference. The question the documents leave open is what happens when writes arrive together, so the sweep
has to make writes from the host and from several cores reach the register in the same `aclk` cycle, on
purpose and in a way that can be checked.

## Decision

- A second driver, `sweep/events_main.cpp`, shares the clocking and APB code of the first
  (`sweep/apb_harness.h`, split out of `sweep/sweep_main.cpp` without a change in behaviour; `make sweep-check`
  gives the same classes). Every case starts from a new model. The driver loads one program per core, starts
  the four cores with one `SFR_CTRL` write, makes the host writes at given pclk edges, waits until every core
  sits on its last word, and reads `SFR_EVENT_STATUS`.
- Every core runs the same shape of program (register loads, a sled of nops, the write or a filler of the same
  length, a second sled, the second write or filler, a jump to itself), so two cores with the same sled write in
  the same cycle. A calibration run at the start of each run measures when a core write and a host write reach
  the aggregator inputs. Nops and pclk edges both move a write by a multiple of four cycles, and the two land on
  different cycles modulo four, so the program carries a few copies of a taken branch to the next word, which
  takes a number of cycles that is not a multiple of four. The planner (`tools/events_plan.py`) picks the sled
  lengths and pclk edges from the calibration.
- The verdict (`tools/events_verdict.py`) does not trust the plan. Read-only probes list the writes seen at the
  aggregator inputs in each cycle; the writes of one cycle are one step of `spec/events_spec.py`, and the status
  is compared with the values the specification permits. A case that did not line up is judged on what
  happened, and the `aligned` column says whether it lined up.
- Three classes. `ok`: the status is permitted. `dropped_write`: it is not, and it is exactly what this rule
  gives: in each cycle only the highest-priority set and the highest-priority clear reach the register (host
  path, then core 0, 1, 2, 3) and a bit both set and cleared keeps its value; the detail names the writes lost.
  `mismatch_unexplained`: anything else, a core that did not finish, a trap, or FIFO flag bits with no trigger
  slot enabled. The sweep keeps the documents' reading (writes that arrive together all take effect) and reports
  the loss as a class rather than switching the specification to `merge=False`, because the loss is not in the
  documents and a program written from them would expect the merged value.
- The `aggregated_events` vector has two drivers in the RTL (bits [23:0] from the set/clear cell, bits [31:24]
  from an `always_ff`). Built as it is, the Verilator model of this harness wrote the whole word back from the
  `always_ff`'s delayed copy and no set ever reached the register, from the host or a core. The harness
  configuration (`sweep/events.vlt`) splits that variable with Verilator's `split_var`; the RTL is not changed.
- Two spaces in `config/events.toml`: `one` (a start value, then one cycle with one to three distinct writers,
  every op and mask) and `two` (a start value, then one writer in each of two cycles: the order of steps). Results
  go to `results/events-<space>.csv.gz`; `results/events-classes.json` is computed from them.
  `make events-check` (in `make check`) runs the known cases of `[[sweep.check]]` through the driver and checks
  that the json follows from the committed csv files.

## Consequences

- The sweep result is in `docs/MEASURED.md`; the map and the README line come next (W5).
- The dropped writes are lost events, not a way across a boundary between cores or between the cores and the
  host, so they are published with the rest of the map.
- A wider space (more writers per cycle, writes one cycle apart, the FIFO page aliases, mapped system events) is a
  change to `config/events.toml` and the planner.
- To undo: delete `sweep/events_main.cpp`, `sweep/events.vlt`, `tools/events_*.py`, `tests/test_events_sweep.py`,
  `results/events-*`, the `[sweep]` tables of `config/events.toml` and the two Makefile targets. Keeping
  `sweep/apb_harness.h` is harmless.
