# 15 — Measure the Git in-progress states that issue 12 left unverified

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Issue 12 measured the rebase to-do (R1–R7 in `docs/protected-git.md`) and
marked the rest "not measured". Measure each remaining state with a crafted
file and a host Git command, on disposable checkouts. This is a measurement
of Git, independent of the launcher.

## Acceptance criteria

- [ ] `rebase-merge/strategy` and `sequencer/opts`: craft a state where the remaining pick needs a real merge (the attempt in issue 12 hit a fast-forward), put a `git-merge-NAME` program on the host `PATH`, and record whether `git rebase --continue` or `git cherry-pick --continue` runs it. Also record whether the agent can make the host run a program it wrote, or only one that already sits on the host `PATH`.
- [ ] `rebase-apply` (`git am`, non-interactive rebase), `gpg_sign_opt`, bisect state (`BISECT_RUN`, `git bisect run` resumed on the host) and `git merge --continue`: each tried with a crafted state. Record for each whether a host command runs a program or shell line, with the Git version.
- [ ] Every state that runs something is added to `gitlayout.rebase_findings`, to the `DANGER` block and to the notification, with a test that fails without the change. A state that runs nothing gets a row in the table and no code.
- [ ] `docs/protected-git.md` loses its "Not measured" paragraph: each state is a measured row or is named as still unverified with the reason.
- [ ] One host run on WSL2 repeats the cases that ran something, with the host's Git version.

## Blocked by

None — can start immediately.

## Comments

**2026-12-22:** Split from issue 13 at the owner's triage. It blocks issue 10, because a default for all Projects makes the claim about rebase state public.
