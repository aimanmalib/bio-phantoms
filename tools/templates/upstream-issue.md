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

Two smaller cases with the same root. `fence` is run as an ALU operation and writes rd: `fence` with rd = x16-x19
(for example `0x0000080F`) pushes one word into that FIFO, and with rd = x20 it halts for a quantum. And in xous-core
at `99bbfcc` I count 11 `lui` words with [19:15] = 30 in 9 `bio_code!` programs (for example `li x2, 0xFF0000` in
`libs/xous-bio/src/bio_tests/units.rs`, and three in dc34-console `lightgenes`). None of these programs sets a mask itself: 8 never
write x27 and `lightgenes` only writes 0 to it. They wait only when the event mask is not 0 from somewhere else.

I am opening a PR on bio-sim with the change to the checker and the patcher, with tests.
The copies in xous-core (`libs/bio-lib`, `services/dc34-console`) carry the same rule; I have not touched them.
$silicon_sentence

<details>
<summary>Reproduction in a bio-sim checkout (no other files needed)</summary>

```sh
python3 -c "import struct; open('h1.bin','wb').write(struct.pack('<6I', 0x00100293, 0x00028c13, 0x00028b13, 0x000a0337, 0x00000b93, 0x0000006f))"
cat > h1.jsonc <<'EOF'
{
  "fclk_mhz": 700,
  "firmware": "h1.bin",
  "load_core": 0,
  "registers": [
    { "name": "sfr_config", "value": "0x000" },
    { "name": "sfr_qdiv0", "value": "0x01000000" }
  ],
  "start": { "cores": [0], "restart": true, "clkdiv_restart": true },
  "monitor": [ { "signal": "gpio_out", "bit": 0 } ],
  "run": { "max_cycles": 120000, "stop_on_trap": true }
}
EOF
./container-run h1.jsonc
```

The six words are `addi x5,x0,1`; `addi x24,x5,0` (output enable, pin 0); `addi x22,x5,0` (pin high); the word under
test; `addi x23,x0,0` (pin low); `jal x0,0`. This prints `gpio_out[0]: 0 -> 1` at cycle 52 and no falling edge.
With `0x00008337` (`lui x6,0x8`) as the fourth word the pin falls at cycle 60. For the event row, put
`0x00028d93` (`addi x27,x5,0`) after the first word (seven words, `'<7I'`), use `0x000f0337`, and set `sfr_qdiv0` to `0x40000000`.

</details>

I found this while building an entry for the Dabao hackathon. The repository with the full sweep and a bounded model
check of the same fields becomes public with the entry; I will link it here then.

Disclosure: I found and wrote this up with the help of an AI coding agent (Claude Code). Every number above was
measured in the bio-sim container image and can be run again with the steps above.
