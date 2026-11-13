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

Cases: `repro/cases.toml`. Expected cycles were first measured with the same image on 2026-11-13 and are compared
cell by cell; any difference makes `make repro` exit 1.

## C demo (`make demo`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make demo` | `demo/stuck/main.c` (`LED_PINS = 0x00FF0000`) built with bio-sim's unchanged `zig build` flow (zig 0.15.2): the official post-link errata check reports PASS; the listing has `lui x11,0xff0` at `0x000a` (bits [19:15] = 30), after the event mask is set |
| 2026-11-13 | `make demo` (simulation) | demo build: `gpio_out[16]` never rises in 120,000 cycles; control build (`LED_PINS = 0x00F00000`, otherwise identical, no U-type word with field 20 or 30): `gpio_out[20]` rises at cycle 80 (`demo/stuck/RESULTS.md`) |
| 2026-11-13 | `time make demo` | 59.9 s wall time on the host including a fresh toolchain image build; 34.8 s when the image is already present |


## Upstream line references (`make issue-draft`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make fetch && make issue-draft` | at bio-sim `7e9c961`: `rtl/bio_bdma.sv` line 2128 (`stalling_for_event`), line 2199 (`quanta_rd = 1` for `raddr1` 20); `rtl/picorv32.v` line 1461 (`ren1`); `sw/bio_errata_check.py` line 44 (rs1 field 16-19 only), line 27 (16-bit words skipped) |
| 2026-11-13 | same | the rule `BUG1_BAD_REGS = {16, 17, 18, 19}` is in bio-sim `sw/clang2rustasm.py` and, at xous-core `99bbfcc`, in `libs/bio-lib/erratum_check.py` and `services/dc34-console/src/bio/clang2rustasm.py` |

## Specification (`spec/`, `make params`)

| Date (UTC) | Command | Result |
|---|---|---|
| 2026-11-13 | `make fetch && make params` | at bio-sim `7e9c961`: the `picorv32` instance in `rtl/bio_bdma.sv` spans lines 1870-1902; with `` `define ENABLE_MUL `` active it sets `ENABLE_REGS_16_31 = 1`, `COMPRESSED_ISA = 1`, `ENABLE_FAST_MUL = 1`, `ENABLE_DIV = 0`, `ENABLE_COUNTERS = 0`, `CATCH_ILLINSN = 1` (`spec/bio_params.json`) |
| 2026-11-13 | `python3 -m unittest tests.test_spec` | 51 instruction words (42 legal, 9 illegal) decode as `riscv64-linux-gnu-objdump -m riscv:rv32 -M no-aliases,numeric` lists them; the 16 rows of the BIO register table in the documentation match `spec/bio_spec.py` |
