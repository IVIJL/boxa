# 15 — A DANGER notification says what to do next, without an ID to type

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [20](../../../../protected-changes/issues/20-danger-notification-page.md)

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
- [x] After the server was killed, the notification is replaced without a new alert by one without a link that names the terminal command. A click while the server runs stays as it is. (Added 2026-12-26, owner's decision.)
- [x] After the server was killed, the replacement pops up on the screen. An orderly end stays quiet. (Added 2026-12-26, owner's decision; replaces "without a new alert" above.)
- [x] Host run on WSL2: with the server killed, the owner says from the notification alone what to do, and it works.
  Failed 2026-12-26 on `5dcdcb9`, see the comment. On `b9dabad` the command was understood, but the popup had gone from the screen. Passed with the popup on `1a75ff0`.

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

**2026-12-26, host run on `5dcdcb9`** (`.scratch/tmp/handoffs/host-test-findings-2-result.md`, step 3): the texts, `show` without an ID and the orderly end passed. After `kill -9` the owner clicked, because the text offers it, got the browser's connection error, and Windows had removed the notification with the command. The owner: "I would click on it to see the show / there was a connection error, so useless, and now the notification is gone too".

**2026-12-26, owner:** "I want to watch the server" (variant b of the host agent): after the crash the notification is quietly replaced by "In a terminal: boxa review show", the click stays in normal operation. A crash of the whole WSL is a known limit.

**2026-12-26, implementation of the watcher:**

- `scripts/review/watch.py`: `boxa review serve` starts a process in a session of its own that waits on a pipe only the server holds. No polling, no pid. A server that ends in order writes a word first; otherwise the process does the same as the orderly end (`ReviewService.farewell`). It holds the server's lock meanwhile, so it never touches the notifications of the next server.
- It does not start a server, as decided. A state found but not yet recorded as announced when the kill came is announced as an alert, because no server may come for a long time.
- Also changed at the orderly end: a Git command that still waits keeps a notification without a click. Before, all of its notifications went away.
- A server started by hand now waits for the lock when no server runs, instead of saying "already running" while the notifications are replaced.
- A kill in the moment between showing a notification and writing that down gives a second alert, now with the terminal command: the process cannot know whether the first one was shown.
- Proposed changes lose their notification, as at the orderly end; the next server announces them again.
- A replaced notification that was still on the screen goes to the notification centre and does not pop up again.
- Tests: `tests/test_review_watch.py`, with real processes, `kill -9`, SIGHUP and SIGTERM to the whole process group, and a stand-in for `powershell.exe`; one new in `test_review_lifecycle.py`.

**2026-12-26, Codex final review of the watcher** (uncommitted diff on `5dcdcb9`, `gpt-6.1-sol`, effort high, thread `01a2b1ca-fd60-7012-92d9-6d36aba197aa`): three rounds, three findings [P2] fixed, one defended.

- Fixed: a `powershell.exe` that outlives the killed server could put the dead link back over the replacement. Senders now inherit `sender.lock`; the watcher and the next server wait for it, at most 30 s.
- Fixed: the whole takeover has one deadline of 40 s, so a new server does not give up waiting for the lock.
- Fixed: a new server that got the lock before the watcher did not wait for the old sender.
- Defended: when server and watcher are both killed during a send, and a new server is started and ended within the same seconds, the old link can come back. It needs four events within the seconds of one send and costs one stale notification; waiting there would hold Ctrl-C for up to 30 s.

**2026-12-26, host run on `b9dabad`** (`.scratch/tmp/handoffs/host-test-findings-3-result.md`): the watcher works as built. Within 0.9 s of `kill -9` the notification was replaced and the process had ended; the return of the server, the click and the orderly end passed too.

- The owner clicked the replacement first, nothing happened and Windows removed it. They would then have opened a terminal and typed the command. They did not say that they ran it; the agent did, with the server dead, and it showed the state.
- The owner on the window that went away: "if I were not at the computer I would not even know that there is one".
- **Owner's decision:** the replacement after a crash pops up on the screen. Proposed with it and not objected to: the orderly end stays quiet. Known cost: a warning already dismissed pops up once more after a crash.
- Not a fault of Boxa: WSL could not start Windows programs for some minutes (`UtilAcceptVsock ... accept4 failed 110`, kernel `page allocation failure: order:7`). No notification can be sent or replaced meanwhile.

**2026-12-26, implementation of the popup:** the watcher sends the replacement as an alert where a quiet one would take the popup off the screen, so only on WSL2 (`quiet_hides` in `scripts/review/platform.py`). This holds for a rebase state and for a Git command that waits. On Linux and macOS a quiet call takes nothing off the screen, so nothing changes there.

- Unchanged: the next server replaces quietly, which takes the popup off the screen again.
- Tests: one new and two extended; three failures with the watcher from before. `test_review_watch`, `_danger`, `_notify`, `_lifecycle`, `_approval`: 196, OK. No Windows has shown the popup yet.
- Codex review (uncommitted diff on `b9dabad`, `gpt-6.1-sol`, effort high, thread `01a2b22a-9e80-7bf2-ac3e-8a031ad14ffc`): clean in round 1.

**2026-12-26, host run on `1a75ff0`: passed** (`.scratch/tmp/handoffs/host-test-findings-4-result.md`).

- After `kill -9` the popup "In a terminal: boxa review show" came on the screen and was still there 15 s later. Once in the history, without a link; the watcher had ended. It took about 20 s, because WSL could not start Windows programs at that moment (kernel `page allocation failure: order:7`, twice, 10 s apart); on `b9dabad` it took 0.9 s.
- The owner again clicked first, nothing happened, and said they would go to the terminal and type the command. They ran it, through a `boxt` command made for the test copy, and it showed the state.
- After `kill -TERM` the popup went away, none came back, and one notification without a link stayed in the history.
