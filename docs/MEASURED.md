# Measured

Every number this repository states publicly has a row here, with the command that produced it and when.
Host for all rows unless stated: shared x86-64 Linux server, Docker, one CPU per container (`--cpus=1`).

## M1. Replay of the known cases (`make repro`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make repro` | 26 cases, 26 match the expected mark A / mark B cycles (`repro/RESULTS.md`); 24.5 s wall time on the host, 23.7 s of it in the container |
| 2026-11-13 | `make repro-quick` | 4 cases (one each: control, rs1 field = 20, compressed shift amount = 20, rs1 field = 30 with event mask), 4 match |
| 2026-11-13 | `make repro` (inside the run) | RTL inside `ghcr.io/baochip/bio-sim@sha256:05dc63ee…af68` matches the pinned SHA-256 of `rtl/picorv32.v` and `rtl/bio_bdma.sv` |
| 2026-11-13 | `make fetch` | bio-sim, baochip-1x, xous-core and bio-loader fetched at the commits in `config/upstream.toml`; both RTL files match the pinned SHA-256 in bio-sim and in baochip-1x |
| 2026-11-16 | `make upstream-head` | at the current upstream heads: bio-sim `HEAD`, baochip-1x `HEAD` and bio-loader `main` are the pinned commits; xous-core `dev` moved from `99bbfcc` to `4e9a990`, with 1 watched file changed (`libs/bio-lib/src/captouch.rs`, one `use` line removed; its BIO programs unchanged) and the RTL unchanged; `ghcr.io/baochip/bio-sim:latest` is the pinned digest. So the pinned `make repro` result applies to the heads; 6.0 s wall time |
| 2026-12-05 | `make upstream-head` | bio-sim `HEAD`, baochip-1x `HEAD` and bio-loader `main` at the pins; `ghcr.io/baochip/bio-sim:latest` is the pinned digest; xous-core `dev` moved from `99bbfcc` to `96ea021`, with 2 watched files changed (`libs/bio-lib/Cargo.toml`: two dependency version bumps; `libs/bio-lib/src/captouch.rs`: one `use` line removed; its BIO programs unchanged) and the RTL unchanged. So the pinned `make repro` result applies to the heads; 8 s wall time |
| 2026-11-16 | `make repro` | 26 cases, 26 match; 25.8 s wall time on the host, 25.1 s of it in the container; `repro/RESULTS.md` unchanged |
| 2026-12-08 | `time make repro` (for the terminal scene of the narrated video) | 26 cases, 26 match; container wall time 29.0 s, 30.0 s wall time on the shared host; `repro/RESULTS.md` unchanged |

Cases: `repro/cases.toml`. Expected cycles were first measured with the same image on 2026-11-13 and are compared
cell by cell; any difference makes `make repro` exit 1.

## C demo (`make demo`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make demo` | `demo/stuck/main.c` (`LED_PINS = 0x00FF0000`) built with bio-sim's unchanged `zig build` flow (zig 0.15.2): the official post-link errata check reports PASS; the listing has `lui x11,0xff0` at `0x000a` (bits [19:15] = 30), after the event mask is set |
| 2026-11-13 | `make demo` (simulation) | demo build: `gpio_out[16]` never rises in 120,000 cycles; control build (`LED_PINS = 0x00F00000`, otherwise identical, no U-type word with field 20 or 30): `gpio_out[20]` rises at cycle 80 (`demo/stuck/RESULTS.md`) |
| 2026-11-13 | `time make demo` | 59.9 s wall time on the host including a fresh toolchain image build; 34.8 s when the image is already present |
| 2026-11-14 | `time make demo` (with the patched build) | third build `patched`: the same `main.c` built with bio-sim `sw/` after `upstream/patches/`; `lui x11,0xff0` is rewritten to `lui x11,0xf00` plus `x5` arithmetic, no U-type word with a phantom rs1 field is left, the post-link check passes, and `gpio_out[16]` first rises at cycle 110 (the unpatched build: never within 120,000 cycles; control: cycle 80); 1 min 42.8 s wall time including a fresh toolchain image build |
| 2026-12-11 | `make demo` in the `demo` job of the public CI (`ci.yml`, ADR 0033), run 48899970254 on `f8c9936`, ubuntu-24.04 runner | stuck: check PASS, pin 16 never rises; control: rises at cycle 80; patched: rises at cycle 110; `git diff --exit-code -- demo/stuck/RESULTS.md` passes; the artifact `demo-run` holds 13 files, 7,244 bytes; the job took 75 s from start to end, including the toolchain image build |


## Upstream line references (`make issue-draft`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make fetch && make issue-draft` | at bio-sim `7e9c961`: `rtl/bio_bdma.sv` line 2128 (`stalling_for_event`), line 2199 (`quanta_rd = 1` for `raddr1` 20); `rtl/picorv32.v` line 1461 (`ren1`); `sw/bio_errata_check.py` line 44 (rs1 field 16-19 only), line 27 (16-bit words skipped) |
| 2026-11-13 | same | the rule `BUG1_BAD_REGS = {16, 17, 18, 19}` is in bio-sim `sw/clang2rustasm.py` and, at xous-core `99bbfcc`, in `libs/bio-lib/erratum_check.py` and `services/dc34-console/src/bio/clang2rustasm.py` |

## Upstream filing (`docs/UPSTREAM.md`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-23 | `make repro`, `make upstream-head`, `make upstream-test`, `make demo` before filing | 26 cases, 26 match; bio-sim, baochip-1x and bio-loader heads at the pins and the image digest unchanged; 32 bio-sim tests pass with the patches; the demo table unchanged (stuck: none in 120,000; control: 80; patched: 110) |
| 2026-11-23 | the steps in the issue, in a new clone of bio-sim `7e9c961` with the pinned image | `000a0337` with `sfr_qdiv0` `0x01000000`: rise at 52, no fall in 120,000; with `0x00FF0000`: fall at 806; `00008337`: fall at 60; `000f0337` with the mask word and `0x40000000`: rise at 56, no fall in 80,000; `00008337` with the mask word: fall at 64 |
| 2026-11-23 | `gh issue create`, `gh pr create` | baochip-1x issue 28 and bio-sim pull request 9 opened; the pull request is 3 commits, 5 files, 350 lines added and 17 removed, and `python3 -m unittest` in its `sw/` runs 32 tests, all pass |
| 2026-12-10 | `gh pr create` on betrusted-io/xous-core (base `dev` at `19bdc467`); `python3 -m unittest test_erratum_check` in `libs/bio-lib`; `python3 -m unittest test_bio_utype_patch test_clang2rustasm` in `services/dc34-console/src/bio`; `erratum_check.py` over the 21 `.rs` files with `bio_code!` | xous-core pull request 1035 opened: 1 commit, 6 files, 250 lines added and 30 removed; 4 and 6 tests, all pass, and the new tests fail on the scripts at `dev`; the check reports 0 findings before the change and 8 after, in 4 files |
| 2026-12-11 | `gh pr create` on baochip/bio-sim (base `main` at `7e9c961`); `python3 -m unittest` in `sw/` with and without the change to `bio_errata_check.py` | bio-sim pull request 11 opened: 1 commit, 2 files, 43 lines added; bio-sim's 22 tests in `sw/` (18 existing, 4 new) all pass, and the 4 new tests fail on the check at `main` |

## Specification (`spec/`, `make params`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make fetch && make params` | at bio-sim `7e9c961`: the `picorv32` instance in `rtl/bio_bdma.sv` spans lines 1870-1902; with `` `define ENABLE_MUL `` active it sets `ENABLE_REGS_16_31 = 1`, `COMPRESSED_ISA = 1`, `ENABLE_FAST_MUL = 1`, `ENABLE_DIV = 0`, `ENABLE_COUNTERS = 0`, `CATCH_ILLINSN = 1` (`spec/bio_params.json`) |
| 2026-11-13 | `python3 -m unittest tests.test_spec` | 51 instruction words (42 legal, 9 illegal) decode as `riscv64-linux-gnu-objdump -m riscv:rv32 -M no-aliases,numeric` lists them; the 16 rows of the BIO register table in the documentation match `spec/bio_spec.py` |
| 2026-11-13 | `make spec-sv` | 100,000 random words (seed 20261113, `config/spec.toml`; 30,039 of them 16-bit) give the same legality, length, register sets and permitted effects in `formal/bio_spec.sv` (Verilator 5.020, bio-sim image) and in `spec/bio_spec.py`, under three core configurations: the BIO one (49,023 legal), 16 registers without C but with divider and 64-bit counters (15,662 legal), and 32 registers with C, multiplier, divider and counters (49,965 legal); 0 differences; 32.1 s container wall time including three Verilator builds |
| 2026-11-13 | `make spec-sv` with a changed mirror | three deliberate changes to `formal/bio_spec.sv` (x20 read policy inverted, `c.lui` with a zero immediate accepted, branch funct3 3 accepted) each make the check report differences and exit 1 |
| 2026-11-13 | `make spec-sv` (first run with 64-bit counters) | found that `spec/bio_spec.py` raised `TypeError` when `counters64` was set; fixed, with a regression test in `tests/test_spec.py` |

## Sweep driver (`make sweep-check`, `tools/sweep.py`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make sweep-check` | 17 known words in 3 contexts (`config/sweep.toml` `[[check]]`) get the expected class from the sweep driver (Verilator 5.020, bio-sim image): rs1 field 20 on `lui`/`auipc` and rs2 field 20 on `lui` late by 738-741 cycles at divider 255 and never finishing at divider 256; `c.slli x8,20` late by 739-742; rs1 field 16 on `lui` pops FIFO0; rs1 field 30 on `lui` waits for an event with the mask set; controls `ok`. Driver build 50-57 s; the cases 1.6 s with the build present |
| 2026-11-13 | `tools/sweep.py run a m0q255 --limit 2400`, then `tools/sweep.py summary a m0q255` | class counts over the first 2,400 cases of space a: 2,361 `ok`, 20 `phantom_quantum`, 11 `mismatch_unexplained` (0x842 0x852 0x8c6 0x8d2 0x8d4 0x94a 0x952 0x954 0x9ce 0x9d2 0x9d4: compressed words that name x16-x19, left for the error map), 8 `trap` |
| 2026-11-13 | `tools/sweep.py run a m1q256 --limit 600` | 600 cases in 25.7 s, 23.4 cases per second, host load average 12-17 (printed by the command). The first 2,400-case run of `tools/sweep.py run a m0q255 --limit 2400` took 59.1 s (about 40 per second) on a less loaded host, so the rate is 22-40 cases per second with `--cpus=1`; at 22 per second one context of space a (49,152 words) takes about 37 minutes |
| 2026-11-13 | `tools/sweep.py run a m0q255` (resumed from the 2,400 rows above), then `tools/sweep.py summary a m0q255` | all 49,152 words of space a plus the 32-bit control, 49,153 cases, written to `results/sweep-a-m0q255.csv.gz`: 22,327 `ok`, 20,324 `trap`, 6,459 `mismatch_unexplained`, 43 `phantom_quantum`. The last 46,753 cases took 2,180.3 s (21.4 cases per second, host load average 18-49). Of the 6,459 unexplained words, 6,280 are quadrant-1 words with funct3 1, 5, 6 or 7 (`c.jal`, `c.j`, `c.beqz`, `c.bnez`), which leave the fixed program; left for the error map |
| 2026-11-13 | `make sweep-check` (inside the run) | a write of `sfr_event_set` (0xFFFFFF) does not end the event wait of a real `x30` read with mask 1: the event register stays 0 for 3,000 more cycles |
| 2026-11-14 | `tools/sweep.py run a m1q256` (old driver, one model for the whole batch) | 28,692 cases in 2,401.5 s (11.7 cases per second): from word 0x852 (`c.slli x16,20`, which halts for a quantum that never comes at divider 256) every later case starts halted at pc 0 (27,092 rows with 6,000 cycles of quantum halt), because the decoded register addresses of the core have no reset and the block reset does not clear them. The run was discarded |
| 2026-11-14 | `make sweep-check` with `fresh_model = false`, then `true` in `config/sweep.toml` | with one model per batch the m1q256 control does not finish after the cases before it; with a new model per case 27 cases, 19/19 classes as expected, including `0x00008337` ok right after `0x0852` in m1q256 |
| 2026-11-14 | `tools/sweep.py run a m1q256 --limit 2000` (new model per case) | 2,000 cases in 190.8 s (10.5 cases per second, host load average 18-25): 1,968 `ok`, 16 `phantom_quantum`, 8 `mismatch_unexplained`, 8 `trap`. The host-visible columns (up to `fifo3`) equal the discarded run for its first 1,600 cases; the probe columns differ in 1,598 of them (one FIFO0 write fewer), so `results/sweep-a-m0q255.csv.gz`, made with the old driver, is to be run again |
| 2026-11-14 | `tools/sweep.py run a m1q256` (resumed twice from the 2,000 rows above), then `tools/sweep.py summary a m1q256` | all 49,152 words of space a plus the 32-bit control with a new model per case, 49,153 cases, written to `results/sweep-a-m1q256.csv.gz`: 22,401 `ok`, 20,330 `trap`, 6,370 `mismatch_unexplained`, 42 `phantom_quantum`, 10 `phantom_event`. The two resumed runs took 2,402.0 s for 45,917 cases (19.1 cases per second) and 123.9 s for 1,236 cases (10.0 per second). Of the 6,370 unexplained words, 6,094 are quadrant-1 words with funct3 1, 5, 6 or 7 (`c.jal`, `c.j`, `c.beqz`, `c.bnez`); left for the error map |
| 2026-11-14 | `tools/sweep.py run a m0q255` (new model per case, from an empty file), then `tools/sweep.py summary a m0q255` | all 49,153 cases of space a in 1,652.9 s (29.7 cases per second), written to `results/sweep-a-m0q255.csv.gz` in place of the old-driver file: 22,406 `ok`, 20,330 `trap`, 6,374 `mismatch_unexplained`, 43 `phantom_quantum`; 6,104 of the unexplained words are quadrant-1 words with funct3 1, 5, 6 or 7. Against the old-driver file of `1c209e9`, 3,841 words change class (1,957 `mismatch_unexplained` to `ok`, 1,878 `ok` to `mismatch_unexplained`, 6 `mismatch_unexplained` to `trap`); 3,732 of them are those quadrant-1 jumps and branches, 100 are quadrant-0 funct3 6 (`c.sw`) |
| 2026-11-14 | `tools/sweep.py run a m0q256` (new model per case, resumed from 217 rows), then `tools/sweep.py summary a m0q256` | all 49,153 cases of space a, written to `results/sweep-a-m0q256.csv.gz`: 22,408 `ok`, 20,330 `trap`, 6,372 `mismatch_unexplained`, 43 `phantom_quantum`. The resumed run took 1,631.2 s for 48,936 cases (30.0 cases per second, host load average 18-20). Of the 6,372 unexplained words, 6,104 are quadrant-1 words with funct3 1, 5, 6 or 7 (`c.jal`, `c.j`, `c.beqz`, `c.bnez`); left for the error map |
| 2026-11-14 | `tools/sweep.py run a m1q255` (new model per case, from an empty file), then `tools/sweep.py summary a m1q255` | all 49,153 cases of space a in 1,284.2 s (38.3 cases per second, host load average 15-18), written to `results/sweep-a-m1q255.csv.gz`: 22,399 `ok`, 20,330 `trap`, 6,372 `mismatch_unexplained`, 42 `phantom_quantum`, 10 `phantom_event`; 6,094 of the unexplained words are quadrant-1 words with funct3 1, 5, 6 or 7. With this file space a is complete in all four minimum contexts (masks 0 and 1, dividers 255 and 256): 4 x 49,153 = 196,612 cases |
| 2026-11-14 | `tools/sweep.py run c <ctx>` for m0q255, m0q256, m1q255, m1q256 | space c (rd 0-31 on `addi rd,x0,0`, `lui rd,0`, `add rd,x0,x0`: 96 words) plus the two controls, 98 cases per context, all `ok` in all four contexts (32-38 cases per second), written to `results/sweep-c-*.csv.gz` |
| 2026-11-15 | `tools/sweep.py run c <ctx>` for m0q255, m0q256, m1q255, m1q256 (resumed after adding `fence` with rd 0-31 to space c, `config/sweep.toml`) | 32 more words, 130 cases per context: `fence` with rd 16-19 pushes FIFO rd-16 once (`mismatch_unexplained`, 4 per context), with rd 20 `phantom_quantum` (late 228 in the 255 contexts, 230 in the 256 contexts), the other 27 `ok` |
| 2026-11-14 | `tools/sweep.py compare a m0q255 m1q255`, `compare a m0q255 m0q256`, `compare a m1q255 m1q256` | masks 0 and 1 (divider 255): 27 words differ in class, 17 with x30 in a register field, the other 10 `mismatch_unexplained` with mask 0 and `phantom_event` with mask 1; 43 and 52 phantom words, 42 in both. Dividers 255 and 256 with mask 0: 45 words differ in class, 1 of them with x30 in a register field; the same phantom words (43 of 43, and 52 of 52 with mask 1); 42 differ only as late against never finishing, 2 change from `mismatch_unexplained` to `ok`. Basis of `docs/decisions/0005-space-b-contexts.md` |
| 2026-11-14 | `tools/sweep.py run b m1q255` (resumed in chunks of `chunk_seconds` 2400; each chunk prints its count, time and rate, then the class counts over all cases so far) | space b has 1,048,576 words plus the two controls. Nineteen chunks: 64,662 cases in 2,401.1 s (26.9 cases per second), 60,149 in 2,401.0 s (25.1), 83,351 in 2,401.2 s (34.7), 70,141 in 2,400.9 s (29.2), 64,059 in 2,401.3 s (26.7), 76,887 in 2,400.7 s (32.0), 84,708 in 2,401.4 s (35.3), 38,529 in 2,401.2 s (16.0), 60,802 in 2,401.6 s (25.3), 48,163 in 2,401.7 s (20.1), 57,868 in 2,401.6 s (24.1), 44,816 in 2,401.4 s (18.7), 46,187 in 2,401.2 s (19.2), 45,294 in 2,401.7 s (18.9), 35,555 in 2,402.0 s (14.8), 42,102 in 2,401.8 s (17.5), 38,891 in 2,402.0 s (16.2), 49,225 in 2,401.2 s (20.5), 37,189 in 1,272.4 s (29.2); host load average 11-78 by `uptime` at the chunk ends. all 1,048,578 cases done, written to `results/sweep-b-m1q255.csv.gz` (`tools/sweep.py summary b m1q255` prints the same counts): 601,635 `trap`, 290,430 `mismatch_unexplained`, 140,145 `ok`, 8,576 `phantom_fifo`, 5,195 `phantom_quantum`, 2,597 `phantom_event` |
| 2026-11-14 | `tools/sweep.py run b30 m0q255`, then `tools/sweep.py summary b30 m0q255` | the 64,512 words of space b with x30 in [19:15] or [24:20], with mask 0, plus the two controls: 64,514 cases in 1,883.7 s (34.2 cases per second, host load average 16-17), written to `results/sweep-b30-m0q255.csv.gz`: 45,313 `trap`, 9,568 `mismatch_unexplained`, 9,161 `ok`, 288 `phantom_fifo`, 184 `phantom_quantum` |

## M2. Sweep totals (`tools/sweep.py summary <space> <ctx>`)

| Space | Contexts | Cases per context | `mismatch_unexplained` per context | Files |
|---|---|---|---|---|
| a (all 49,152 16-bit words) | m0q255, m0q256, m1q255, m1q256 | 49,153 | 6,374, 6,372, 6,372, 6,370 | `results/sweep-a-*.csv.gz` |
| b (1,048,576 structured 32-bit words) | m1q255 | 1,048,578 | 290,430 | `results/sweep-b-m1q255.csv.gz` |
| b30 (the x30 words of b) | m0q255 | 64,514 | 9,568 | `results/sweep-b30-m0q255.csv.gz` |
| c (rd 0-31, write side; `fence` added 2026-11-15) | m0q255, m0q256, m1q255, m1q256 | 130 | 4 | `results/sweep-c-*.csv.gz` |

1,310,224 cases in all. The sweep classifier leaves 325,502 of them `mismatch_unexplained`; `make errata-map`
explains all of them (next section), so the M2 target of 0 is met.

## Errata map (`make errata-map`, `tools/explain.py`, `docs/ERRATA-MAP.md`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-14 | `make errata-map` | 1,310,096 cases from the 10 sweep files above; the 325,486 sweep `mismatch_unexplained` cases are explained by the rules of `tools/explain.py` (`config/errata.toml`), 0 left; writes `results/classes.json` and `docs/ERRATA-MAP.md` (20 class rows); 1 min 53 s wall time on the host |
| 2026-11-14 | `make errata-map-check` | a second run gives the same bytes for both files |
| 2026-11-14 | `make errata-map` (mechanism counts in `results/classes.json`) | FIFO drained during a quantum halt or event wait: 14,412 cases; repeated pop until the FIFO is empty: 190,568 (928 of them `mul`, `mulh`, `mulhsu`, `mulhu`, the rest illegal words); illegal word that never traps: 247,653; pop lost when [19:15] and [24:20] name the same FIFO: 220; harness limits: control transfer 74,541, store into the case program 764, permitted event wait not released 7,911 |
| 2026-11-14 | same (hypotheses) | H5: of 365,453 cases of illegal words with a field of 16-19, 20 or 30, 247,653 stall before the trap and never trap, 117,800 trap; H6: 4,224 JAL words with [19:15] in 16-19, none removes a FIFO entry (the official check reports all of them); H7: space c, 392 cases, all `ok` |
| 2026-11-14 | `make errata-map` (patched check column) | the map gets a "Patched check" column: words of each class row that bio-sim's post-link check with `upstream/patches/` applied reports; every word of every phantom, `missing_pop` and `trap_masked` row except 1 `phantom_quantum` word and 299 `phantom_event` words, all jumps whose effect shows at the jump target (M4); 2 min 35.6 s wall time on the host |
| 2026-11-15 | `make errata-map` (after `make crosscheck` found classes that hid a halt, ADR 0009) | 1,310,224 cases, 0 `mismatch_unexplained`. A quantum halt the probe saw for a word with a field of 20 that does not ask for it is now named in every class: 45,325 `trap` cases (illegal words that halt, then trap) become `phantom_quantum+trap`, 2,123 `wander` cases (`jal`/`jalr` that halt, then jump) `phantom_quantum+wander`, 141 `ok` and `phantom_event` cases (133 of them with a permitted event wait) gain `phantom_quantum`. Field 20 halts for a quantum: 61,816 cases. `fence` writes rd: 20 cases (16 `phantom_push`, 4 `phantom_quantum`). H5: 72,475 illegal-word cases with a BIO field trap with no effect seen, 45,325 halt before the trap; H7: space c 520 cases, 500 `ok`, 16 `phantom_push`, 4 `phantom_quantum` |
| 2026-11-15 | `make errata-map` (`formal_predicate` in `results/classes.json`) | 329,790 phantom rows give 194 clauses (field x word kind x group; 22 for legal words, 172 for illegal ones); 15,766 rows with two candidate fields are covered by a clause from another row (0 widened); 2,015 rows have no candidate field (repeated pops and pops during a halt, where the word reads the FIFO); 331 rows are attributed to the word a jump landed on, where the core stayed stalled without a trap |

## Wider contexts and H4 (`make contexts`, `docs/CONTEXTS.md`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-15 | `tools/contexts.py run` (`results/contexts.json`) | 247 words (2 legal x20 accesses, the 194 clause examples of the formal predicate, the space-a phantom words) in 18 contexts: dividers 1, 16, 70, 255, 256, 4096, prefix `c.nop` or `addi x0,x0,0`, core 3, each with the event mask off and on; 4,482 cases, 0 `mismatch_unexplained` after `tools/explain.py` and the divider-1 rule `stale_fetch`. The prefix `addi x0,x0,0` and core 3 change no class; the prefix `c.nop` changes only 10 compressed jumps (`wander` to `ok`). With `--cpus=1` each context took 8.1-15.8 s, divider 4096 23.9-29.9 s (`run_quanta` 3) |
| 2026-11-15 | same, divider 1 | 7 phantom words per mask and the legal read `addi x5,x20,0` trap one word past the final jump (`stale_fetch`); the legal write `addi x20,x5,0` does not |
| 2026-11-15 | same, divider 4096 with `run_quanta` 3 | 43 (mask 0) and 42 (mask 1) `mismatch_unexplained` after `tools/explain.py`: `c.slli` words reached the final jump in the cycle the run ended; `run_quanta` 4 removes them |
| 2026-11-15 | `tools/contexts.py h4` (`results/h4.json`) | 60 traced cases (5 words, dividers 2, 3, 16, 17, 255, 256, without and with `c.nop` before W): of the quantum pulses while halted, 18 of 18 with a fetch pending and `mem_ready` 1 ended the halt, 0 of 6,643 with `mem_ready` 0 did; `mem_ready` changed value in 28,469 of 28,469 halted cycles with a fetch pending. 12 halts never ended, all at even dividers (2, 16, 256) without the prefix: `lui`/`auipc` with field 20 and the legal read `addi x5,x20,0`; with `c.nop` before W all 30 prefixed cases ended |
| 2026-11-15 | `make contexts-check` | the json files and `docs/CONTEXTS.md` follow from the two csv files (no simulation) |

## Board test expectations (`make silicon`, `silicon/expected.json`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-15 | `make silicon` | 9 test programs (`config/silicon.toml`) × 2 `bio clk` values = 18 runs in the bio-sim image, set up as dabao-console sets up the core (FIFO0 triggers, integer divider): 700 MHz / 2,745,098 Hz gives divider 255 (`sfr_qdiv0` `0x00FF0000`), 700 MHz / 2,734,375 Hz gives 256 (`0x01000000`). FIFO0 words after 120,000 cycles per `rx` step: controls `t0-control`, `t0c-control` read markers 1 and 2 at both dividers; `t1-bug2` (rs2 field 20) and `t2-h1` (rs1 field 20) read 1 and 2 at divider 255 and only 1 at divider 256; `t5-h3` (`c.slli x8,20`) reads 1 and 2 at both; `t3-h2` (rs1 field 30, mask = FIFO0 level at least 1) reads nothing until the host pushes the sentinel, then the sentinel and 2 (control: 2, then the sentinel); `t4-bug1` (rs1 field 16) reads nothing, then only 2 after the host push, the sentinel taken by the phantom pop (control: 2, then the sentinel) |
| 2026-11-15 | `time python3 silicon/gen.py --check` | 18 runs, 0 stale files, 30.3 s wall time on the host |
| 2026-11-15 | `python3 silicon/gen.py --check` with one byte appended to `silicon/bins/t2-h1.bin` and an extra `.bin` | both reported stale, exit 1 |
| 2026-11-15 | `time python3 -m unittest tests.test_silicon_replay -q` | 10 replay tests pass in 8.9 s wall time: `silicon/replay.py` against `tests/fake_console.py` (a pty that answers like dabao-console) runs all 18 test × clock pairs and exits 0 when the fake returns the RTL words; exits 1 and marks `differs` when one word changes, and when the core never resumes (all 18 pairs still run); exits 3 without sending `bio clk` when `bio rx` answers ERR or `bio` is missing; exits 2 when the port closes; exits 130 on SIGINT during `bio rx`, with `bio clear` as the last line sent |
| 2026-11-15 | the same with the final `bio clear` removed from `replay.py`, then with the chunk CRC packed little-endian | 4 and 6 of the 10 tests fail |
| 2026-12-08 | `time python3 -m unittest tests.test_silicon_replay tests.test_absorb_board tests.test_kit_zip -q` | 23 tests in these three modules pass in 18.3 s wall time: 12 replay tests (the 10 above plus a console that reports `v0.10.1` exits 3 with `bio clear` as the only `bio` command sent, and the version compare), each result file follows `silicon/result.schema.json`, every reading carries its host time in ms and the run its score card (`18 of 18 readings match the RTL` on the passing fake); 7 `tools/absorb_board.py` tests on frozen runs in `tests/fixtures/board/` (MEASURED rows, `Tested on: Both`, own-board and volunteer wording, a file that breaks the schema is skipped); 4 `tools/kit_zip.py` tests (both zips from a commit, no Malay file in the English zip, a private word stops the build, quoted `for /f` in both Windows launchers) |
| 2026-12-08 | `python3 -m unittest tests.test_absorb_board -q`, then the same with `tools/absorb_board.py` as it was | 14 tests in this module pass; with the old tool 7 of them fail. The new 7 use a Xous app result (`tests/fixtures/board-xous/`, cut down from a host build of `silicon/xous/` and given the board image's fields: no wall clock, firmware from xous-core) and a header pin demo file: the date comes from the capture time in the file name, the row and sentence say "test board running the Xous app" and never "stock", the event register summary and the readings outside the specification are carried over, and a pin demo with at least one answer counts as a board run |

## M5. Upstream scan (`make upstream-scan`, `docs/UPSTREAM-SCAN.md`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-15 | `make upstream-scan` (`results/upstream-scan.json`) | 85 `bio_code!`/`bio_code_aligned!` programs at the pinned commits (7 in bio-sim `sw/`, 78 in xous-core); 82 assembled and scanned, 3 not assembled (all in `libs/bio-lib/src/qspi_to_8080.rs`, a file no `mod` line builds); 3,857 instruction items checked; 11 words reported in 9 programs, all `phantom-rs1-event` (`lui` with bits [19:15] = 30); 0 BUG 1 or BUG 2 words; 34 instruction words with an absolute address in 4 programs, none of them reported |
| 2026-11-15 | same (event mask) | 8 of the 9 programs never write x27; the ninth (dc34-console `lightgenes`, 3 words) writes it once, with 0 (`set_event_mask(0)`) |
| 2026-11-15 | `time make upstream-scan-check` | 34.3 s on the host (toolchain image present, sources fetched) |

## Hackathon scan (`make hackathon-scan`, `docs/HACKATHON-SCAN.md`, ADR 0025)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `make hackathon-scan` (`results/hackathon-scan.json`) | 10 public repositories of other entries at pinned commits, 7 with BIO programs; 37 programs found: 14 with the same bytes as an upstream bio-sim program, 3 repeats of an earlier program, 3 compiler outputs before clang2rustasm not checked, 17 distinct programs scanned with 420 instruction items; 24 C sources counted, not compiled |
| 2026-12-08 | same (checks) | the official check reports 0 words; the patched check reports 2 words, both latent: `li x9, 1000000` (`lui` with bits [19:15] = 30) in two assembly programs that never write x27 |
| 2026-12-08 | same (by hand) | one compiler output has `addi a3, a3, 596` (BUG 2); the committed program built from it has the bio-sim toolchain rewrite `addi a3, a3, 595` + `addi a3, a3, 1` |
| 2026-12-08 | `time make hackathon-scan-check` | 0.33 s (tracked result only); `make hackathon-scan` 98 s on the host with the toolchain image present. The counts in the rows above were then for 10 repositories; superseded by the 2026-12-10 rows below |
| 2026-12-10 | `make hackathon-scan` with six more repositories (bao-ecu, Dabao_ECC, baogfx, doomchip, baochip-freertos, piggy), in a clean sandbox with network | 16 public repositories of other entries at pinned commits, 9 with BIO programs; 42 programs found: 14 with the same bytes as an upstream bio-sim program, 3 repeats, 3 compiler outputs not checked, 22 distinct programs scanned with 858 instruction items; 120 C sources counted, not compiled; scan 29 s, `make hackathon-scan-check` rc 0 |
| 2026-12-10 | same (checks) | the official check reports 0 words; the patched check reports 2 words, both latent (the same two as on 2026-12-08); the 5 new programs (3 in bao-ecu, 2 in piggy) give 0 |
| 2026-12-10 | same (by hand) | the 3 bao-ecu programs assembled with `.option norvc` equal the word arrays its firmware loads (92, 161 and 138 words); with compressed instructions one `jal` offset changes and both checks report a word (BUG2) the chip never runs, so the repository's `directives` setting is needed |

## M3. Formal check (`make formal-find`, `results/formal-find.json`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-15 | `make formal-find` (task `find`) | cover mode, depth 20, smtbmc with boolector (OSS CAD Suite 2026-11-12): all 12 covers reached, 11 s solver wall time; every witness word passes the check against `spec/bio_spec.py`. BUG 1: `auipc` with [19:15] = 17 strobes the FIFO read at step 5; BUG 2: `lbu` with [24:20] = 20 raises the quantum halt at step 4; [19:15] = 20 on `lui` and `jal`, and the 16-bit `c.slli` with shift amount 20, at step 4; [19:15] or [24:20] = 30 on `fence`/`lui` waits for an event at step 8; `mulhsu` holds a FIFO read strobe for a second cycle at step 6; `lb` with both fields = 16 passes `ld_rs1` with no strobe at step 5 |
| 2026-11-15 | `make formal-find` (task `raw`) | bmc, depth 12, A1-A3 asserted: fails as expected, first at A2, step 4, 5 s |
| 2026-11-15 | `make crosscheck` (task `clean`, `results/formal-clean.json`) | bmc, depth 25 from reset, smtbmc with boolector: A1-A3 hold outside the 194-clause `errata` predicate generated from `results/classes.json`; 169 s solver wall time. Earlier runs of the same task failed, each on a phantom the map did not name: `jal` with [24:20] = 20, an illegal load-opcode word with [19:15] = 20 that halts and then traps, `fence` with rd = 20 (ADR 0009) |
| 2026-11-15 | `make crosscheck` (task `cross`) | cover mode, depth 20: all 194 clause covers reached (each only when that clause alone permits the flagged strobe), at steps 4-8; every witness word matches its clause by `spec/bio_spec.py`; 277 s. An earlier run did not reach `jal` with [19:15] = 30, which the map had from a jump landing inside the next word (ADR 0009) |

Witnesses are found from reset with every instruction word and every FIFO, GPIO and event input free, for one
core without the clock gate. `find` and `cross` are reachability results (cover). `clean` is a bounded model check
to depth 25 from reset, for every instruction stream and every FIFO, event and GPIO input; no induction was run.

## M4. Patched upstream tools (`make upstream-test`, `make check-against-sweep`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-14 | `make upstream-test` | the 3 patches in `upstream/patches/` apply to a copy of bio-sim at the pinned commit; bio-sim's own unittest files pass there: 31 tests (the 18 existing ones and 13 added by the patches; one of them rewrites every `lui`/`auipc` immediate whose [19:15] is 20 or 30, 65,536 immediates, each through `lui` and `auipc`, and evaluates the result) |
| 2026-11-14 | `make check-against-sweep` (`results/checker.json`) | 1,097,822 distinct words in the sweep files; 259,660 are hits (a case with a phantom, `missing_pop` or `trap_masked` class part); the patched check reports 397,860 words: **0 false negatives**. 374 more words have a hit only at a jump target and are not counted. With the same rule the official check misses 247,783 of the 259,660 hits |
| 2026-11-14 | same (false positives) | 138,200 words reported without a hit: 93,312 words the check refuses as 48-bit or longer encodings (unchanged behaviour; all trap); 38,503 illegal words reported for a field (2,730 of them by the unchanged BUG 2 rule) that trap in every swept context; 6,385 legal words, 5,352 of them reported only by the unchanged BUG 1/BUG 2 rules (JAL with [19:15] in 16-19 among them, H6) and 1,033 by the new rules (1,016 JAL words with [19:15] = 20 and 16 JALR words with the same FIFO register in both fields, whose cases leave for the jump target, and `c.slli x20,20`, which reads x20 anyway) |
| 2026-11-14 | `time make check-against-sweep-check` | 19.2 s with the word classes cached in `build/`; about 2 min 15 s to read them from the sweep files on a clean checkout |
| 2026-11-15 | `make upstream-test` | the 4 patches in `upstream/patches/` (0004: the check reports `fence` with rd 16-20 as `fence-writes-rd`) apply to a copy of bio-sim at the pinned commit; 32 bio-sim tests pass there (the 18 existing ones and 14 added by the patches) |
| 2026-11-15 | `make check-against-sweep` (`results/checker.json`, after the map changes of 2026-11-15) | 1,097,853 distinct words; 303,347 hits (class parts now include `phantom_push`); the patched check reports 397,865 words: **0 false negatives**. 2,438 more words have a hit only at a jump target and are not counted (among them the `jal`/`jalr` words of `phantom_quantum+wander`, which the check reports). The official check misses 288,632 of the 303,347 hits |
| 2026-11-15 | same (false positives) | 94,518 words reported without a hit: 86,528 refused as 48-bit or longer encodings (unchanged behaviour; all trap), 2,056 jumps whose halt case is counted at the jump target, 4,277 words reported by the unchanged BUG 1/BUG 2 rules (`wander`, `ok`, `phantom_event`, `phantom_quantum`), 1,608 illegal words reported for a field that trap in every swept context, 49 others (groups in `results/checker.json`) |

## Demo video (`make video-record`, `make video`, `make gif`, ADR 0015)

| Date | Command | Result |
|---|---|---|
| 2026-11-16 | `make video-record` (`tools/video.py record`, asciinema 2.4.0, demo and formal images present) | five terminal scenes recorded to `docs/media/casts/`; last output at 43.3 s (`stuck`), 3.3 s (`why`), 87.1 s (`sweep`), 22.6 s (`bmc`), 44.2 s (`patched`) after the scene starts; no cast matches the forbidden patterns of `config/lint.toml` |
| 2026-11-16 | `make video`, then `python3 tools/video.py measure` (agg 1.5.0, ffmpeg 6.1.1) | `docs/media/demo.mp4`: 115.1 s, 1920x1080 H.264, 0 audio streams, 1,181,619 bytes; waits longer than 1.5 s cut to 1.5 s; scenes 14.6 s, 23.3 s, 22.5 s, 20.5 s, 22.1 s and two 6.0 s cards; 1 min 31 s wall time on the host |
| 2026-11-16 | `make gif`, then `python3 tools/video.py measure` | `docs/media/demo.gif`: the `stuck` scene, 979x515, 6.1 s, 16,204 bytes |

## Narrated video (`tools/video_film.py`, `video/`, ADR 0026)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | voice step of the video engine (ten lines in `video/skrip.json`) | ten voice files, 119.4 s of speech in all; `tools/video_film.py --write` places them with the gaps of `config/video_film.toml`: film length 143.1 s, ten scenes, 46 caption groups |
| 2026-12-08 | `hyperframes render` 0.9.52 on a build machine (`--crf 20`) | `video/index.html` (from `video/index.tmpl` and `video/filem.json`) to 1920x1080, 30 fps, H.264 with AAC audio, 143.1 s, 8.8 MB; 4 min 26 s render. After the loudness pass `video/demo.mp4` is 9,222,373 bytes; `tools/video_film.py --srt` writes its 46 captions to `video/demo.srt` |
| 2026-12-08 | loudness pass of the video engine, then its measure step on `video/demo.mp4` | video 143.1 s, audio 143.08 s; -16.5 LUFS integrated, -3.2 dBTP true peak (-14.4 LUFS and -1.2 dBTP before) |

## M8. Fresh clone (`git clone`, `make repro`)

| Date | Command | Result |
|---|---|---|
| 2026-11-16 | `git clone https://github.com/aimanmalib/bio-phantoms` (at `64ca940`), then `make repro` in the clone, no local `config.local.mk` | 26 cases, 26 match; 26.9 s wall time on the host, 26.6 s of it in the container, with the bio-sim image already pulled; the clone has no changed or new file afterwards |
| 2026-11-16 | `make test lint` in the same clone | the suite then held 250 tests; all passed (2 skipped), lint 0 problems; 11.7 s wall time. Superseded by the 2026-12-10 rows below |
| 2026-12-10 | Fresh clone stand-in (the private origin needs credentials the build machine does not hold): a copy of the tracked files at `b523a1c` in a new git repository on a separate 2-vCPU Linux machine (Docker 28.0.4, Python 3.12.3, no bio-sim image and no `build/` beforehand), then the three README commands in order: `make repro`, `make demo`, `make test lint` | All three exit 0. `make repro`: 26 cases, 26 match, 12.9 s in the container, 17.4 s wall time including the image pull. `make demo`: fetches the four pinned sources and checks the RTL hashes, then stuck first rise none, control 80, patched 110; 26.8 s wall time. `make test lint`: 453 tests OK, lint 290 files, 0 problems; 11.0 s wall time. No changed or new tracked file afterwards |
| 2026-12-10 | `time make test lint` on the shared host, after `make fetch`, with the two form field tests in `tests/test_submission.py` added to `6dc16d3` | 458 tests then passed (0 skipped), lint 291 files, 0 problems; 22.5 s wall time on a busy shared host. Superseded by the next row |
| 2026-12-10 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_reproducible.py` (11 tests, ADR 0029) added to `27bc32d` | 469 tests then passed (0 skipped), lint 296 files, 0 problems; 43.3 s wall time on a busy shared host. Superseded by the next row |
| 2026-12-10 | `time make test lint` on the shared host, after `make fetch`, with the two scan setting tests in `tests/test_hackathon_scan.py` added to `fe347d3` | 471 tests then passed (0 skipped), lint 296 files, 0 problems; 49.7 s wall time on a busy shared host. Superseded by the next row |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_web_parity.py` (5 tests, ADR 0030) added to `9e944d6` | 476 tests then passed (0 skipped), lint 304 files, 0 problems; 130.4 s wall time on a busy shared host, most of it in the parity test |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_web_ui.py` (7 tests) added to `7bc626b` | 483 tests then passed (0 skipped), lint 312 files, 0 problems; 199.6 s wall time on a busy shared host, most of it in the parity test |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_ci_pages.py` (the Pages job in `ci.yml`, 5 tests) and the Malay register-name test added to `861fdd1` | 489 tests then passed (0 skipped), lint 313 files, 0 problems; 199.3 s wall time on a busy shared host, most of it in the parity test. Superseded by the next row |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_xous_emu.py` (15 tests, ADR 0031) added to `4d3dee7` | 504 tests then passed (0 skipped), lint 320 files, 0 problems; 66.4 s wall time on the shared host. Superseded by the next row |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_fifo_sweep.py` (22 tests of the FIFO sweep tools, ADR 0032) added to `245c458` | 554 tests then passed (0 skipped), lint 334 files, 0 problems; 45.8 s wall time on the shared host. Superseded by the next row |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_fifo_map.py` (6 tests of the FIFO map) added to `427969d` | 560 tests then passed (0 skipped), lint 338 files, 0 problems; 44.4 s wall time on the shared host for the tests. Superseded by the next row |
| 2026-12-12 | `time make test lint` on the shared host, after `make fetch`, with 5 tests of the form page's fixed and personal fields added to `tests/test_submission.py` on top of `fe569c6` | 564 tests then passed (0 skipped), lint 338 files, 0 problems; 114.3 s wall time on a busy shared host. Superseded by the next row |
| 2026-12-11 | `time make test lint` on the shared host, after `make fetch`, with `tests/test_ci_demo.py` (the demo job in `ci.yml`, 4 tests, ADR 0033) added to `67a201b` | 568 tests pass (0 skipped), lint 340 files, 0 problems; 193.9 s wall time on a busy shared host for the tests. This is the one suite count every page uses |

## Browser checker (`make web-check`, `tests/test_web_parity.py`, ADR 0030)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-11 | `python3 -m unittest tests.test_web_parity` (node 22.23.1, Python 3.12) | 1,107,848 words (1,097,853 distinct words of the ten sweep files, the example words of `docs/ERRATA-MAP.md`, the demo word and 10,000 random words, seed 20261211): `web/bio_check.js` and `tools/phantom_report.py` give the same report for every word, 0 differ; 5 tests in this module pass in 100.3 s wall time on a busy shared host |
| 2026-12-11 | the same module, sabotage test: one line of a copy of `web/tables.js` changed (x30 `readable` true to false) | 1 of the 3 test words gets a different report (`lw x10,0(x30)` then lists x30 as an undefined read), so the test fails on a changed table line |
| 2026-12-11 | `make web-check` | `web/tables.js` equals what `tools/web_tables.py` writes; exit status 0 |
| 2026-12-11 | `python3 tools/web_shot.py` on a copy of `web/` (Playwright: WebKit as iPhone 13, WebKit at 320 px, Chromium at 1440 px; example loaded, then the Malay text) | in all 3 views the example gives 4 rows, the field 30 / x30 row is listed, page `scrollWidth` equals `clientWidth` in both languages and no cell content sticks out of its row; with the narrow-screen badge wrap rule removed the 320 px Malay view fails (1 badge outside its row). `docs/media/web-checker.png` is the Chromium view |
| 2026-12-11 | `python3 -m unittest tests.test_web_ui` | the module's 7 tests all pass: English and Malay strings have the same keys, every key the page names exists, the page loads nothing from another site and uses no storage, and the built-in example reports 4 words, 3 with a phantom field, 1 reported and 2 missed by the official check |

## History scan (`make history-scan`, ADR 0017)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-05 | `make history-scan` | 65 commits, 305 blobs, 270 text blobs scanned over all refs; 0 problems with one commit message accepted by id (`config/history.toml`) |

## Xous app, host build (`make xous-plan`, `silicon/xous/`, ADR 0019)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `time make xous-plan` | `silicon/xous/plan.txt`: 9 board tests on 4 FIFOs (36 cases), 5 of the 22 legal predicate clauses on 4 FIFOs (20 clause entries), 17 clauses skipped with no board test that exercises them; 16 s wall time |
| 2026-12-08 | `cargo test --offline --locked` in `silicon/xous/` (rustc 1.100.1, on a build machine) | 15 Rust tests pass (7 unit, 8 host-run); host build only, no chip |
| 2026-12-08 | `bio-phantoms-check --seed 0x2a` (host build, stand-in BIO block) | 608 readings (4 cores, 4 FIFOs, 2 clocks, 9 cases and 5 clauses with 2 words each), all `match` against the plan's own RTL words; the same transcript SHA-256 on the host and on the build machine. This checks the run logic and the result file, not the chip |
| 2026-12-08 | `python3 -m unittest tests.test_xous_plan` | 10 tests in this module pass: FIFO moves, clause words (200 draws per clause entry stay in their clause only), every legal clause run or skipped, case expectations equal `silicon/expected.json`, and the cargo tests above |
| 2026-12-08 | `make xous-plan` with the `[[event]]` entries of `config/xous.toml` (ADR 0027) | 3 `event` lines added to `silicon/xous/plan.txt`: distinct sets (`merge` 0x00000f:0xfffff0, `one` 0x00000f:0xffffff), distinct clears from 0x0000f0, and four sets of one bit (`merge` = `one` = 0x000100:0xfffeff); `make xous-plan-check` 11 s |
| 2026-12-08 | `cargo test --offline --locked` in `silicon/xous/` (rustc 1.99.1, shared host) | 22 Rust tests pass (11 unit, 11 host-run), including event verdicts (`merged`, `one-writer`, `outside`) and an `outside` status giving exit status 1; host build only, no chip |
| 2026-12-08 | `bio-phantoms-check --seed 0x2a` (host build) with the event cases | 608 of 608 readings match as before; 48 event readings (3 cases, 8 repeats, 2 clocks), all `merged`, because the stand-in applies every write; the result file parses as JSON with every field `silicon/result.schema.json` requires |
| 2026-12-08 | `python3 -m pytest -q tests/test_xous_plan.py` | 15 tests in this file pass, 5 of them new: event programs are `addi x28/x29, x0, mask` then a jump to itself, permitted bits equal `spec/events_spec.py` `step` for both readings, masks of 0x800 or more refused, the host result file is JSON with 48 event readings |

## Xous app, board image (`silicon/xous/board/build-image.sh`, ADR 0020)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `silicon/xous/board/build-image.sh OUT` on `git archive` of commit `9a975de` (xous-core `99bbfcc`, rustc 1.100.1 and the matching Xous toolchain, on a build machine) | `cargo xtask dabao bio-phantoms-board --no-timestamp` builds; app image 195,896 bytes on disk; `loader.uf2` 242,176 bytes (SHA-256 `13395b1c…`), `xous.uf2` 2,352,640 bytes (`34d5d037…`), `apps.uf2` 402,944 bytes (`c804943b…`). A second build of the same tree gave the same three hashes; a change that moves source lines changes `apps.uf2`, because panic messages carry line numbers. Built only: the image has not run on a board, so there are no chip readings from it |
| 2026-12-08 | `silicon/xous/board/build-image.sh OUT` on `git archive` of commit `25f01a9` (event cases, ADR 0027; xous-core `99bbfcc`, rustc 1.100.1, on a build machine) | builds; the bao1x-hal register names for the event set, clear and status ports compile; `loader.uf2` and `xous.uf2` unchanged (`13395b1c…`, `34d5d037…`), `apps.uf2` 419,328 bytes (`eb9d0d46…`); a build of the uncommitted tree before the commit gave the same three hashes. Built only: no board has run it |
| 2026-12-08 | `python3 -m unittest tests.test_xous_capture tests.test_kit_zip` | 17 tests in these two modules pass: result between the markers (whole copy, a copy cut short, log prefix, other schema), the board crate prints the markers capture looks for, plan and Malay guide carry the configured timings, image files go in both kit zips and a file that does not match `SHA256SUMS` stops the kit build |
| 2026-12-08 | `make check` | 308 unit tests and 32 sweep-tool tests pass; 6 min 22 s wall time on the shared host |

## Xous app, hosted mode (`make xous-emu`, `results/xous-emu.json`, ADR 0031)

No board and no chip: the app runs as a Xous process under the xous-core kernel in hosted mode, and every BIO answer
comes from the RTL table in `silicon/xous/src/fake.rs`.

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-11 | `silicon/xous/hosted/run-hosted.sh OUT` on a copy of the working tree before commit (xous-core `99bbfcc`, rustc 1.100.1, on a 2-vCPU build machine), then `tools/xous_emu.py record` | The kernel starts the log server (PID 2), the name server (PID 3) and the app (PID 4); the app prints its result and score line `608 of 608 readings match the RTL (exit 0)`; event register `48 merged, 0 one-writer, 0 outside (of 48 event readings)`; seed `0xbaf941113b6d0ff6` from the hosted kernel's pool. Build 44 s, run 1 s, 85 s for the whole job. The kernel then exits with status 134 (its shutdown panic at this commit), after the result is out. `results/xous-emu.json`: 1,291 lines, runner `xous-hosted` |
| 2026-12-11 | `python3 -m unittest tests.test_xous_emu` | the module's 15 tests all pass: the result is found when a log line from another process lands inside it (and is not found without the filter), the committed file follows the board result schema, names the hosted runner and the pinned commit, its score counts its readings, and it is not in `silicon/results/` |

## Same bytes on two machines (`make reproducible`, `results/reproducible.json`, ADR 0029)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-10 | On each of two fresh virtual build machines (8 vCPU, kernel 6.12, Docker 28.0.4, rustc 1.100.1; boot ids `47edcc15…` and `e325b9d2…`): `git archive` of commit `27bc32d`, then `make demo`, `silicon/xous/board/build-image.sh OUT` and `tools/reproducible.py record` | Both machines: `make demo` exit 0 (31 s and 36 s), the image build exit 0 (91 s and 95 s). `tools/reproducible.py compare` exit 0: 6 of 6 files the same on both machines. `stuck.bin` 38 bytes (`9d3e31e8…`), `control.bin` 38 bytes (`d33d238f…`), `patched.bin` 54 bytes (`026ab4e3…`), each equal to the tracked file in `silicon/demo/`; `loader.uf2` 242,176 bytes (`9cffbafa…`), `xous.uf2` 2,352,640 bytes (`453facb9…`), `apps.uf2` 427,520 bytes (`1c0329ef…`) |
| 2026-12-10 | `strings` on `apps.uf2` from these builds and from the 2026-12-08 build above | The image keeps absolute Cargo registry paths in panic messages: the 2026-12-08 build had Cargo under a different folder, which is why its three UF2 hashes differ from these. The Cargo home folder is part of the build environment; the demo binaries carry no path |
| 2026-12-10 | `python3 -m unittest tests.test_reproducible` | 11 tests in this module pass: one changed byte in a build output makes `compare` exit 1, two records from one boot are not two machines, a file built once is not enough, and `results/reproducible.json` holds and matches the tracked demo binaries |

## Second block: event register sweep (`make events-sweep`, `make events-check`, ADR 0022)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `tools/events_sweep.py calibrate` (pinned bio-sim image, `--cpus=1`) | A core write after the register loads reaches the aggregator input at cycle 58 after the `SFR_CTRL` write, each nop adds 4 cycles, a write followed by a write or by the filler 4, one taken branch to the next word 7; a host write started at pclk edge 0 arrives at cycle 51, the next one back to back 64 cycles later. With 3 branch words a core write lands on cycle 79; the planner puts slot 1 at cycle 83 and slot 2 at cycle 147 |
| 2026-12-08 | the same harness without `split_var` on `aggregated_events` in `sweep/events.vlt` | No set reaches the register: a host write of `0xffffff` to `SFR_EVENT_SET` before the cores start, a host set of `0x3`, or a core 0 set of `0x5` all leave `SFR_EVENT_STATUS` at 0, while the probes show the write at the aggregator input and the set aggregator output carrying the mask for one cycle. In the generated model the `always_ff` of bits [31:24] writes the whole 32-bit word back from its delayed copy. With `split_var` the same host cases read `0x00ffffff` and `0x00000002` (set `0x3`, then clear `0x1`) |
| 2026-12-08 | `tools/events_sweep.py run one` | 22,100 cases (2 start values; 1 to 3 distinct writers among host and cores 0-3 in one cycle; set or clear; 5 masks) in 8 min 4 s with host load average 28-36; all 22,100 lined up as planned. 17,660 `ok`, 4,440 `dropped_write`, 0 `mismatch_unexplained`. Writes lost: host 0, core 0 796, core 1 1,416, core 2 1,860, core 3 2,128. Every `dropped_write` status is permitted by the specification with `merge=False` |
| 2026-12-08 | `tools/events_sweep.py run two` | 5,000 cases (2 start values; one writer in each of two cycles 64 apart) in 2 min 55 s: 5,000 `ok`, 0 `mismatch_unexplained`. The first `aligned` check marked the 500 cases with the same writer in both cycles as not lined up (it matched each writer over all cycles); after the fix `tools/events_sweep.py classes --rejudge` judged the rows again without simulation: 5,000 of 5,000 lined up |
| 2026-12-08 | `make events-check` | 9 of 9 known cases give their class and line up, 2.2 s plus about 60 s for the first build of the driver; `results/events-classes.json` follows from the 2 csv files |
| 2026-12-08 | `tools/sweep.py check` after moving the clocking and APB code to `sweep/apb_harness.h` | 27 cases, 19 of 19 classes as expected, 95.1 s including the container and the new build |
| 2026-12-08 | `make check` (now with `events-check`) | 345 unit tests and 32 sweep-tool tests pass; 13 min 8 s wall time on the shared host, including the first builds of both sweep drivers |
| 2026-12-08 | `make events-map` (`tools/events_map.py`, no simulation) | `docs/EVENTS-MAP.md` from the 2 result files: in the 1,000 space `one` cases with two writers doing the same operation in one cycle, the status matches only the first writer in the order host, core 0-3 in 280, only the second in 0, both in 0, none in 0, and 2 rules give the same status in 720; a bit set by one writer and cleared by another in the same cycle keeps its start value in 680 of 680 cases (340 from `0x000000`, 340 from `0xffffff`); in space `two` 5,000 of 5,000 cases match the writes applied in order, and in the 1,700 cases where the second write undoes part of the first the later write decides those bits in 1,700. `make events-map-check` 6.5 s |

## Third block: FIFO sweep (`make fifo-sweep`, `make fifo-check`, ADR 0032)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-11 | `tools/fifo_sweep.py` first cases (pinned bio-sim image, `--cpus=1`, shared host) | With `SFR_CTRL` enable bits alone (`0x00f`, and `0xf0f` with the clock-divider restart) no core program runs: no FIFO strobe and no core on its last word in 3,000 cycles. With the core restart bits (`0xfff`) it runs, and the restart empties the FIFOs, so the driver starts the cores first and pushes the start values while every program waits in a delay loop (120 turns) |
| 2026-12-11 | `tools/fifo_sweep.py calibrate` | Counted from cycle 0 (after the start values): a core push with no fill reaches FIFO 0 at cycle 611, a core pop at 609; each nop adds 4 cycles, each taken branch to the next word 7; push to push 4, push to pop 2, pop to push 6, pop to pop 4. A host push, pop or clear started at pclk edge 0 arrives at cycle 50; the next host operation back to back 64 cycles later |
| 2026-12-11 | `tools/fifo_sweep.py run one` (build machine, 2 vCPU) | 1,472 cases (FIFOs 0 and 3; start levels 0, 1, 7, 8; in one step up to 3 writers among host and cores 0-3, up to 2 readers among host and cores 0, 1, 3, with or without a host clear; one host operation per step) in 22.6 s, 46 s with the driver build; all 1,472 lined up as planned. 522 `ok`, 704 `lost_write`, 108 `late_read+lost_write`, 60 `lost_write+ninth_entry`, 60 `late_read`, 18 `ninth_entry`, 0 `mismatch_unexplained`. In 90 cases a core read of an empty FIFO halts for good, as the documentation says, so the run ends at `max_cycles` |
| 2026-12-11 | `tools/fifo_sweep.py run two` (same machine) | 800 cases (one operation in each of two steps; 5 pushes, 4 pops and the clear) in 11.1 s: 626 `ok`, 150 `ninth_entry`, 24 `late_read`, 0 `mismatch_unexplained`. 788 lined up; the other 12 have a core read of an empty FIFO in step 1 and the same core in step 2: the core halts for good, so its step 2 never comes |
| 2026-12-11 | counted from `results/fifo-*.csv.gz` | Core writes that did not halt and whose value the FIFO did not store: core 0 96, core 1 216, core 2 472, core 3 400; host writes not stored 10, each to a FIFO holding 9 entries. The `SFR_FLEVEL` field reads 9 at the end of 150 cases. Example of `late_read` (`f0/L0/hp+0q`): the core read of the empty FIFO halts in the cycle of the host write and the next one, and returns the host's value 2 cycles after the write |
| 2026-12-11 | `tools/fifo_sweep.py classes --rejudge`, then both spaces again from empty files | The first verdict left 28 space `one` cases unexplained (start level 8, core writes and a clear in one cycle: the write is taken, then the clear empties the FIFO). The verdict now follows every combination of rules from each state and names the one with the fewest rules; the 28 rows became `ninth_entry` or `lost_write+ninth_entry` without simulation. A second full run gave byte-identical `results/fifo-one.csv.gz`, `fifo-two.csv.gz` and `fifo-classes.json` |
| 2026-12-11 | `make fifo-check` | 8 of 8 known cases give their class and line up, 4.1 s on the shared host including the container, about 50 s more for the first build of the driver; `results/fifo-classes.json` follows from the 2 csv files. The sweep drives the main register page only; the FIFO page aliases are not swept |
| 2026-12-11 | `make fifo-map`, counted from `results/fifo-*.csv.gz` by `tools/fifo_map.py` | `docs/FIFO-MAP.md`, 2,272 cases (1,472 + 800), 0 `mismatch_unexplained`; cases with each rule: `lost_write` 872, `late_read` 192 (168 + 24), `ninth_entry` 228 (78 + 150). 1,184 core writes neither halted nor were stored, all in space `one`; host writes not stored 10; core writes that halted 40 (10 per core), each to a FIFO holding 9 entries. In all 872 cycles of space `one` with two or three writes that did not halt, the value stored is the first writer's in the order host, core 0, 1, 2, 3. 150 cases end with `SFR_FLEVEL` reading 9. 234 core reads halted and then returned a value, each 2 aclk cycles after the value was stored. `make fifo-map-check` 0.2 s |

## split_var check (`make split-check`, `tools/split_check.py`, ADR 0023)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `tools/split_check.py biosim` (pinned bio-sim image, `config/split.toml`) | The bio-sim harness as published (`/opt/bio-sim/build/bio_sim`, pinned commit = head of bio-sim `main` on this date): a host write of `0xff00` to `SFR_EVENT_SET`, a host write of `0xf00` to `SFR_EVENT_CLR`, then core 0 writing `0x10` to x28 leave `SFR_EVENT_STATUS` at 0 after each step, while core 0 did run (FIFO0 holds its push, `0x55`). The same harness rebuilt by its own Makefile with `sweep/split.vlt` (93 s, `--cpus=1`) reads `0xff00`, `0xf000`, `0xf010`: the values the RTL gives |
| 2026-12-08 | `tools/split_check.py sweep`, first sweep driver built as committed (with the `armed_` fix of ADR 0023) | 2,736 cases: every case where the driver wrote `sfr_event_set` in space a (139, 139, 413, 413 in m0q255, m0q256, m1q255, m1q256), 1,496 of the 294,610 such cases of b-m1q255 at a fixed step, all 130 cases of c-m1q255, and the controls. Host columns and classes equal `results/` in every case; 196 s plus a 54 s build |
| 2026-12-08 | the same 2,736 cases, driver built with `sweep/split.vlt` (`wb_events` = host read of `SFR_EVENT_STATUS`) | Event mask off (m0q255, m0q256) and space c: no difference. a-m1q255 and a-m1q256, each: 245 of 413 cases now released by the write (before: 0), host columns differ in 258, class changed in 18 (10 `phantom_event` and 4 `ok` trap after the release and become `mismatch_unexplained`, 4 `mismatch_unexplained` become `ok`). b-m1q255 sample: 31 released; of the 1,446 illegal words, 258 waited on an event and 224 of them now trap as the specification says (34 do not); the 1,188 that did not wait are unchanged (944 never trap, 244 trap in both builds); class changed in 229 (224 to `trap`, 5 to `mismatch_unexplained`); 217 s |

## C demo on the board header (`make board-demo`, `silicon/pin_demo.py`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `make demo`, then `time make board-demo-check` | the rebuilt `stuck.bin` (38 bytes), `control.bin` (38 bytes) and `patched.bin` (54 bytes) are byte for byte the files in `silicon/demo/`, and `demo.json` is current; 0.1 s. With one byte appended to `silicon/demo/stuck.bin`: `demo.json` stale and the build output different, exit 1 |
| 2026-12-08 | `time make board-demo-sim` | 11 of 11 claimed pins as expected in the pinned bio-sim image (demo settings, 120,000 cycles): `stuck` GPIO 16, 17, 18, 19 and 23 never rise; `control` GPIO 23 (PC7) first rises at cycle 80, the same cycle as GPIO 20 in the demo results; `patched` GPIO 16, 17, 18, 19 and 23 first rise at cycle 110; 11.6 s wall time |
| 2026-12-08 | `python3 -m unittest tests.test_board_demo` | 14 tests in this module pass: `stuck.bin` and `patched.bin` equal the listings in `demo/stuck/RESULTS.md`; every probe is one of its build's LED pins, allowed by the console (`ALLOWED_PINS`, 17 pins) and on the header (BIO 20 to 22 are not routed); `pin_demo.py` against the fake console sends `bio pin` with the claimed pins and the demo clock before each `bio reload`, records the answers next to the RTL prediction and ends with `bio clear`, also when input ends; `tools/absorb_board.py` leaves its result files alone |

## Live demo (`make live-demo`, `docs/LIVE-DEMO.md`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-12-08 | `time make live-demo` (rehearsal; images already present) | 6 of 6 steps ok in 72.6 s of a 180 s budget: `build` (`make demo`) 41.6 s, `repro` (`make repro`, 26 cases, 26 match) 25.7 s, `events` (`make events-check`, 9 of 9 cases) 5.3 s, the three text steps under 0.1 s; no tracked file changed |
