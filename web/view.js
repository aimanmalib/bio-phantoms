// View model for the browser checker page: turns the output of checkText()
// (bio_check.js) into rows and a summary in the chosen language. No DOM here,
// so tests/test_web_ui.py can run it under node.

/** Text for a phantom mechanism: the language's own title, else the English one from the tables. */
export function mechanismTitle(id, lang, tables) {
  const own = lang.mechanisms && lang.mechanisms[id];
  if (own) return own;
  const m = tables.mechanisms[id];
  return m ? m.title : id;
}

/** Name of a register by number: the language's own name, else the English one from the tables. */
export function registerName(reg, lang, tables) {
  const own = lang.registers && lang.registers[String(reg)];
  if (own) return own;
  const r = tables.registers[String(reg)];
  return r ? r.name : `x${reg}`;
}

/** What the official post-link check does with a word: "reports", "misses" or "none". */
export function officialState(report) {
  if (report.official) return "reports";
  return report.phantoms.length ? "misses" : "none";
}

/** One display row per word. */
export function viewRows(result, lang, tables) {
  return result.rows.map(({ line, report }) => ({
    line,
    word: report.word,
    name: report.legal ? report.name : lang.illegal,
    phantoms: report.phantoms.map((p) => ({
      field: `${p.bits} = ${p.reg}`,
      reg: `x${p.reg}`,
      regName: registerName(p.reg, lang, tables),
      mechanism: mechanismTitle(p.mechanism, lang, tables),
    })),
    official: officialState(report),
  }));
}

/** Counts for the summary line. */
export function summarize(rows) {
  const hit = rows.filter((r) => r.phantoms.length);
  return {
    words: rows.length,
    hit: hit.length,
    reports: hit.filter((r) => r.official === "reports").length,
    misses: hit.filter((r) => r.official === "misses").length,
  };
}

/** Fill {name} slots in a template string. */
export function fill(template, values) {
  return template.replace(/\{(\w+)\}/g, (m, k) => (k in values ? String(values[k]) : m));
}
