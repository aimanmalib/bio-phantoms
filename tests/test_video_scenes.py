"""The recorded scenes of the narrated video beyond the opening one (config/video_clip.toml,
ADR 0035): each clip fills its film scene, sits in the page as a timed top-level video, and
its recording shows what the repository says."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check_bin  # noqa: E402
import video  # noqa: E402

CFG = video.load(ROOT / "config" / "video_clip.toml")
FILM = json.loads((ROOT / "video" / "filem.json").read_text(encoding="utf-8"))["teks"]
TMPL = (ROOT / "video" / "index.tmpl").read_text(encoding="utf-8")


def cast_text(scene: str) -> str:
    """Everything the recording printed, ANSI colours dropped."""
    text = (ROOT / CFG["cast_dir"] / f"{scene}.cast").read_text()
    out = "".join(json.loads(x)[2] for x in text.splitlines()[1:] if x.strip())
    return re.sub(r"\x1b\[[0-9;]*m", "", out).replace("\r", "")


def div_depth(text: str) -> int:
    return len(re.findall(r"<div\b", text)) - len(re.findall(r"</div>", text))


def scene(scene_id: str) -> dict:
    return next(s for s in CFG["scene"] if s["id"] == scene_id)


class Clips(unittest.TestCase):
    def test_every_clip_fills_its_film_scene(self):
        self.assertGreaterEqual(len(video.clips(CFG)), 5)
        for c in video.clips(CFG):
            with self.subTest(c["scene"]):
                self.assertGreaterEqual(c["seconds"], float(FILM[f"d_{c['film_scene']}"]))

    def test_every_clip_is_a_timed_top_level_video_of_its_scene(self):
        for c in video.clips(CFG):
            with self.subTest(c["scene"]):
                src = "assets/" + Path(c["video"]).name
                m = re.search(rf'<video [^>]*src="{re.escape(src)}"[^>]*>', TMPL)
                self.assertIsNotNone(m, src)
                fs = c["film_scene"]
                start = "0" if fs == "s1" else f"{{{{t_{fs}}}}}"
                for attr in (f'data-start="{start}"', f'data-duration="{{{{d_{fs}}}}}"', "muted"):
                    self.assertIn(attr, m.group(0))
                self.assertEqual(div_depth(TMPL[:m.start()]), div_depth(TMPL[:TMPL.index('<div id="s1"')]),
                                 "the video sits at the level of the scenes, not inside a timed scene")

    def test_recordings_exist_without_host_paths_and_start_with_their_command(self):
        patterns = video.forbidden_patterns(ROOT)
        for c in video.clips(CFG):
            with self.subTest(c["scene"]):
                raw = (ROOT / CFG["cast_dir"] / f"{c['scene']}.cast").read_text()
                self.assertEqual(video.cast_problems(raw, patterns), [])
                self.assertIn(scene(c["scene"])["commands"][0], cast_text(c["scene"]).splitlines()[0])


class Recorded(unittest.TestCase):
    def test_map_scroll_shows_the_case_count_of_the_film(self):
        self.assertIn(f"{FILM['n_cases']} cases, 0 `mismatch_unexplained`", cast_text("errata-map"))

    def test_postlink_official_passes_and_patched_reports_the_word(self):
        out = cast_text("postlink")
        word = FILM["word_hex"]
        self.assertRegex(out, r"official check \(bio-sim [0-9a-f]{7}\): PASS")
        self.assertRegex(out, rf"patched check \({FILM['n_patches']} patches\): FAIL 0x[0-9a-f]{{4}}=0x{word} ")
        self.assertRegex(out, r"\s+".join(map(re.escape, FILM["patched_asm"].split())))

    def test_repro_recording_matches_the_film(self):
        n = FILM["repro_cases"]
        self.assertRegex(cast_text("repro"), rf"{n} cases, {n} match")

    def test_board_recording_says_fake_console_and_scores(self):
        out = cast_text("fake-board")
        self.assertIn("not a board", out.splitlines()[1] + out.splitlines()[2])
        self.assertRegex(out, r"Score: (\d+) of \1 readings match the RTL")


class Tools(unittest.TestCase):
    def test_scroll_cuts_table_columns_and_width(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.md"
            p.write_text("# Title that is long\n\n| a | b | c |\n|---|---|---|\n| `x` | 1 | 2 |\n")
            self.assertEqual(video.scroll_lines(p, [1, 3], 12),
                             ["# Title that", "", "a | c", "--- | ---", "`x` | 2"])

    def test_check_bin_words_both_verdicts(self):
        clean = types.SimpleNamespace(scan_linked_code=lambda image, end: [])
        strict = types.SimpleNamespace(scan_linked_code=lambda image, end: [(10, 0x00FF05B7, "phantom-rs1-event")])
        out = check_bin.lines("x.bin", b"\0" * 38, 38, clean, strict, "7e9c9615e1", 4)
        self.assertEqual(out, ["x.bin: 38 bytes of code",
                               "official check (bio-sim 7e9c961): PASS",
                               "patched check (4 patches): FAIL 0x000a=0x00ff05b7 (phantom-rs1-event)"])


try:
    import serial  # noqa: F401
except ImportError:  # pragma: no cover
    serial = None


@unittest.skipIf(serial is None, "pyserial is not installed")
class FakeBoard(unittest.TestCase):
    def test_kit_runs_against_the_fake_console_and_leaves_no_silicon_results(self):
        before = sorted((ROOT / "silicon").rglob("results*"))
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "fake_board.py"), "--test", "t0-control"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(out.stdout.startswith("fake console (tests/fake_console.py) on "))
        self.assertRegex(out.stdout, r"Score: 2 of 2 readings match the RTL")
        self.assertEqual(sorted((ROOT / "silicon").rglob("results*")), before)


if __name__ == "__main__":
    unittest.main()
