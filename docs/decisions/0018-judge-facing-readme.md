# 0018. Judge-facing README header

Status: accepted, amended by 0038

Supersedes: the disclosure bullet of ADR 0001 and the disclosure part of ADR 0016.

## Context

Judges open the repository page first and give it about two minutes. The old README opened with a line that
said the results were "replayed on a stock Dabao", which is not true yet: the board kit has not been run on a
board. It had no mark, no link to a video or a quick path near the top, and no section on tests. It also ended
with a voluntary disclosure section about how the work was written, which the event rules do not ask for.

## Decision

- The README opens with a centred header: a mark generated from settings (`tools/logo.py`,
  `config/logo.toml`, checked by `make logo-check`), the name, a licence badge, a one-line summary in English
  and Malay, a link line (video with its length, judge path, method, Malay README), one sentence with the main
  numbers, and the terminal recording.
- The summary says "with a replay kit for a stock Dabao" until a board result exists in `silicon/results/`.
- `## Judges in 2 minutes` follows the header: three commands and what each one prints.
- `## Tests` says what `make check` covers and gives the measured test count.
- `README.ms.md` is a short Malay summary, linked from the header.
- The voluntary disclosure section is removed from the README and from the form text. Commits keep their
  `Assisted-by` trailer.
- `make lint` now requires the headings `## Judges in 2 minutes`, `## Tests` and `## Limits` (`headings` in
  `config/lint.toml`) and ignores numbers inside HTML tags (image sizes, badge colours); text between tags is
  still checked.
- The README stays at most 150 lines; details stay in `docs/`.

## Consequences

- A number in the header still needs a row in `docs/MEASURED.md`.
- When a board run lands, the summary line and the silicon status change in the same commit as the result.
- To undo: `git revert` the commit that adds this record.
