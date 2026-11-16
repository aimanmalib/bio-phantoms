# 0015. Demo video and README GIF from terminal recordings

Status: accepted

## Context

The entry needs a short video (at most 2:30, 1080p, burned-in English captions, no audio) and a GIF at the top
of the README (at most 3 MB). Both should show what the commands of this repository print, not a drawing of it,
and anyone should be able to check that the frames match a real run.

## Decision

- `config/video.toml` lists the scenes in order. A terminal scene is a list of repository commands and a caption
  of at most three lines; a card scene is a few lines of text (the silicon status and the repository address).
- `tools/video.py record` runs each terminal scene in the repository root under `asciinema rec` (100 x 22
  terminal). A small bash script prints the prompt and the command, waits one second, runs it, and stops the scene
  on the first failure, so a failing command cannot end up in the video. The casts are tracked in
  `docs/media/casts/` and are checked against the forbidden patterns of `config/lint.toml` (host paths) when
  recorded and by `tests/test_video.py`.
- `tools/video.py render` turns each cast into a GIF with `agg` (font DejaVu Sans Mono, theme monokai), then
  with `ffmpeg` scales and pads it into the 1920 x 1080 frame, burns in the caption under the terminal and a
  corner label, and joins the scenes (H.264, 15 frames per second, no audio track). It fails when the result is
  longer than `max_video_seconds`, not 1920 x 1080, or has an audio stream. `tools/video.py gif` renders the
  README GIF from the first scene with a smaller font and fails above `max_gif_bytes`.
- Waits longer than `idle_time_limit` (1.5 s) are cut to that length, which shortens the container runs from
  minutes to seconds. The corner label of every terminal scene says so. Nothing else is changed: no typing
  effect, no edited output, no music.
- The commands avoid output with host paths: they call the Python tools rather than `make` (whose echo shows the
  local image builder), and write the long JSON line of `tools/formal.py` to a log in `build/` and print the
  witnesses with `jq`.
- The RTL lines of the "why" scene are printed from the fetched sources by `tools/video.py lines`, with the line
  numbers of `bio_bdma.sv` and `picorv32.v` at the pinned commits; the RTL is not copied into the repository.
- The video shows the cycle counts of the simulation, not a waveform viewer: a viewer is not a terminal program,
  and the counts are the numbers that `demo/stuck/RESULTS.md` records.

## Consequences

- `make video` and `make gif` need only the tracked casts, `agg` and `ffmpeg`; `make video-record` needs what the
  commands need (`make fetch`, the demo toolchain image, the formal image) and about six minutes.
- When a recorded command changes its output, the cast is recorded again and the video rendered again; the
  casts show the output as it was at that commit.
- `jq` is used only in the recording, on the host; it is not a dependency of the checks or of the board kit.
- To drop the video: remove `docs/media/`, the README image line and the `video` targets.
