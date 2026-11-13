# 0004. Sweep driver and verdict

Status: accepted

## Context

The sweep runs every 16-bit word and a structured set of 32-bit words through the BIO RTL. Starting a container
or a simulator per word is too slow, and the result must be something a host could also measure on silicon.

## Decision

- `sweep/sweep_main.cpp` drives `bio_bdma_wrapper` as bio-sim builds it (its `rtl.f`, `+define+SIM`, the RTL inside
  the pinned image, not copied here) and runs many cases in one process. Its clocking and APB transactor follow
  bio-sim's `sim/sim_main.cpp` (credited in the file header).
- Probes are read-only and selected in `sweep/sweep.vlt` (`public_flat_rd`); the RTL has no `/*verilator public*/`.
- Every case: block reset, program written over APB (only changed words, plus any word the previous case's core
  wrote), sentinels into the FIFOs, `sfr_config` and the quantum divider, start with the restart bit, run until the
  PC settles on the final jump, a trap, or a time limit; then `sfr_event_set`, more cycles, and APB reads.
- The program stamps the cycle count (x31) into FIFO0 before and after the word under test. The verdict compares
  the stamps with a control word of the same length, the sentinels left in each FIFO, the trap bit and the release
  with the specification (`spec/bio_spec.py`). Probe counts must agree with the verdict, otherwise the case is
  `mismatch_unexplained`.
- Two measured RTL facts shape the program: the core clock is gated while a core is disabled, so the block reset
  alone leaves the core's state from the previous case and the restart bit is needed; and the restart of core k also
  resets FIFO k, so the program fills its own FIFO and the host fills the others. Sentinels differ per slot so that
  a pop followed by a push of the same word is still seen.
- In this RTL model a write of `sfr_event_set` does not end an event wait (the event register stays 0); the verdict
  then relies on the event-wait probe and says so in the `detail` column. To be explained from waveforms later.
- Settings, the context matrix, the spaces and the known cases with their expected class are in
  `config/sweep.toml`. `tools/sweep.py run` resumes from its partial file and stops starting cases after
  `chunk_seconds`; the finished file in `results/` is gzip with a fixed timestamp, so a rerun gives the same bytes.

## Rollback

Delete `sweep/`, `tools/sweep.py` and the `sweep-check` target; nothing else depends on them.
