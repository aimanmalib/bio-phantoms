"""The `errata` predicate of the formal `clean` task, built from the sweep map.

A1-A3 (formal/checker.patch) flag a FIFO read strobe, the quantum halt or the
event wait for a register the decoded word does not read. The sweep map gives
the words where the core does that. This module turns those words into
clauses, each one "a register field at position f1 or f2 holds a register of
group G, in a word of kind K":

  kind K   32-bit word: (opcode [6:0], legal); 16-bit word: (quadrant [1:0],
           funct3 [15:13], legal). `legal` is the spec decoder's verdict.
  field    f1 = [19:15] (16-bit: [11:7]), f2 = [24:20] (16-bit: [6:2]), the two
           fields the core puts on its register read ports (tools/explain.py);
           rd = [11:7] of a 32-bit word that writes no register (FENCE), which
           the core writes anyway (quantum group only). An rd clause is about
           the word that executed (`fb_exec`), as the write comes after the
           next word is decoded.
  group    fifo (x16-x19, per FIFO), quantum (x20), event (x30).

tools/errata_map.py collects the clauses into results/classes.json
["formal_predicate"]; tools/formal.py writes them as the SystemVerilog module
`bio_errata` (`sv_module`), which the checker uses under FORMAL_BIO_ERRATA.
"""
from __future__ import annotations

GROUP_OF_CLASS = {"phantom_fifo": "fifo", "phantom_quantum": "quantum", "phantom_event": "event"}
FIELDS = ("f1", "f2")


def group_regs(ecfg: dict) -> dict[str, set[int]]:
    return {"fifo": set(ecfg["fifo_regs"]), "quantum": {ecfg["quantum_reg"]}, "event": {ecfg["event_reg"]}}


def word_fields(word: int) -> tuple[int, int]:
    if word & 3 == 3:
        return (word >> 15) & 31, (word >> 20) & 31
    return (word >> 7) & 31, (word >> 2) & 31


def kind(word: int, legal: bool) -> dict:
    if word & 3 == 3:
        return {"length": 4, "opcode": word & 0x7F, "legal": legal}
    return {"length": 2, "quadrant": word & 3, "funct3": (word >> 13) & 7, "legal": legal}


def kind_tag(k: dict) -> str:
    base = f"op{k['opcode']:02x}" if k["length"] == 4 else f"c{k['quadrant']}{k['funct3']}"
    return f"{base}_{'l' if k['legal'] else 'u'}"


def label(group: str, field: str, k: dict) -> str:
    return f"{group}_{field}_{kind_tag(k)}"


def candidates(word: int, insn, group: str, ecfg: dict) -> list[str]:
    """Fields of `word` that hold a register of `group` the word does not touch
    (read; for the quantum group also write, as A2 allows a write of x20)."""
    regs = group_regs(ecfg)[group]
    touched = set(insn.reads) | (set(insn.writes) if group == "quantum" else set())
    out = [f for f, v in zip(FIELDS, word_fields(word)) if v in regs and v not in touched]
    rd = (word >> 7) & 31
    if group == "quantum" and word & 3 == 3 and not insn.writes and rd in regs and rd not in touched:
        out.append("rd")
    return out


class Collector:
    """Clauses from the phantom rows of the sweep map.

    A row with one candidate field gives a clause. A row with two (both
    fields hold an untouched register of the group) is ambiguous: it must be
    covered by a clause another row gave, or both fields become clauses.
    """

    def __init__(self, ecfg: dict):
        self.ecfg = ecfg
        self.clauses: dict[str, dict] = {}
        self.ambiguous: list[tuple[str, dict, list[str], int, str]] = []
        self.rows = 0
        self.no_field = 0
        self.held = 0

    def add(self, word: int, insn, class_names: set[str], held=None) -> None:
        """`held` = (word, insn) the core stopped at when that is not W (a jump
        that lands inside the case program): when it has a field of the group,
        the phantom is that word's, not W's."""
        for cls, group in GROUP_OF_CLASS.items():
            if cls not in class_names:
                continue
            self.rows += 1
            w, i = word, insn
            if held and candidates(held[0], held[1], group, self.ecfg):
                w, i = held
                self.held += 1
            k = kind(w, i.legal)
            fs = candidates(w, i, group, self.ecfg)
            if len(fs) == 1:
                self._clause(group, fs[0], k, w, i.name)
            elif fs:
                self.ambiguous.append((group, k, fs, w, i.name))
            else:
                self.no_field += 1

    def _clause(self, group: str, field: str, k: dict, word: int, name: str) -> None:
        c = self.clauses.setdefault(label(group, field, k), {
            "group": group, "field": field, **k, "rows": 0, "names": {}, "example": f"{word:#x}"})
        c["rows"] += 1
        c["names"][name] = c["names"].get(name, 0) + 1

    def result(self) -> dict:
        widened = 0
        for group, k, fs, word, name in self.ambiguous:
            if any(label(group, f, k) in self.clauses for f in fs):
                continue
            widened += 1
            for f in fs:
                self._clause(group, f, k, word, name)
        clauses = []
        for lab in sorted(self.clauses):
            c = dict(self.clauses[lab], label=lab)
            c["names"] = " ".join(n for n, _ in sorted(c["names"].items(), key=lambda kv: (-kv[1], kv[0])))
            clauses.append(c)
        return {"rows": self.rows, "rows_two_fields": len(self.ambiguous), "rows_two_fields_widened": widened,
                "rows_no_field": self.no_field, "rows_held_elsewhere": self.held, "clauses": clauses}


def sv_kind(k: dict, prefix: str = "") -> str:
    legal = f"{prefix}legal" if k["legal"] else f"!{prefix}legal"
    if k["length"] == 4:
        return f"{prefix}len4 && {prefix}op == 7'h{k['opcode']:02x} && {legal}"
    return f"!len4 && quad == 2'd{k['quadrant']} && f3 == 3'd{k['funct3']} && {legal}"


def sv_module(pred: dict, ecfg: dict) -> str:
    """SystemVerilog module `bio_errata`: which strobes the clauses permit for
    the word, and (under FORMAL_BIO_CROSS) one cover per clause that is reached
    only when that clause alone permits a flagged strobe."""
    fifo0 = min(ecfg["fifo_regs"])
    q, e = ecfg["quantum_reg"], ecfg["event_reg"]
    lines = [
        "// Generated by tools/formal.py from results/classes.json [\"formal_predicate\"]",
        "// (tools/formal_predicate.py). Do not edit.",
        "module bio_errata (",
        "  input  logic        en,",
        "  input  logic [31:0] word,",
        "  input  logic        legal,",
        "  input  logic [31:0] exec,",
        "  input  logic        exec_legal,",
        "  input  logic [3:0]  a1_bad,",
        "  input  logic        a2_bad,",
        "  input  logic        a3_bad,",
        "  output logic [3:0]  fifo,",
        "  output logic        quantum,",
        "  output logic        event_wait",
        ");",
        "  wire       len4 = word[1:0] == 2'b11;",
        "  wire [6:0] op   = word[6:0];",
        "  wire [1:0] quad = word[1:0];",
        "  wire [2:0] f3   = word[15:13];",
        "  wire [4:0] f1   = len4 ? word[19:15] : word[11:7];",
        "  wire [4:0] f2   = len4 ? word[24:20] : word[6:2];",
        "  wire       exec_len4 = exec[1:0] == 2'b11;",
        "  wire [6:0] exec_op   = exec[6:0];",
        "  wire [4:0] rd        = exec[11:7];",
        f"  wire [3:0] f1_fifo = (f1 >= 5'd{fifo0} && f1 < 5'd{fifo0 + 4}) ? 4'b1 << (f1 - 5'd{fifo0}) : 4'b0;",
        f"  wire [3:0] f2_fifo = (f2 >= 5'd{fifo0} && f2 < 5'd{fifo0 + 4}) ? 4'b1 << (f2 - 5'd{fifo0}) : 4'b0;",
    ]
    by_group: dict[str, list[str]] = {"fifo": [], "quantum": [], "event": []}
    for c in pred["clauses"]:
        lab, f, g = c["label"], c["field"], c["group"]
        if g == "fifo":
            lines.append(f"  wire [3:0] c_{lab} = ({sv_kind(c)}) ? {f}_fifo : 4'b0;")
        elif f == "rd":
            lines.append(f"  wire c_{lab} = {sv_kind(c, 'exec_')} && rd == 5'd{q};")
        else:
            reg = q if g == "quantum" else e
            lines.append(f"  wire c_{lab} = {sv_kind(c)} && {f} == 5'd{reg};")
        by_group[g].append(f"c_{lab}")
    zero = {"fifo": "4'b0", "quantum": "1'b0", "event": "1'b0"}
    out = {"fifo": "fifo", "quantum": "quantum", "event": "event_wait"}
    for g, names in by_group.items():
        lines.append(f"  assign {out[g]} = {' | '.join(names) or zero[g]};")
    lines.append("`ifdef FORMAL_BIO_CROSS")
    lines.append("  always @* if (en) begin")
    bad = {"fifo": "a1_bad", "quantum": "a2_bad", "event": "a3_bad"}
    for c in pred["clauses"]:
        g, lab = c["group"], c["label"]
        others = [n for n in by_group[g] if n != f"c_{lab}"]
        rest = f" & ~({' | '.join(others)})" if others else ""
        lines.append(f"    fe_{lab}: cover (|({bad[g]} & c_{lab}{rest}));")
    lines += ["  end", "`endif", "endmodule", ""]
    return "\n".join(lines)
