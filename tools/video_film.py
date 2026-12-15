#!/usr/bin/env python3
"""Write `video/filem.json` for the narrated video (ADR 0026).

The video engine renders `video/index.tmpl` with the values in `video/filem.json`. This tool fills that file from
`config/video_film.toml` and the repository, so the template holds no timing or number of its own:

* line start times and the film length, from the spoken length of each voice file (`video/work/suara/<id>.json`,
  character timings) and the gaps in the config;
* cue times (`c_*`): the moment the voice starts a named word;
* scene starts and lengths (`t_*`, `d_*`);
* data the scenes draw: the bits of the stuck word, the BIO register table (`spec/bio_spec.py`), the replay rows
  (`repro/RESULTS.md`) and the logo pixels (`docs/media/logo.svg`), plus the on-screen numbers of `[text]`.

`--data-only` skips everything that needs the voice files (they are not tracked) and checks or writes the data keys.

    python3 tools/video_film.py --write        # after the voice step
    python3 tools/video_film.py --check        # data keys in video/filem.json match the sources (no voice files needed)
    python3 tools/video_film.py --srt          # captions of the generated page → video/demo.srt (beside the video)
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spec.bio_spec import REGISTERS  # noqa: E402

CONFIG = ROOT / "config" / "video_film.toml"
FILM = ROOT / "video" / "filem.json"
VOICE = ROOT / "video" / "work" / "suara"
SRT = ROOT / "video" / "demo.srt"
CLIP = ROOT / "config" / "video_clip.toml"


def load_config(path: Path = CONFIG) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def words(al: dict) -> list[tuple[str, float]]:
    """Character timings → [(word, start)], word lowercased with punctuation removed."""
    out, cur, start = [], "", None
    for ch, t in zip(al["characters"], al["character_start_times_seconds"]):
        if ch.isspace():
            if cur:
                out.append((cur, start))
            cur, start = "", None
            continue
        if start is None:
            start = t
        cur += ch
    if cur:
        out.append((cur, start))
    return [(re.sub(r"[^a-z0-9]", "", w.lower()), s) for w, s in out]


def spoken_length(al: dict) -> float:
    return max(al["character_end_times_seconds"])


def cue(ws: list[tuple[str, float]], word: str) -> float:
    for w, s in ws:
        if w == word:
            return s
    raise ValueError(f"cue word {word!r} not spoken")


def timing(cfg: dict, voice: dict[str, dict]) -> dict:
    """→ {"suara": [...], "tempoh": s, "keys": {c_*, t_*, d_*}} from the voice timings and the config."""
    film = cfg["film"]
    t, starts, ends = film["lead_in"], {}, {}
    for line in cfg["line"]:
        t += line["gap"]
        starts[line["id"]] = round(t, 2)
        t += spoken_length(voice[line["id"]])
        ends[line["id"]] = t
    length = round(t + film["tail"], 1)
    keys = {}
    for name, c in cfg["cues"].items():
        keys[name] = round(starts[c["line"]] + cue(words(voice[c["line"]]), c["word"]), 2)
    lead = cfg["scenes"]["lead"]
    order = cfg["scenes"]["order"]
    # A scene may set its own lead, e.g. a silent scene that runs in the pause before its line.
    scene_starts = [0.0 if i == 0 else max(0.0, round(starts[s["line"]] - s.get("lead", lead), 2)) for i, s in enumerate(order)]
    if any(b <= a for a, b in zip(scene_starts, scene_starts[1:])):
        raise ValueError(f"scene starts are not increasing: {scene_starts}")
    for i, s in enumerate(order):
        end = scene_starts[i + 1] if i + 1 < len(order) else length
        keys["t_" + s["name"]] = scene_starts[i]
        keys["d_" + s["name"]] = round(end - scene_starts[i], 2)
    suara = [{"id": line["id"], "mula": starts[line["id"]]} for line in cfg["line"]]
    return {"suara": suara, "tempoh": length, "keys": keys}


def bits(word_hex: str) -> str:
    return format(int(word_hex, 16), "032b")


def register_table() -> str:
    """`16:fifo[0];17:fifo[1];...` from the specification's register table."""
    return ";".join(f"{n}:{REGISTERS[n][0]}" for n in sorted(REGISTERS))


def repro_rows(path: Path = ROOT / "repro" / "RESULTS.md") -> str:
    """`case word expected observed match;...` from the replay table."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 9 or not cells[1].startswith("`"):
            continue  # header, separator or other table
        word = cells[1].strip("`").replace(" + ", "+")
        rows.append(" ".join([cells[0], word, cells[6], cells[7], cells[8]]))
    if not rows:
        raise ValueError(f"no replay rows in {path}")
    return ";".join(rows)


def logo_pixels(path: Path = ROOT / "docs" / "media" / "logo.svg") -> str:
    """`x,y,k;...` for each 5x5 pixel of the logo (k = a for the accent colour, i for ink)."""
    px = []
    for x, y, fill in re.findall(r'<rect x="(\d+)" y="(\d+)" width="5" height="5" fill="(#[0-9a-f]{6})"/>', path.read_text()):
        px.append(f"{x},{y},{'a' if fill == '#ff2f00' else 'i'}")
    if not px:
        raise ValueError(f"no pixels in {path}")
    return ";".join(px)


def clip_keys(path: Path = CLIP) -> dict:
    """The longest wait in the recorded make demo run and the length it is cut to (config/video_clip.toml)."""
    with open(path, "rb") as f:
        clip = tomllib.load(f)
    cast = ROOT / clip["cast_dir"] / f"{clip['clip'][0]['scene']}.cast"
    times = [0.0] + [float(json.loads(x)[0]) for x in cast.read_text().splitlines()[1:] if x.strip()]
    wait = max(b - a for a, b in zip(times, times[1:]))
    return {"clip_wait": f"{wait:.1f}", "clip_cut": f"{clip['idle_time_limit']:.1f}"}


def data_keys(cfg: dict) -> dict:
    d = cfg["data"]
    keys = dict(cfg["text"])
    keys.update(word_hex=d["word_hex"], word_asm=d["word_asm"], patched_asm=d["patched_asm"], code_line=d["code_line"], repo_url=d["repo_url"],
                word_bits=bits(d["word_hex"]), regs=register_table(), repro_rows=repro_rows(),
                logo_px=logo_pixels(), **clip_keys())
    return keys


def build(cfg: dict, old: dict, voice: dict[str, dict] | None) -> dict:
    film = dict(old)
    film["_nota"] = ("Generated by tools/video_film.py from config/video_film.toml, the voice timings and repository files; "
                     "do not edit by hand. Then: python3 -P -E <video engine> video bina <repo>.")
    film["sari"] = {"maks_perkataan": cfg["film"]["caption_words"], "tanpa": cfg["film"]["no_captions"]}
    teks = {k: v for k, v in old.get("teks", {}).items() if k.startswith(("c_", "t_", "d_"))}
    teks.update(data_keys(cfg))
    if voice is not None:
        tm = timing(cfg, voice)
        film["suara"], film["tempoh"] = tm["suara"], tm["tempoh"]
        teks.update({k: f"{v:g}" for k, v in tm["keys"].items()})
    film["teks"] = dict(sorted(teks.items()))
    return film


CAP_RE = re.compile(r'<div id="cap-[\w-]+" class="clip cap" data-start="([\d.]+)" data-duration="([\d.]+)"[^>]*><span>(.*?)</span></div>')


def srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(page: str) -> str:
    """Caption clips of the generated page → SubRip text; a caption ends before the next one starts."""
    caps = sorted((float(a), float(b), html.unescape(t)) for a, b, t in CAP_RE.findall(page))
    if not caps:
        raise ValueError("no caption clips in the page")
    out = []
    for i, (start, dur, text) in enumerate(caps):
        end = start + dur
        if i + 1 < len(caps):
            end = min(end, caps[i + 1][0] - 0.01)
        out.append(f"{i + 1}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n")
    return "\n".join(out)


def load_voice(cfg: dict) -> dict[str, dict]:
    out = {}
    for line in cfg["line"]:
        p = VOICE / f"{line['id']}.json"
        if not p.is_file():
            raise SystemExit(f"voice timing missing: {p.relative_to(ROOT)} (run the voice step first, or use --check)")
        out[line["id"]] = json.loads(p.read_text(encoding="utf-8"))["al"]
    return out


def dump(film: dict) -> str:
    return json.dumps(film, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="write video/filem.json (needs the voice timings)")
    g.add_argument("--check", action="store_true", help="exit 1 if the data keys of video/filem.json are out of date")
    g.add_argument("--srt", action="store_true", help="write video/demo.srt from the captions of the generated video/index.html")
    a = ap.parse_args(argv)
    cfg = load_config()
    old = json.loads(FILM.read_text(encoding="utf-8")) if FILM.is_file() else {}
    if a.srt:
        SRT.write_text(srt((ROOT / "video" / "index.html").read_text(encoding="utf-8")), encoding="utf-8")
        print(f"wrote {SRT.relative_to(ROOT)}")
        return 0
    if a.write:
        FILM.write_text(dump(build(cfg, old, load_voice(cfg))), encoding="utf-8")
        print(f"wrote {FILM.relative_to(ROOT)}")
        return 0
    want = build(cfg, old, None)
    if dump(want) != dump(old):
        print(f"{FILM.relative_to(ROOT)} is out of date: run python3 tools/video_film.py --write")
        return 1
    print(f"{FILM.relative_to(ROOT)} up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
