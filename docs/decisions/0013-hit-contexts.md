# 0013. Wider contexts for the hit words, and H4

Status: accepted

## Context

The sweep ran every word in the minimum contexts (event mask 0/1, quantum divider 255/256; ADR 0005). The plan asks
for more contexts on the words that hit: dividers 1, 16, 70 and 4096, an instruction before W, core 3. It also asks
for H4 (a phantom quantum halt is permanent at some dividers) to be explained from the waveform, not guessed.

## Decision

- Words: one example per clause of the formal predicate (`results/classes.json`, every opcode x field x effect group
  that hits), every space-a word with a phantom class, and two legal x20 accesses (read, write) as controls.
  Running all hit words of space b (about 300,000) in every context would take days of a shared host for no new
  pattern: the clauses already cover each opcode and field.
- Contexts: one factor at a time from divider 255, no prefix, core 0, each with mask 0 and 1 (18 contexts), not the
  full product. A context that changes nothing for a factor is reported as such.
- Prefix: the instruction runs between the first stamp and W, so it is the instruction just before W; with it the
  slot after the first stamp is 8 bytes (W, then `c.nop` padding), so the controls in the same context give the
  baseline. Without a prefix the program is unchanged (tested).
- Core 3: the program fills x19 (its own FIFO), and FIFO3 takes the 11-bit sentinels.
- Classes: the sweep classifier, then `tools/explain.py` as for the sweep, then one rule of this tool: `stale_fetch`
  for divider 1, where the trace shows a fetch during an x20 halt completing one cycle early. Its conditions are
  narrow (divider 1, a halt that stalled nothing, both stamps, a trap one word past the final jump).
- H4: the driver prints a per-cycle trace of the quantum strobe and the fetch handshake (`param trace_cycles`,
  probes added to `sweep/sweep.vlt`, read only). `tools/contexts.py h4` keeps every quantum pulse during a halt and
  checks the rule "a pending fetch ends the halt at a pulse where `mem_ready` is 1" against all of them;
  `docs/CONTEXTS.md` says H4 is explained only when the rule holds for every pulse.
- `run_quanta` 4: with 3 the run at divider 4096 ended in the cycle `c.slli` cases reached the final jump.

## Results

`docs/CONTEXTS.md`, numbers in `docs/MEASURED.md`. Two findings beyond the map: at an even divider a legal x20 read can
also halt forever (same parity cause), and at divider 1 any x20 read makes the core skip the final jump.

## Rollback

Delete `tools/contexts.py`, `tools/contexts_doc.py`, `config/contexts.toml`, `results/contexts.*`, `results/h4*` and
`docs/CONTEXTS.md`; the trace code in the driver is inactive without `trace_cycles`.
