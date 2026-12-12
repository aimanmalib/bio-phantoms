# 0038. The form's required AI answer

Status: accepted

Amends: ADR 0016 (the form text) and ADR 0018 (the disclosure removed from the form text).

## Context

ADR 0018 removed the voluntary disclosure section from the README and from the form text, because the event rules
did not ask for one. The live submission form, read again on 12 December, has a field "How did you use AI and for
what?" that is required and asks the entrant to "Be specific." The copy-and-paste page left that field empty and
marked it optional, so the form could not be sent as prepared. It also marked "Why did you build it and what
problem does it solve?" as optional, and the form requires that field too.

## Decision

- `docs/submission/SUBMISSION.md` gets a `## How did you use AI and for what?` section, in the form's field order,
  that names the tools and what each was used for. This section is the only place in the form text that names them.
- `config/form_page.toml` takes the field from `SUBMISSION.md` and marks it and the "Why" field as required in the
  hint.
- The README, the Malay README and the write-up stay as ADR 0018 left them. Commits keep their `Assisted-by`
  trailer.
- `tests/test_submission.py` checks that the answer exists, is at most 60 words, and that the tool names appear in
  no other section; it also checks that both required fields are marked.

## Consequences

- The copy-and-paste page fills every field the form requires, except the personal details kept outside the repo.
- To undo: `git revert` the commit that adds this record and the status lines of ADR 0016 and ADR 0018.
