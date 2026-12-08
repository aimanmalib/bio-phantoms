# 0027. Event register cases in the Xous app

Status: accepted

## Context

The event register sweep (ADR 0022) found that writes from several writers in one cycle do not all apply:
per cycle one set and one clear count, in the order host, core 0, 1, 2, 3. That result is RTL only. The
board kit cannot check it: the stock console drives one core and cannot put two writers into one cycle.
The Xous app for a test board (ADR 0019, ADR 0020) claims all four cores, so it can.

## Decision

- The app runs event cases after the board cases. Each case is a `[[event]]` entry in `config/xous.toml`:
  a start value and one write per core (set or clear, mask below 0x800). `tools/xous_plan.py` turns it into an
  `event` line of `silicon/xous/plan.txt`: one two-word program per core (`addi x28|x29, x0, mask`, then a jump
  to itself) and the free event bits [23:0] that `spec/events_spec.py` permits after the four writes, once
  when concurrent writes merge and once when any one writer's mask may be the one that takes effect.
- On the board the host clears bits [23:0] and sets the start value through FIFO0's register page (the RTL
  aliases SFR_EVENT_SET, SFR_EVENT_CLR and SFR_EVENT_STATUS there), loads the four programs and starts the
  cores with one `set_core_state` request, which bao1x-hal turns into one write of SFR_CTRL. After
  `event_wait_ms` it reads SFR_EVENT_STATUS. Bits [31:24] (FIFO level flags) are kept in the file and not
  judged.
- A reading is `merged`, `one-writer` (permitted only under the second reading of the documents) or
  `outside` (permitted by neither: a finding). An `outside` reading makes the exit status 1. The result file
  keeps its schema; the readings are in `app.events` with a summary in `app.events_summary`.
- The expectation is the specification's set of values, not the RTL's single value. If the sweep's rule holds
  on the chip, the distinct-bit cases read `one-writer` (only core 0's write applies); the board decides.

## Consequences

- Three cases, eight repeats, two clocks: 48 event readings per run. The host build answers every case with
  the merged value, so it tests the plan, the run and the file, not the chip.
- The image is rebuilt: `apps.uf2` changes with any change to the app's source or plan.
- Revert: remove the `[[event]]` entries (the plan then has no `event` lines and the app runs none), or
  `git revert` the commit.
