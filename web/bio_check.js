// Browser checker for BIO programs: which instruction words act on a BIO register
// the program never named. A port of spec/bio_spec.py (decode, effects) and
// tools/phantom_report.py (phantom fields, the official check); the data comes
// from tables.js, generated from the same Python sources. tests/test_web_parity.py
// runs this file and the Python reference on the same words and requires the same
// output. No dependencies, no network.

import { TABLES as T } from "./tables.js";

const bits = (w, hi, lo) => (w >>> lo) & ((1 << (hi - lo + 1)) - 1);
const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, String(key));
const sorted = (xs) => [...new Set(xs)].sort((a, b) => a - b);

// --- 32-bit decoding (spec/bio_spec.py _decode32) ---------------------------
function decode32(w, cfg) {
  const D = T.decode;
  const op = bits(w, 6, 0), rd = bits(w, 11, 7), f3 = bits(w, 14, 12);
  const rs1 = bits(w, 19, 15), rs2 = bits(w, 24, 20), f7 = bits(w, 31, 25);
  if (op === 0x37) return ["lui", [], [rd]];
  if (op === 0x17) return ["auipc", [], [rd]];
  if (op === 0x6f) return ["jal", [], [rd]];
  if (op === 0x67 && f3 === 0) return ["jalr", [rs1], [rd]];
  if (op === 0x63 && has(D.branch, f3)) return [D.branch[f3], [rs1, rs2], []];
  if (op === 0x03 && has(D.load, f3)) return [D.load[f3], [rs1], [rd]];
  if (op === 0x23 && has(D.store, f3)) return [D.store[f3], [rs1, rs2], []];
  if (op === 0x13) {
    const name = D.op_imm[f3] || D.shift_imm[`${f3},${f7}`];
    return name ? [name, [rs1], [rd]] : null;
  }
  if (op === 0x33) {
    let name = D.op[`${f3},${f7}`];
    if (f7 === D.muldiv_f7) name = (cfg.mul ? D.mul[f3] : undefined) || (cfg.div ? D.div[f3] : undefined);
    return name ? [name, [rs1, rs2], [rd]] : null;
  }
  if (op === 0x0f && f3 === 0) return ["fence", [], []];
  if (op === 0x73) {
    if (w === D.ecall_word) return ["ecall", [], []];
    if (w === D.ebreak_word) return ["ebreak", [], []];
    const csr = bits(w, 31, 20);
    const names = cfg.counters64 ? { ...D.counter_csrs, ...D.counter_csrs_h } : D.counter_csrs;
    if (cfg.counters && D.csr_read_funct3.includes(f3) && rs1 === 0 && has(names, csr)) return [names[csr], [], [rd]];
  }
  return null;
}

// --- 16-bit decoding (spec/bio_spec.py _decode16; RV32C, no F/D) ------------
function decode16(h) {
  const quad = h & 3, f3 = bits(h, 15, 13), b12 = bits(h, 12, 12);
  const rHi = bits(h, 11, 7), rLo = bits(h, 6, 2);
  const rpHi = 8 + bits(h, 9, 7), rpLo = 8 + bits(h, 4, 2);
  if (quad === 0) {
    if (f3 === 0) return bits(h, 12, 5) ? ["c.addi4spn", [2], [rpLo]] : null;
    if (f3 === 2) return ["c.lw", [rpHi], [rpLo]];
    if (f3 === 6) return ["c.sw", [rpHi, rpLo], []];
    return null;
  }
  if (quad === 1) {
    if (f3 === 0) return rHi === 0 ? ["c.nop", [], []] : ["c.addi", [rHi], [rHi]];
    if (f3 === 1) return ["c.jal", [], [1]];
    if (f3 === 2) return ["c.li", [], [rHi]];
    if (f3 === 3) {
      if (!(b12 || rLo)) return null;
      return rHi === 2 ? ["c.addi16sp", [2], [2]] : ["c.lui", [], [rHi]];
    }
    if (f3 === 4) {
      const f2 = bits(h, 11, 10);
      if (f2 === 0 || f2 === 1) return b12 ? null : [f2 === 0 ? "c.srli" : "c.srai", [rpHi], [rpHi]];
      if (f2 === 2) return ["c.andi", [rpHi], [rpHi]];
      if (b12) return null;
      return [["c.sub", "c.xor", "c.or", "c.and"][bits(h, 6, 5)], [rpHi, rpLo], [rpHi]];
    }
    if (f3 === 5) return ["c.j", [], []];
    return [f3 === 6 ? "c.beqz" : "c.bnez", [rpHi], []];
  }
  if (quad === 2) {
    if (f3 === 0) return b12 ? null : ["c.slli", [rHi], [rHi]];
    if (f3 === 2) return rHi ? ["c.lwsp", [2], [rHi]] : null;
    if (f3 === 4) {
      if (!b12) {
        if (rLo) return ["c.mv", [rLo], [rHi]];
        return rHi ? ["c.jr", [rHi], []] : null;
      }
      if (rLo) return ["c.add", [rHi, rLo], [rHi]];
      return rHi ? ["c.jalr", [rHi], [1]] : ["c.ebreak", [], []];
    }
    if (f3 === 6) return ["c.swsp", [2, rLo], []];
  }
  return null;
}

/** Decode one word: {word, length, name, legal, reads, writes}; x0 never listed. */
export function decode(word) {
  const cfg = T.config;
  let w, length, found;
  if ((word & 3) !== 3) {
    w = word & 0xffff; length = 2;
    found = cfg.compressed ? decode16(w) : null;
  } else {
    w = word >>> 0; length = 4;
    found = decode32(w, cfg);
  }
  if (found && [...found[1], ...found[2]].some((r) => r >= cfg.regs)) found = null;
  if (!found) return { word: w, length, name: "illegal", legal: false, reads: [], writes: [] };
  return { word: w, length, name: found[0], legal: true,
           reads: sorted(found[1].filter((r) => r)), writes: sorted(found[2].filter((r) => r)) };
}

/** Side effects the BIO register table permits (event mask and events 0). */
export function effects(insn, ctx = { eventMask: 0, events: 0 }) {
  const none = { trap: false, pops: [], pushes: [], quantum_halt: false, event_wait: false,
                 io_writes: [], undefined_reads: [], ignored_writes: [] };
  if (!insn.legal || T.trapping.includes(insn.name)) return { ...none, trap: true };
  const R = T.registers, q = T.quantum_reg;
  const x20Read = insn.reads.includes(q) && T.x20_read_halts;
  return {
    trap: false,
    pops: sorted(insn.reads.filter((r) => has(T.fifo_regs, r)).map((r) => T.fifo_regs[r])),
    pushes: sorted(insn.writes.filter((r) => has(T.fifo_regs, r)).map((r) => T.fifo_regs[r])),
    quantum_halt: insn.writes.includes(q) || x20Read,
    event_wait: insn.reads.includes(T.event_wait_reg) && (ctx.eventMask & ctx.events) === 0,
    io_writes: sorted(insn.writes.filter((r) => T.io_write_regs.includes(r))),
    undefined_reads: sorted(insn.reads.filter((r) => has(R, r) && !R[r].readable && !(r === q && x20Read))),
    ignored_writes: sorted(insn.writes.filter((r) => has(R, r) && !R[r].writable)),
  };
}

/** Register fields the core reads: [f1, f2] ([19:15], [24:20] or [11:7], [6:2]). */
export function fields(word, length) {
  return length === 4 ? [bits(word, 19, 15), bits(word, 24, 20)] : [bits(word, 11, 7), bits(word, 6, 2)];
}

/** True when the official post-link check reports the word (it skips 16-bit words). */
export function official(word, length) {
  const o = T.official;
  if (length !== 4) return false;
  const op = word & 0x7f;
  return (o.bug1_opcodes.includes(op) && o.bug1_rs1.includes(bits(word, 19, 15)))
      || (o.bug2_opcodes.includes(op) && bits(word, 24, 20) === o.bug2_rs2);
}

/** Fields holding 16-19, 20 or 30 that the instruction does not read (FENCE: also rd). */
export function phantoms(insn) {
  const out = [];
  const add = (field, reg, group, mechanism) => out.push({
    field, bits: T.bits[insn.length][field], reg, reg_name: T.registers[reg].name, group, mechanism });
  fields(insn.word, insn.length).forEach((reg, i) => {
    for (const [group, regs] of Object.entries(T.groups)) {
      const touched = group === "quantum" ? [...insn.reads, ...insn.writes] : insn.reads;
      if (regs.includes(reg) && !touched.includes(reg)) add(i ? "f2" : "f1", reg, group, T.field_mechanism[group]);
    }
  });
  const rd = bits(insn.word, 11, 7);
  if (insn.length === 4 && T.rd_writers.includes(insn.name)) {
    for (const group of ["fifo", "quantum"]) if (T.groups[group].includes(rd)) add("rd", rd, group, T.rd_mechanism);
  }
  return out;
}

const hex = (w, length) => "0x" + w.toString(16).padStart(length === 4 ? 8 : 4, "0");

/** Everything about one word, in the key order of tools/phantom_report.py. */
export function report(word) {
  const insn = decode(word);
  return {
    word: hex(insn.word, insn.length), length: insn.length, name: insn.name, legal: insn.legal,
    reads: insn.reads, writes: insn.writes, effects: effects(insn), phantoms: phantoms(insn),
    official: official(insn.word, insn.length),
  };
}

/** Reports for a list of words. */
export function phantomReport(words) {
  return words.map(report);
}

// --- Input ------------------------------------------------------------------
const OBJDUMP = /^\s*[0-9a-f]+:\s+([0-9a-f]{8}|[0-9a-f]{4}|(?:[0-9a-f]{2} ){1,3}[0-9a-f]{2})(?=\s|$)/i;
const HEX = /^(0x)?([0-9a-f]{1,8})$/i;

function objdumpWord(raw) {
  if (!raw.includes(" ")) return parseInt(raw, 16);
  const bytes = raw.split(" ").map((b) => parseInt(b, 16));   // llvm-objdump: bytes, little endian
  const n = (bytes[0] & 3) === 3 ? 4 : 2;
  if (bytes.length < n) return null;
  return bytes.slice(0, n).reduce((acc, b, i) => acc + b * 2 ** (8 * i), 0);
}

/**
 * Words from pasted text: hexadecimal words (one or more per line, with or
 * without 0x, separated by spaces or commas) or `objdump -d` lines (the word
 * column is used, the mnemonic is ignored). Returns {words: [{line, word}],
 * skipped: [{line, text}]}; blank lines and comments (# or //) are dropped.
 */
export function parseInput(text) {
  const words = [], skipped = [];
  text.split(/\r?\n/).forEach((src, i) => {
    const line = i + 1;
    const m = OBJDUMP.exec(src);
    if (m) {
      const w = objdumpWord(m[1]);
      if (w === null) skipped.push({ line, text: src }); else words.push({ line, word: w });
      return;
    }
    const body = src.replace(/(#|\/\/).*$/, "").trim();
    if (!body) return;
    const tokens = body.split(/[\s,;]+/).filter(Boolean);
    if (!tokens.every((t) => HEX.test(t))) { skipped.push({ line, text: src }); return; }
    for (const t of tokens) words.push({ line, word: parseInt(HEX.exec(t)[2], 16) });
  });
  return { words, skipped };
}

/** Parse pasted text and report each word: {rows: [{line, report}], skipped}. */
export function checkText(text) {
  const { words, skipped } = parseInput(text);
  return { rows: words.map(({ line, word }) => ({ line, report: report(word) })), skipped };
}

export { TABLES } from "./tables.js";
