# 15 — A DANGER notification says what to do next, without an ID to type

Status: in-progress

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [20](../../protected-changes/issues/20-danger-notification-page.md)

## What to build

The owner sees that something bad has happened, but not what to do. "See it: boxa
review show 42c0b5e1" does not say that this is a command for a terminal. A
notification cannot be copied from, and `boxa review show` without the ID ends
with an error, also when only one state waits.

Proposal: `boxa review show` without an ID shows the one thing that waits, or the
list when there are more. The first line of the notification is then "Click, or
run: boxa review show" with a link and "In a terminal: boxa review show" without
one (31 characters each, the limit is 36).

## Acceptance criteria

- [x] `boxa review show` without an ID prints the rebase state or Git command that waits when there is exactly one, the list when there are more, and says so when there is none. It decides nothing.
- [x] The first line of the notification is the one proposed above and has no ID. With several states (`boxa review list`) and for a waiting Git command the wording is the same.
- [x] The text fits the limit of issue [07](07-danger-toast-shows-the-way-on.md).
- [x] `docs/review.md` and `docs/protected-git.md` match.
- [ ] Host run on WSL2: with the server killed, the owner says from the notification alone what to do, and it works.
  Open. Guide: `.scratch/tmp/handoffs/host-test-findings-2.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-26:** Created from the host run of issue 07, step 5 (`.scratch/tmp/handoffs/host-test-findings-result.md`). It decides the last open criterion of protected-changes 20.

- The owner: "it is not clear from it what next, when a click takes me nowhere"; and on the terminal: "either it has to get into the clipboard somehow, or open the web so that I can copy it from there". `boxa review open` without an ID already opens the list in the browser.
- One notification took more than 6 s to be sent, the next one 1 s. The cause is not known.

**2026-12-26, owner:** "3x yes, do it all at once and then /cr", on the proposals for 14 (also `boxa remove`), 15, 16 and 17.

**2026-12-26, implementation:**

- `way_in` in `scripts/review/platform.py` makes the first line for all three notifications. `osascript` on macOS cannot be clicked, so there it says "In a terminal".
- A kept state does not count as waiting. A rebase that waits in a guarded command is also found as a state; the command stands for it when it shows the same programs, otherwise `show` would always have given the list there. An unreadable Project is named on standard error.
- The logs and the terminal messages keep the command with its ID: those can be copied.
- Tests: new ones for `show` in `test_review_danger.py` and `test_review_approval.py`, the macOS line in `test_review_notify.py`; the notification tests hold the new text.
- Not looked at: why one notification took more than 6 s.

**2026-12-26, Codex final review of 14 to 17** (uncommitted diff on `e7ad9fd`, `gpt-6.1-sol`, effort high, thread `01a2b192-1ab9-75e1-96b4-255c0a98f46a`): clean in round 2. Round 1 had one finding [P1], in 14, fixed.
