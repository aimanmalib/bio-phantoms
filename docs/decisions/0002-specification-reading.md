# 0002. How the specification reads the documents

Status: accepted

## Context

`spec/bio_spec.py` states which register side effects each instruction is permitted to have. The sweep and the
bounded proofs compare the RTL against it, so every reading of the documents that is not literal must be visible
and easy to change.

## Decision

- **Register file.** The documentation calls the core RV32E, but the core is instantiated with
  `ENABLE_REGS_16_31 = 1` and x16-x31 are the BIO registers. The specification decodes all 32 register numbers and
  takes the instruction set (compressed, multiplier, divider, counters) from the instance parameters, read from the
  RTL by `spec/read_params.py` into `spec/bio_params.json`.
- **Architectural registers only.** `reads` and `writes` follow the RISC-V unprivileged specification, not the
  internal fields of PicoRV32. A U-type or J-type instruction reads nothing, whatever bits [19:15] and [24:20] hold.
  x0 is never counted as a read or a write.
- **Reading x20.** The register table lists x20 as write-only. A read of x20 is treated as a permitted quantum halt
  (`X20_READ_HALTS = True`), because the RTL asserts the halt on a read on purpose. This is a note in the map, not a
  finding.
- **Reading x30.** A wait is permitted when `(x27 & events) == 0`, as the documentation states it. The RTL also needs
  a non-zero mask before it waits. Waiting less than permitted is not counted as a phantom.
- **Repeated operands.** `add x5, x16, x16` reads x16 once, so one FIFO entry is permitted to leave, not two.
- **Write-only and read-only registers.** A read of a write-only register and a write to x30 or x31 have no
  permitted side effect; they are reported separately (`undefined_reads`, `ignored_writes`) so that program
  errors are not confused with phantoms.

## Rollback

Each point is one constant or one branch in `spec/bio_spec.py`. Change it, run `make check`, and regenerate the map.
