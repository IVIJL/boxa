# 12 — Stop a Container from running code through host rebase state

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Close or bound the rebase limit that issue 04 left open. The agent can
write `.git/rebase-merge/git-rebase-todo`, and `git rebase --continue` on
the host runs the `exec` lines in it. Layout L3 does not cover this path.
Measure the attack first, then deliver the strongest protection that keeps
the agent's own rebase working in the Shared checkout. Work on disposable
checkouts only.

## Acceptance criteria

- [x] Reproduce on a fixture under L3, with the agent as a non-root user: (a) the agent creates rebase state from nothing and the host continues it, (b) the host starts an interactive rebase that stops on a conflict or an `edit`, the agent adds an `exec` line, the host continues. Record for each whether the host runs the line. Case (b) is an inference so far, case (a) was measured on a plain repository in issue 04.
- [x] List every other in-progress state file under `.git` that makes a later host Git command run a program or a shell line: `rebase-merge/`, `rebase-apply/`, `sequencer/`, bisect state, and what `git status`, `git commit` and `git merge --continue` read. Each entry is measured, with the Git version, or marked unverified.
- [x] Deliver a protection and prove it against the cases above. Candidates to measure, none decided: a host check that reports `exec` lines and rebase state the host did not create (in `boxa review git-layout check` and at Container start), a per-Container private rebase state, a host-side record of the todo that detects a change before continuing. The agent's own `git rebase`, including interactive and with conflicts, keeps working in the Container and its result stays visible on the host.
- [x] If no candidate blocks the attack, say so. Then the host gets a warning at the moment it matters, with the offending lines shown, and the docs name the exact host commands that stay outside the guarantee. A sentence that asks the user to remember who started the rebase is not enough.
- [x] Update `docs/protected-git.md` and the attack matrix to the measured result. Each new test fails without its fix.

## Blocked by

None — can start immediately. Issue [04](04-protect-git.md) is done.

## Comments

**2026-12-22:** Created on the owner's decision after issue 04 closed. The owner chose to handle the limit in its own issue inside this feature. Issue 10 (default protection) waits for it, because a default for all Projects makes the claim public.

- Known: locking `rebase-merge` read-only would take the agent's own rebase away, and ADR 0040 requires rebases to keep working.
- Known: Git has no hook that runs before `rebase --continue` and no setting that disables `exec`.
- Unverified: whether an empty `rebase-merge` mount point on the host makes Git report a rebase in progress. That decides the private-state candidate.

**2026-12-22, implementation (not reviewed, not committed):** The attack is confirmed and cannot be blocked by the layout. Delivered: detection and a warning.

- Measured, host Git 2.47.3. Under L3 with the agent in the pinned view (Git 2.39.5, rootless inner engine, agent as that engine's uid 0): a complete `rebase-merge` written from nothing runs on `--continue`; a line appended to a host rebase stopped on `edit` runs on `--continue`. On a plain repository: the same after a conflict stop and on `--skip`; `--abort`, `status`, `commit`, `log` and `diff` run nothing; an `exec` line in `sequencer/todo` during a cherry-pick is refused.
- The private-state candidate is dead: an empty `.git/rebase-merge` on the host makes `git status` report a rebase and `git rebase` refuse to start.
- Code: `gitlayout.rebase_findings` reads the to-do of `.git`, every submodule gitdir and every linked worktree. `check` lists the lines under "Not protected" with control characters replaced. `ReviewService.notify_rebase` runs in the `serve` loop and sends one notification per Project and distinct set of lines; `--no-notify` still logs.
- Tests: 8 in `tests/test_review_gitlayout.py` (`RebaseState`), 3 in `tests/test_review_gitcontainer.py` (`RebaseState`). The review suite is 201 tests, all pass in the Container. Removing the call in `check` fails 5 of the 8, dropping the `x` short form fails 1.
- Docs: `docs/protected-git.md` has the section "Rebase state: reported, not blocked" with the table R1–R7; `docs/review.md` names the warning.

Criteria 3 and 4 stay unticked. They need the owner:

- Criterion 3 asks for a protection. What exists is a report. The agent's own interactive rebase keeps working (tested in the L3 view).
- Criterion 4 asks for the offending lines in the warning. The notification deliberately omits them, because the agent writes them and a toast would carry its text to the user. The lines appear in `boxa review git-layout check`. Accept or reject this deviation.
- No warning at Container start: the launcher does not use the layout yet. It belongs to the issue that wires the launcher.
- Limits of the warning: the server polls once per second, it covers only Projects in the policy, and nothing starts it yet.
- Unverified: `rebase-merge/strategy` and `sequencer/opts` (a strategy runs `git-merge-NAME` from the host `PATH`; one attempt did not reach the merge), `rebase-apply`, `gpg_sign_opt`, bisect state, `git merge --continue`. No host run, no rootful engine with a non-root agent.

**2026-12-22, owner decisions:** The owner accepted "reported, not blocked" as the result (criterion 3) and the notification without the agent's lines (criterion 4). Condition from the owner: the report must be loud enough that nobody reads past it, and it must say that Boxa could not block this and that the lines need a real look.

Done for that condition: `check` returns the findings under their own key `danger`; the command prints a `!!! DANGER` block first (bold red on a terminal), names the two ways out, repeats the warning as the last line and exits with 3; the notification is titled "DANGER: do NOT continue the rebase yet" and says that Boxa cannot block the lines. One more test covers the command output. The docs state that a line written less than a second before `--continue` runs without a notification, and that none follows if the rebase then finishes.

Moved to [issue 13](13-launcher-wiring.md): the warning at Container start, starting `boxa review serve`, and the host run. Still open here: review (`/cr`) and commit.

**2026-12-22, review and closeout:** Codex review (`gpt-6.1-sol`, effort high, thread `01a29d53-234e-7e23-9767-0c7c885f833f`). Round 1: one P2, the report showed five program lines and cut long ones while telling the user to read every line. Fixed: every line is printed in full, one per row; past 500 lines or 4000 characters the report says the list is incomplete. Round 2: clean. The review suite is 203 tests and passes in the Container. All five criteria are ticked on Container evidence and the owner's decisions. Host evidence is requested in `.scratch/tmp/handoffs/host-test-12.md` and owned by issue 13.


**2026-12-22, host run and follow-up (not reviewed, not committed):** Host run of `tmp/handoffs/host-test-12.md` on `1fb1326` (WSL2, Docker 29.10.1, host Git 2.43.0): step 1, 13 `RebaseState` tests on the host engine, `OK`, 0 skipped; step 2, the `!!! DANGER` block comes first with the line in full and `exit code: 3`; step 3, the toast arrived, title and body shown in full, no `AGENT-TEXT`. Owner finding: the toast looked like an ordinary notification, and its text did not say what to do; a click opened the review start page, which says nothing about the rebase. Changed on the owner's approval: a new `Platform.warn` sends the DANGER notification with a red warning icon (`scripts/review/danger.png`, written to `%LOCALAPPDATA%\Boxa` by the toast script; `notify-send -u critical` on Linux), no click action and no `boxa review open` hint; the body says not to continue and that the check lists the lines and the ways out. 2 new tests, review suite 205 tests: 191 without Docker and 14 Git container tests on the host engine, all pass. The owner wants the rebase handled in a browser page with automatic `--continue` on "Agree"; that goes to the new feature `boxa-dashboard/NOTES.md` (grill first). Owner checked the new toast on the desktop: icon visible, text in full, the click opens nothing. Codex review (`gpt-6.1-sol`, effort high, thread `01a29db1-496d-7742-8bb6-4a42e5fc0709`): clean in round 1.

**2026-12-22, owner:** The `!!! DANGER` block was red in the host terminal. That closes the one point host test 12 left open (bold red on a TTY). The launcher work went to issues [13](13-launcher-wiring.md) and [14](14-review-service-lifecycle.md), the unmeasured states to [15](15-rebase-state-measurements.md).
