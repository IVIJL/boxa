# 18 — Approve a guarded rebase in the browser or in a terminal

Status: in-progress

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

The Git guard of issue [17](17-safe-continue.md) asks on the terminal and
refuses without one, so Continue in an editor fails when the state would run
a program. The owner wants to press Continue in the editor and only agree or
reject, without going to a terminal. Someone on a VPS without a browser needs
to do everything in a terminal. Both are complete ways to the same decision.

Without a terminal the guard files a request with the review server, the host
notifies, and a page shows what would run. The waiting Git command goes on
after Agree and ends without running anything after Reject. The same request
can be shown and decided with `boxa review` commands alone. With a terminal
the question of issue 17 stays as it is.

The guard also stops pausing for commands that were measured to ignore a
later write.

## Acceptance criteria

- [ ] A `git rebase` that starts one passes without a pause, a question or Docker when its command line and settings are of a kind measured as `ignored` in "A rebase that is still running" (plain, `--autostash`, `--onto`, upstream and branch arguments). `-i`, `--exec`, every option the guard does not know and every setting that can make it interactive still pause. The list is one of allowed forms, never of forbidden ones. Each allowed form is backed by a row of `tests/running-rebase.sh`; one that has no row gets measured or stays paused. `--continue` and `--skip` stay guarded, also after a conflict of a plain rebase.
- [ ] A guarded command without a terminal whose state would run a program files a request and waits. No program line and no foreign strategy: it runs at once, as today. The request holds the operation, the Project, every line and strategy in full, and a fingerprint of the whole state that Git will read. Nothing a Container can write creates, changes or decides a request.
- [ ] The Containers are not paused while the request waits for the owner. After Agree the guard pauses them, reads the state again and compares it with the fingerprint of what was shown. Any difference runs nothing and shows a new request. Equal: Git runs in the waiting command, in the caller's environment, and its exit code and output reach the caller. Prove it with a Container process that writes between the display and Agree, and between Agree and the pause.
- [ ] The page shows the operation, the lines with control characters replaced, as escaped plain text, and the commits already made by the rebase with their changes. It has Agree, Reject and Abort. Reject runs nothing and leaves the rebase in progress. Abort runs `git rebase --abort` or `git cherry-pick --abort` under the same pause. The session, CSRF and origin rules are those of the existing review pages.
- [ ] The notification for a waiting request opens that page. Without a review server the guard starts one the way the launcher does, or says why it cannot.
- [ ] Everything works with a terminal alone: `boxa review` lists waiting requests, shows one in full, and agrees, rejects or aborts it, with a confirmation on the terminal. Without a browser or a notification program the caller's message names the exact command. No step needs a graphical session. Nothing is decided without a terminal or an authorized browser session.
- [ ] A request ends when it is decided, when the waiting command dies or is interrupted, when the state changes, and after a stated time limit. The time limit counts as Reject. A decision on an ended request runs nothing and says so. Two windows, or a browser and a terminal, cannot both decide one request. No path leaves a Container paused.
- [ ] Without Docker the request says that nothing could be paused; Agree then still needs an equal fingerprint. The terminal question of issue 17 is unchanged.
- [ ] `docs/protected-git.md`, `docs/review.md`, the `DANGER` block, the notification and the start-time warning describe both ways. Each new test fails without its fix; terminal flows are tested through a real pty.
- [ ] Host run on WSL2: Continue in VS Code with a dangerous state, Agree, Reject and Abort from the notification, and the same request decided in a terminal with no browser involved.

## Blocked by

Issue 17 (implemented).

## Comments

**2026-12-25:** Created on the owner's word. Owner decisions:

- He never wants to be sent to a terminal himself: he agrees or rejects in the web interface and that carries it out.
- Everything planned for the browser must also have a terminal-only path, for people who do not want or do not have a browser, for example on a VPS.
- A plain rebase should pass; the guard should catch the continue. This replaces "every starting `git rebase` pauses" of issue 17.
- Accepted from 17: a shell alias that mentions rebase or cherry-pick counts as `--continue`.

Orchestrator's proposal, shown to the owner before his go-ahead: Reject leaves the rebase in progress, Abort is a separate button, and the pause comes after Agree. Removing lines from the to-do and the wider dashboard stay in `boxa-dashboard`.
