"""The browser checker (web/bio_check.js) and its Python reference
(tools/phantom_report.py over spec/bio_spec.py) give the same report, word for word.

Corpus: every distinct word of the sweep files (results/sweep-*.csv.gz), the
example words of docs/ERRATA-MAP.md, the demo word, and RANDOM_WORDS random
32-bit words from a fixed seed. node runs the JavaScript; without node the test
fails, it is not skipped. Also: web/tables.js is what tools/web_tables.py
writes, a changed table line makes the reports differ, and the input parser
reads hexadecimal words and both objdump layouts.
"""
from __future__ import annotations

import gzip
import itertools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import phantom_report  # noqa: E402
import web_tables  # noqa: E402

RUNNER = REPO / "tests" / "web_parity_run.mjs"
WEB = REPO / "web"
SEED = 20261211
RANDOM_WORDS = 10_000
DEMO_WORD = 0x00FF05B7          # lui x11,0xff0, from LED_PINS = 0x00FF0000 (demo/stuck)
CHUNK = 20_000


def node() -> str:
    path = shutil.which("node")
    if not path:
        raise AssertionError("node is required for the browser checker parity test (it is not skipped)")
    return path


def sweep_words() -> list[int]:
    words: set[int] = set()
    for f in sorted((REPO / "results").glob("sweep-*.csv.gz")):
        with gzip.open(f, "rt") as fh:
            header = fh.readline().rstrip("\n").split(",")
            col = header.index("word")
            for row in fh:
                words.add(int(row.split(",")[col], 16))
    return sorted(words)


def corpus() -> list[int]:
    examples = {int(h, 16) for h in re.findall(r"`(0x[0-9a-f]+)`", (REPO / "docs/ERRATA-MAP.md").read_text())}
    rng = random.Random(SEED)
    extra = examples | {DEMO_WORD} | {rng.getrandbits(32) for _ in range(RANDOM_WORDS)}
    return sorted(set(sweep_words()) | extra)


def run_js(web: Path, words: list[int], out: Path) -> None:
    src = out.with_suffix(".in")
    src.write_text("".join(f"{w:x}\n" for w in words))
    with out.open("w") as fh:
        subprocess.run([node(), str(RUNNER), str(web), str(src)], stdout=fh, check=True, timeout=600)


def py_lines(chunk: list[int]) -> list[str]:
    return [phantom_report.line(w) for w in chunk]


def compare(words: list[int], js_out: Path, limit: int = 5) -> tuple[int, list[str]]:
    """Number of differing words and the first few, Python computed in parallel chunks."""
    chunks = [words[i:i + CHUNK] for i in range(0, len(words), CHUNK)]
    diffs, shown = 0, []
    workers = max(1, min(4, os.cpu_count() or 1))
    with js_out.open() as js, ProcessPoolExecutor(workers) as pool:
        for chunk, lines in zip(chunks, pool.map(py_lines, chunks)):
            for w, py in zip(chunk, lines):
                got = js.readline().rstrip("\n")
                if got != py:
                    diffs += 1
                    if len(shown) < limit:
                        shown.append(f"{w:#x}\n  py {py}\n  js {got}")
        if js.readline():
            diffs += 1
            shown.append("the JavaScript printed more lines than there are words")
    return diffs, shown


class WebParity(unittest.TestCase):
    def test_tables_are_generated(self):
        self.assertEqual((WEB / "tables.js").read_text(), web_tables.render(), "web/tables.js is stale: make web")

    def test_same_report_for_every_word(self):
        words = corpus()
        self.assertGreater(len(words), 1_000_000)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "js.jsonl"
            run_js(WEB, words, out)
            diffs, shown = compare(words, out)
        self.assertEqual(diffs, 0, f"{diffs} of {len(words)} words differ:\n" + "\n".join(shown))

    def test_a_changed_table_line_is_caught(self):
        """Sabotage one line of the generated tables (x30 no longer readable): the reports differ."""
        words = sorted({DEMO_WORD, 0x000F2503, 0x00F00533})   # lui x11,0xff0 · lw x10,0(x30) · add x10,x0,x15
        with tempfile.TemporaryDirectory() as tmp:
            web = Path(tmp) / "web"
            shutil.copytree(WEB, web)
            text = (web / "tables.js").read_text()
            bad, n = re.subn(r'("halt to event",\n\s*"readable": )true', r"\1false", text)
            self.assertEqual(n, 1, "the sabotaged line was not found in web/tables.js")
            (web / "tables.js").write_text(bad)
            out = Path(tmp) / "js.jsonl"
            run_js(web, words, out)
            diffs, _ = compare(words, out)
        self.assertGreater(diffs, 0)

    def test_parse_hex_and_objdump(self):
        text = "\n".join([
            "0x00ff05b7",                                   # 1 hexadecimal with 0x
            "00ff05b7, 0x852  # two words",                 # 2 two words, comment
            "",                                             # 3 blank: dropped
            "00000000 <main>:",                             # 4 label: skipped
            "   0:\t00ff05b7          \tlui\ta1,0xff0",     # 5 GNU objdump, 32-bit
            "   4:\t0852                \tslli\ta6,a6,0x14",  # 6 GNU objdump, 16-bit
            "       8: b7 05 ff 00   lui a1, 4080",         # 7 llvm-objdump bytes, 32-bit
            "       c: 52 08         slli a6, a6, 20",      # 8 llvm-objdump bytes, 16-bit
            "// note",                                      # 9 comment: dropped
            "lui x11, 0xff0",                               # 10 assembly text: skipped
        ])
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.txt"
            src.write_text(text)
            out = subprocess.run([node(), str(RUNNER), str(WEB), "--parse", str(src)],
                                 capture_output=True, text=True, check=True, timeout=60).stdout
        got = json.loads(out)
        self.assertEqual([(w["line"], w["word"]) for w in got["words"]],
                         [(1, 0xFF05B7), (2, 0xFF05B7), (2, 0x852), (5, 0xFF05B7), (6, 0x852),
                          (7, 0xFF05B7), (8, 0x852)])
        self.assertEqual([s["line"] for s in got["skipped"]], [4, 10])

    def test_demo_word_reports_field_30(self):
        r = phantom_report.report(DEMO_WORD)
        self.assertEqual((r["name"], r["official"]), ("lui", False))
        self.assertEqual([(p["field"], p["reg"], p["mechanism"]) for p in r["phantoms"]],
                         [("f1", 30, "event_field")])


if __name__ == "__main__":
    unittest.main()
