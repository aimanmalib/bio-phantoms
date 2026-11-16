"""Tests of tools/video.py that need no asciinema, agg or ffmpeg."""

from __future__ import annotations

import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import video  # noqa: E402

CFG = video.load(REPO / video.CONFIG)

# A small cast: header, then output at 0.5 s, 10.5 s and 11.0 s.
CAST = "\n".join([
    '{"version": 2, "width": 10, "height": 2}',
    '[0.5, "o", "a"]',
    '[10.5, "o", "b"]',
    '[11.0, "o", "c"]',
]) + "\n"


class ConfigTest(unittest.TestCase):
    def test_tracked_config_is_valid(self):
        video.check_config(CFG)

    def test_long_caption_line_is_refused(self):
        cfg = copy.deepcopy(CFG)
        cfg["scene"][0]["caption"] = ["x" * (cfg["caption_max_chars"] + 1)]
        with self.assertRaises(ValueError):
            video.check_config(cfg)

    def test_too_many_caption_lines_are_refused(self):
        cfg = copy.deepcopy(CFG)
        cfg["scene"][0]["caption"] = ["x"] * (cfg["caption_max_lines"] + 1)
        with self.assertRaises(ValueError):
            video.check_config(cfg)

    def test_gif_scene_must_be_a_terminal_scene(self):
        cfg = copy.deepcopy(CFG)
        cfg["gif_render"]["scene"] = [s["id"] for s in cfg["scene"] if s["kind"] == "card"][0]
        with self.assertRaises(ValueError):
            video.check_config(cfg)

    def test_duplicate_scene_ids_are_refused(self):
        cfg = copy.deepcopy(CFG)
        cfg["scene"].append(copy.deepcopy(cfg["scene"][0]))
        with self.assertRaises(ValueError):
            video.check_config(cfg)


class ScriptTest(unittest.TestCase):
    def test_script_shows_then_runs_each_command_and_stops_on_failure(self):
        scene = {"id": "t", "kind": "terminal", "commands": ["echo 'one two'", "false", "echo never"]}
        cfg = dict(CFG, command_pause_s=0, hold_s=0)
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "s.sh"
            script.write_text(video.scene_script(cfg, scene))
            res = subprocess.run(["bash", str(script)], capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("echo 'one two'\n", res.stdout)
        self.assertIn("\none two\n", res.stdout)
        self.assertNotIn("never\n", res.stdout.replace("echo never", ""))

    def test_pipeline_failure_stops_the_scene(self):
        scene = {"id": "t", "kind": "terminal", "commands": ["false | cat", "echo after"]}
        cfg = dict(CFG, command_pause_s=0, hold_s=0)
        res = subprocess.run(["bash", "-c", video.scene_script(cfg, scene)], capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertNotIn("\nafter\n", res.stdout)


class CastTest(unittest.TestCase):
    def test_cast_seconds_cuts_waits(self):
        # gaps 0.5, 10.0, 0.5 -> 0.5 + 1.5 + 0.5 with a 1.5 s limit, plus 2 s last frame
        self.assertAlmostEqual(video.cast_seconds(CAST, 1.5, 2.0), 4.5)
        self.assertAlmostEqual(video.cast_seconds(CAST, 1.5, 0.0, speed=2.0), 1.25)

    def test_cast_problems_finds_host_paths(self):
        patterns = video.forbidden_patterns(REPO)
        host_path = "/" + "home" + "/someone/x"  # split so that the lint does not match this file
        self.assertTrue(video.cast_problems(f'[1.0, "o", "{host_path}"]', patterns))
        self.assertEqual(video.cast_problems(CAST, patterns), [])

    def test_tracked_casts_exist_and_are_clean(self):
        patterns = video.forbidden_patterns(REPO)
        for scene in video.terminal_scenes(CFG):
            cast = REPO / CFG["cast_dir"] / f"{scene['id']}.cast"
            with self.subTest(scene=scene["id"]):
                self.assertTrue(cast.exists())
                text = cast.read_text()
                self.assertEqual(video.cast_problems(text, patterns), [])
                for cmd in scene["commands"]:
                    self.assertIn(cmd.split()[0], text)


class LinesTest(unittest.TestCase):
    def test_lines_are_numbered_and_one_is_highlighted(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.sv"
            f.write_text("a\nb\n\tc\nd\n")
            out = video.show_lines(f, "2-3", 3)
        self.assertEqual(out[0], "2: b")
        self.assertEqual(out[1], f"{video.HIGHLIGHT}3:     c{video.RESET}")


class FilterTest(unittest.TestCase):
    def test_terminal_filter_keeps_the_frame_size(self):
        f = video.terminal_filter(CFG, Path("cap.txt"), Path("label.txt"))
        self.assertIn(f"pad={CFG['width']}:{CFG['height']}", f)
        self.assertIn("textfile=cap.txt", f)
        self.assertIn("textfile=label.txt", f)

    def test_encode_has_no_audio(self):
        self.assertIn("-an", video.encode_args(CFG))


if __name__ == "__main__":
    unittest.main()
