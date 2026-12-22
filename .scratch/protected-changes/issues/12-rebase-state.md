# 12 — Stop a Container from running code through host rebase state

Status: ready-for-agent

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

- [ ] Reproduce on a fixture under L3, with the agent as a non-root user: (a) the agent creates rebase state from nothing and the host continues it, (b) the host starts an interactive rebase that stops on a conflict or an `edit`, the agent adds an `exec` line, the host continues. Record for each whether the host runs the line. Case (b) is an inference so far, case (a) was measured on a plain repository in issue 04.
- [ ] List every other in-progress state file under `.git` that makes a later host Git command run a program or a shell line: `rebase-merge/`, `rebase-apply/`, `sequencer/`, bisect state, and what `git status`, `git commit` and `git merge --continue` read. Each entry is measured, with the Git version, or marked unverified.
- [ ] Deliver a protection and prove it against the cases above. Candidates to measure, none decided: a host check that reports `exec` lines and rebase state the host did not create (in `boxa review git-layout check` and at Container start), a per-Container private rebase state, a host-side record of the todo that detects a change before continuing. The agent's own `git rebase`, including interactive and with conflicts, keeps working in the Container and its result stays visible on the host.
- [ ] If no candidate blocks the attack, say so. Then the host gets a warning at the moment it matters, with the offending lines shown, and the docs name the exact host commands that stay outside the guarantee. A sentence that asks the user to remember who started the rebase is not enough.
- [ ] Update `docs/protected-git.md` and the attack matrix to the measured result. Each new test fails without its fix.

## Blocked by

None — can start immediately. Issue [04](04-protect-git.md) is done.

## Comments

**2026-12-22:** Created on the owner's decision after issue 04 closed. The owner chose to handle the limit in its own issue inside this feature. Issue 10 (default protection) waits for it, because a default for all Projects makes the claim public.

- Known: locking `rebase-merge` read-only would take the agent's own rebase away, and ADR 0040 requires rebases to keep working.
- Known: Git has no hook that runs before `rebase --continue` and no setting that disables `exec`.
- Unverified: whether an empty `rebase-merge` mount point on the host makes Git report a rebase in progress. That decides the private-state candidate.
