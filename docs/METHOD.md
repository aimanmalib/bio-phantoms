# Method

How the errata map is built, step by step, and what each step does not show. Every number here has a row in
`docs/MEASURED.md` with the command that produced it (`make lint` checks this). Design decisions are in
`docs/DECISIONS.md`.

The chain is: specification → RTL sweep → explanation of every mismatch → wider contexts → bounded formal check
→ patched upstream tools → board replay kit. Steps 8 and 9 run the same chain (specification, RTL sweep,
every mismatch explained, generated map) on two more blocks: the event register and the FIFOs. Each step uses the published RTL at the commits pinned in
`config/upstream.toml` (checked by SHA-256 at fetch time). The RTL is never copied into this repository and never
changed.

**Silicon status: one board, not mine.** The Bao ECU author ran the board replay kit on their Dabao under Xous on
15 December: 18 of 18 readings match the RTL, and the logs are in `silicon/results/`. Everything else measured
here was measured on the published RTL.

## 1. Specification (`spec/`, `formal/bio_spec.sv`)

`spec/bio_spec.py` is plain Python with no dependencies. `decode(word)` gives the length, legality and the
architectural registers an instruction reads and writes, by the unprivileged RISC-V specification, not by the
internal fields of the core. `effects()` gives the side effects the BIO register table in the documentation
permits: a read of x16-x19 pops one FIFO entry, a read or write of x20 waits for a quantum, a read of x30 waits
for an event, a write of x16-x19 pushes one entry. The core parameters (C extension, multiplier, no divider,
registers 16-31) are read from the `picorv32` instance in `bio_bdma.sv` by a script (`make params`).

- Tests: 51 instruction words decode as `objdump` lists them; the 16 rows of the register table match.
- A SystemVerilog mirror (`formal/bio_spec.sv`) gives the same answers on 100,000 random words in three core
  configurations, with 0 differences; three deliberate changes to the mirror are each caught (`make spec-sv`).

Limits: the specification is a reading of the documentation ([ADR 0002](decisions/0002-specification-reading.md)). One choice is a policy, not a fact: an
architectural read of x20 is treated as permitted, because the documentation names only the write. A different
reading moves words between `ok` and `phantom_quantum`; it does not hide them.

## 2. RTL sweep (`sweep/`, `tools/sweep.py`)

The device is `bio_bdma_wrapper`, built as bio-sim builds it, in Verilator. A C++ driver runs many cases in one
process: for each case a new model, load a short program through APB, set the divider and event mask, run to a
marker or a cycle limit, write one CSV row ([ADR 0004](decisions/0004-sweep-driver.md)).

- **Verdict (black box).** The program pushes the cycle counter to FIFO0 before and after the word under test;
  the host compares the delta with a control word of the same length. FIFOs are pre-filled with sentinels, so a
  phantom pop shows as a lower FIFO level. An event wait is detected by a time-out. The same observations can be
  made on a board.
- **Probes (white box).** Read-only probes chosen by `sweep/sweep.vlt` (`regfifo_rd`, `quanta_halt`,
  `stalling_for_event`, `stall`, the PC, trap) explain the verdict. They do not decide it.
- **Spaces.** (a) all 49,152 16-bit words; (b) 1,048,576 structured 32-bit words: every opcode and funct3, four
  funct7 values, every value of the two register fields, rd fixed; (c) the write side: rd 0-31 on four
  instructions, 130 cases per context.
- **Contexts.** Event mask 0 and 1 × quantum divider 255 and 256 for spaces a and c. Space b runs once (mask 1,
  divider 255) plus the x30 words with mask 0, because the four contexts of space a changed only the words with
  x30 in a field and late against never finishing ([ADR 0005](decisions/0005-space-b-contexts.md)).

Total: 1,310,224 cases. A fresh model per case was needed: the decoded register addresses of the core have no
reset, and with one model per batch a permanent halt carried into every later case (`docs/MEASURED.md`, 2026-11-14).

## 3. Explaining every mismatch (`tools/explain.py`, `docs/ERRATA-MAP.md`)

The sweep classifier leaves a case `mismatch_unexplained` when the black-box verdict and the probes do not agree
on one class. `tools/explain.py` places such a case only when every observation fits one rule from
`config/errata.toml` ([ADR 0006](decisions/0006-explaining-mismatches.md)). All 325,502 of them are placed; 0 are left. The rules name two kinds of cause:

- mechanisms of the core: a FIFO drained during a halt, a repeated pop until the FIFO is empty, an illegal word
  that stalls and never traps, a pop lost when both fields name the same FIFO;
- limits of the test setup: a control transfer that leaves the case program, a store into the case program, a
  permitted event wait that the model does not release.

`make errata-map` writes `results/classes.json` and `docs/ERRATA-MAP.md`; a second run gives the same bytes.

Limits: "explained" means one rule fits all observations, not that the rule is the only possible cause. Words
in the test-setup rows are not judged: a jump leaves the fixed program, and its effect is attributed to the
word it lands on. The sweep driver was built without `split_var` on `aggregated_events`, which loses the
`sfr_event_set` write, so the event-release half of the verdict is not tested in the published results.
`make split-check` (ADR 0023) runs a sample again with the split build: permitted waits are released and stay
`ok`, and most illegal words that waited on an event then trap.

## 4. Wider contexts and H4 (`tools/contexts.py`, `docs/CONTEXTS.md`)

The 247 words that hit (or stand for a hit clause) run in 18 more contexts, one factor at a time: dividers 1, 16,
70, 255, 256 and 4096, an instruction before the word (`c.nop` or `addi x0,x0,0`), core 3, each with mask 0 and
1 ([ADR 0013](decisions/0013-hit-contexts.md)): 4,482 cases, 0 unexplained. The prefix `addi` and core 3 change no class; `c.nop` changes only
compressed jumps. At divider 1 phantom words and the legal x20 read trap one word past the final jump
(`stale_fetch`).

H4 (a phantom quantum halt that never ends) is explained from cycle traces, not guessed. With a fetch pending,
a halt ends only on a quantum pulse that falls in a cycle with `mem_ready` 1: 18 of 18 such pulses ended it, 0
of 6,643 with `mem_ready` 0 did. `mem_ready` alternates every cycle, so with an even divider the pulses keep the
same parity and a halt that misses once misses forever. The halts that never ended were all at even dividers
(2, 16, 256), and an instruction before the word changes the parity. The legal x20 read behaves the same way:
it can also wait forever at an even divider. This is a stop of the core itself, not a path out of it.

## 5. Bounded formal check (`formal/`, `make formal-find`, `make crosscheck`)

DUT-F is `picorv32` with the BIO parameters plus the register-file module extracted from `bio_bdma.sv` by a
script. A patch adds a checker inside `` `ifdef FORMAL_BIO `` only; `git diff` shows it adds assertions and
nothing else. Instruction words, memory ready, FIFO data, GPIO and event inputs are free. Properties, every cycle
after reset:

- A1: a FIFO read strobe ⇒ the current instruction reads that FIFO register architecturally;
- A2: a quantum halt ⇒ it reads or writes x20;
- A3: an event wait ⇒ it reads x30.

Tasks (SymbiYosys, OSS CAD Suite pinned by date, [ADR 0008](decisions/0008-formal-find.md), [ADR 0009](decisions/0009-formal-clean-crosscheck.md)):

- `raw`: A1-A3 as stated fail, as expected.
- `find`: cover mode, depth 20; all 12 class covers reached, each witness word checked against `spec/`.
- `clean`: A1-A3 outside the `errata` predicate generated from `results/classes.json` (194 clauses) hold in a
  bounded model check to depth 25 from reset, for every instruction stream and every input.
- `cross`: each of the 194 clauses is needed: its cover is reached only when that clause alone permits the
  strobe. Together, `clean` and `cross` check the map against the formal model in both directions.

Earlier `clean` runs failed on phantoms the map did not yet name (`jal` with [24:20] = 20, an illegal word that
halts and then traps, `fence` with rd = 20); the sweep space and the map were extended until it passed.

Limits: bounded, depth 25 from reset; no induction was run, so this is not an unbounded proof. One core, without
the clock gate of the block: the properties are about the strobes being raised, not about how long a halt
lasts (that is the sweep and H4). The A4 and A5 write-side and exactly-once properties are not checked.

## 6. Upstream tools (`upstream/`, `make upstream-test`, `make upstream-scan`)

Four patches to bio-sim's post-link errata check, its C-to-assembly rewriter and its README ([ADR 0007](decisions/0007-upstream-tool-patches.md)). They apply to the pinned commit
and bio-sim's own tests pass there with the added ones. `make check-against-sweep` runs the patched check over
every swept word: 303,347 words hit, 0 are missed by the patched check; the official check misses 288,632 of
them. False positives are listed by group in `results/checker.json`.

The scan ([ADR 0010](decisions/0010-upstream-scan.md)) assembles the BIO programs at the pinned upstream commits: 85 found, 82 assembled; 11 words
in 9 programs have [19:15] = 30 on `lui`; 0 BUG 1 or BUG 2 words.

The same checks over other public entries of the event ([ADR 0025](decisions/0025-hackathon-scan.md), `docs/HACKATHON-SCAN.md`): 23 repositories at pinned
commits, 27 distinct programs, 1748 instruction items. Their code is read and assembled with this repository's
toolchain, never built or run. The official check reports 0 words; the patched check reports 8, all latent (`lui`
with [19:15] = 30 in programs that never write x27).

Limits: a word whose effect only shows at a jump target is counted at the target, not at the jump. The scan
reports words, not failures: whether a program stops also depends on its event mask.

## 7. Board replay kit (`silicon/`)

`silicon/gen.py` builds 9 short test programs from `config/silicon.toml` and runs each in the RTL at two
`bio clk` values that give dividers 255 and 256, set up as the stock console sets up the core. What the RTL
reads from FIFO0 is written to `silicon/expected.json` ([ADR 0011](decisions/0011-silicon-expectations.md)): 18 runs, generated, not typed.
`silicon/replay.py` (Python and pyserial only) sends the same programs through the console's `bio` commands on a
stock Dabao with no firmware change and records what the board returns ([ADR 0012](decisions/0012-board-replay.md)). It is tested against a fake
console (`tests/fake_console.py`); the tests do not touch a board.

Limits: the console drives one core (any free one) and FIFO0 only, so classes that need another FIFO or core are RTL only. The
expectations assume a 700 MHz fast clock and core 0; the replay records the frequency and core the board reports.
A board result that differs from the RTL is a finding to report, not an expectation to correct.

## 8. Second block: the event register (`spec/events_spec.py`, `tools/events_sweep.py`, `docs/EVENTS-MAP.md`)

The event register holds 24 bits that the host and the four BIO cores set and clear, and that a core waits on
through x30. `spec/events_spec.py` states what the BIO chapter of the documentation permits, quoted line by line in
`config/events.toml` and checked against the fetched RTL file ([ADR 0021](decisions/0021-second-block-event-register.md)). Its two open questions (several
writers in one cycle, a set and a clear of one bit in one cycle) are policies, so the verdict can tell which one the
RTL follows.

`tools/events_sweep.py` drives the RTL with a second Verilator driver (`sweep/events_main.cpp`) that shares the
clock and bus code of the first. Every core runs the same program shape; a calibration run measures when a core
write and a host write reach the register, and the planner times the writes of a case to arrive in one cycle. The
verdict uses the cycle each write was seen in, so a case that did not line up is still judged on what happened
([ADR 0022](decisions/0022-event-register-sweep.md)). 22,100 cases with one to three writers in one cycle and 5,000 cases with writes in two
cycles: 0 `mismatch_unexplained`, and every case lined up. The 4,440 `dropped_write` cases all follow one rule:
per cycle one set and one clear count, in the order host, core 0, 1, 2, 3. `tools/events_map.py` writes
`docs/EVENTS-MAP.md` from the result files; its tables compare each status with each candidate rule rather than
assume the order.

Limits: two start values and five masks, not every value; the FIFO level flags and DMA sources are not driven; no
core waits on x30 in this sweep. The board kit does not cover this block: the stock console drives one core and
cannot time two writers into one cycle. The Xous app for a test board can: it starts all four cores with one
write and reads the event register after each core has written it once
([ADR 0027](decisions/0027-xous-event-cases.md)). It has not run on a board yet.

## 9. Third block: the FIFOs (`spec/fifo_spec.py`, `tools/fifo_sweep.py`, `docs/FIFO-MAP.md`)

The four FIFOs carry words between the host (`SFR_TXF#`, `SFR_RXF#`) and the cores (x16-x19). `spec/fifo_spec.py`
states what the BIO chapter of the documentation permits: the host first and then lower-numbered cores on the
write side, a contested core write halting until its turn, a shared entry for reads in one cycle, 8 entries, and a
clear that moves the pointers only. Each sentence it relies on is quoted in `config/fifo.toml` next to the RTL lines
the sweep drives ([ADR 0032](decisions/0032-third-block-fifos.md)). Its three open readings (a write and a read in
one cycle, the order of a clear, what "the last value" is) are policies, as in step 8.

`tools/fifo_sweep.py` drives the RTL with a third driver (`sweep/fifo_main.cpp`, sharing the bus code and
build steps of step 8). A core only starts with the restart bit, which empties the FIFOs, so every program first waits in a
delay loop while the host pushes the start values. The driver records what each operation did in each cycle:
stored, halted or neither, and the value each read returned. `tools/fifo_verdict.py` walks those cycles through the
specification from every state it permits and names each step it cannot explain by the smallest set of three rules:
`lost_write`, `ninth_entry`, `late_read`. 2,272 cases, 0 `mismatch_unexplained`. `tools/fifo_map.py` writes
`docs/FIFO-MAP.md` from the result files; its tables read whose value was stored from the trace rather than assume
the priority order.

Limits: FIFOs 0 and 3, four start levels, at most one host operation per step; the FIFO page aliases, the level
flags as event bits and DMA are not driven. Within one FIFO every writer may already write it, so a lost write is a
hazard for programs, not a breach of isolation. The board kit and the Xous app have no FIFO cases yet.

## 10. Fourth block: the public-key engine (`tools/pke_spike.py`, `tools/pke_map.py`, `docs/PKE-STALL.md`)

This block is in the crypto block, not the BIO, and the question is different: two other teams measured the engine
on their boards ([ADR 0036](decisions/0036-simulating-the-public-key-engine.md) links both at a commit), and a job
that needs the compute core never finished. The chip vendor's own Verilator build leaves the engine out.
`tools/pke_spike.py` fetches the 22 RTL files it needs at the pinned commit, checks each against
`config/pke-rtl.sha256`, and builds a harness of our own around them (`sweep/pke_*`: the APB bus as plain ports,
the DMA channels answered from a model of the crypto RAM, and plain models of the cells the RTL uses but does not
publish). The bus clock and the engine clock are separate inputs; four settings run the same jobs: the engine
clock at the bus rate, at a third of it, at twice it, and stopped.

Each setting runs the load-only job, the modulus setup with J0, four GCDs and, with the engine clock running, modular
add, subtract and product on two moduli ([ADR 0037](decisions/0037-public-key-engine-table.md),
[ADR 0042](decisions/0042-modular-product-needs-h.md)); the compute core alone
computes J0 for three moduli. `tools/pke_map.py` checks every answer again against Python integers from the inputs
the results record, and writes `docs/PKE-STALL.md`: the boards' observations against the RTL outcome, and the 17
numbered operations. With the engine clock running every job finishes with Python's answer; with it stopped the
modulus setup stays at control state `0x71`, as on the boards. `make pke-check` (in `make check`) checks the
answers and that the table is current without Docker; `make pke-spike` reruns the simulation.

The product is two Montgomery steps through the H slot, so its modulus setup runs with the H calculation on and the
harness writes the start value 2²⁵⁶ mod n after n; without it H is 0 and every product is 0 (ADR 0042).

Limits: the RAM macros, clock gate and debug bridge are our models, not the vendor's cells; no netlist,
timing or clock tree is simulated, which is where the chip and the published RTL can differ. Nothing here was run
on a board of ours.

## 11. Fifth block: the Keccak core of the hash engine (`spec/hash_spec.py`, `tools/hash_spike.py`, `tools/hash_map.py`, `docs/HASH-MAP.md`)

Also in the crypto block. Two other teams use the engine's "SHA3" mode on their boards as a raw Keccak-f[1600]
permutation ([ADR 0039](decisions/0039-simulating-the-keccak-core.md) links both at a commit). `spec/hash_spec.py`
computes the permutation from FIPS 202 and its SHA3-256 equals Python's `hashlib`. The published core
(`hashcore_sha3.sv`) runs in Verilator with a harness of our own that plays its RAM and lane registers; the
all-zero state, its permutation and 256 random states from a fixed seed go through it, and every lane is compared
with the specification. Four lines of two more RTL files are read and checked on every run: the steps of the SHA3
mode and its state size (`combohasha.sv`), and the order of a lane's 32-bit halves (`hashcore.sv`).
`tools/hash_map.py` sets the teams' observations against these readings in `docs/HASH-MAP.md`
([ADR 0040](decisions/0040-hash-engine-table.md)) and checks every recorded state against the specification again;
`make hash-check` (in `make check`) runs it without Docker, `make hash-spike` reruns the simulation.

Limits: only the permutation core runs; the engine's other modes and its bus interface are read, not simulated.
Nothing here was run on a board of ours.

## What this does not cover

- Silicon: one kit run, on the Bao ECU author's board (see the top of this file).
- 32-bit words outside space b (other funct7 values, other rd values) are not swept; the formal `clean` task
  covers every word, but only to depth 25 and only for the three properties above.
- Timing beyond the contexts listed: other dividers, longer instruction sequences, several cores at once.
- Security: the sweep and the formal check look at side effects inside one core's register file; nothing here
  tests isolation between cores or the host.

## Reproduce

`make check` runs the fast checks (unit tests, lint, the mirror check, the known-word sweep, the replay subset,
patch tests, and the checks that generated files are current). `make repro` replays the known cases; `make
errata-map`, `make events-sweep`, `make events-map`, `make fifo-sweep`, `make fifo-map`, `make pke-spike`, `make pke-map`, `make hash-spike`, `make hash-map`, `make contexts`, `make formal-find`, `make crosscheck`, `make upstream-scan` and `make silicon`
rebuild the results. Full sweeps take hours on one CPU; `tools/sweep.py run <space> <ctx>` resumes
an interrupted run from its partial file.
