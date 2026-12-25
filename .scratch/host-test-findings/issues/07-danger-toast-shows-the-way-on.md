# 07 — A DANGER notification shows what to do in the lines Windows displays

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [20](../../protected-changes/issues/20-danger-notification-page.md)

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

- [ ] The command `boxa review show <id>` is in the first body line, for a notification with a link and for one without. The title still says not to continue the rebase or cherry-pick.
- [ ] The whole body of a DANGER notification fits the four lines the popup shows, also with a long Project name (cut the name, not the command) and for a cherry-pick. A test holds a length limit; the limit and where it comes from are written next to it.
- [ ] A notification without a link does not look as if a click would open something: its first line says to run the command in a terminal.
- [ ] The text still names the Project and the count only, never a line, a path or a strategy name from the state.
- [ ] The summary for several states and the "Git waits for your decision" notification are checked for the same fault, and changed in the same way when they have it.
- [ ] One state is still one notification: replacing, withdrawing and the quiet replacement after a server restart behave as before.
- [ ] Texts in `docs/` that quote the notification match.
- [ ] Host run on WSL2: the owner reads the command in the popup and says what the notification centre shows. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 20. Evidence: `.scratch/tmp/handoffs/host-test-20-result.md` (step 3, the finding on the cut text; step 4, points 1 and 3) and `20-toast-abort-full.png` in `.scratch/tmp/host-test-logs-2026-12-25/20-22/`. Seen on Windows 10.0.26300, code `7c47ce3`.

- The texts come from `alert` and `_hint` in `scripts/review/danger.py`; the hint is sent as the last paragraph. The toast itself is built in `scripts/review/platform.py`.
- The owner on the notification centre: only one line was there, it could not be expanded, "I read almost nothing from it".
- Whether Windows lets a clicked notification without a link stay in the centre was not looked at. If that is a small change it helps, but the visible command is the requirement.
