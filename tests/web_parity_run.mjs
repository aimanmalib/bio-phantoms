// Runner for tests/test_web_parity.py: `node web_parity_run.mjs <web dir> <words file>`
// prints one compact JSON report per word (hexadecimal, one per line) from
// <web dir>/bio_check.js, and `--parse <text file>` prints parseInput as JSON.
import { readFileSync, writeSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const [dir, mode, file] = process.argv.length === 5 ? process.argv.slice(2) : [process.argv[2], "--report", process.argv[3]];
const m = await import(pathToFileURL(resolve(dir, "bio_check.js")).href);
const text = readFileSync(file, "utf8");
if (mode === "--parse") {
  process.stdout.write(JSON.stringify(m.parseInput(text)) + "\n");
} else {
  const out = [];
  for (const w of text.split("\n")) if (w) out.push(JSON.stringify(m.report(parseInt(w, 16))));
  const buf = Buffer.from(out.join("\n") + "\n");
  for (let off = 0; off < buf.length;) off += writeSync(1, buf, off);
}
