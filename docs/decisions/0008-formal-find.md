# 0008. Bounded formal check: DUT-F, checker and the `find` task

Status: accepted

## Context

The sweep (ADR 0004, 0005) gives a class to every swept word in a few contexts. The formal check asks the
complementary question for one core with every input free: from reset, which instruction streams make the
register file raise a FIFO read, the quantum halt or the event wait for a register the instruction does not
read. The first step (`find`) only has to show that each class is reachable and give the shortest stream.

## Decision

- Tools: Yosys, SymbiYosys and boolector from one OSS CAD Suite release, pinned by date and the sha256 of the
  release asset (`config/formal.toml` [image]); the image is built from `formal/Dockerfile`.
- DUT-F = the pinned `picorv32.v` (copied to `build/formal/`, hash checked) with `formal/checker.patch` applied,
  plus `picorv32_regs_bio` cut from `bio_bdma.sv` by line range of `module` ... `endmodule` (no edit). Core
  parameters come from `spec/bio_params.json`; `PC_SIZE_BITS` and `STACKADDR` are computed from the
  `MEM_SIZE_BYTES` localparam of `bio_bdma.sv`. The patch only adds lines, all inside `` `ifdef FORMAL_BIO ``
  (a unit test checks this).
- The spec mirror (`formal/bio_spec.sv`, a package and packed structs) is read with the slang plugin of the same
  release; the core and the checker are read by Yosys' own frontend in formal mode (`$initstate`, labelled
  covers). The register numbers the checker needs (x16, x20, x30) are passed as defines from `spec/bio_spec.py`.
- Environment: reset low in the first cycle, high after; PCPI and IRQ inputs held at 0, as in the core
  instance in `bio_bdma.sv`; a memory request waits fewer than `mem_wait_max` cycles; every other input free.
  The clock gate (`stall`) is outside DUT-F, so properties are about strobes, not halt lengths.
- Shadow words: `fb_insn` is the word the decoder takes (`mem_do_rinst && mem_done`, raw 16 or 32 bits);
  `fb_exec` is the word that passed `ld_rs1`. A1 and A3 use `fb_insn`; A2 allows a write of x20 by either word,
  because the write-back of one instruction can happen after the next word is decoded. Properties start at the
  first decode: before it, `decoded_rs1/rs2` are not reset and hold any value (not claimed here).
- `find` (cover mode) has one cover per class in `config/formal.toml` [covers]. Covers that are not about
  U-type or compressed words ask for a legal word, so the witness is an instruction a toolchain emits. Each
  witness word is checked with `spec/bio_spec.py`: the named field holds a BIO register the word does not read
  (A1-A3 covers) or does read (A5 covers). `raw` (bmc, A1-A3 asserted) must fail.
- Output: `results/formal-find.json` (word, step, a per-step trace of a few signals); VCD files stay in
  `build/formal/`.

## Consequences

- `make formal-find` is not part of `make check`: it needs the fetched RTL and the 3.5 GB image.
- The `clean` task (P13) adds the `errata` predicate generated from `results/classes.json` to A1-A3.

## Undo

Delete `formal/Dockerfile`, `formal/checker.patch`, `tools/formal.py`, `results/formal-find.json` and the
`formal-find` target; the sweep and the map do not depend on them.
