"""tools/video_film.py and video/: the narrated video reads its numbers, data and timing from tracked sources (ADR 0026)."""
import json
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import lint_docs  # noqa: E402
import video_film  # noqa: E402

# Keys of filem.json that hold data drawn by the template, not prose numbers.
DATA_KEYS = {"word_bits", "regs", "repro_rows", "logo_px", "word_hex", "code_line", "word_asm", "patched_asm", "repo_url"}
# Numbers in the narration that are names, not measurements: the licence version.
NAME_NUMBERS = {"2.0"}

REPRO_FIXTURE = """# Replay results

| Case | Instruction under test | Meaning | `sfr_qdiv0` | Cycle limit | Mark A | Mark B expected | Mark B observed | Match |
|---|---|---|---|---|---|---|---|---|
| ctrl-a | `00008337` | lui x6,0x8 (control) | `0x00FF0000` | 120000 | 52 | 60 | 60 | yes |
| h3-b | `0452 + 0001` | c.slli x8,20 ; c.nop (shift amount = 20) | `0x01000000` | 120000 | 52 | none | none | yes |
"""


def timing_of(text: str, start: float = 0.0, step: float = 0.1) -> dict:
    """Character timings for `text`, one character every `step` seconds."""
    n = len(text)
    return {"characters": list(text), "character_start_times_seconds": [start + i * step for i in range(n)],
            "character_end_times_seconds": [start + (i + 1) * step for i in range(n)]}


class Data(unittest.TestCase):
    def test_film_data_matches_sources(self):
        self.assertEqual(video_film.main(["--check"]), 0)

    def test_stuck_word_and_assembly_are_the_demo_listing(self):
        cfg = video_film.load_config()["data"]
        demo = (ROOT / "demo" / "stuck" / "RESULTS.md").read_text(encoding="utf-8")
        self.assertRegex(demo, rf"\s{cfg['word_hex']}\s+lui\s+x11,0xff0")
        self.assertIn(cfg["word_asm"], demo)
        self.assertIn(cfg["code_line"], (ROOT / "demo" / "stuck" / "main.c").read_text(encoding="utf-8"))
        self.assertIn(cfg["patched_asm"], (ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8"))

    def test_other_boards_are_the_docs(self):
        t = video_film.load_config()["text"]
        boards = (ROOT / "docs" / "BIO-BOARDS.md").read_text(encoding="utf-8")
        self.assertIn(f"{t['boards_records']} rows from {t['boards_repos']} repositories: {t['boards_match']} \"matches the published RTL\", "
                      f"{t['boards_differ']} \"differs from the published RTL\", {t['boards_unjudged']} \"cannot be judged from the log\"", boards)
        verdicts = [r.split("|")[1] for r in t["boards_rows"].split(";")]
        self.assertEqual(verdicts.count("matches"), int(t["boards_match"]))
        self.assertEqual(verdicts.count("cannot be judged"), int(t["boards_unjudged"]))
        self.assertEqual(len(verdicts), int(t["boards_records"]))
        self.assertIn(t["log_a"], boards)
        self.assertIn(t["log_b"], boards)
        self.assertIn(f"`{t['lane0']}`", (ROOT / "docs" / "HASH-MAP.md").read_text(encoding="utf-8"))
        self.assertIn(f"`{t['pke_state']}`", (ROOT / "docs" / "PKE-STALL.md").read_text(encoding="utf-8"))
        measured = (ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8")
        self.assertIn(f"{t['report_match']} of {t['report_total']} readings match the RTL", measured)
        self.assertIn(t["report_label"].replace(" · ", "; ").lower(), measured.lower())
        logs = [p.read_text(encoding="utf-8") for p in sorted((ROOT / "silicon" / "results").glob("*.txt"))]
        for key in ("report_score_a", "report_score_b"):
            self.assertTrue(any(re.search(rf"^{re.escape(t[key])}$", log, re.M) for log in logs), t[key])
        self.assertIn(re.search(r"\d+ of \d+", t["report_bare"]).group(0) + " readings match the RTL", measured)

    def test_bits_spell_register_30(self):
        b = video_film.bits("00ff05b7")
        self.assertEqual(len(b), 32)
        self.assertEqual(int(b[31 - 19:31 - 15 + 1], 2), 30)
        self.assertEqual(b[-7:], "0110111")  # lui

    def test_repro_rows_include_two_part_words(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "RESULTS.md"
            p.write_text(REPRO_FIXTURE, encoding="utf-8")
            self.assertEqual(video_film.repro_rows(p), "ctrl-a 00008337 60 60 yes;h3-b 0452+0001 none none yes")

    def test_every_replay_case_is_shown(self):
        rows = video_film.repro_rows().split(";")
        n = int(video_film.load_config()["text"]["repro_cases"])
        self.assertEqual(len(rows), n)

    def test_logo_pixels_are_the_logo(self):
        svg = (ROOT / "docs" / "media" / "logo.svg").read_text(encoding="utf-8")
        px = video_film.logo_pixels().split(";")
        self.assertEqual(len(px), len(re.findall(r'width="5" height="5"', svg)))
        self.assertTrue(any(p.endswith(",a") for p in px))


class Captions(unittest.TestCase):
    PAGE = ('<div id="cap-a-0" class="clip cap" data-start="0.55" data-duration="3.00" data-track-index="30"><span>One &amp; two</span></div>\n'
            '<div id="cap-a-1" class="clip cap" data-start="3.24" data-duration="1.35" data-track-index="30"><span>Three.</span></div>')

    def test_srt_from_caption_clips(self):
        self.assertEqual(video_film.srt(self.PAGE),
                         "1\n00:00:00,550 --> 00:00:03,230\nOne & two\n\n2\n00:00:03,240 --> 00:00:04,590\nThree.\n")

    def test_tracked_srt_has_one_entry_per_caption_line_group(self):
        text = (ROOT / "video" / "demo.srt").read_text(encoding="utf-8")
        self.assertEqual(text.count(" --> "), int(re.search(r"its (\d+) captions", (ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8")).group(1)))
        for line in json.loads((ROOT / "video" / "skrip.json").read_text(encoding="utf-8"))["baris"]:
            if line["id"] not in video_film.load_config()["film"]["no_captions"]:
                self.assertIn(line["sari"].split()[0], text, line["id"])


class Numbers(unittest.TestCase):
    """Every number the video says or shows has a row in docs/MEASURED.md, as the docs lint asks of the README."""

    def setUp(self):
        self.measured = set(lint_docs.numbers((ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8")))

    def missing(self, text: str) -> list[str]:
        return [n for n in lint_docs.numbers(text) if n not in self.measured and n not in NAME_NUMBERS]

    def test_captions(self):
        for line in json.loads((ROOT / "video" / "skrip.json").read_text(encoding="utf-8"))["baris"]:
            self.assertEqual(self.missing(line["sari"]), [], line["id"])

    def test_on_screen_text(self):
        for k, v in video_film.load_config()["text"].items():
            self.assertEqual(self.missing(v), [], k)


class Timing(unittest.TestCase):
    def cfg(self):
        return {"film": {"lead_in": 0.5, "tail": 2.0},
                "line": [{"id": "a", "gap": 0.0}, {"id": "b", "gap": 1.0}],
                "cues": {"c_x": {"line": "b", "word": "cycle"}},
                "scenes": {"lead": 0.25, "order": [{"name": "s1", "line": "a"}, {"name": "s2", "line": "b"}]}}

    def test_lines_cues_and_scenes(self):
        voice = {"a": timing_of("one two"), "b": timing_of("at cycle eighty.")}
        tm = video_film.timing(self.cfg(), voice)
        self.assertEqual(tm["suara"], [{"id": "a", "mula": 0.5}, {"id": "b", "mula": 2.2}])
        self.assertAlmostEqual(tm["tempoh"], 2.2 + 1.6 + 2.0, places=1)
        self.assertAlmostEqual(tm["keys"]["c_x"], 2.2 + 0.3, places=2)
        self.assertEqual(tm["keys"]["t_s1"], 0.0)
        self.assertEqual(tm["keys"]["t_s2"], 1.95)
        self.assertAlmostEqual(tm["keys"]["t_s2"] + tm["keys"]["d_s2"], tm["tempoh"], places=2)

    def test_scene_with_its_own_lead(self):
        cfg = self.cfg()
        cfg["scenes"]["order"].insert(1, {"name": "quiet", "line": "b", "lead": 0.75})
        tm = video_film.timing(cfg, {"a": timing_of("one two"), "b": timing_of("the cycle")})
        self.assertEqual(tm["keys"]["t_quiet"], 1.45)
        self.assertEqual(tm["keys"]["d_quiet"], 0.5)
        self.assertEqual(tm["keys"]["t_s2"], 1.95)

    def test_scenes_out_of_order_are_an_error(self):
        cfg = self.cfg()
        cfg["scenes"]["order"][1]["lead"] = 5.0
        with self.assertRaises(ValueError):
            video_film.timing(cfg, {"a": timing_of("one two"), "b": timing_of("the cycle")})

    def test_unspoken_cue_word_is_an_error(self):
        voice = {"a": timing_of("one two"), "b": timing_of("at nothing")}
        with self.assertRaises(ValueError):
            video_film.timing(self.cfg(), voice)


class Template(unittest.TestCase):
    def test_template_keys_exist_in_the_film(self):
        tmpl = (ROOT / "video" / "index.tmpl").read_text(encoding="utf-8")
        film = json.loads((ROOT / "video" / "filem.json").read_text(encoding="utf-8"))
        keys = set(film["teks"]) | {"tempoh"}
        used = set(re.findall(r"\{\{(\w+)\}\}", tmpl))
        self.assertEqual(used - keys, set())
        cues = set(video_film.load_config()["cues"])
        self.assertEqual(cues - used, set(), "a cue in config/video_film.toml is not used by the template")

    def test_voice_lines_match_the_script(self):
        film = json.loads((ROOT / "video" / "filem.json").read_text(encoding="utf-8"))
        script = json.loads((ROOT / "video" / "skrip.json").read_text(encoding="utf-8"))
        self.assertEqual([v["id"] for v in film["suara"]], [b["id"] for b in script["baris"]])
        self.assertTrue(120 <= film["tempoh"] <= 180, film["tempoh"])


if __name__ == "__main__":
    unittest.main()


class Tracked(unittest.TestCase):
    """Only the inputs and the output of the video are tracked; the engine's run receipt is local (ADR 0026)."""

    def test_only_inputs_and_output_are_tracked(self):
        import shutil
        import subprocess
        if not (ROOT / ".git").exists() or not shutil.which("git"):
            self.skipTest("not a git checkout")
        files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "video"], capture_output=True, text=True,
                               check=True).stdout.split()
        allowed = {"video/demo.mp4", "video/demo.srt", "video/filem.json", "video/hyperframes.json",
                   "video/index.tmpl", "video/skrip.json"}
        # The recorded terminal clips and their casts, one pair per [[clip]] (ADR 0034, ADR 0035).
        clips = tomllib.loads((ROOT / "config" / "video_clip.toml").read_text())
        for c in clips["clip"]:
            allowed |= {c["video"], f"{clips['cast_dir']}/{c['scene']}.cast"}
        # Browser recordings of web/, each placed by the template (config/video_clip.toml browser_clips).
        tmpl = (ROOT / "video" / "index.tmpl").read_text(encoding="utf-8")
        for b in clips.get("browser_clips", []):
            self.assertIn(f'src="assets/{Path(b).name}"', tmpl, b)
            allowed.add(b)
        extra = [f for f in files if f not in allowed and not f.startswith("video/assets/fonts/")]
        self.assertEqual(extra, [])

    def test_line_ids_are_english_words(self):
        ids = [line["id"] for line in json.loads((ROOT / "video" / "skrip.json").read_text(encoding="utf-8"))["baris"]]
        self.assertIn("close", ids)
        self.assertNotIn("tutup", ids)
