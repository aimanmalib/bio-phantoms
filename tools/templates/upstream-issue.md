**Title:** BIO phantom-register erratum also triggers on rs1 field = x20 and x30 (`lui`/`auipc`); not covered by the docs or by `bio_errata_check.py`

The erratum section of the BIO chapter lists a phantom rs1 read for x16-x19 and a phantom rs2 read for x20.
In bio-sim at `$bio_sim_short` I see three more cases. `bio_errata_check.py` and `clang2rustasm.py` let the first two
through, and the post-link check skips the third because it is a 16-bit instruction.

Each program is $program_words instruction words ($program_words_mask with the event mask): set pin 0 high (mark A), the word under test, set pin 0 low (mark B).
Cycles are those at which `gpio_out[0]` falls; "none" means it did not fall within the cycle limit shown.

| Instruction | Field | Mark B with the word under test | Control, same `sfr_qdiv0` as the first entry |
|---|---|---|---|
$table

For comparison, the documented BUG 2 word `$bug2_word` gives $bug2_effect.

Why: `quanta_rd` is set whenever `raddr1 == 20`, without looking at `ren1` (`bio_bdma.sv` line $quanta_rd_line), and
`ren1` is high in `cpu_state_ld_rs1` for every instruction (`picorv32.v` line $ren1_line), so the [19:15] bits of a
U-type word act as a register read. The same holds for the event wait: `stalling_for_event` checks `raddr1 == 30`
(`bio_bdma.sv` line $stall_event_line). The checker only tests 16-19 on that field (`bio_errata_check.py` line
$check_rs1_line; `BUG1_BAD_REGS` in `clang2rustasm.py`), and steps over 16-bit words (line $check_compressed_line).

In C this is any constant whose `lui` immediate has bits [19:15] = 20 or 30, for example $constants.
A small C program built with the unchanged `zig build` flow, with `LED_PINS = $demo_constant`, compiles to
`$demo_hit` after the event mask is set; the post-link check reports $demo_check and the LED pin does not rise within
$demo_limit cycles.

Reproduction: $repro_url (the program words and a jsonc config per case; one command, `make repro`).
I have a patch for the checker and the patcher with tests and can open a PR on bio-sim if that is useful.
$silicon_sentence
The copies in xous-core (`libs/bio-lib`, `services/dc34-console`) carry the same rule.

Disclosure: I found and wrote this up with the help of an AI coding agent. Every number above comes from the script in
the link.
