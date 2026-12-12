# 0041. A manual Pages run and a link preview for the checker

Status: accepted

## Context

ADR 0030 publishes the browser checker in `web/` with GitHub Pages from the `pages` job, which runs on a push to
main of a public repository. The repository turns public close to the deadline, after the last push. With a
push-only trigger the page would need an empty commit to go live. The page also had no icon and no link preview
tags, so a link to it in a chat app or on a judging form showed a bare URL.

## Decision

- `ci.yml` gains `workflow_dispatch`. The `pages` job runs on main for a push or a manual run, and still only when
  the repository is public. Once Pages is turned on, `gh workflow run ci.yml --ref main` publishes the page
  without a new commit.
- `web/index.html` names an icon (`favicon.svg`) and the Open Graph and Twitter card tags. The preview title and
  text repeat the page's `<title>` and description; the image is the link preview card `docs/media/social.png`,
  with its size from `config/social.toml`. The image URL is absolute, as link previews require.
- The two images keep one source in `docs/media/`. `make web-assets` copies them into `web/` (ignored by git);
  the `pages` job runs it before the upload, and `make web-serve` and `make web-shot` run it too.
- `tests/test_ci_pages.py` checks the trigger, the job condition, the copy step and the tags.

## Consequences

A private repository still skips the job, so CI stays green until the repository is public. If the page moves,
the two absolute URLs in `web/index.html` change with it.
