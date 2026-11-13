# 0001. Scope, language and license

Status: accepted

## Context

This repository is a research and tooling project about the BIO block of the Baochip-1x. Its readers are engineers:
the upstream maintainers, people who write BIO programs, and judges of the Dabao Open Hardware Hackathon. It has no
end-user interface and no end users.

Some general project rules used by the author apply to products with users: text in two languages from the first
day, and a designed user interface. Neither applies here.

## Decision

- **Scope.** Specification, RTL sweep, bounded model checking, upstream tool patch, and a board replay kit that uses
  stock firmware only. No hardware build, no custom firmware, no web interface.
- **Language.** All tracked text is English. Working notes in other languages stay outside the repository.
- **No UI rule.** The bilingual-text and product-UI rules are recorded as not applicable: there is no UI.
- **Configuration.** Values that may change (upstream pins, sweep ranges, time limits, board settings) live in
  `config/*.toml`, not in code. Machine-local settings go in `config.local.mk`, which is not tracked.
- **License.** Apache-2.0, the same as `baochip/bio-sim`, so changes can move upstream easily.
- **Upstream RTL.** Not copied (it is CERN-OHL-W-2.0). It is fetched at build time from pinned commits and checked
  against pinned SHA-256 hashes (`config/upstream.toml`).
- **Disclosure.** Commits written with an AI agent carry the trailer `Assisted-by: Claude Code`; the README has an
  `## AI disclosure` section.

## Consequences

- `make check` runs a documentation lint that enforces the English-only, no-host-path and number-sourcing rules.
- Anyone can rebuild from a clean clone with Docker and network access to GitHub; no local files are required.

## Rollback

Each point is independent. Changing the license would need agreement from every contributor; the other points can
be changed by a new decision record.
