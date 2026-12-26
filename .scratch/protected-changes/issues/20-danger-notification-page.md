# 20 — Open the found rebase lines from the DANGER notification and resolve them there

Status: done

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

- [x] A click on the DANGER notification opens the page of that Project's state without a terminal step, also when the browser has no review session.
- [x] The page shows the operation, the Project, every program line and strategy with the file it is in, and the commits already made. Text a Container wrote is escaped, with control characters replaced.
- [x] Remove and Abort hold every Container that writes the Project, compare the state with what was shown, and change nothing when it differs; the page then shows the new state. No path leaves a Container paused.
  This engine has no freezer, so the tests use `SIGSTOP` in place of `docker pause`. The real pause was proven in host test 20.
- [x] Remove leaves all other lines of the to-do, and Git can go on with them. Prove it with host Git 2.43.0.
  Proven with Ubuntu's `git 1:2.43.0-1ubuntu7.5` in a container, not on the host itself.
- [x] Keep holds for exactly the state that was shown. The same state is not announced again, also after a restart of the review server. Any change is.
- [x] Everything also works with a terminal alone through `boxa review`, with a confirmation on the terminal.
- [x] A click on an old notification does not end in a browser connection error without an explanation. Decide how: remove the notification when its state or server ends, or use an address that can always explain.
  Host test 20: Windows removes the toasts when the state is decided or the server ends, and a used link is explained. Open: after `kill -9` a click ends in the browser's connection error, and the terminal command was not visible in the notification. [Issue host-test-findings 07](../../archive/2026-12/host-test-findings/issues/07-danger-toast-shows-the-way-on.md) made it visible. The owner still could not tell what to do next, so this waits for [host-test-findings 15](../../archive/2026-12/host-test-findings/issues/15-danger-way-on.md), where a process now replaces the notification of a killed server. Its host run passed on `1a75ff0`: the replacement pops up and names the terminal command. A click between the kill and the replacement still ends in the connection error.
- [x] The notification sent by the launcher when a Container starts without a terminal opens the same page.
- [x] One state gives one notification. In host test 13 the launcher and the newly started review server both announced the same state.
- [x] Host run on WSL2 with the real notification: Remove, Abort and Keep, each from the click.
  Passed 2026-12-25, see the comment.

## Blocked by

None. Shares the page and the fingerprint with issue [18](18-rebase-approval.md) (implemented, host test open).

## Comments

**2026-12-25:** Created on the owner's word during the host tests. His words: the notification with the exclamation mark "should certainly go to those lines, so that one can see what is going on and has options to solve it somehow". The three actions are the host agent's proposal, shown to the owner before his go-ahead; "Remove the lines" and "Abort" are also in `boxa-dashboard/NOTES.md`.

- The owner first expected the wrapper inside the Container. A wrapper there cannot stop this: the agent writes the state files directly, without Git (cases R1 and R2 of `docs/protected-git.md`). He then accepted the guard on the host, on the condition that ordinary Git work stays as it is and it speaks up only for something suspicious. Issue [17](17-safe-continue.md) stays as built.
- Host evidence on dead clicks: notifications of finished servers opened `127.0.0.1` ports where nothing listened ("cannot connect" in the browser), and once "This launch link is invalid, expired or already used". See `.scratch/tmp/handoffs/host-test-18-result.md`.
- The page for a used or ended link ("This launch link is invalid, expired or already used ... a new notification comes") does not say which case it is, so the owner took it for a fault during host test 18. It should say that the request has ended, and offer the way to what waits now.

**2026-12-25, owner:** Ordered issues 20, 21 and 22 as one AFK batch with native Opus 5.6.

**2026-12-25, implementation (not reviewed):** Description and limits are in `docs/protected-git.md`, "Resolving the state before anybody continues it", and `docs/review.md`, "Old notifications".

- Built: `scripts/review/danger.py` finds, announces and resolves states; page `/s/<id>`; `boxa review show|remove|abort|keep|open <id>`, and a line in `boxa review list` and on the overview. A state is one operation in one gitdir. The guard is not needed; its finder, fingerprint and keeper are reused, not copied.
- Remove and Abort run in a process of their own, so killing the server or the terminal leaves nothing paused. When that process and its keeper are killed at once, the server unpauses by the guard's record within 30 seconds.
- A decision and a guarded Git command exclude each other by a lock per Project in the guard's state directory. An installed guard from before this commit does not take that lock; the look for a running Git and for `index.lock` still covers it.
- A decision also binds what Abort would lose, because a planted state can name any commit as its start.
- Docker does not answer: nothing changes at first; a second question offers to go on without the pause. A stopped Container is not looked at.
- Old notifications: removal, not a permanent address, because that would need a permanent service. **Limit:** a server that is killed removes nothing. Until the next one starts, a click on its toast ends in the browser's connection error; the toast itself says "If no page opens, or in a terminal: boxa review show ID". On Linux a click does not depend on the server, but the launcher's warning without a server has no click.
- A restart, or a used link without a session, replaces the notification without a new alert. Three or more states at once give one summary. A notification that failed is tried again after a minute.
- Keep compares everything the guard compares. So a staged file is a change, and each step of an agent's running `rebase --exec` announces a kept state again. A state that ended and comes back is announced again: it is a new operation.
- **Deviation:** no Abort in a linked worktree, in a submodule that is not converted and in a Project whose protection is not intact. A Container can write the Git pointers or configuration there, so host Git would run what it names. The page says so; Remove works.
- Measured, the same with Git 2.47.3 and 2.43.0: without a strategy Git passes over strategy options it does not know, so they stay. An empty to-do is refused only while `done` is missing; then Remove writes `noop`. Git's to-do has no line continuation, and nothing after a NUL byte runs.
- Tests: 58 new (56 in `test_review_danger.py`, 2 in `test_review_notify.py`), each failed under at least one mutation. All review tests and `test_host_python.py`: 520, 0 skipped. `test_review_danger.py` also with Git 2.43.0 and with Python 3.11, there without its 5 Container tests; `test_review_guard.py` with Python 3.9.25, without its Container tests. `tests/test_provisioning.sh` 72 pass; shellcheck clean. The toast scripts parse in PowerShell, but no Windows ran them.

**2026-12-25, Codex final review, round 1:** Two findings [P2], both reproduced with a failing test and fixed.

- **A decision did not bind what the listing cuts** (`danger.py`). With over 50 newer commits, the saved branch could move to an older private commit and Abort still ran. The digest now has every lost commit and the commit the branch stands on. The same fault nearby: a branch name that is not UTF-8, or ends in a no-break space, was taken for no branch, so the page said that nothing is lost. Names are now read as bytes. The other cut values (program lines, commits already made) are covered by the fingerprint.
- **A link was sent after the end of the server** (`cli.py`). The sweep went on when a notification took longer than 5 seconds, and this also held for waiting Git commands (issue 18) and proposals. Now nothing is sent once the server ends, and the farewell waits for the one being sent, at most 40 seconds. What was not sent is not recorded, so the next server announces it. `server.json` goes away before that wait, and a launched server waits up to 60 seconds (was 15) for one that ends.
- Tests: 5 new in `test_review_danger.py`. All review tests and `test_host_python.py`: 526, 0 skipped.
- Found while fixing: a NUL byte in `rebase-merge/head-name` or `orig-head` ended the page and `boxa review show` with an error instead of a reason. Such a state is now shown as one that cannot be read, and nothing can be decided about it there. 1 new test.

**2026-12-25, Codex final review, round 2:** round 1 closed, one new finding [P2], reproduced with a failing test and fixed.

- **Slow notifications added up at the end of the server** (`danger.py`, `cli.py`). One in flight and one farewell per state could hold the server's lock longer than the 60 seconds a new server waits, so no server was left. All of the end now has one deadline of 40 seconds, after which no notification is started, and the new server waits 90 seconds. A state left without a notification gets one from the next server.
- Tests: 1 new. All review tests and `test_host_python.py`: 528, 0 skipped.

**2026-12-25, Codex final review of the batch 20-22** (`f55bd12..7c47ce3`, `gpt-6.1-sol`, effort high, thread `01a2acc9-9d67-7200-b37d-f8e485d22515`): clean in round 3. Open: host test 20 (`.scratch/tmp/handoffs/host-test-20.md`).

**2026-12-25, host test 20 on `7c47ce3`: passed with one finding** (`.scratch/tmp/handoffs/host-test-20-result.md`; Windows 10.0.26300, a real Container from the launcher, image built from this commit).

- One notification at a start without a terminal; the new server did not repeat it. Remove, Abort and Keep each from the click. The Container was paused for about 0.6 s and ran again, none of the programs ran. A changed state was refused and shown anew. The terminal commands passed too.
- Old notifications: gone after a decision, also from the screen; after an ordered end of the server one without a link stays; the next server replaces quietly; a used link answers 403 and says why.
- **Finding:** Windows shows the title and four lines, the notification centre less. The text ended before `boxa review show ID`, and a click on a notification without a link or with a killed server removes it. This is host-test-findings 07 and the reason why this issue stays open.

**2026-12-26:** Closed. The last open criterion passed in the host run of [host-test-findings 15](../../archive/2026-12/host-test-findings/issues/15-danger-way-on.md) on `1a75ff0`.
