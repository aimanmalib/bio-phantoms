# 0023. Event register writes in the Verilator models: measure the split_var artifact, keep the old results

Status: accepted

## Context

ADR 0022 found that the event register sweep needs `split_var` on `aggregated_events` in
`sweep/events.vlt`: without it no set is ever kept. In `bio_bdma.sv` that word has two drivers (bits [23:0]
from the `event_aggregator` cell, bits [31:24] from an `always_ff`), and Verilator 5.020 writes the whole word
back from the delayed copy of the `always_ff`, so a new [23:0] is lost. Two other builds use the same RTL
without that line:

- the first sweep driver (`sweep/sweep_main.cpp` with `sweep/sweep.vlt`), whose results are in
  `results/sweep-*.csv.gz`, `results/classes.json` and `docs/ERRATA-MAP.md`; it also makes
  `aggregated_events` a public probe, and Verilator does not split a public variable;
- the bio-sim harness in the pinned image (`config/upstream.toml`), built by its own Makefile. The pinned
  commit is the head of bio-sim `main` on 2026-12-08, and that repository has no Verilator configuration file.

Earlier text (README "Limits", `docs/METHOD.md`, `config/errata.toml`) said that the model does not release an
event wait. That was an observation, not a cause.

## Decision

- `tools/split_check.py` (settings `config/split.toml`, `make split-check`) measures both builds with and
  without one extra Verilator file, `sweep/split.vlt` (the same `split_var` line). The RTL and the bio-sim
  Makefile are not changed: the harness is rebuilt with `make build VERILATOR='verilator sweep/split.vlt'`.
  The result is written to `results/split-check.json`.
- bio-sim part: one script for both binaries (host set, host clear, then core 0 sets a bit through x28 and
  pushes to FIFO0 so the host can see that it ran); `SFR_EVENT_STATUS` is compared with the value the RTL gives.
- Sweep part: the cases of `results/` where the driver wrote `sfr_event_set` (every case in space a, a fixed
  step sample of space b) plus all of space c as a control, run through the driver built as committed and
  built with `split_var`. The split build cannot have the `aggregated_events` probe, so with
  `-DSWEEP_SPLIT_EVENTS` the `wb_events` column holds a host read of `SFR_EVENT_STATUS` instead.
- A driver fix found on the way: `run()` only counted a case as finished after the PC had left `spin_pc`
  within the same call. A core freed by the `sfr_event_set` write can reach `spin_pc` during that APB write,
  before the second call starts. The flag now lives for the whole case. With the committed build the release
  never works, so this cannot change a published row; the control run shows 0 differences on 2,736 cases.
- The old sweep results stay as they are. They were taken with the build that loses the write, and the text
  that describes them now names that cause (README "Limits", `docs/METHOD.md`, the `event_not_released`
  mechanism in `config/errata.toml`). A full sweep again with `split_var` is not part of this decision.

## Consequences

- The numbers are in `docs/MEASURED.md` (section "split_var check"). In short: the published bio-sim binary
  leaves `SFR_EVENT_STATUS` at 0 after every set; the same harness with `split_var` gives the RTL values.
  In the first sweep driver, with `split_var`, the permitted x30 waits in space a are released and stay `ok`,
  and illegal words in space b that waited and never trapped now trap, as the specification says.
- The `phantom_event` finding (a field of 30 waits when it should not) does not depend on the release: the
  wait is seen in both builds. What follows a release is not part of the published classes.
- Anyone who tests an event-driven BIO program in bio-sim as published sees host and core sets lost.
  That is a simulator build issue, not a chip or RTL issue, and not a security issue. Reporting it upstream
  needs the owner's approval (as for any upstream comment).
- To undo: drop `sweep/split.vlt`, `tools/split_check.py`, `config/split.toml`, `results/split-check.json` and
  the `SWEEP_SPLIT_EVENTS` block; the `armed_` fix in the driver can stay (it is neutral for the old build).
