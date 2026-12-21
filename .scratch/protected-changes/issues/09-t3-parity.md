# 09 — Verify the same publication checks in T3 Lab

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Keep Boxa usable without T3. For users with Lab, demonstrate the same
required checks and GitLab publication result as the terminal, using a
local remote and a simulated forge.

## Acceptance criteria

- [ ] Preserve ADR 0039's disabled host Git hooks and trust warning. Demonstrate a supported way to invoke approved checks for Lab pushes, including combined actions. If unavailable, report the limitation and keep this path unsupported. Never skip a mandatory check in T3. Do not re-enable arbitrary hooks or silently fork T3.
- [ ] Test Push alone, Create MR and combined publication. Validate Project, remote, selected commit, source and target. Require a pre-push check only for an applicable push. Do not publish a changed or failed candidate.
- [ ] Return the validated GitLab MR link. Handle a successful create with delayed lookup or a lost response without creating duplicates. Distinguish publication, MR creation and merging.
- [ ] T3's change view shows gitlink changes that the submodule-ignoring options hide, and matches the commit being published. T3's native worktree creation follows issue 11.
- [ ] Exercise automatic status and diff, worktree inspection inside a verified Container, project isolation, explicit HOST mode and provider failure. Preserve original T3, existing permissions and optional HOST behavior. No silent fallback.
- [ ] Confirm no real push, MR, paid prompt or credential access is required for automated tests. Record any remaining owner-led browser steps separately.

## Blocked by

- [08 — Run Project commands in the correct Inner container](08-inner-checks.md)
- [11 — Manage worktrees and nested repositories under protection](11-worktrees-nested-repos.md)

## Comments

Existing Lab suppresses repository hooks. A green terminal test alone does not demonstrate Lab parity.

**2026-12-21:** From the host evidence of issue 01. The installed T3 routing sets four Git options. With `diff.ignoreSubmodules=all` a staged gitlink change disappears from `diff --cached`. To verify, not decided: opening an editor in the right Container from T3 (T3 Lab 0.1.16 finds no `code` or `zed` in its PATH), without a new SSH access and without opening a host editor on failure. Zed attaching to an existing Container has no evidence.
