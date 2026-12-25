# 20 — Open the found rebase lines from the DANGER notification and resolve them there

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

When a Container writes rebase or cherry-pick state that would run a program
on the host, the review server sends the notification "DANGER: do NOT
continue the rebase yet". It has no click action. The owner clicked it during
the host tests and nothing happened. The text only sends him to a terminal
command.

A click opens a page for that state. It shows what would run and where it was
found, and lets the owner resolve it there. This needs no waiting Git
command and no Git guard: the state is found by watching the files, before
anyone continues. The page of issue [18](18-rebase-approval.md) belongs to a
Git command that already waits; this one comes earlier. Both show the same
state the same way.

Actions:

- **Remove the lines:** takes the program lines or the foreign merge strategy
  out of the state and leaves the rest of the operation in progress.
- **Abort:** `git rebase --abort` or `git cherry-pick --abort`, after saying
  what is lost.
- **Keep:** the owner knows the lines, for example from the agent's own
  `rebase --exec`. Nothing changes and this state is not announced again
  until it changes.

Continuing the rebase is not an action of this page. That stays with the Git
command and the guard.

## Acceptance criteria

- [ ] A click on the DANGER notification opens the page of that Project's state without a terminal step, also when the browser has no review session.
- [ ] The page shows the operation, the Project, every program line and strategy with the file it is in, and the commits already made. Text a Container wrote is escaped, with control characters replaced.
- [ ] Remove and Abort hold every Container that writes the Project, compare the state with what was shown, and change nothing when it differs; the page then shows the new state. No path leaves a Container paused.
- [ ] Remove leaves all other lines of the to-do, and Git can go on with them. Prove it with host Git 2.43.0.
- [ ] Keep holds for exactly the state that was shown. The same state is not announced again, also after a restart of the review server. Any change is.
- [ ] Everything also works with a terminal alone through `boxa review`, with a confirmation on the terminal.
- [ ] A click on an old notification does not end in a browser connection error without an explanation. Decide how: remove the notification when its state or server ends, or use an address that can always explain.
- [ ] The notification sent by the launcher when a Container starts without a terminal opens the same page.
- [ ] One state gives one notification. In host test 13 the launcher and the newly started review server both announced the same state.
- [ ] Host run on WSL2 with the real notification: Remove, Abort and Keep, each from the click.

## Blocked by

None. Shares the page and the fingerprint with issue [18](18-rebase-approval.md) (implemented, host test open).

## Comments

**2026-12-25:** Created on the owner's word during the host tests. His words: the notification with the exclamation mark "should certainly go to those lines, so that one can see what is going on and has options to solve it somehow". The three actions are the host agent's proposal, shown to the owner before his go-ahead; "Remove the lines" and "Abort" are also in `boxa-dashboard/NOTES.md`.

- The owner first expected the wrapper inside the Container. A wrapper there cannot stop this: the agent writes the state files directly, without Git (cases R1 and R2 of `docs/protected-git.md`). He then accepted the guard on the host, on the condition that ordinary Git work stays as it is and it speaks up only for something suspicious. Issue [17](17-safe-continue.md) stays as built.
- Host evidence on dead clicks: notifications of finished servers opened `127.0.0.1` ports where nothing listened ("cannot connect" in the browser), and once "This launch link is invalid, expired or already used". See `.scratch/tmp/handoffs/host-test-18-result.md`.
- The page for a used or ended link ("This launch link is invalid, expired or already used ... a new notification comes") does not say which case it is, so the owner took it for a fault during host test 18. It should say that the request has ended, and offer the way to what waits now.

**2026-12-25, owner:** Ordered issues 20, 21 and 22 as one AFK batch with native Opus 5.6.
