# 07 — A DANGER notification shows what to do in the lines Windows displays

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [20](../../../../protected-changes/issues/20-danger-notification-page.md)

## What to build

Windows cuts the DANGER notification. The popup shows the title and four lines
and ends at "... Boxa cannot block it."; the notification centre shows the title
and the Project only, and it cannot be expanded. So the owner never sees "Do not
run `git rebase --continue`", nor the way on without a browser, `boxa review show
<id>`. That way matters most when a click does not help: after the server ends,
a click removes the notification and opens nothing, and with a killed server the
browser reports a connection error. In both cases nothing is left on the desktop.

The most useful words have to come first, short enough to be seen.

## Acceptance criteria

- [x] The command `boxa review show <id>` is in the first body line, for a notification with a link and for one without. The title still says not to continue the rebase or cherry-pick.
- [x] The whole body of a DANGER notification fits the four lines the popup shows, also with a long Project name (cut the name, not the command) and for a cherry-pick. A test holds a length limit; the limit and where it comes from are written next to it.
- [x] A notification without a link does not look as if a click would open something: its first line says to run the command in a terminal.
- [x] The text still names the Project and the count only, never a line, a path or a strategy name from the state.
- [x] The summary for several states and the "Git waits for your decision" notification are checked for the same fault, and changed in the same way when they have it.
- [x] One state is still one notification: replacing, withdrawing and the quiet replacement after a server restart behave as before.
- [x] Texts in `docs/` that quote the notification match.
- [x] Host run on WSL2: the owner reads the command in the popup and says what the notification centre shows. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.
  Passed 2026-12-26 on `f5404d9`, see the comment. That the text is not enough for the owner is issue [15](15-danger-way-on.md).

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 20. Evidence: `.scratch/tmp/handoffs/host-test-20-result.md` (step 3, the finding on the cut text; step 4, points 1 and 3) and `20-toast-abort-full.png` in `.scratch/tmp/host-test-logs-2026-12-25/20-22/`. Seen on Windows 10.0.26300, code `7c47ce3`.

- The texts come from `alert` and `_hint` in `scripts/review/danger.py`; the hint is sent as the last paragraph. The toast itself is built in `scripts/review/platform.py`.
- The owner on the notification centre: only one line was there, it could not be expanded, "I read almost nothing from it".
- Whether Windows lets a clicked notification without a link stay in the centre was not looked at. If that is a small change it helps, but the visible command is the requirement.

**2026-12-25, implementation (not reviewed):** The body starts with the command, on a line of its own: "See it: boxa review show ID" with a link, "Terminal: boxa review show ID" without one. Then "Project NAME: N program(s) would run on this machine. Git guard: not installed." (or "installed.").

- Limit: 36 characters in a line of the body, 38 in the title, and title and body together five lines. Source: the popup of host test 20, where lines of 40 to 45 characters fit and one of 43 did not. It is written at `WhatWindowsShows` in `tests/test_review_danger.py`. The limit counts characters, so a name of only very wide letters can take one line more; the command stays first.
- The cherry-pick title is now "DANGER: do NOT continue cherry-pick", because the old one would take two lines. Names are cut to 20 characters, the names in a summary to 34.
- Both other notifications had the fault. Summary: "See it: boxa review list" (or "Terminal: ..."), then "N states would run programs in NAMES."; its title takes two lines and is counted so. Waiting Git command: "See it: boxa review show ID", then what waits and "Nothing runs yet."
- Dropped from the text: that Boxa cannot block it, the command not to run (the title says it) and the three answers. The page, `boxa review show` and the docs have them. `osascript` on macOS cannot be clicked, so the line for a link says "See it", not "Click".
- Not done: whether a clicked notification without a link can stay in the centre. That needs a Windows to try it.
- Tests: 3 new, 1 extended, 5 adjusted to the new text. All review tests and `test_host_python.py`: 531 pass, 0 skipped. Each new test failed with the old text, without cutting the names, and with other mutations.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 5. The popup shows the title and the whole body, nothing cut. The notification centre shows the title and the command with its ID, not the line about the Project. The owner did not type the command: it cannot be copied, and typing the ID is a nuisance. With the server killed he saw that something bad had happened, but not what to do. Both are issue [15](15-danger-way-on.md). Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
