#!/usr/bin/env python3
"""What one instruction word does on the BIO core, as the browser checker reports it.

This is the reference for web/bio_check.js: tests/test_web_parity.py runs both
on the same words and requires the same output, word for word.

    report(word) -> dict
        the decoding and permitted effects from spec/bio_spec.py, the phantom
        register fields (a field of 16-19, 20 or 30 that the instruction does
        not read, so the core acts on a register the program never named), and
        whether the official post-link check reports the word.

Fields, as the core puts them on its register read ports (tools/explain.py):
f1 = [19:15], f2 = [24:20] of a 32-bit word; [11:7], [6:2] of a 16-bit word.
A FENCE also writes its rd field [11:7] (mechanism `rd_write`). The rules and
register groups come from config/errata.toml; nothing is repeated here.

    python3 tools/phantom_report.py 0x00ff05b7 ...    one JSON line per word
"""
from __future__ import annotations

import json
import sys
import tomllib
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
from bio_spec import REGISTERS, Ctx, decode, effects  # noqa: E402

# Register group of a phantom field -> mechanism id in config/errata.toml.
FIELD_MECHANISM = {"fifo": "fifo_field", "quantum": "quantum_field", "event": "event_field"}
RD_MECHANISM = "rd_write"
RD_WRITERS = ("fence",)          # words with an rd field the core writes though the ISA writes none
BITS = {4: {"f1": "[19:15]", "f2": "[24:20]", "rd": "[11:7]"}, 2: {"f1": "[11:7]", "f2": "[6:2]"}}


@lru_cache(maxsize=1)
def errata() -> dict:
    return tomllib.loads((ROOT / "config/errata.toml").read_text())


def groups(ecfg: dict) -> dict[str, list[int]]:
    return {"fifo": list(ecfg["fifo_regs"]), "quantum": [ecfg["quantum_reg"]], "event": [ecfg["event_reg"]]}


def fields(word: int, length: int) -> tuple[int, int]:
    if length == 4:
        return (word >> 15) & 31, (word >> 20) & 31
    return (word >> 7) & 31, (word >> 2) & 31


def official(word: int, length: int, ecfg: dict) -> bool:
    """True when the official post-link check reports the word (it skips 16-bit words)."""
    o = ecfg["official"]
    if length != 4:
        return False
    op = word & 0x7F
    return ((op in o["bug1_opcodes"] and (word >> 15) & 31 in o["bug1_rs1"])
            or (op in o["bug2_opcodes"] and (word >> 20) & 31 == o["bug2_rs2"]))


def phantoms(word: int, insn, ecfg: dict) -> list[dict]:
    out = []

    def add(field: str, reg: int, group: str, mechanism: str) -> None:
        out.append({"field": field, "bits": BITS[insn.length][field], "reg": reg,
                    "reg_name": REGISTERS[reg][0], "group": group, "mechanism": mechanism})

    for field, reg in zip(("f1", "f2"), fields(insn.word, insn.length)):
        for group, regs in groups(ecfg).items():
            # A write of x20 is the documented halt, so the quantum group also skips written registers.
            touched = insn.reads | (insn.writes if group == "quantum" else frozenset())
            if reg in regs and reg not in touched:
                add(field, reg, group, FIELD_MECHANISM[group])
    rd = (insn.word >> 7) & 31
    if insn.length == 4 and insn.name in RD_WRITERS:
        for group in ("fifo", "quantum"):
            if rd in groups(ecfg)[group]:
                add("rd", rd, group, RD_MECHANISM)
    return out


def report(word: int) -> dict:
    ecfg = errata()
    insn = decode(word)
    eff = effects(insn, Ctx())
    return {
        "word": f"{insn.word:#010x}" if insn.length == 4 else f"{insn.word:#06x}",
        "length": insn.length, "name": insn.name, "legal": insn.legal,
        "reads": sorted(insn.reads), "writes": sorted(insn.writes),
        "effects": {"trap": eff.trap, "pops": sorted(eff.pops), "pushes": sorted(eff.pushes),
                    "quantum_halt": eff.quantum_halt, "event_wait": eff.event_wait,
                    "io_writes": sorted(eff.io_writes), "undefined_reads": sorted(eff.undefined_reads),
                    "ignored_writes": sorted(eff.ignored_writes)},
        "phantoms": phantoms(word, insn, ecfg),
        "official": official(insn.word, insn.length, ecfg),
    }


def line(word: int) -> str:
    """One report as compact JSON, the form the parity test compares."""
    return json.dumps(report(word), separators=(",", ":"))


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(line(int(arg, 16)))
