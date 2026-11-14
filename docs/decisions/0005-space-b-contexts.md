# 0005. Contexts for the 32-bit space

Status: accepted

## Context

Space b (structured 32-bit words, `rd = 5`) has 1,048,576 words. At the measured 19-40 cases per second with one
CPU, one context takes about 7-15 hours, so all four minimum contexts (event mask 0/1, quantum divider 255/256)
would take one to three days of a shared host. The instruction space is not to be cut; the context matrix may be.

Space a, complete in all four contexts (`results/sweep-a-*.csv.gz`), shows what each context adds
(`tools/sweep.py compare a <ctx> <ctx>`):

- Dividers 255 and 256 give the same set of words with a phantom class, for both masks (43 with mask 0, 52 with
  mask 1). Divider 256 turns the 42 late cases into cases that never finish, which costs 6,000 cycles per hit;
  2 more words change from `mismatch_unexplained` to `ok`.
- Masks 0 and 1 give a different class on 27 words. 17 of them have x30 in a register field: with mask 1 a real
  x30 read waits for an event, and in this RTL model that wait is not released, which hides any other effect of the
  word (for example `0xf52`, late with mask 0, `ok` with mask 1). The other 10 are compressed jumps that leave the
  program and are `mismatch_unexplained` with mask 0 anyway.

## Decision

- Space b runs in `m1q255` only: mask 1 shows `phantom_event`, divider 255 shows quantum halts as a finite delay.
- Space `b30` (the words of space b with x30 in `[19:15]` or `[24:20]`) runs in `m0q255`, so the effects
  that a real event wait hides in `m1q255` are still seen.
- Space c (rd 0-31, 96 words) is small and runs in all four contexts.
- The allowed contexts are the `contexts` list of each space in `config/sweep.toml`; `tools/sweep.py` refuses others.
- Classes found in space b get the wider contexts later (dividers 1, 16, 70, 4096, a preceding instruction,
  core 3), on the hit words only.

## Rollback

Remove the `contexts` lists from `config/sweep.toml` and run space b in the other contexts with `--resume`.
