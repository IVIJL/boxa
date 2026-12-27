# 18 — Approve a guarded rebase in the browser or in a terminal

Status: done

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

- [x] A `git rebase` that starts one passes without a pause, a question or Docker when its command line and settings are of a kind measured as `ignored` in "A rebase that is still running" (plain, `--autostash`, `--onto`, upstream and branch arguments). `-i`, `--exec`, every option the guard does not know and every setting that can make it interactive still pause. The list is one of allowed forms, never of forbidden ones. Each allowed form is backed by a row of `tests/running-rebase.sh`; one that has no row gets measured or stays paused. `--continue` and `--skip` stay guarded, also after a conflict of a plain rebase.
  Exception: measured with Git 2.47.3 and 2.39.5; host Git 2.43.0 gave the same rows in host test 17, step 1.
- [x] A guarded command without a terminal whose state would run a program files a request and waits. No program line and no foreign strategy: it runs at once, as today. The request holds the operation, the Project, every line and strategy in full, and a fingerprint of the whole state that Git will read. Nothing a Container can write creates, changes or decides a request.
- [x] The Containers are not paused while the request waits for the owner. After Agree the guard pauses them, reads the state again and compares it with the fingerprint of what was shown. Any difference runs nothing and shows a new request. Equal: Git runs in the waiting command, in the caller's environment, and its exit code and output reach the caller. Prove it with a Container process that writes between the display and Agree, and between Agree and the pause.
  Host test 18, step 1: the tests passed with the real `docker pause`; step 2: a line written after the display gave `the state changed after it was shown` and a new request.
- [x] The page shows the operation, the lines with control characters replaced, as escaped plain text, and the commits already made by the rebase with their changes. It has Agree, Reject and Abort. Reject runs nothing and leaves the rebase in progress. Abort runs `git rebase --abort` or `git cherry-pick --abort` under the same pause. The session, CSRF and origin rules are those of the existing review pages.
  Host test 18, step 2: Abort with the real pause. A shell alias offers no Abort, see Comments.
- [x] The notification for a waiting request opens that page. Without a review server the guard starts one the way the launcher does, or says why it cannot.
  Host test 18, step 2 (the owner clicked) and step 4 (the guard started a new server).
- [x] Everything works with a terminal alone: `boxa review` lists waiting requests, shows one in full, and agrees, rejects or aborts it, with a confirmation on the terminal. Without a browser or a notification program the caller's message names the exact command. No step needs a graphical session. Nothing is decided without a terminal or an authorized browser session.
- [x] A request ends when it is decided, when the waiting command dies or is interrupted, when the state changes, but never because time passed (owner, 2026-12-25; the first version had a limit). A decision on an ended request runs nothing and says so. Two windows, or a browser and a terminal, cannot both decide one request. No path leaves a Container paused.
  Host test 18: no Container was paused at the end, with the real `docker pause`.
- [x] Without Docker the request says that nothing could be paused; Agree then still needs an equal fingerprint. The terminal question of issue 17 is unchanged.
- [x] `docs/protected-git.md`, `docs/review.md`, the `DANGER` block, the notification and the start-time warning describe both ways. Each new test fails without its fix; terminal flows are tested through a real pty.
- [x] Host run on WSL2: Continue in VS Code with a dangerous state, Agree, Reject and Abort from the notification, and the same request decided in a terminal with no browser involved.
  Host test 18, steps 2 and 3.

## Blocked by

Issue 17 (implemented).

## Comments

**2026-12-25:** Created on the owner's word. Owner decisions:

- He never wants to be sent to a terminal himself: he agrees or rejects in the web interface and that carries it out.
- Everything planned for the browser must also have a terminal-only path, for people who do not want or do not have a browser, for example on a VPS.
- A plain rebase should pass; the guard should catch the continue. This replaces "every starting `git rebase` pauses" of issue 17.
- Accepted from 17: a shell alias that mentions rebase or cherry-pick counts as `--continue`.

Orchestrator's proposal, shown to the owner before his go-ahead: Reject leaves the rebase in progress, Abort is a separate button, and the pause comes after Agree. Removing lines from the to-do and the wider dashboard stay in `boxa-dashboard`.

**2026-12-25, implementation (not reviewed):** `scripts/review/approval.py` is the exchange, `guard.py` waits and compares, the server and `boxa review show|agree|reject|abort` decide. Description and limits: `docs/protected-git.md`, "Deciding without the terminal of the command" and "A plain rebase".

- Exchange: files in `~/.local/state/boxa/git-guard/requests/` (0700), no socket and no port. The guard writes a request once and holds a lock on it while it lives. A decision is one word in a file created with `link`, so there is exactly one, and the kernel ends the request of a killed command. The guard reads only that word. The installation and doctor check that no Container mount reaches the directory; each request checks it again with the bind mounts of the Containers that run then, before it is filed and after Agree.
- Fingerprint: every file below `rebase-merge`, `rebase-apply` and `sequencer`, eleven files next to them (`HEAD`, `MERGE_MSG`, `CHERRY_PICK_HEAD`, ...), the commit of `HEAD`, `refs/rewritten`, and the staged content with its flags. A test changes every file of a real stopped rebase and more than 25 that it does not have, one at a time. Not covered, and stated: the content of the programs the lines start, and a commit a line names by a branch.
- Limits: 10 minutes per request (recorded in the root-owned configuration), then Reject. After five changes of the state the command gives up. The waiting command looks at the state once per second (5.6 ms) and at its caller ten times per second: a changed parent process or closed output pipes end the request.
- Plain rebase: nine new rows in `tests/running-rebase.sh`, 31 in all, same for 2.47.3 and 2.39.5. Three of them plant a whole state, before Git starts and in the `pre-rebase` hook after its check for a rebase in progress; nothing ran. `rebase --autosquash` with a `squash!` commit ran the agent's line with 2.47.3, although it is not interactive, and does nothing in 2.39.5, so it pauses, has no row, and `rebase.autoSquash=true` pauses too. The same for every other `rebase.*` value and for `includeIf "onbranch:"`.
- Cost: a plain rebase 87-100 ms through the wrapper against 4-5 ms (Python, one `git config`); `git status` unchanged (1.2-1.4 ms more, `git-guard.sh` was not edited). From Agree to the end of a short rebase 0.2 s without a Container.
- Tests: 405 pass, 0 skipped (350 before; 55 in `tests/test_review_approval.py`), `tests/test_provisioning.sh` 68 pass, shellcheck clean. 51 mutation runs each failed at least one test. Terminal decisions go through a real pty, browser decisions over HTTP with a session.

Design decisions and deviations:

- The notification's link is a single-use launch link for the request's page, valid as long as the command waits. The link of a proposal still needs a session. Without this, a click without a session would end in "run `boxa review open`", which the owner ruled out. The exposure is that of a launch URL, for up to 10 minutes instead of 2.
- Abort is compared like Agree, runs in the waiting command with the caller's environment and global options, and ends with exit code 1. A shell alias gets no Abort, because its text does not say what to abort.
- When the state changes so that no program is left, the command still asks again, as the criterion says. When no rebase is in progress any more, it ends.
- Changed from 17: a command whose three standard streams are all no terminal does not ask on the controlling terminal any more. An editor started from a shell keeps that shell's terminal, and the question would appear where nobody looks.
- Kept from 17: without Docker and without a terminal, a state that runs no program, and an interactive rebase, are refused. The contract files requests only for a state that runs a program.
- The first line the command prints is true before and after the decision, because an editor's error dialog is expected to show that line. What VS Code really shows is in host test 18.

**2026-12-25, Codex review of issue 18, round 1 (bbc869f..1e0cd0b):** two findings, both reproduced with a failing test and fixed.

- [P2] An empty file that is only announced (`git add -N`) and the same file staged gave one fingerprint, because `ls-files --stage` lists them alike. The intent-to-add flag of every entry now counts.
- [P2] With `GIT_INDEX_FILE` the fingerprint read the default index, not the one Git goes on with. The guard now asks Git for the index path in the call that already locates the repository, so there is no extra process, and compares that index.
- Review suite 407 tests. In the full parallel run one test (`test_nothing_the_agent_writes_after_the_pause_reaches_git`) failed once because the `docker pause` stand-in did not answer within 30 s on a loaded machine; the guard asked, as designed. The test alone passed 4 of 4 and the whole class passed again.

**2026-12-25, Codex review of issue 18, round 2 (bbc869f..43770e7):** clean. Open: host tests 17 and 18, and three owner answers (time limit 10 or 30 minutes, the one-time session of the notification link, a request instead of a refusal when Docker is stopped and the state is harmless).

**2026-12-25, owner's answers and what changed:**

- No time limit: "we cannot reject something the user has not managed to read", it may be the next day. The request waits as long as the command does. A restart of the machine or a closed editor ends it, nothing runs, and Continue asks again. The guard looks less often after ten minutes, restarts a crashed review server, and gives up on a changing state only when five changes come within a minute of each other.
- The one-time link of the notification stays, valid until it is used or the request ends. When it was used and no browser session is left, the server sends a new notification, so the way back never needs a terminal.
- With Docker stopped a harmless state is a request too instead of a refusal. The page works then, because the review server is a host process. Without a rebase in progress there is nothing to ask and the command ends with the reason.

**2026-12-25, Codex review of issue 18, round 3 (commit 1948a34):** one finding, reproduced with a failing test and fixed.

- [P2] The timer that starts a crashed review server again began anew with every request, so a state that changes every few minutes put the start off for good. The timer now belongs to the waiting command.

**2026-12-25, Codex review of issue 18, round 4 (43770e7..3eca8b5):** clean. Open: host tests 17 and 18.

**2026-12-25, closed on host evidence:** host test 18 passed (`.scratch/tmp/handoffs/host-test-18-result.md`, code of `f55bd12`). One test of `Server` fails while a protected Container runs on the engine and passed without one. Exception: Docker Desktop switched off was skipped with the owner's consent; that case is proven in tests only. Follow-ups: issues [20](20-danger-notification-page.md) and [22](22-guard-output-in-editors.md).

**2026-12-27, owner decision:** "The link of a proposal still needs a session" no longer holds. The notification of a proposal gets a one-time link too, see issue [23](23-proposal-notification-link.md).
