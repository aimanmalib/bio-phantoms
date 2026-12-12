# 0035. Four more scenes of the narrated video show real recordings

Status: accepted

## Context

After ADR 0034 the narrated video opened on a real run of `make demo`, but the scenes that state the main results
were still drawn: the errata-map counts, the post-link check and the rewrite, the `make repro` line (typed by the
page, with numbers copied from the replay table) and the board kit (a list of file names). A viewer could not tell
which of these came from running the code. The recorder and the clip renderer of ADR 0034 handle any command.

## Decision

- `config/video_clip.toml` holds one `[[clip]]` per recorded scene, each naming its scene of `video/filem.json`;
  `tools/video.py clip` renders each one the way ADR 0034 renders the opening clip. A scene can set its own number of
  rows and its own pause before each command, so a command appears about when the narration names it.
- Scene `s4r` scrolls the committed `docs/ERRATA-MAP.md` (`tools/video.py scroll`: class, cases, official and patched
  check columns) beside the count of words the official check misses.
- Scene `s5` runs `tools/check_bin.py` on the `stuck` binary that `make demo` builds: the official post-link check of
  the pinned bio-sim says PASS, the same check with the four patches reports `lui x11,0xff0`; then it lists the
  rewritten instructions of the `patched` build. The drawn pin traces stay beside it.
- Scene `s6` shows the recorded `make repro` run in place of lines the page typed.
- Scene `s8` runs the board kit, `silicon/run.sh`, against the fake console of the tests (`tools/fake_board.py`).
  The frame title and the first line of output say it is a fake console, not a board; its result files go to a
  temporary folder, never to `silicon/results/`, and the "Not yet run on silicon" label stays.
- The narration, its timing, the captions and the other scenes do not change. Each clip is a top-level `<video>` of
  `video/index.tmpl`, timed like its scene (ADR 0034).

## Consequences

- Five of the ten scenes show recorded terminal output. `tests/test_video_scenes.py` checks that each clip fills its
  scene and that the recordings say what the film says (case count, PASS and FAIL lines, replay count, fake-console
  label and score).
- Recording needs Docker and the network, as in ADR 0034; `tools/fake_board.py` also needs pyserial.
- To undo: restore the `s4r`, `s5`, `s6` and `s8` blocks of `video/index.tmpl` from the commit before this one, keep
  only the first `[[clip]]` in `config/video_clip.toml`, delete the four `video/assets/*.cast` and `*.mp4` files they
  name, `tools/check_bin.py`, `tools/fake_board.py`, `tests/test_video_scenes.py` and this row from
  `docs/DECISIONS.md`.
