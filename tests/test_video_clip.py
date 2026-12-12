"""The terminal clips of the narrated video: real recordings (config/video_clip.toml, ADR 0034, ADR 0035)."""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import video  # noqa: E402
import video_film  # noqa: E402

CLIP_CFG = ROOT / "config" / "video_clip.toml"


def cast_lines(text: str) -> list[str]:
    """Output lines of a cast, in order."""
    out = "".join(json.loads(x)[2] for x in text.splitlines()[1:] if x.strip())
    return [x for x in out.replace("\r", "").split("\n")]


class Clip(unittest.TestCase):
    def setUp(self):
        self.cfg = video.load(CLIP_CFG)
        self.clip = video.clips(self.cfg)[0]
        self.cast = (ROOT / self.cfg["cast_dir"] / f"{self.clip['scene']}.cast").read_text()
        self.film = json.loads((ROOT / "video" / "filem.json").read_text(encoding="utf-8"))["teks"]

    def test_config_loads_without_a_gif(self):
        self.assertNotIn("gif_render", self.cfg)
        video.check_config(self.cfg)

    def test_clip_covers_the_opening_scene(self):
        self.assertEqual(self.clip["film_scene"], "s1")
        self.assertGreaterEqual(self.clip["seconds"], float(self.film["d_s1"]))

    def test_recorded_command_is_make_demo(self):
        self.assertEqual(self.cfg["scene"][0]["commands"], ["make demo"])
        self.assertIn("make demo", cast_lines(self.cast)[0])

    def test_recorded_results_are_the_committed_demo(self):
        """The three result lines in the recording say what demo/stuck/RESULTS.md and the film say."""
        text = video_film.load_config()["text"]
        lines = [x for x in cast_lines(self.cast) if x.startswith("demo ")]
        rises = {m.group(1): m.group(2) for m in (re.match(r"demo (\w+): .* first rise (\w+)", x) for x in lines) if m}
        self.assertEqual(rises, {"stuck": "none", "control": text["cycle_control"], "patched": text["cycle_patched"]})
        results = (ROOT / "demo" / "stuck" / "RESULTS.md").read_text()
        for cycle in (text["cycle_control"], text["cycle_patched"]):
            self.assertRegex(results, rf"\| {cycle} \|")

    def test_no_host_paths_in_the_recording(self):
        self.assertEqual(video.cast_problems(self.cast, video.forbidden_patterns(ROOT)), [])

    def test_played_at_real_speed_and_results_before_the_narration_says_never(self):
        plan = video.clip_plan(self.cfg, self.clip, self.cast)
        self.assertEqual(plan["speed"], 1.0)
        self.assertLessEqual(plan["run_s"], float(self.film["c_never"]))

    def test_label_numbers_come_from_the_recording(self):
        self.assertEqual(video_film.clip_keys(), {"clip_wait": self.film["clip_wait"], "clip_cut": self.film["clip_cut"]})


class Plan(unittest.TestCase):
    CAST = "\n".join(['{"version": 2, "width": 10, "height": 2}', '[1.0, "o", "a"]', '[12.0, "o", "b"]']) + "\n"

    CFG = {"idle_time_limit": 3.0}

    def clip(self, max_run_s: float, seconds: float = 12.0) -> dict:
        return {"scene": "x", "seconds": seconds, "max_run_s": max_run_s}

    def test_waits_cut_then_held_to_the_clip_length(self):
        self.assertEqual(video.clip_plan(self.CFG, self.clip(8.0), self.CAST),
                         {"run_s": 4.0, "speed": 1.0, "last_frame_s": 8.0})

    def test_sped_up_only_past_max_run(self):
        self.assertEqual(video.clip_plan(self.CFG, self.clip(2.0), self.CAST)["speed"], 2.0)

    def test_a_clip_can_cut_waits_its_own_way(self):
        c = dict(self.clip(8.0), idle_time_limit=1.0)
        self.assertEqual(video.clip_plan(self.CFG, c, self.CAST)["run_s"], 2.0)

    def test_no_room_for_the_last_screen_is_an_error(self):
        with self.assertRaises(ValueError):
            video.clip_plan(self.CFG, self.clip(8.0, seconds=4.5), self.CAST)

    def test_clip_keys_read_the_longest_wait(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.cast").write_text(self.CAST)
            cfg = Path(d) / "c.toml"
            cfg.write_text(f'cast_dir = "{d}"\nidle_time_limit = 3.0\n[[clip]]\nscene = "x"\n')
            self.assertEqual(video_film.clip_keys(cfg), {"clip_wait": "11.0", "clip_cut": "3.0"})


class Template(unittest.TestCase):
    def test_clip_is_a_timed_top_level_video_in_the_opening_scene(self):
        tmpl = (ROOT / "video" / "index.tmpl").read_text(encoding="utf-8")
        m = re.search(r'<video id="s1-term"[^>]*>', tmpl)
        self.assertIsNotNone(m)
        tag = m.group(0)
        for attr in ('src="assets/make-demo.mp4"', 'data-start="0"', 'data-duration="{{d_s1}}"', "muted"):
            self.assertIn(attr, tag)
        s1 = tmpl[tmpl.index('<div id="s1"'):tmpl.index('<div id="s2"')]
        depth = 0
        for tok in re.findall(r"<div\b|</div>|<video\b", s1):
            if tok == "<video":
                self.assertEqual(depth, 0, "the video sits inside the timed scene")
            depth += {"<div": 1, "</div>": -1}.get(tok, 0)


if __name__ == "__main__":
    unittest.main()
