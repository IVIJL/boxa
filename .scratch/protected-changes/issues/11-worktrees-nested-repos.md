# 11 — Manage worktrees and nested repositories under protection

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Let both agents create and clean up a linked worktree through one Boxa
operation that protects it automatically. Keep a Project with submodules
or a newly added gitlink usable and safe for the host. Work on disposable
Shared checkouts only.

## Acceptance criteria

- [ ] One ordinary create and one safe remove operation serve Claude and Codex with the same short instruction. The agent needs no sudo, no host Docker socket and no confirmation per operation. The agent can tell when to ask for help. A host-controlled step pins the new worktree and every ancestor of its protected paths and verifies the result before the agent uses it.
- [ ] Removal refuses a worktree with uncommitted or untracked work, never deletes a branch and never touches another session's worktree. Exercise interruption, restart, a concurrent host Git command and files that were already open.
- [ ] A worktree made with plain Git, by the agent or by T3's native worktree creation, opens no unprotected host execution path. Either it is protected before the host reads it or the host refuses it with a reason. Prove the bypass attempt on a fixture.
- [ ] Cover existing, missing, nested and renamed submodules at deep paths and a gitlink added after start. An absent `.gitmodules` at start is no evidence. The host never runs Git inside an unreviewed nested repository and stops an unsupported operation with a reason.
- [ ] Host status and change views show gitlink changes without running nested Git. Compare the gitlink in HEAD with the index, including the first commit, additions, removals, conflicts, unusual path names and concurrent changes. Mark the nested state as unchecked. A staged gitlink change is visible. The list of changes matches the commit being published.
- [ ] Ordinary manual host commands need no hand-typed prefix to stay safe, or the result names each command that remains outside the guarantee. Cover `status`, `diff`, `commit`, `restore` and `merge`.

## Blocked by

- [04 — Protect shared Git settings and executable hook inputs](04-protect-git.md)

## Comments

Added 2026-12-21 from the host evidence of issue 01 and the owner's decisions Q21, Q22 and Q25.

- Decided by the owner: worktrees through Boxa without a confirmation per operation, automatic protection, removal refuses uncommitted work and keeps branches, submodules and new gitlinks must work for public users.
- Measured in issue 01: a new worktree or submodule is unprotected until pinned with all ancestors (A20–A22, A31–A35). `diff.ignoreSubmodules=all` hides a staged gitlink from `diff --cached` while `git ls-tree HEAD` and `git ls-files --stage` show the two IDs.
- Unverified: the pin as a product operation, deep submodule paths, and the safety of manual commands inside a nested repository or a GUI.
