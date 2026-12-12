#!/usr/bin/env python3
"""Record and render the demo video and the README GIF from real terminal runs.

  python3 tools/video.py record [scene ...]  run the commands of each terminal scene under
                                             asciinema; writes <cast_dir>/<scene>.cast
  python3 tools/video.py render              casts -> agg -> ffmpeg (captions burned in,
                                             cards for text scenes) -> the video file
  python3 tools/video.py gif                 the README GIF from one cast
  python3 tools/video.py clip [scene ...]    each [[clip]] cast as a silent clip for the narrated
                                             video (with --config config/video_clip.toml)
  python3 tools/video.py scroll FILE         print a Markdown file line by line (table rows cut
                                             to --fields), for a scrolling shot in a recording
  python3 tools/video.py measure             duration, size and resolution (ffprobe)
  python3 tools/video.py lines FILE A-B N    print lines A-B of FILE with numbers, line N
                                             highlighted (used inside the recordings)

Settings: config/video.toml. Tools: asciinema, agg, ffmpeg, ffprobe (names can be changed
with the environment variables ASCIINEMA, AGG, FFMPEG, FFPROBE). Recording needs what the
recorded commands need (`make fetch`, the demo and formal images); rendering needs only the
casts. Nothing is drawn that the casts do not contain, apart from captions and text cards.
Decision record: docs/decisions/0015-demo-video.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = "config/video.toml"
HIGHLIGHT = "\x1b[1;33m"
RESET = "\x1b[0m"


def load(path: Path) -> dict:
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    check_config(cfg)
    return cfg


def check_config(cfg: dict) -> None:
    """Raise ValueError when scenes, captions or the GIF scene break the limits in the config."""
    ids = [s["id"] for s in cfg["scene"]]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate scene ids: {ids}")
    for s in cfg["scene"]:
        kind = s["kind"]
        if kind == "terminal":
            if not s.get("commands"):
                raise ValueError(f"scene {s['id']}: no commands")
            text = s.get("caption", [])
        elif kind == "card":
            text = s.get("text", [])
        else:
            raise ValueError(f"scene {s['id']}: unknown kind {kind!r}")
        if not text or len(text) > cfg["caption_max_lines"]:
            raise ValueError(f"scene {s['id']}: 1 to {cfg['caption_max_lines']} text lines")
        long = [t for t in text if len(t) > cfg["caption_max_chars"]]
        if long:
            raise ValueError(f"scene {s['id']}: line longer than {cfg['caption_max_chars']}: {long[0]!r}")
    if "gif_render" not in cfg:
        return
    gif_scene = cfg["gif_render"]["scene"]
    if gif_scene not in [s["id"] for s in terminal_scenes(cfg)]:
        raise ValueError(f"gif scene {gif_scene!r} is not a terminal scene")


def terminal_scenes(cfg: dict) -> list[dict]:
    return [s for s in cfg["scene"] if s["kind"] == "terminal"]


def tool(name: str) -> str:
    return os.environ.get(name.upper(), name)


def scene_script(cfg: dict, scene: dict) -> str:
    """Bash script that shows each command after the prompt, then runs it; stops on failure."""
    lines = ["set -e", "set -o pipefail"]
    for cmd in scene["commands"]:
        lines.append(f"printf {shlex.quote(cfg['prompt'])} {shlex.quote(cmd)}")
        lines.append(f"sleep {scene.get('command_pause_s', cfg['command_pause_s'])}")
        lines.append(f"bash -o pipefail -c {shlex.quote(cmd)}")
    lines.append(f"sleep {cfg['hold_s']}")
    return "\n".join(lines) + "\n"


def forbidden_patterns(root: Path) -> list[str]:
    with open(root / "config/lint.toml", "rb") as f:
        return tomllib.load(f)["forbidden_patterns"]


def cast_problems(text: str, patterns: list[str]) -> list[str]:
    """Patterns from config/lint.toml that the cast text matches (host paths and the like)."""
    return [p for p in patterns if re.search(p, text)]


def cast_seconds(text: str, idle_limit: float, last_frame: float, speed: float = 1.0) -> float:
    """Length of the rendered cast: gaps cut to idle_limit, divided by speed, plus the last frame."""
    times = [0.0]
    for line in text.splitlines()[1:]:
        if line.strip():
            times.append(float(json.loads(line)[0]))
    total = sum(min(b - a, idle_limit) for a, b in zip(times, times[1:]))
    return total / speed + last_frame


def record(cfg: dict, ids: list[str]) -> int:
    work = ROOT / cfg["work_dir"]
    casts = ROOT / cfg["cast_dir"]
    work.mkdir(parents=True, exist_ok=True)
    casts.mkdir(parents=True, exist_ok=True)
    patterns = forbidden_patterns(ROOT)
    env = dict(os.environ, TERM="xterm-256color")
    for scene in terminal_scenes(cfg):
        if ids and scene["id"] not in ids:
            continue
        script = work / f"{scene['id']}.sh"
        script.write_text(scene_script(cfg, scene))
        out = casts / f"{scene['id']}.cast"
        cmd = [tool("asciinema"), "rec", "--overwrite", "--quiet",
               "--cols", str(scene.get("cols", cfg["cols"])), "--rows", str(scene.get("rows", cfg["rows"])),
               "-c", f"bash {shlex.quote(str(script.relative_to(ROOT)))}", str(out)]
        print(f"video: recording {scene['id']}", flush=True)
        subprocess.run(cmd, cwd=ROOT, env=env, check=True, stdin=subprocess.DEVNULL)
        bad = cast_problems(out.read_text(errors="replace"), patterns)
        if bad:
            print(f"video: {out.relative_to(ROOT)} matches {bad}; not usable", file=sys.stderr)
            return 1
    return 0


def agg_cmd(cfg: dict, cast: Path, out: Path, opts: dict) -> list[str]:
    return [tool("agg"), "--font-family", cfg["font_family"], "--font-size", str(opts["font_size"]),
            "--theme", cfg["theme"], "--idle-time-limit", str(opts["idle_time_limit"]),
            "--last-frame-duration", str(opts["last_frame_s"]), "--fps-cap", str(opts["fps_cap"]),
            *([] if opts.get("loop") else ["--no-loop"]), str(cast), str(out)]


def drawtext(cfg: dict, textfile: Path, size: int, y: str, color: str = "white") -> str:
    return (f"drawtext=fontfile={cfg['caption_font_file']}:textfile={textfile}:fontsize={size}"
            f":fontcolor={color}:line_spacing={size // 3}:text_align=center:x=(w-text_w)/2:y={y}")


def encode_args(cfg: dict) -> list[str]:
    return ["-an", "-c:v", "libx264", "-preset", "slow", "-crf", str(cfg["crf"]),
            "-pix_fmt", "yuv420p", "-r", str(cfg["fps"]), "-movflags", "+faststart"]


def terminal_filter(cfg: dict, caption: Path, label: Path) -> str:
    w, h, band, bg = cfg["width"], cfg["height"], cfg["caption_band"], cfg["background"]
    top = h - band
    y_cap = f"{top}+({band}-{cfg['label_band']}-text_h)/2"
    return ",".join([
        f"fps={cfg['fps']}",
        f"scale={w}:{top}:force_original_aspect_ratio=decrease:flags=lanczos",
        f"pad={w}:{top}:(ow-iw)/2:(oh-ih)/2:color={bg}",
        f"pad={w}:{h}:0:0:color=black",
        drawtext(cfg, caption, cfg["caption_font_size"], y_cap),
        drawtext(cfg, label, cfg["label_font_size"], f"{h}-text_h-12", "gray"),
        "format=yuv420p",
    ])


def card_filter(cfg: dict, text: Path) -> str:
    return ",".join([drawtext(cfg, text, cfg["card_font_size"], "(h-text_h)/2"), "format=yuv420p"])


def render(cfg: dict) -> int:
    work = ROOT / cfg["work_dir"]
    work.mkdir(parents=True, exist_ok=True)
    label = work / "label.txt"
    label.write_text(cfg["label"])
    opts = {"font_size": cfg["font_size"], "idle_time_limit": cfg["idle_time_limit"],
            "last_frame_s": cfg["last_frame_s"], "fps_cap": cfg["fps"]}
    parts = []
    for scene in cfg["scene"]:
        sid = scene["id"]
        seg = work / f"{sid}.mp4"
        text = work / f"{sid}.txt"
        if scene["kind"] == "terminal":
            cast = ROOT / cfg["cast_dir"] / f"{sid}.cast"
            if not cast.exists():
                print(f"video: {cast.relative_to(ROOT)} missing; run `make video-record`", file=sys.stderr)
                return 1
            gif = work / f"{sid}.gif"
            scene_opts = dict(opts, last_frame_s=scene.get("last_frame_s", cfg["last_frame_s"]))
            subprocess.run(agg_cmd(cfg, cast, gif, scene_opts), check=True, capture_output=True)
            text.write_text("\n".join(scene["caption"]))
            cmd = [tool("ffmpeg"), "-y", "-loglevel", "error", "-i", str(gif),
                   "-vf", terminal_filter(cfg, text, label)] + encode_args(cfg) + [str(seg)]
        else:
            text.write_text("\n".join(scene["text"]))
            src = f"color=c={cfg['background']}:s={cfg['width']}x{cfg['height']}:d={cfg['card_seconds']}:r={cfg['fps']}"
            cmd = [tool("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi", "-i", src,
                   "-vf", card_filter(cfg, text)] + encode_args(cfg) + [str(seg)]
        subprocess.run(cmd, check=True)
        parts.append(seg)
        print(f"video: {sid} {probe(seg)['duration']:.1f} s", flush=True)
    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    out = ROOT / cfg["video"]
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([tool("ffmpeg"), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(out)], check=True)
    return limits(cfg)


def gif(cfg: dict) -> int:
    g = cfg["gif_render"]
    cast = ROOT / cfg["cast_dir"] / f"{g['scene']}.cast"
    out = ROOT / cfg["gif"]
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(agg_cmd(cfg, cast, out, g), check=True, capture_output=True)
    size = out.stat().st_size
    print(f"video: {cfg['gif']} {size} bytes")
    if size > cfg["max_gif_bytes"]:
        print(f"video: GIF larger than {cfg['max_gif_bytes']} bytes", file=sys.stderr)
        return 1
    return 0


def clips(cfg: dict) -> list[dict]:
    """The [[clip]] entries of a clip config: one silent terminal clip each for the narrated video."""
    return cfg.get("clip", [])


def clip_plan(cfg: dict, c: dict, cast_text: str) -> dict:
    """Speed and last-frame length that make the cast exactly c["seconds"] long."""
    run_s = cast_seconds(cast_text, c.get("idle_time_limit", cfg["idle_time_limit"]), 0.0)
    speed = max(1.0, run_s / c["max_run_s"])
    last = c["seconds"] - run_s / speed
    if last < 1.0:
        raise ValueError(f"clip {c.get('scene')}: run of {run_s:.1f} s leaves {last:.1f} s for the last screen")
    return {"run_s": round(run_s, 2), "speed": round(speed, 3), "last_frame_s": round(last, 2)}


def clip(cfg: dict, ids: list[str] | None = None) -> int:
    """Render each [[clip]] scene to its video: no captions, no audio, the terminal at its own size."""
    rc = 0
    for c in clips(cfg):
        if ids and c["scene"] not in ids:
            continue
        rc |= clip_one(cfg, c)
    return rc


def clip_one(cfg: dict, c: dict) -> int:
    cast = ROOT / cfg["cast_dir"] / f"{c['scene']}.cast"
    text = cast.read_text(errors="replace")
    bad = cast_problems(text, forbidden_patterns(ROOT))
    if bad:
        print(f"video: {cast.relative_to(ROOT)} matches {bad}; not usable", file=sys.stderr)
        return 1
    plan = clip_plan(cfg, c, text)
    work = ROOT / cfg["work_dir"]
    work.mkdir(parents=True, exist_ok=True)
    gif_out = work / f"{c['scene']}.gif"
    opts = {"font_size": c.get("font_size", cfg["font_size"]),
            "idle_time_limit": c.get("idle_time_limit", cfg["idle_time_limit"]),
            "last_frame_s": plan["last_frame_s"], "fps_cap": cfg["fps"]}
    cmd = agg_cmd(cfg, cast, gif_out, opts)
    cmd[1:1] = ["--speed", str(plan["speed"])]
    subprocess.run(cmd, check=True, capture_output=True)
    out = ROOT / c["video"]
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = f"fps={cfg['fps']},scale=trunc(iw/2)*2:trunc(ih/2)*2:flags=lanczos,format=yuv420p"
    subprocess.run([tool("ffmpeg"), "-y", "-loglevel", "error", "-i", str(gif_out), "-vf", vf]
                   + encode_args(cfg) + [str(out)], check=True)
    v = probe(out)
    print(f"video: {c['video']} {v['duration']:.2f} s, {v['width']}x{v['height']}, {v['size']} bytes;"
          f" run {plan['run_s']} s with waits cut, speed {plan['speed']}, last screen {plan['last_frame_s']} s")
    if v["duration"] < c["seconds"] - 0.2 or v["audio_streams"]:
        print(f"video: clip {c['scene']} should be {c['seconds']} s without audio", file=sys.stderr)
        return 1
    return 0


def probe(path: Path) -> dict:
    res = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries",
                          "format=duration,size:stream=width,height,codec_name,codec_type",
                          "-of", "json", str(path)], check=True, capture_output=True, text=True)
    d = json.loads(res.stdout)
    video = [s for s in d["streams"] if s.get("codec_type") == "video"][0]
    return {"duration": float(d["format"]["duration"]), "size": int(d["format"]["size"]),
            "width": video["width"], "height": video["height"], "codec": video["codec_name"],
            "audio_streams": sum(1 for s in d["streams"] if s.get("codec_type") == "audio")}


def limits(cfg: dict) -> int:
    v = probe(ROOT / cfg["video"])
    problems = []
    if v["duration"] > cfg["max_video_seconds"]:
        problems.append(f"longer than {cfg['max_video_seconds']} s")
    if (v["width"], v["height"]) != (cfg["width"], cfg["height"]):
        problems.append("wrong size")
    if v["audio_streams"]:
        problems.append("has audio")
    print(f"video: {cfg['video']} {v['duration']:.1f} s, {v['width']}x{v['height']} {v['codec']},"
          f" {v['size']} bytes, {v['audio_streams']} audio streams")
    for p in problems:
        print(f"video: {p}", file=sys.stderr)
    return 1 if problems else 0


def measure(cfg: dict) -> int:
    rc = limits(cfg)
    g = probe(ROOT / cfg["gif"])
    print(f"video: {cfg['gif']} {g['duration']:.1f} s, {g['width']}x{g['height']}, {g['size']} bytes")
    if g["size"] > cfg["max_gif_bytes"]:
        print(f"video: GIF larger than {cfg['max_gif_bytes']} bytes", file=sys.stderr)
        rc = 1
    return rc


def scroll_lines(path: Path, fields: list[int], width: int) -> list[str]:
    """Lines of a Markdown file for a scrolling shot: table rows cut to the given 1-based
    columns, other lines as they are; every line cut to width characters."""
    out = []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("|"):
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            line = " | ".join(cells[i - 1] for i in fields if i <= len(cells))
        out.append(line[:width])
    return out


def show_lines(path: Path, span: str, mark: int) -> list[str]:
    a, b = (int(x) for x in span.split("-"))
    text = path.read_text(errors="replace").splitlines()
    out = []
    for n in range(a, b + 1):
        line = f"{n}: {text[n - 1].expandtabs(4)}"
        out.append(f"{HIGHLIGHT}{line}{RESET}" if n == mark else line)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=CONFIG)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("scenes", nargs="*")
    sub.add_parser("render")
    sub.add_parser("gif")
    sub.add_parser("measure")
    sub.add_parser("clip").add_argument("scenes", nargs="*")
    sc = sub.add_parser("scroll")
    sc.add_argument("file")
    sc.add_argument("--fields", default="1", help="table columns to keep, 1-based, comma-separated")
    sc.add_argument("--width", type=int, default=80)
    sc.add_argument("--to", type=int, help="last line to print (default: the end of the file)")
    sc.add_argument("--delay", type=float, default=0.1, help="seconds between lines")
    ln = sub.add_parser("lines")
    ln.add_argument("file")
    ln.add_argument("span")
    ln.add_argument("mark", type=int)
    args = ap.parse_args(argv)
    if args.cmd == "scroll":
        lines = scroll_lines(Path(args.file), [int(x) for x in args.fields.split(",")], args.width)
        for line in lines[:args.to]:
            print(line, flush=True)
            time.sleep(args.delay)
        return 0
    if args.cmd == "lines":
        print("\n".join(show_lines(Path(args.file), args.span, args.mark)))
        return 0
    cfg = load(ROOT / args.config)
    return {"record": lambda: record(cfg, args.scenes), "render": lambda: render(cfg),
            "gif": lambda: gif(cfg), "measure": lambda: measure(cfg),
            "clip": lambda: clip(cfg, args.scenes)}[args.cmd]()


if __name__ == "__main__":
    sys.exit(main())
