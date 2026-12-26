# 14 — `* Stop all` is the last entry of the `boxa stop` picker

Status: done

## Parent

[ADR 0006 — Interactive picker conventions](../../../../../docs/adr/0006-interactive-picker-conventions.md)

## What to build

`* Stop all` was the first line of the picker, and fzf preselects the first line.
So Enter alone stopped every Container, also after a mistyped name. It has to be
the last entry, and Up from the first line has to reach it with one key.

## Acceptance criteria

- [x] `* Stop all` is the last entry, with and without a name, with and without `--clean`, in fzf and in the numbered list.
- [x] Up from the first line goes to it.
- [x] Enter alone, and Enter after a part of a Container's name, chooses a Container and not `* Stop all`.
- [x] The same for `* Remove all` and `* Purge all paths` of `boxa remove`.
- [x] Review.

## Blocked by

None — can start immediately.

## Comments

**2026-12-26, owner:** "Yes, put it at the end, but ideally Up takes me straight to the end."

**2026-12-26, implementation:**

- `lib/picker.sh` has `--last-option`; `boxa stop` uses it. In the numbered list it keeps the letter `a` and is printed last. fzf gets `--cycle` in every Boxa picker.
- Found on the way: fzf puts the best match first, so "al" + Enter took `* Stop all` and not `boxa-alpha`. A menu with a last-option now gets `--no-sort`. A filter that matches only `* Stop all`, such as "stop", still chooses it.
- Tried on a pty with the real fzf 0.44.1 against the stand-in `docker` of `test_stop_name_pty.py`: Enter, Up, Up twice, "al", "a", "stop", Esc. That run is not part of the test suite, because the Container has no fzf.
- Tests: `picker.sh`, `stop-all.sh`, `remove.sh`, `help.sh`, `ssh.sh`, `agent-browser-broker.sh`, `test_stop_name_pty`, `test_mcp_apply` pass.
- Codex review, round 1 [P1]: `--tac` in the user's `FZF_DEFAULT_OPTS` turned the list around, so Enter alone took the last-option. Such a menu now gets `--no-tac`; tried with the real fzf 0.44.1 and 0.24.0.
- `boxa remove` had the same fault and does not ask again, so Enter alone deleted the data of every stopped Project. On the owner's word `* Remove all` and `* Purge all paths` are last too.

**2026-12-26, Codex final review of 14 to 17** (uncommitted diff on `e7ad9fd`, `gpt-6.1-sol`, effort high, thread `01a2b192-1ab9-75e1-96b4-255c0a98f46a`): clean in round 2. Round 1 had one finding [P1], in 14, fixed.
