#!/usr/bin/env python3
"""Programs, slot timing and case spaces of the event register sweep.

Pure functions (no simulator) used by tools/events_sweep.py; see its docstring
for the program shape. `cal` is the calibration that tools/events_sweep.py
measures: c0 (cycle of a core write after the register loads), cpi (cycles per
nop), w (from one write to the next), fill_w (the same after the filler),
phase (cycles of one `program.phase` word), h0 (cycle of a host write started
at pclk edge 0) and hgap (from one host write to the next, back to back).
"""
from __future__ import annotations

import itertools
import math

CORES = 4
SRC = {"host": "h", "core0": "0", "core1": "1", "core2": "2", "core3": "3"}
OPS = {"set": "s", "clear": "c"}


def lui(rd: int, imm20: int) -> int:
    return (imm20 & 0xFFFFF) << 12 | rd << 7 | 0x37


def addi(rd: int, rs1: int, imm: int) -> int:
    return (imm & 0xFFF) << 20 | rs1 << 15 | rd << 7 | 0x13


NOP, SPIN = addi(0, 0, 0), 0x0000006F


def load(rd: int, value: int) -> list[int]:
    """lui + addi that put `value` in rd (always two words, so every program has the same shape)."""
    lo = value & 0xFFF
    lo = lo - 0x1000 if lo & 0x800 else lo
    return [lui(rd, (value - lo) >> 12), addi(rd, rd, lo)]


def core_program(writes: list[tuple[str, int] | None], sleds: list[int], cfg: dict, phase: int = 0) -> list[int]:
    """Program for one core: `writes[i]` is (op, mask) in slot i or None, `sleds[i]` the nops
    before it; `phase` copies of `program.phase` follow the register loads."""
    p = cfg["program"]
    regs = p["registers"]
    words = []
    for i, r in enumerate(regs):
        words += load(r, writes[i][1] if i < len(writes) and writes[i] else 0)
    words += [p["phase"]] * phase
    for i, (w, n) in enumerate(zip(writes, sleds)):
        words += [NOP] * n
        rd = p["filler_rd"] if w is None else (p["set_rd"] if w[0] == "s" else p["clear_rd"])
        words.append(addi(rd, regs[i], 0))
    return words + [SPIN]


def phase_words(cal: dict, cfg: dict) -> int:
    """How many `program.phase` words put a core write on a cycle a host write can reach
    (a nop and a pclk edge are both multiples of 4 aclk cycles; the phase word is not)."""
    g = math.gcd(cal["cpi"], cfg["pclk_div"])
    for n in range(g):
        if (cal["c0"] + n * cal["phase"] - cal["h0"]) % g == 0:
            return n
    raise ValueError("events: no number of phase words lines a core write up with a host write")


def slot_times(cal: dict, cfg: dict) -> tuple[int, int, int]:
    """(c0, T0, gap): the first core write's cycle after the phase words, the first slot's
    cycle and the distance to the second, reachable by both a core (c0 + cpi*n, then
    w + cpi*n) and the host (h0 + pclk_div*n)."""
    pd = cfg["pclk_div"]
    if cal["fill_w"] != cal["w"]:
        raise ValueError("events: the filler word does not take as long as a write")
    c0 = cal["c0"] + phase_words(cal, cfg) * cal["phase"]
    t0 = next(t for t in range(max(c0, cal["h0"]), 100000)
              if (t - c0) % cal["cpi"] == 0 and (t - cal["h0"]) % pd == 0)
    gap = next(g for g in range(max(cal["w"], cal["hgap"]), 100000)
               if (g - cal["w"]) % cal["cpi"] == 0 and g % pd == 0)
    return c0, t0, gap


def plan(start: int, slots: list[list[tuple[str, str, int]]], cal: dict, cfg: dict) -> tuple[list, list]:
    """(host writes, four programs) for a case."""
    c0, t0, gap = slot_times(cal, cfg)
    pd = cfg["pclk_div"]
    host = []
    writes = [[None] * len(slots) for _ in range(CORES)]
    for i, slot in enumerate(slots):
        for src, op, mask in slot:
            if src == "h":
                host.append(((t0 + i * gap - cal["h0"]) // pd, op, mask))
            else:
                writes[int(src)][i] = (op, mask)
    sleds = [(t0 - c0) // cal["cpi"]] + [(gap - cal["w"]) // cal["cpi"]] * (len(slots) - 1)
    n = phase_words(cal, cfg)
    progs = [core_program(w, sleds, cfg, n) if any(w) else [SPIN] for w in writes]
    return host, progs



def case_id(start: int, slots) -> str:
    return f"{start:06x}/" + "/".join("+".join(f"{s}{o}{m:x}" for s, o, m in slot) for slot in slots)


def parse_id(cid: str) -> tuple[int, list[list[tuple[str, str, int]]]]:
    head, *rest = cid.split("/")
    return int(head, 16), [[(w[0], w[1], int(w[2:], 16)) for w in slot.split("+")] for slot in rest]


def space_cases(name: str, cfg: dict):
    """(start, slots) of a space, in a fixed order."""
    srcs = [SRC[s] for s in cfg["sources"]]
    ops = list(OPS.values())
    if name == "one":   # one slot, 1 to max_writes_per_step distinct writers
        for start in cfg["starts"]:
            for n in range(1, cfg["max_writes_per_step"] + 1):
                masks = cfg["masks"]
                for who in itertools.combinations(srcs, n):
                    for opm in itertools.product(itertools.product(ops, masks), repeat=n):
                        yield start, [[(s, o, m) for s, (o, m) in zip(who, opm)]]
    elif name == "two":  # two slots, one writer each: the order of steps
        for start in cfg["starts"]:
            for a, b in itertools.product(itertools.product(srcs, ops, cfg["masks"]), repeat=2):
                yield start, [[a], [b]]
    else:
        raise ValueError(f"events: unknown space {name}")
