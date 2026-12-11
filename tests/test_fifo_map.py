"""tools/fifo_map.py: the FIFO map is counted from the sweep rows' traces, and is current."""
import csv
import gzip
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fifo_map as fm  # noqa: E402

COLS = ["id", "level", "drain", "hostreads", "done", "trap", "trace", "class", "detail", "aligned"]


def row(cid: str, trace: str, cls: str = "ok", level: int = 1, detail: str = "", aligned: str = "1") -> dict:
    return {"id": cid, "level": str(level), "drain": "", "hostreads": "", "done": "1", "trap": "0",
            "trace": trace, "class": cls, "detail": detail, "aligned": aligned}


# Shapes copied from results/fifo-one.csv.gz.
LOST = row("f0/L0/hp+0p", "626:hp=b000000f/0p=b0000000/W=b000000f", "lost_write", detail="lost_write@626")
LATE = row("f0/L0/hp+0q", "642:hp=b000000f/0qs/W=b000000f;643:0qs;644:0q=b000000f/D", "late_read", 0,
           "late_read@643")
NINTH = row("f0/L8/hp", "-142:hp=50000007/W=50000007;50:hp=b000000f/W=b000000f", "ninth_entry", 9,
            "ninth_entry@50")
# Made up: the lower-priority core's value stored. The table must show it, not assume the order.
LOWER = row("f0/L0/1p+2p", "623:1p=b0000001/2p=b0000002/W=b0000002", "lost_write")
HALT = row("f0/L8/hp/0p", "-142:hp=50000007/W=50000007;50:hp=b000000f/W=b000000f;611*9:0ps=b0000100",
           "ninth_entry", 9)


class Counting(unittest.TestCase):
    def test_contested_reads_the_stored_value(self):
        c = fm.contested([LOST, LOWER, LATE])
        self.assertEqual(dict(c[("h", "0")]), {"h": 1})
        self.assertEqual(dict(c[("1", "2")]), {"2": 1})
        self.assertEqual(len(c), 2)                      # one write in LATE: not contested
        text = fm.contested_table([LOST, LOWER])
        self.assertIn("| host, core0 | 1 | 1 | 0 |", text)
        self.assertIn("| core1, core2 | 1 | 0 | 1 |", text)

    def test_writes_by_writer(self):
        w = fm.writes({"one": [LOST, NINTH], "two": [HALT]})
        self.assertEqual(dict(w["h"]), {"writes": 3, "stored": 3})   # start values (cycle < 0) left out
        self.assertEqual(dict(w["0"]), {"writes": 2, "gone": 1, "halted": 1})

    def test_read_delay_from_the_stored_cycle(self):
        self.assertEqual(dict(fm.read_delays({"one": [LATE, LOST]})), {2: 1})
        self.assertEqual(fm.span(fm.read_delays({"one": [LATE]})), "2")

    def test_rule_counts_split_combined_classes(self):
        rows = [LOST, row("x", "", "late_read+lost_write"), LATE, row("y", "", "ok")]
        text = fm.spaces_table({"one": rows, "two": []})
        self.assertIn("| `one` | 4 | 4 | 1 | 2 | 2 | 0 | 0 |", text)


class Render(unittest.TestCase):
    def test_render_and_check_on_a_copy(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel in ("config/fifo.toml", "tools/templates/fifo-map.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / rel, root / rel)
            (root / "results").mkdir()
            (root / "docs").mkdir()
            for name, rows in {"one": [LOST, LATE, NINTH], "two": [HALT]}.items():
                with gzip.open(root / f"results/fifo-{name}.csv.gz", "wt", newline="") as f:
                    w = csv.DictWriter(f, COLS)
                    w.writeheader()
                    w.writerows(rows)
            self.assertEqual(fm.run(True, root), 1)
            self.assertEqual(fm.run(False, root), 0)
            self.assertEqual(fm.run(True, root), 0)
            text = (root / "docs/FIFO-MAP.md").read_text()
            self.assertNotRegex(text, r"\{[a-z_]+\}")
            self.assertIn("4 cases, 0 `mismatch_unexplained`.", text)
            self.assertIn("1 core writes were gone and 2 cases ended", text)
            self.assertIn("returns the value 2 aclk cycles", text)
            self.assertIn("| `lost_write` | `f0/L0/hp+0p` | 1 | lost_write@626 |", text)
            self.assertIn("host > core0 > core1 > core2 > core3", text)
            (root / "docs/FIFO-MAP.md").write_text(text + "edit\n")
            self.assertEqual(fm.run(True, root), 1)

    def test_committed_map_is_current(self):
        self.assertEqual(fm.run(True), 0)


if __name__ == "__main__":
    unittest.main()
