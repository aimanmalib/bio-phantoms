"""tools/live_demo.py: the live-demo steps, their checks and their time budget (make live-demo)."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import live_demo  # noqa: E402

# The shape of demo/stuck/RESULTS.md, with its own values.
RESULTS = """# Demo results

| Build | bio-sim tools | `LED_PINS` | Post-link check | U-type words with a phantom rs1 field | Pin watched | First rise (cycle) | Cycle limit |
|---|---|---|---|---|---|---|---|
| stuck | unchanged | `0x00FF0000` | PASS | `0x000a: lui x11,0xff0` (field 30, event (H2)) | `gpio_out[16]` | none | 5000 |
| control | unchanged | `0x00F00000` | PASS | none | `gpio_out[20]` | 40 | 5000 |
| patched | patched | `0x00FF0000` | PASS | none | `gpio_out[16]` | 80 | 5000 |

## Listing of the `stuck` build (`stuck.dis`, register names from bio-sim)

```text
   a:	00ff05b7          	lui	x11,0xff0
```
"""

BOARD = """kit - read me first

Steps
  1. Plug it in.

  2. Run it.
Next
  not this
"""

CONFIG = """budget_s = {budget}
log = "out/rehearsal.log"
pause_prompt = "next"
[wave]
results = "RESULTS.md"
builds = ["control", "patched", "stuck"]
cycles = 160
width = 16
low = "_"
high = "#"
[[step]]
id = "first"
title = "a command"
run = ["{py}", "-c", "print('hello')"]
[[step]]
id = "wave"
title = "pins"
show = "wave"
[[step]]
id = "board"
title = "kit"
show = "board"
file = "BOARD.txt"
section = "Steps"
lines = 5
results = "results"
[[step]]
id = "last"
title = "exit code"
run = ["{py}", "-c", "import sys; sys.exit({rc})"]
"""


def fixture(tmp: Path, budget=60, rc=0) -> Path:
    (tmp / "config").mkdir()
    (tmp / "config/live_demo.toml").write_text(CONFIG.format(budget=budget, rc=rc, py=sys.executable))
    (tmp / "RESULTS.md").write_text(RESULTS)
    (tmp / "BOARD.txt").write_text(BOARD)
    return tmp


class Pieces(unittest.TestCase):
    def test_wave_draws_each_build_from_the_results(self):
        rows = live_demo.wave(RESULTS, {"builds": ["control", "patched", "stuck"], "cycles": 160,
                                        "width": 16, "low": "_", "high": "#"})
        self.assertEqual(rows[0].split()[2], "____" + "#" * 12)   # 40 of 160 cycles = 4 of 16
        self.assertTrue(rows[0].endswith("rises at cycle 40"))
        self.assertEqual(rows[1].split()[2], "________" + "#" * 8)
        self.assertEqual(rows[2].split()[2], "_" * 16)
        self.assertTrue(rows[2].endswith("no rise in 5,000 cycles"))

    def test_section_stops_at_the_next_heading(self):
        self.assertEqual(live_demo.section(BOARD, "Steps", 9), ["  1. Plug it in.", "  2. Run it."])
        self.assertEqual(live_demo.section(BOARD, "Steps", 1), ["  1. Plug it in."])

    def test_board_names_result_files_or_says_there_are_none(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = fixture(Path(d))
            step = {"file": "BOARD.txt", "section": "Steps", "lines": 5, "results": "results"}
            self.assertIn("has not run on a board", live_demo.board(tmp, step)[-1])
            (tmp / "results").mkdir()
            (tmp / "results/own.json").write_text("{}")
            self.assertEqual(live_demo.board(tmp, step)[-1], "board result: results/own.json")

    def test_config_rejects_a_step_with_both_or_neither(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = fixture(Path(d))
            p = tmp / "config/live_demo.toml"
            p.write_text(p.read_text().replace('show = "wave"', 'show = "wave"\nrun = ["true"]'))
            with self.assertRaises(ValueError):
                live_demo.load_config(tmp)


class Run(unittest.TestCase):
    def run_demo(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            tmp = fixture(Path(d), **kw)
            cfg = live_demo.load_config(tmp)
            with open(tmp / "out.txt", "w+") as out:
                done, total = live_demo.run_steps(tmp, cfg, out=out)
                out.seek(0)
                text = out.read()
            return cfg, done, total, text

    def test_every_step_runs_in_order(self):
        cfg, done, total, text = self.run_demo()
        self.assertEqual([d["id"] for d in done], ["first", "wave", "board", "last"])
        self.assertTrue(all(d["ok"] for d in done))
        self.assertIn("hello", text)
        self.assertIn("rises at cycle 80", text)
        lines, ok = live_demo.report(done, total, cfg["budget_s"], len(cfg["step"]))
        self.assertTrue(ok)
        self.assertRegex(lines[-1], r"^live demo: 4 of 4 steps ok, [0-9.]+ s of a 60 s budget$")

    def test_a_failing_step_stops_the_run(self):
        cfg, done, total, _ = self.run_demo(rc=2)
        self.assertFalse(done[-1]["ok"])
        self.assertFalse(live_demo.report(done, total, cfg["budget_s"], len(cfg["step"]))[1])

    def test_over_budget_fails(self):
        done = [{"id": "a", "ok": True, "s": 5.0}]
        lines, ok = live_demo.report(done, 5.0, 4, 1)
        self.assertFalse(ok)
        self.assertTrue(lines[-1].endswith("(OVER)"))


class Repository(unittest.TestCase):
    def test_the_talk_has_a_section_for_every_step(self):
        cfg = live_demo.load_config(ROOT)
        talk = (ROOT / "docs/LIVE-DEMO.md").read_text()
        heads = re.findall(r"^### .*`([a-z]+)`", talk, flags=re.M)
        self.assertEqual(heads, [s["id"] for s in cfg["step"]])

    def test_the_repository_steps_read_real_files(self):
        cfg = live_demo.load_config(ROOT)
        for step in cfg["step"]:
            if step.get("show") in ("excerpt", "wave", "board"):
                self.assertTrue(live_demo.show(ROOT, cfg, step), step["id"])
            if "run" in step and step["run"][0] == "make":
                self.assertRegex((ROOT / "Makefile").read_text(), rf"(?m)^{step['run'][-1]}:")


if __name__ == "__main__":
    unittest.main()
