# 0009. Formal `clean` task and the two-way check with the sweep map

Status: accepted

## Context

`find` (ADR 0008) shows that each phantom class is reachable. The `clean` task asks the converse: with the errata
the sweep map lists excluded, do A1-A3 hold for every instruction stream? The excluded set (the `errata` predicate)
must come from the map, and each part of it must be needed, so that the map and the formal check describe the same
behaviour.

## Decision

- Predicate clauses (`tools/formal_predicate.py`): "a field holds a register of group G in a word of kind K".
  Kind = (opcode, legal) for 32-bit words, (quadrant, funct3, legal) for 16-bit words; `legal` from the spec.
  Fields = f1 and f2, the two fields the core puts on its read ports; and rd of a 32-bit word that writes no
  register, for the quantum group, checked on the word that executed (`fb_exec`). Groups: FIFO (per FIFO),
  quantum, event.
- `tools/errata_map.py` collects the clauses from every phantom row into `results/classes.json`
  ["formal_predicate"]: a row whose word has one candidate field gives a clause; a row with two must be covered by
  a clause from another row (none needed widening). When an unfinished case stopped at a word other than W inside
  the case program (a jump landed there), the phantom is attributed to that word.
- `tools/formal.py` writes the clauses as the module `bio_errata` (`build/formal/bio_errata.sv`); the checker uses
  it under `` `ifdef FORMAL_BIO_ERRATA ``.
- `make crosscheck` (`tools/formal_cross.py`): `clean` (bmc, depth 25) asserts A1-A3 outside the predicate:
  formal within map. `cross` (cover) has one cover per clause, reached only when that clause alone permits a
  flagged strobe: map within formal. Each cross witness word is checked against its clause with `spec/bio_spec.py`.
  Output: `results/formal-clean.json`.

## What the first runs changed in the map

Each disagreement was traced to the sweep data, not to the predicate:

- `clean` failed on `jal` with [24:20] = 20 and on illegal words with a field of 20 that later trap: the probe had
  recorded the quantum halt, but the class (`wander`, `trap`) did not name it. `tools/explain.py`
  `with_unasked_halts` now adds `phantom_quantum` (or `phantom_event`) to any class when the probe saw a halt the
  word does not ask for and a field holds x20 (x30).
- `cross` did not reach `jal` with [19:15] = 30: those 8 rows were a `jal` that lands at byte 26, inside the next
  word, where the halfwords decode as a `fence` with [19:15] = 30. Hence the attribution rule above.
- `clean` failed on `fence` with rd = 20: picorv32 has no FENCE case in `cpu_state_ld_rs1`, so FENCE runs as an
  ALU operation and writes rd. Space c now includes `fence` with rd 0-31: rd 16-19 pushes that FIFO
  (`phantom_push`, explained by the `rd_pushed` rule), rd 20 halts (`rd_write` mechanism). The patched post-link
  check reports it (`upstream/patches/0004-errata-check-fence-rd.patch`).

## Claim language

"Bounded model check to depth 25 from reset, for every instruction stream and every FIFO, event and GPIO input";
no induction is run, so nothing is called proved. Before the first decode, `decoded_rs1/rs2` are not reset and
are not claimed (ADR 0008).

## Undo

Remove `make crosscheck`, `tools/formal_cross.py`, `tools/formal_predicate.py`, the `FORMAL_BIO_ERRATA` block of
`formal/checker.patch` and `results/formal-clean.json`; the map changes stand on the sweep data alone.
