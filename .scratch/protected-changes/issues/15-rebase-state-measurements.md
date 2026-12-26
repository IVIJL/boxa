# 15 — Measure the Git in-progress states that issue 12 left unverified

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Issue 12 measured the rebase to-do (R1–R7 in `docs/protected-git.md`) and
marked the rest "not measured". Measure each remaining state with a crafted
file and a host Git command, on disposable checkouts. This is a measurement
of Git, independent of the launcher.

## Acceptance criteria

- [x] `rebase-merge/strategy` and `sequencer/opts`: craft a state where the remaining pick needs a real merge (the attempt in issue 12 hit a fast-forward), put a `git-merge-NAME` program on the host `PATH`, and record whether `git rebase --continue` or `git cherry-pick --continue` runs it. Also record whether the agent can make the host run a program it wrote, or only one that already sits on the host `PATH`.
- [x] `rebase-apply` (`git am`, non-interactive rebase), `gpg_sign_opt`, bisect state (`BISECT_RUN`, `git bisect run` resumed on the host) and `git merge --continue`: each tried with a crafted state. Record for each whether a host command runs a program or shell line, with the Git version.
- [x] Every state that runs something is added to `gitlayout.rebase_findings`, to the `DANGER` block and to the notification, with a test that fails without the change. A state that runs nothing gets a row in the table and no code.
- [x] `docs/protected-git.md` loses its "Not measured" paragraph: each state is a measured row or is named as still unverified with the reason.
- [x] One host run on WSL2 repeats the cases that ran something, with the host's Git version.
  Host test 15: R8 to R10 and R14 gave the same result with host Git 2.43.0, R11 ran nothing.

## Blocked by

None — can start immediately.

## Comments

**2026-12-22:** Split from issue 13 at the owner's triage. It blocks issue 10, because a default for all Projects makes the claim about rebase state public.

**2026-12-22, measurement and detection (not reviewed):** Measured on disposable repositories under a temp directory, host Git 2.47.3 (this Container's Git, outside the pinned view), agent writes in the L3 view with Git 2.39.5. Rows R8–R17 in `docs/protected-git.md`.

- `rebase-merge/strategy` (R8, R9): runs. With a pick that needs a real merge (host rebase stopped on a conflict or on `break`), `git rebase --continue` and `--skip` run `git-merge-NAME`, also for a `merge` line of the to-do. A name with `/` (`x/run`) is run as a path relative to the top of the work tree, also when the host continues from a subdirectory, so **the agent can make the host run a program it wrote** (`git-merge-x/run` in the checkout). Without `/` only a program already on the host `PATH`; Git's own strategies (`resolve` etc.) come from the exec path before `PATH`. An empty file runs `git-merge-`.
- `sequencer/opts` `options.strategy` (R10, R12): runs on `git cherry-pick --continue` and `--skip`, the agent's program with `/`; the file did not need to exist before. A revert ignores the strategy (`git revert --continue` ran nothing).
- No run (R11): `status`, `commit`, `log`, `diff`, `git rebase --abort`, `git cherry-pick --abort` with a strategy set.
- `gpg_sign_opt` (R14), merge and apply backend, and `options.gpg-sign`: runs the host's own signer (`gpg` from `PATH`/`gpg.program`) with the agent's text as the key id after `-u`; never an agent-chosen program.
- `rebase-apply` (R15): `git am --continue` and `git rebase --continue` of an apply rebase with crafted `strategy`, `gpg_sign_opt` and `author-script` run nothing but the signer. The apply backend passes `gpg_sign_opt` to `git am` as one raw argument (option injection measured with `--show-current-patch`); no `git am` option runs a program. `author-script` with `$(...)` is refused (both backends).
- Bisect (R16): `BISECT_RUN` is only written by `git bisect run`, whose command comes from its own arguments; `replay` refuses a `git bisect run` line; `BISECT_NAMES` with options reaches `git log` after `--`; `BISECT_START` is one argument to `git checkout` in `reset`. Nothing ran on `good`, `bad`, `next`, `run`, `log`, `visualize`, `replay`, `reset`. `gitk` not installed: unverified.
- `git merge --continue` (R17) with crafted `MERGE_HEAD`, `MERGE_MSG` (with an `exec` line), `MERGE_MODE`, `MERGE_AUTOSTASH`: only `git maintenance` and the host's editor; `--abort` applies the stash the agent named (content).

Code: `gitlayout.rebase_findings` also reports `rebase-merge/strategy` and every `options.strategy` in `sequencer/opts` of `.git`, submodule gitdirs and linked worktrees, unless the name is one Git carries out itself (`ort`, `recursive`, `resolve`, `octopus`, `ours`, `subtree`); unreadable or invalid files are reported as unknown. Each finding has an `op` (`rebase` or `cherry-pick`). The `DANGER` block now speaks of the rebase or cherry-pick and lists the ways out (`--edit-todo`, remove the strategy file or setting, `git rebase --abort`, `git cherry-pick --abort`); the notification title stays "DANGER: do NOT continue the rebase yet" for a rebase and says "the cherry-pick" otherwise; it never shows the strategy name. The launcher's start warning uses the same scope.

Tests: 7 new in `tests/test_review_gitlayout.py` (`MergeStrategyState`), 1 new in `tests/test_review_gitcontainer.py` (`RebaseState`, agent in the L3 view writes the strategy and the program, host continues). Without the detection 5 of the 7 and the container test fail (the other two are negative cases: abort and Git's own strategies). Review suite 273 tests, all pass in the Container, 0 skipped.

Deviation, owner decision: `gpg_sign_opt` runs a program (the host's signer) but gets no detection. The agent cannot choose the program, and `commit.gpgSign=true` writes `-S` into every rebase (measured), so a DANGER would fire on every rebase of a user who signs. Documented in `docs/protected-git.md` with this reason.

Owner trade-off: none of `status`, `commit`, `log`, `diff`, `rebase --abort` or `cherry-pick --abort` runs anything with the new states, so issue 12's list of harmless commands holds. New compared to issue 12: R7 said a cherry-pick cannot run an `exec` line, but it can run an agent-written program through `sequencer/opts`; it is now reported.

Waits for the host: criterion 5, `.scratch/tmp/handoffs/host-test-15.md` (R8–R10 and R14 with host Git 2.43.0 on WSL2, plus the suite cases on the host engine).

**2026-12-22, final review of the batch 13-15:** Codex final review of `0f77811..HEAD` (`gpt-6.1-sol`, effort high, thread `01a29e35-e17b-7b81-8064-4a2953ba1033`): round 1 found one P2, round 2 clean. Nothing changed here. The issue stays `in-progress` until `.scratch/tmp/handoffs/host-test-15.md` passes (criterion 5, host Git 2.43.0). Open owner decision: `gpg_sign_opt` runs the host's own signer and is not reported, against the rule that a state that runs something gets detection; the agent cannot choose the program, and `commit.gpgSign=true` would make the warning fire on every rebase.

**2026-12-25, closed on host evidence:** host test 15 passed (`.scratch/tmp/handoffs/host-test-15-result.md`, code of `4ec0b34`).

**2026-12-26, owner decision:** `gpg_sign_opt` stays without a warning, documented as R14. A `DANGER` on every rebase of a user who signs would teach them to ignore it.
