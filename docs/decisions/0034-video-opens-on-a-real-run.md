# 0034. The narrated video opens on a real run of make demo

Status: accepted

## Context

The narrated video (ADR 0026) opened on a drawn scene: the C line, a cycle counter and two pin traces. The first
terminal output a viewer saw was the replay scene, more than a minute in. A viewer could not tell from the first
seconds that the result comes from running the code rather than from a slide. The terminal recorder of the older
video (`tools/video.py`, ADR 0015) already records commands under asciinema and checks the casts for host paths.

## Decision

- The opening scene shows a real asciinema recording of `make demo`, made with `tools/video.py record` and its own
  settings, `config/video_clip.toml` (84 by 16 terminal, one command). It is recorded after one warm-up run, so the
  screen shows the three builds and their results, not image downloads.
- `tools/video.py clip` turns the cast into `video/assets/make-demo.mp4`: no captions, no audio, played at real speed;
  the one long wait (the builds and the three simulations) is cut to `idle_time_limit` and the last screen is held to
  the length of the opening scene. The frame title states both lengths; `tools/video_film.py` reads them from the
  cast and the config.
- The drawn pin traces stay beside the terminal; their cycles come from `demo/stuck/RESULTS.md`, the table that run
  writes. The pinned simulator writes no waveform in the demo configuration, so no VCD is drawn.
- The clip is a top-level `<video>` element in `video/index.tmpl`, timed like the scene, because the renderer does not
  time a video inside a timed element. The narration and its timing do not change.

## Consequences

- The first frame of the film is a real command and its output; the stuck, control and patched result lines are on
  screen before the narration says "never".
- Recording needs Docker and the network (`make video-clip-record`); rendering the clip needs only agg and ffmpeg.
  `tests/test_video_clip.py` checks that the recorded results match the committed demo table.
- To undo: remove the `<video id="s1-term">` element and the `#s1-frame` block from `video/index.tmpl`, then
  `config/video_clip.toml`, the two `video/assets/make-demo.*` files and this row from `docs/DECISIONS.md`.
