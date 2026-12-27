# 19 — Review proposals with a terminal alone

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Proposals to protected files can only be read, approved, rejected and
restored in a browser session; `boxa review list` only lists them. The owner
decided on 2026-12-25 that everything the browser does must also work in a
terminal alone, for people without a browser, for example on a VPS. Give
`boxa review` commands that show a diff in full and approve, reject and
restore, with the same checks as the page.

## Commands

| Command | Does |
| ------- | ---- |
| `boxa review list` | as today, and ends with `show` instead of `open` for proposals |
| `boxa review show [ID]` | as today, also for a pending proposal, a decided one and a restore |
| `boxa review approve ID` | shows the proposal, asks, applies it |
| `boxa review reject ID` | as today for a Git command, now also for a proposal |
| `boxa review history` | the decisions of the last 30 days, as the History page |
| `boxa review restore ID` | shows the restore diff, asks, restores the version before that change |

`approve` is a word of its own: `agree` lets a waiting Git command run programs,
`approve` changes a protected file.

## Acceptance criteria

- [x] **Everything of the page.** Without a browser a user can list, read, approve and reject a proposal, read the history and restore a version. Decisions go through the same `ReviewService.decide` and `restore` as the page, not through a copy of their checks. A changed target, a changed policy, a symlink at the target, a layout that is not intact and a missing helper are refused with the same reason, and the agent's `boxa-review status` shows the same result.
- [x] **The whole diff.** `show`, `approve` and `restore` print the effect, target, destination, Project, scope, the agent's note labelled as written by the agent, and the full diff, never shortened. Two different versions never look alike, with the same rules as the page: control and format characters, non-ASCII code points, carriage returns, invalid bytes and a missing final newline are spelled out. Nothing from a Container (path, note, content) can send a control sequence to the terminal. After a long diff the effect, destination and scope are repeated right above the question.
- [x] **A person decides.** `approve`, `reject` and `restore` ask on the controlling terminal, and only `yes` goes on. Anything else, an empty answer, Ctrl-C and the end of input decide nothing, exit 1, and the proposal stays pending. Without a terminal: an error, exit 1, nothing decided. Piped input (`yes | boxa review approve ID`) does not answer. There is no flag or environment variable that does, also not for tests.
  Note: the shared question of issue 18 takes `yes` in any letter case; it was left as it is, because a change to it makes every installed Git guard outdated.
- [x] **Exactly what was shown.** The decision carries the digest and scope of the version printed before the question. If the proposal was replaced, decided or became stale while the question waited, nothing is applied and the text says why. A browser and a terminal, or two terminals, cannot both decide one proposal.
- [x] **IDs.** An ID can be shortened as for a Git command. One that fits more than one proposal, record, Git command or rebase state decides nothing and names the matches. `approve` on a Git command and `agree` on a proposal say which command is the right one. `show` without an ID counts pending proposals too: it shows the one thing that waits, or the list.
- [x] **Secrets.** A pending secret-bearing proposal is shown as on the page, after a line that says so and that the text stays in the scrollback of the terminal. After the decision no command prints its content, and `restore` gives the page's reason why it is not available. No content goes into a log, an error text or a process list.
- [x] **Without the review server** all of these commands work on what the host already has. `list` says when no server runs, because new proposals do not arrive then, and names the command that starts it.
- [x] **An interrupted decision.** A command killed at any point of `approve` or `restore` leaves the target whole, old or new. The next `boxa review` command that lists, shows or decides settles the record, also while a review server is running, which today does this only at its start. No leftover temporary file stays.
  Note: the agent's status file is repaired too, since the review fixes below.
- [x] **Notifications and texts.** A proposal's notification names `boxa review show`, as the others do, and goes away after a decision in the terminal. The page for a browser without a session, `boxa review list`, `--help` and `boxa help` name the terminal way. `open` stays.
- [x] **ADR 0040 is amended** in the same change: a decision is authorized by a review session in the host browser, or by a typed `yes` on a terminal of the same host user. It states the limit: an agent that runs on the host as that user can open a terminal and type the answer, as it can change the files directly. That is outside the Container boundary, and a password or PIN would not reliably stop it. A Container has no access to the review state and cannot decide. `docs/review.md` and `docs/protected-git.md` describe both ways.
- [x] **Proof.** Terminal decisions are tested through a real pty, the races of a browser and a terminal with real processes. Each new test fails without its fix. The existing review suite passes.
- [x] **Host run** on WSL2 with a disposable Project: a real proposal from a Container is read, rejected, approved and restored in a terminal with no browser involved, one of them over SSH or with no `DISPLAY` and no Windows programs on `PATH`; then one decided in the browser while a terminal question waits.

## Not in this issue

- A password, PIN or hardware confirmation (owner, 2026-12-26).
- Approving several proposals with one answer.
- A way for a Container to ask for a decision in its own terminal.

## Blocked by

Issue [18](18-rebase-approval.md), whose terminal commands set the pattern.

## Comments

**2026-12-26, owner decision:** A terminal decision needs a real terminal and a typed confirmation, as in issue 18. No password or PIN: an agent that runs on the host has the user's rights anyway, and a PIN would not stop it reliably. ADR 0040 gets this as an amendment together with the limit.

**2026-12-26, triage:** Criteria written on the owner's request, from the code of `7344d45`. Chosen here and not discussed with him: the names `approve`, `history` and `restore`; `yes` as the typed text, as in issue 18; a pending secret-bearing diff is printed after a warning, because the page shows it too. Coding backend not chosen yet.

**2026-12-27, owner decision:** The criteria, the names `approve`, `history` and `restore`, the typed `yes` and the display of a secret-bearing proposal after a warning are confirmed. Coding backend: native Opus 5.6, no fallback.

**2026-12-27, implementation:** Built: `approve`, `reject`, `history` and `restore` in `scripts/review/cli.py`, `show`, `list` and `open` for proposals and shortened IDs, and the text output in `scripts/review/terminal.py`. What is spelled out, the rows of a diff and the rows about a record come from `render.py` for both outputs. In a terminal a mark is written `<\r>`, text that looks like one has its `<` spelled out, and a row longer than the terminal goes on after `<wrapped>`, so versions differ also without a style. Every command that lists, shows or decides runs the server's start-up recovery first, now under the store's lock, which a decision holds from its journal to the end. It also removes temporary files a killed process left in the state and the outbox. The agent's status is written before the journal goes, a decision in the browser settles an interrupted one first, and Ctrl-C right after the rename keeps the journal.

Proven by `tests/test_review_terminal.py` (43 tests): real `boxa review` processes on a real pty, a real `boxa review serve` process for the races and beside each killed command, SIGKILL at each checkpoint and before each file is put in place. Each test was seen to fail with the code it covers broken. The whole review suite and `tests/help.sh` pass.

Not proven: the host run. Chosen where the criteria are silent: with standard output not on a terminal `approve`, `reject` and `restore` of a proposal ask nothing, because nobody could read what is decided; without a server these commands also delete what is older than 30 days, as the server does.

**2026-12-27, review round 1** (Codex, `4a7f9e3..38cc90e`): four P2, all fixed. A tab looked like spaces in the terminal, now it is a mark. A decision made between the arrival of a proposal and the server's first status for the agent was overwritten with `pending`. The 30-day cleanup of a running server could drop the record of an approval that was killed after the rename. A kill between saving a rejection, a refused approval or a replacement and telling the agent left the agent at `pending`; the record now carries a mark until the agent is told, and the next command finishes it. The four new tests and the widened diff test fail on `38cc90e`; 576 review tests pass.

**2026-12-27, review round 2** (`4a7f9e3..4989846`): two P2, both fixed. When the same content was submitted twice, only the first request learned the decision; the proposal now keeps up to 100 further requests and tells each of them. A space at the end of a line was not visible, in the terminal and on the page; spaces and tabs at the end are now marks in both. The new tests fail on `4989846`; 578 review tests pass.

**2026-12-27, review round 3** (`4a7f9e3..1276b26`): the six earlier fixes hold, one new P2, fixed. A command killed while it checked a Git proposal left the copy that Git reads in the system's temporary directory, with a credential if the proposal had one. The temporary files of a review command now lie in the review state directory, one locked directory per process, and the next command removes those whose process is gone. `gitcheck.py` is unchanged, so an installed Git guard stays valid. 580 review tests pass.

**2026-12-27, review round 4** (`4a7f9e3..35a938c`): the fix of round 3 holds, two new P2, both fixed. A host check that names a configuration key with a password in it was kept with the decided record and shown; a decided secret-bearing record keeps no host checks now, and a failed check of such a proposal names only its code. The check of destinations gave URLs to Git as arguments, visible in the process list, also before this issue; they go through the scratch configuration now. This changes `gitcheck.py`, so an installed Git guard needs `boxa review git-guard install` once after the update. 583 review tests pass.

**2026-12-27, review round 5** (`4a7f9e3..7187a26`): the fixes of round 4 hold, two new P2, both fixed. The snapshot of a secret-bearing proposal stayed for up to an hour when a newer one replaced it; now its content goes with every end, also when an interrupted decision is settled or an automatic operation is refused. An automatic `set-upstream` kept the whole configuration in history, with a credential elsewhere in the file; its record is classified like a proposal now. 585 review tests pass.

**2026-12-27, review round 6** (`4a7f9e3..21c600b`): clean, "No discrete correctness issues were identified". Open: the host run, written down as `host-test-19.md` in `.scratch/tmp/handoffs/`.

**2026-12-27, host run** (WSL2, Docker 29.10.1, code of `21c600b`, image `ivijl/boxa:latest`, a disposable Project; the typed answers went through tmux with the owner's consent, the owner clicked in the browser): passed.

- Real proposals from a Container were read, rejected, approved and restored in a terminal. `no` decided nothing and exited 1. `yes | setsid -w boxa review approve` decided nothing. The Container saw `rejected` and `applied`. Up to the end of the approval the server had no request for a page.
- The approval ran without `DISPLAY`, `WAYLAND_DISPLAY` and `powershell.exe` on `PATH`. A real SSH login was not tried.
- Reject on the page while a terminal question waited: the `yes` was refused with "no longer pending (rejected)", exit 1, nothing was written.
- Without a server `list` says so and names `boxa review serve`; `history` works. `temp` and `journal` were empty at the end.
- The notifications came and went away after the decisions. The owner did not confirm their exact text.

Two findings, neither against these criteria: a click on a proposal's notification needs `boxa review open` first, now issue [23](23-proposal-notification-link.md), and `boxa remove` fails on a stopped Container, now [remove-stopped-container 01](../../archive/2026-12/remove-stopped-container/issues/01-remove-with-a-stopped-container.md).
