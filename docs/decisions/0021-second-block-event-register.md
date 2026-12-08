# 0021. Second block: the BIO event register

Status: accepted

## Context

The method so far covers one block, the BIO core register side effects. Applying the same method to a second
block shows that it carries over: a specification written from the documents, a black-box sweep of the RTL,
and a map of every difference with an explanation. The candidate blocks with open RTL inside `bio_bdma.sv` are
the event register (the "event aggregator" that the four cores, the host and mapped system events all write)
and the BDMA address filter.

## Decision

- The second block is the event register: free bits [23:0] set and cleared by the host (main page and the four
  FIFO page aliases), by each core through x28/x29, and by mapped system events; FIFO level flags in bits
  [31:24]; the x30 wait condition; the interrupt masks.
- `spec/events_spec.py` is its specification, written from the Baochip-1x documentation only, standard library
  only, importing nothing from the repository. `config/events.toml` holds every documentation sentence it
  relies on and the RTL lines the sweep will drive; `tests/test_events_spec.py` checks both against the fetched
  sources and runs the vectors.
- The documents do not say what happens when writes arrive together. The specification therefore returns a set
  of permitted values per step, with the reading held in two named constants: writes that arrive together all
  take effect (`CONCURRENT_WRITES_MERGE`), and a bit set and cleared in the same step may end either way
  (`SAME_STEP_SET_CLEAR = "any"`). The other readings are available as arguments, so a sweep verdict can be
  repeated under each.
- The BDMA address filter is not chosen. A difference there could bear on memory isolation, which is a matter
  for the vendor before any public write-up.

## Consequences

- The sweep of the event register (next step) compares RTL results with the permitted sets; an outcome outside
  them is a finding, an outcome inside a wider set is not.
- To undo: delete `spec/events_spec.py`, `config/events.toml` and `tests/test_events_spec.py`.
