# 0032. Third block: the FIFOs between the host and the cores

Status: accepted

## Context

The method covers two blocks so far: the BIO core register side effects and the event register (ADR 0021).
A third block tests whether it carries over again. The candidates left inside `bio_bdma.sv` are the four
FIFOs that the host and the cores share (SFR_TXF#, SFR_RXF#, SFR_FLEVEL, SFR_FIFO_CLR and x16-x19), the
BDMA data path, and the BDMA address filter.

## Decision

- The third block is the FIFO interface between the host and the cores: 8 entries per FIFO, a priority
  resolver on the enqueue side (host first, then lower-numbered cores, losing core writes halt), shared
  dequeue for reads that arrive together, host writes to a full FIFO dropped, core reads and writes halting on
  empty and full, a host read of an empty FIFO returning "the last value", and SFR_FIFO_CLR emptying a FIFO
  without clearing its contents.
- `spec/fifo_spec.py` is its specification, written from the Baochip-1x documentation only, standard library
  only, importing nothing from the repository. `config/fifo.toml` holds every documentation sentence it relies
  on, the RTL lines the sweep will drive and the sweep space; `tests/test_fifo_spec.py` checks both against
  the fetched sources and runs the cases.
- The documents leave four things open, so a step returns a set of permitted outcomes, with each reading held
  in a named constant: whether operations of one step see each other at the full and empty boundaries
  (`SAME_STEP_PUSH_POP = "any"`), the order of a clear and core operations in one step
  (`CLEAR_ORDER = "any"`), whether "the last value" may be an entry a clear left in place
  (`LAST_VALUE = "stale"`), and the value a host read returns before anything was dequeued (any value).
- The host is one APB master, so a step holds at most one host operation; the specification rejects more.
- The FIFOs were chosen over the DMA data path because they can be specified from the documents in the time
  set for this step. The BDMA address filter is not chosen: a difference there could bear on memory
  isolation, which is a matter for the vendor before any public write-up. The same holds for any sweep result
  on the FIFO page aliases that crosses from one alias to another: it is reviewed before it is published.

## Consequences

- The RTL sweep of the FIFOs (next step) compares RTL results with the permitted sets; an outcome outside
  them is a finding, an outcome inside a wider set is not.
- To undo: delete `spec/fifo_spec.py`, `config/fifo.toml` and `tests/test_fifo_spec.py`, and this row in
  `docs/DECISIONS.md`.
