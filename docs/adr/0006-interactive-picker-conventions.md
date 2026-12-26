# ADR 0006 — Interactive picker conventions

- **Status:** accepted
- **Date:** 2026-05-04

## Context

`docker-run.sh` had four interactive selection sites with copy-pasted logic
and divergent UX:

| Site             | Mode  | "Expand all" sentinel    | Fallback shortcuts        |
|------------------|-------|--------------------------|---------------------------|
| `pick_container` | one   | optional `with_all`      | numbered only             |
| `remove`         | one   | always "* Remove all"    | numbered only             |
| `blocked`        | many (fzf) | "* Allow all"       | numbered + `a`/`q`        |
| `deny`           | many (fzf) | none                | numbered + `q`, **single-only fallback** |

Each site re-implemented `command -v fzf` detection, the numbered fallback
loop, and the cancel/expand keys — with subtle drift. `deny` was the
clearest bug: fzf path was `--multi`, fallback was single-select. No module
owned "interactive selection" as a concept; adding a new shortcut, changing
the cancel key, or extending the no-fzf UX required edits in three or four
places.

## Decision

Introduce `lib/picker.sh` as the single owner of interactive selection.

**Two functions, not one with a flag.** Bash flag-parsing for a boolean
switch is verbose and error-prone; a separate name is cheap.

```bash
picker::one  --prompt "<p>" [--header "<h>"] [--first-option "<s>"] [--last-option "<s>"]   # single
picker::many --prompt "<p>" [--header "<h>"] [--first-option "<s>"] [--last-option "<s>"]   # multi
```

**Stdin = items, stdout = selection.** Items arrive as one-per-line on
stdin. Selection is printed on stdout (newline-separated for `picker::many`
when multiple are picked). Returns 1 on cancel or empty input.

**`--first-option` as a sentinel.** When set, the option string is
prepended to the menu (rendered as `a)` in the fallback) and returned
verbatim if the user picks it. Caller string-compares the return value to
its own sentinel to detect "expand all". This keeps the picker neutral
about what "all" means — `pick_container` interprets it as "stop all
running", `remove` as "wipe all volumes", `blocked` as "allow every blocked
domain".

**`--last-option` for an option that must not be preselected.** fzf preselects
the first line, so with `--first-option "* Stop all"` Enter alone stopped every
Container. `--last-option` puts the sentinel at the end of the menu, in the
fallback too, where it gets the next letter after the first-options. fzf always
gets `--cycle`, so Up from the first line reaches it with one key. Such a menu
also gets `--no-sort`: fzf otherwise puts the best match first, and "al" + Enter
took "* Stop all" instead of `boxa-alpha`. `--no-tac` keeps a user's
`FZF_DEFAULT_OPTS` from turning the list around. `boxa stop` uses it, and
`boxa remove` for "* Remove all" and "* Purge all paths" (added 2026-12-26).

**Unified fallback UX:** numbered list, `a` shortcut for first-option,
`q` to cancel. `picker::many` accepts comma-separated indices (`1,3,5`,
spaces tolerated). fzf, when present, gets `--multi` for `picker::many`.
fzf always gets `--no-select-1`, so a user's `FZF_DEFAULT_OPTS` cannot choose a
lone item without a question (added 2026-12-25).

**`--header` for caller context.** fzf takes over the full screen and
clears everything that was on it, so any error or status line the caller
wrote to stderr just before launching the picker is invisible by the time
the user is choosing. `--header` threads that context inside the picker:
fzf renders it via its own `--header` option (sticky above the prompt);
the numbered fallback prints it to stderr just above the option list.
Added 2026-05-21 for `agent-browser-broker.sh`'s missing-session fallback
(ADR 0010), but generally applicable to any picker site that needs the
user to see *why* they're picking.

**`--accept-query` for prompts that invite a paste.** A picker whose prompt
reads like a value prompt (the forge token-source menu, for example) gets
values pasted into it: fzf matches nothing, Enter exits 1, and the paste is
lost with no explanation. With `--accept-query`, free text that matches no
item is returned on stdout with exit 0 (fzf via `--print-query`; the
fallback returns any input that is not a letter, number, `q` or comma
list). Esc, `q` and empty input still cancel. The picker never echoes the
accepted text to stderr because it may be a secret; the caller decides
whether the text is meaningful. Added 2026-09-07 after a GitLab token was
pasted into the `forge` token-source menu.

**Data is deleted only for a Project named in full.** One key in a picker must
not delete data: `boxa stop --clean playground` had no such Container, opened
the picker with another Boxa preselected, and Enter would have deleted its data.
So `boxa stop --clean NAME` without such a Container is an error and opens no
picker. `boxa stop --clean` without a name opens it without "* Stop all", and
after the choice, before anything is stopped, asks the person to type the name
of the Project. A name given on the command line is not asked for again.

`boxa remove` follows the same rule. Without a name or a path it asks, after the
choice, for exactly what the picker showed: the name, or the path for an entry
that has only a path. "* Remove all" stays, but it lists the Projects and wants
the text `remove all`; the list it shows is the list it deletes. The path picker
for a name with several paths does not ask again: the name was typed.

**`picker::confirm` for that question.** It shows what is deleted, reads one line
from the terminal and returns 0 only for exactly the `--expect` text. Anything
else, also an empty answer, Ctrl-C and the end of input, prints the `--refusal`
text and returns 1, with no second try. No environment variable or flag answers
it, also not for tests: that would be a way to delete data without a person. The
tests type on a real pty. Without a terminal it refuses (added 2026-12-26).

**Pure-logic core (`_picker::select`).** The selection parser is split out
from the I/O-rendering wrapper so it can be exercised by `tests/picker.sh`
without a tty or fzf. The wrapper renders the menu to stderr, reads from
stdin, then delegates parsing to the pure function.

## Behavior changes for callers

- `pick_container` and `remove` gain `q` (cancel) and `a` (expand-all
  shortcut where applicable). Numbered input still works.
- `blocked` fallback gains comma-multi (`1,3,5`), matching its fzf
  `--multi` path. Previously single-only.
- `deny` fallback gains comma-multi, matching its fzf `--multi` path.
  Previously single-only — closes the inconsistency that was effectively a
  bug.

## Out of scope

- **bats harness.** `tests/picker.sh` follows the same plain-bash pattern as
  `tests/naming.sh`. Test harness adoption is its own decision.
- **fzf I/O testing.** Tests focus on `_picker::select`. Mocking fzf would
  require either a fake binary on `PATH` or a more elaborate harness, and
  fzf's own behavior is not the surface under test.
- **A yes-no question.** No call site needs one. `picker::confirm` is not one: it
  asks for a text, because `y` is as easy to press as Enter.

## Consequences

- The four selection sites in `docker-run.sh` shrank by ~70 lines net.
- A future fifth site (or an extension to multi-select with a default
  set, fuzzy-filter in fallback, etc.) is a single-edit change in
  `lib/picker.sh`.
- A pre-existing `deny` fallback bug (single-only when fzf was multi) is
  fixed as a side effect of unifying the UX.
- `tests/picker.sh` can be run directly (`bash tests/picker.sh`) to verify
  the parser; the I/O path remains exercised by manual use of the
  surrounding subcommands.
