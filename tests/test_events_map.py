"""tools/events_map.py: the event register map is counted from the sweep rows, and is current."""
import csv
import gzip
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import events_map as em  # noqa: E402

ORDER = list(em.ev.PRIORITY)
COLS = ["id", "status", "done", "trap", "arrivals", "class", "detail", "aligned"]


def row(cid: str, status: int, cls: str = "ok", arrivals: str = "", detail: str = "") -> dict:
    return {"id": cid, "status": f"{status:08x}", "done": "1", "trap": "0", "arrivals": arrivals,
            "class": cls, "detail": detail, "aligned": "1"}


class Apply(unittest.TestCase):
    def test_set_clear_and_both(self):
        self.assertEqual(em.apply(0, [("h", "s", 0x3)]), 0x3)
        self.assertEqual(em.apply(0xFFFFFF, [("0", "c", 0x1)]), 0xFFFFFE)
        self.assertEqual(em.apply(0, [("0", "s", 0x1), ("1", "c", 0x1)]), 0)       # keeps its value
        self.assertEqual(em.apply(0xFFFFFF, [("0", "s", 0x1), ("1", "c", 0x1)]), 0xFFFFFF)
        self.assertEqual(em.apply(0, [("h", "s", 0xFF000001)]), 0x1)                 # bits [31:24] not free


class Pairs(unittest.TestCase):
    def test_outcomes_are_read_from_the_status_not_assumed(self):
        rows = [
            row("000000/hs1+0s2", 0x1, "dropped_write"),   # only the host's write
            row("000000/1s1+2s2", 0x2),                    # only the lower one (made up: must show as such)
            row("000000/0s1+3s2", 0x3),                    # both
            row("ffffff/2s1+3s2", 0xFFFFFF),               # every rule gives 0xffffff
            row("000000/0c1+1c2", 0x4),                    # none of the rules
            row("000000/0s1+1c1", 0x0),                    # set and clear: not a pair of the same op
            row("000000/0s1", 0x1),                        # one writer
        ]
        po = em.pair_outcomes(rows, ORDER)
        self.assertEqual(po[("h", "0", "s")]["higher"], 1)
        self.assertEqual(po[("1", "2", "s")]["lower"], 1)
        self.assertEqual(po[("0", "3", "s")]["both"], 1)
        self.assertEqual(po[("2", "3", "s")]["either"], 1)
        self.assertEqual(po[("0", "1", "c")]["other"], 1)
        self.assertEqual(sum(sum(c.values()) for c in po.values()), 5)

    def test_order_of_the_id_does_not_matter(self):
        po = em.pair_outcomes([row("000000/3s2+hs1", 0x1)], ORDER)
        self.assertEqual(dict(po[("h", "3", "s")]), {"higher": 1})


class SetClear(unittest.TestCase):
    def test_kept_and_changed(self):
        rows = [row("000000/0s1+1c1", 0x0), row("ffffff/0s3+1c1", 0xFFFFFF),
                row("ffffff/2s1+3c1", 0xFFFFFE),          # made up: the clear won
                row("000000/0s1+1c2", 0x1)]               # masks do not overlap: left out
        text = em.set_clear_table(rows)
        self.assertIn("| `0x000000` | 1 | 1 | 0 |", text)
        self.assertIn("| `0xffffff` | 2 | 1 | 1 |", text)


class TwoCycles(unittest.TestCase):
    def test_later_write_decides(self):
        rows = [row("000000/0s3/1c1", 0x2), row("ffffff/hc1/2s1", 0xFFFFFF),
                row("000000/0s1/1c1", 0x1),               # made up: the earlier set survived
                row("000000/0s1/1s2", 0x3)]               # no conflict
        self.assertEqual(em.order_counts(rows), (3, 2, 3))


class Render(unittest.TestCase):
    def test_render_and_check_on_a_copy(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel in ("config/events.toml", "tools/templates/events-map.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / rel, root / rel)
            (root / "results").mkdir()
            (root / "docs").mkdir()
            spaces = {
                "one": [row("000000/hs1+0s2", 0x1, "dropped_write", "83:h:s:000001;83:0:s:000002",
                            "core0 set 0x000002 @ 83"), row("000000/0s1+1c1", 0x0, "ok", "83:0:s:000001;83:1:c:000001")],
                "two": [row("000000/0s3/1c1", 0x2, "ok", "83:0:s:000003;147:1:c:000001")],
            }
            for name, rows in spaces.items():
                with gzip.open(root / f"results/events-{name}.csv.gz", "wt", newline="") as f:
                    w = csv.DictWriter(f, COLS)
                    w.writeheader()
                    w.writerows(rows)
            self.assertEqual(em.run(True, root), 1)
            self.assertEqual(em.run(False, root), 0)
            self.assertEqual(em.run(True, root), 0)
            text = (root / "docs/EVENTS-MAP.md").read_text()
            self.assertNotRegex(text, r"\{[a-z_]+\}")
            self.assertIn("3 cases, 0 `mismatch_unexplained`.", text)
            self.assertIn("| `000000/hs1+0s2` | `0x000001` | core0 set 0x000002 @ 83 |", text)
            self.assertIn("1 of 1 cases match the two writes", text)
            self.assertIn("host > core0 > core1 > core2 > core3", text)
            (root / "docs/EVENTS-MAP.md").write_text(text + "edit\n")
            self.assertEqual(em.run(True, root), 1)

    def test_committed_map_is_current(self):
        self.assertEqual(em.run(True), 0)


if __name__ == "__main__":
    unittest.main()
