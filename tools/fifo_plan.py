#!/usr/bin/env python3
"""Programs, step timing and case spaces of the FIFO sweep (the third block).

Pure functions (no simulator) used by tools/fifo_sweep.py. A case is one FIFO,
a start level and one or two steps; a step is a set of operations meant to
reach the FIFO in the same aclk cycle. Every core runs

    delay loop ; lui/addi x6 ; lui/addi x7 ; (fill ; OP) per step it takes part in ; jal x0,0

where OP is `addi x(16+f),xR,0` (push the value in xR to FIFO f) or
`addi x5,x(16+f),0` (pop FIFO f), and a fill is b taken branches to the next
word (`program.phase`) then a nops, chosen so that OP reaches the FIFO in the
planned cycle. `cal` is what tools/fifo_sweep.py measures: c0[kind] (cycle of
a core push or pop with no fill), cpi (cycles per nop), phase (cycles per
branch), w[a][b] (from a core operation a to the next one b with no fill),
h0[kind] (cycle of a host push, pop or clear started at pclk edge 0) and hgap
(from one host operation to the next, back to back).
"""
from __future__ import annotations

import itertools

from events_plan import NOP, SPIN, addi, load

CORES = 4
SRC = {"host": "h", "core0": "0", "core1": "1", "core2": "2", "core3": "3"}
KIND = {"p": "push", "q": "pop", "c": "clear"}
HOST_OP = {"p": 0, "q": 1, "c": 2}
PRELOAD = 0x50000000       # start entry i holds PRELOAD | i
PUSHED = 0xB0000000        # source s pushes PUSHED | step << 8 | code(s)
VALUE_REGS = (6, 7)        # the value a core pushes in step i is loaded into VALUE_REGS[i]
POP_RD = 5


def code(src: str) -> int:
    return 0xF if src == "h" else int(src)


def pushed(src: str, step: int) -> int:
    """The value `src` pushes in `step`: distinct per writer, so every read names its writer."""
    return PUSHED | step << 8 | code(src)


def preload(level: int) -> list[int]:
    return [PRELOAD | i for i in range(level)]


def case_id(fifo: int, level: int, steps) -> str:
    return f"f{fifo}/L{level}/" + "/".join("+".join(f"{s}{k}" for s, k in step) for step in steps)


def parse_id(cid: str) -> tuple[int, int, list[list[tuple[str, str]]]]:
    f, lv, *rest = cid.split("/")
    return int(f[1:]), int(lv[1:]), [[(op[0], op[1]) for op in step.split("+")] for step in rest]


def check_step(step) -> None:
    """Raise ValueError when the operations cannot be planned in one step."""
    host = [k for s, k in step if s == "h"]
    if len(host) > 1:
        raise ValueError("one host operation per step")
    cores = [s for s, _ in step if s != "h"]
    if len(set(cores)) != len(cores):
        raise ValueError("one operation per core per step")
    if any(k == "c" for s, k in step if s != "h"):
        raise ValueError("only the host clears")


def fill(n: int, cal: dict) -> list[int] | None:
    """Words that take exactly n cycles (branches then nops), or None when none do."""
    for b in range(cal["cpi"]):
        rest = n - b * cal["phase"]
        if rest >= 0 and rest % cal["cpi"] == 0:
            return [None] * b + [NOP] * (rest // cal["cpi"])  # None: a phase word, filled in later
    return None


def _fits(t: int, prev_t: int | None, step, last: dict, cal: dict, pd: int) -> bool:
    for src, kind in step:
        if src == "h":
            if t < cal["h0"][kind] or (t - cal["h0"][kind]) % pd:
                return False
        else:
            base = (prev_t + cal["w"][last[src]][kind]) if src in last else cal["c0"][kind]
            if fill(t - base, cal) is None:
                return False
    return prev_t is None or t - prev_t >= cal["hgap"]


def step_times(steps, cal: dict, pd: int) -> list[int]:
    """The planned cycle of every step: the first one every operation of the step can reach."""
    times: list[int] = []
    last: dict[str, str] = {}
    start = min(min(cal["c0"].values()), min(cal["h0"].values()))
    for step in steps:
        check_step(step)
        prev = times[-1] if times else None
        t = start if prev is None else prev
        while not _fits(t, prev, step, last, cal, pd):
            t += 1
            if t > start + 100000:
                raise ValueError("fifo: no cycle lines the step up")
        times.append(t)
        last.update({s: k for s, k in step if s != "h"})
    return times


def bne_back(rs1: int, words: int) -> int:
    """bne rs1,x0 to `words` words back."""
    imm = (-4 * words) & 0x1FFF
    return ((imm >> 12 & 1) << 31 | (imm >> 5 & 0x3F) << 25 | rs1 << 15 | 1 << 12
            | (imm >> 1 & 0xF) << 8 | (imm >> 11 & 1) << 7 | 0x63)


def delay(loops: int) -> list[int]:
    """A loop of `loops` turns on x8: the wait while the host pushes the start values."""
    return [addi(8, 0, loops), addi(8, 8, -1), bne_back(8, 1)]


def program(core: int, fifo: int, ops: list[tuple[int, str]], fill_words: list[list[int | None]],
            prog: dict) -> list[int]:
    """Program of `core`: `ops` are its (step, kind) in order, `fill_words[i]` the words before op i."""
    phase = prog["phase"]
    words = delay(prog["delay_loops"])
    for i, reg in enumerate(VALUE_REGS):
        pushes = any(s == i and k == "p" for s, k in ops)
        words += load(reg, pushed(str(core), i) if pushes else 0)
    for (s, kind), fw in zip(ops, fill_words):
        words += [phase if w is None else w for w in fw]
        words.append(addi(16 + fifo, VALUE_REGS[s], 0) if kind == "p" else addi(POP_RD, 16 + fifo, 0))
    return words + [SPIN]


def plan(fifo: int, steps, cal: dict, cfg: dict) -> tuple[list[tuple[int, int, int]], list[list[int]]]:
    """(host operations as (pclk, op, value), four programs) for a case."""
    pd = cfg["pclk_div"]
    times = step_times(steps, cal, pd)
    host = []
    ops: list[list[tuple[int, str]]] = [[] for _ in range(CORES)]
    fills: list[list[list[int | None]]] = [[] for _ in range(CORES)]
    last: dict[str, tuple[int, str]] = {}
    for i, (step, t) in enumerate(zip(steps, times)):
        for src, kind in step:
            if src == "h":
                host.append(((t - cal["h0"][kind]) // pd, HOST_OP[kind], pushed("h", i) if kind == "p" else 0))
                continue
            base = (times[last[src][0]] + cal["w"][last[src][1]][kind]) if src in last else cal["c0"][kind]
            ops[int(src)].append((i, kind))
            fills[int(src)].append(fill(t - base, cal))
            last[src] = (i, kind)
    progs = [program(k, fifo, ops[k], fills[k], cfg["program"]) if ops[k] else [SPIN]
             for k in range(CORES)]
    return host, progs


def space_cases(name: str, cfg: dict):
    """(fifo, level, steps) of a space, in a fixed order."""
    writers = [SRC[s] for s in cfg["writers"]]
    readers = [SRC[s] for s in cfg["readers"]]
    for fifo, level in itertools.product(cfg["fifos"], cfg["start_levels"]):
        if name == "one":   # one step: up to max_writers pushes, max_readers pops, maybe a clear
            for nw in range(cfg["max_writers_per_step"] + 1):
                for who in itertools.combinations(writers, nw):
                    for nr in range(cfg["max_readers_per_step"] + 1):
                        for rd in itertools.combinations(readers, nr):
                            for clear in ([False, True] if cfg["with_clear"] else [False]):
                                step = [(s, "p") for s in who] + [(s, "q") for s in rd] + ([("h", "c")] if clear else [])
                                if not step:
                                    continue
                                try:
                                    check_step(step)
                                except ValueError:
                                    continue
                                yield fifo, level, [step]
        elif name == "two":  # two steps, one operation each: the order of steps
            single = [(s, "p") for s in writers] + [(s, "q") for s in readers] + ([("h", "c")] if cfg["with_clear"] else [])
            for a, b in itertools.product(single, repeat=2):
                yield fifo, level, [[a], [b]]
        else:
            raise ValueError(f"fifo: unknown space {name}")
