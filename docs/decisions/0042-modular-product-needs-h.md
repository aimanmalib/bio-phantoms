# 0042. The modular product needs H, and the harness supplies its start value

Status: accepted, amended by 0044

## Context

ADR 0037 left the modular product (`RSAMM`, `0x12`) out of the public-key engine table: in this harness it
returned 0 for every input, with the H calculation on or off and with or without `NT`, and the cause was not traced.

Reading the published RTL at the pinned commit:

- In `PkeCtrl.sv`, the product runs two Montgomery steps (`MODMUL_MMAH`, then `MODMUL_MMAB`): first x with the
  value in the H slot (`MM_H`), then the result with y. With H = R² mod n (R = 2²⁵⁶) this is x · y mod n. With H = 0
  it is 0.
- In `pke.sv`, `RSAINIT` with option mask bit 0 clear (H calculation on) goes `LD_N`, `LD_H`, J0, then the core's
  H calculation. `LD_H` copies a start value from the constant segment just after n into the H slot (`RSASEG_H`).
  The H calculation (`HCAL_*` states in `PkeCtrl.sv`) doubles that value 256 times, subtracting n when it can, so
  it leaves start · 2²⁵⁶ mod n.
- With bit 0 set and bit 1 clear, `LD_NT` copies n itself into the same H slot, so the first step gives x · n · R⁻¹ ≡ 0 (mod n).
- The harness wrote nothing after n, so the start value was 0, H was 0, and every product was 0.

## Decision

- A `[[modular]]` block in `config/pke.toml` can set `hcal = true`. For such a block `tools/pke_spike.py` runs
  `RSAINIT` with `opt_mask_hcal` (0) and writes the start value 2²⁵⁶ mod n into the constant segment after n,
  computed from n in Python. H is then 2⁵¹² mod n. This is the value a driver would supply; the RTL is not changed.
- Two such blocks run 4 products (1 × 1, 12 × 18, and two 255-bit pairs on the two moduli already used). The
  reference is Python's `x * y % n`, in `tools/pke_spike.py` and again in `tools/pke_map.py`.
- `docs/PKE-STALL.md` lists the products with the other operations (17 numbered, was 13) and says why H matters.
- The add and subtract blocks keep option mask 1, so their jobs and cycle counts do not change.

## Consequences

- Every function of the engine this harness runs now gives Python's answer whenever the engine clock runs. The
  board rows are unchanged: no other team reported a product result, so there is nothing to compare there.
- The finding is about the harness, not the chip: a product of 0 on a board would point at a missing start value
  before it points at the silicon.
- To undo: remove the two `hcal` blocks and `opt_mask_hcal`, `func_mul` from `config/pke.toml`, the `hcal` and
  `mul` lines in `tools/pke_spike.py` and `tools/pke_map.py`, rerun `make pke-spike` and `make pke-map`, and delete
  this file and its row in `docs/DECISIONS.md`.
