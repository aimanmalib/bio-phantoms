# Patches to the bio-sim errata tools

`patches/` holds `git diff` patches against bio-sim at the pinned commit (`config/upstream.toml`), applied in name
order. Decision record 0007 explains the choices.

| Patch | Files in bio-sim `sw/` | Change |
|---|---|---|
| `0001-errata-check-bio-register-fields.patch` | `bio_errata_check.py`, `test_bio_errata_check.py` | The post-link check also reports the register-field cases of the errata map, 16-bit words included, under neutral names; BUG 1 and BUG 2 output is unchanged |
| `0002-patch-u-type-rs1-quantum-event.patch` | `clang2rustasm.py`, `test_bio_utype_patch.py` | `lui`/`auipc` with bits [19:15] equal to 20 or 30 are rewritten like BUG 1 (30 always: the event mask is not known when compiling) |
| `0003-readme-erratum-cases.patch` | `README.md` | Two sentences in the ERRATUM section; BUG 1 and BUG 2 keep their names |
| `0004-errata-check-fence-rd.patch` | `bio_errata_check.py`, `test_bio_errata_check.py` | The post-link check also reports `fence` with rd 16-20 (`fence-writes-rd`): the core writes rd for FENCE (found by `make crosscheck`, decision record 0009) |

Commands (from the repository root):

- `make upstream-test`: copy the pinned checkout to `build/upstream-patched/`, apply the patches, run bio-sim's
  unittest files there (the existing ones and the new ones).
- `make check-against-sweep`: scan every word of the sweep with the patched check and write
  `results/checker.json` (M4 in `docs/MEASURED.md`); it fails when a word the sweep marks as an erratum is not
  reported. `make check-against-sweep-check` only compares.

Scripts: `patched.py` (make the copy, load the check), `run_tests.py`, `check_against_sweep.py`.
