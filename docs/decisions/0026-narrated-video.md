# 0026. A narrated video built from the repository's numbers

Status: accepted

## Context

The demo video in `docs/media/demo.mp4` (ADR 0015) is 115.1 s of terminal recording with no sound, and its
first frame is an almost empty terminal. The event asks for a 2 to 3 minute video. A reviewer of an earlier
version could not see the problem in the first seconds and had no narration to follow.

## Decision

- A second, narrated video lives in `video/`: `video/demo.mp4`, 1920x1080, with burned-in captions, in the
  same colours as the README figures.
- Its inputs are tracked: the narration text (`video/skrip.json`, `sari` = caption, `baca` = the words read
  aloud where numbers or register names are spelled out), the HTML template `video/index.tmpl`, the fonts
  (`video/assets/fonts/`, SIL Open Font License) and the film values `video/filem.json`.
- `video/filem.json` is written by `tools/video_film.py` from `config/video_film.toml` and repository files:
  line start times and cue times from the spoken length of each voice file and the gaps in the config,
  scene times, the bits of the stuck word, the register table of `spec/bio_spec.py`, the rows of
  `repro/RESULTS.md` and the logo pixels. The template holds no number or time of its own.
- `tests/test_video_film.py` checks that the data keys match their sources, that every number in the captions
  and on screen has a row in `docs/MEASURED.md` (the rule the docs lint applies to the README), and that the
  template uses only keys the film file has.
- The terminal scene shows the output of a real `make repro` run with the waits shortened, and says so on
  screen. The board scene says the kit has not run on silicon.
- `docs/media/demo.mp4` stays as it is; the README links the narrated video.
- The voice files, the generated `video/index.html` and the render cache are not tracked, and neither is the
  run receipt the engine writes next to the video (`video/JANA.json`: hashes, loudness and voice settings of
  one build machine). `tests/test_video_film.py` checks that only the inputs and `demo.mp4`/`demo.srt` are tracked.

- The input files keep the names the video engine reads, which are Malay words: `skrip.json` (script),
  `filem.json` (film), and the keys `baris` (lines), `sari` (caption), `baca` (read aloud), `tempoh` (length),
  `suara` (voice lines), `mula` (start), `teks` (text keys), `maks_perkataan` (most words per caption) and
  `tanpa` (lines without a caption). Line ids are English words.

## Consequences

- A change of a number in the narration fails `make test` until `docs/MEASURED.md` has the row.
- New voice lines need the voice step and a new render; the tracked files say what was said and shown.
- To undo: delete `video/`, `tools/video_film.py`, `config/video_film.toml`, `tests/test_video_film.py`, and point the
  README link back to `docs/media/demo.mp4`.
