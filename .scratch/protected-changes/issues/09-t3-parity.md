# 09 — Verify the same publication checks in T3 Lab

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Keep Boxa usable without T3. For users with Lab, demonstrate the same
required checks and GitLab publication result as the terminal, using a
local remote and a simulated forge.

## Acceptance criteria

- [ ] Preserve ADR 0039's disabled host Git hooks and trust warning. Demonstrate a supported way to invoke approved checks for Lab pushes, including combined actions. If unavailable, report the limitation and block activation for this path. Do not re-enable arbitrary hooks or silently fork T3.
- [ ] Test Push alone, Create MR and combined publication. Validate Project, remote, selected commit, source and target. Require a pre-push check only for an applicable push. Do not publish a changed or failed candidate.
- [ ] Return the validated GitLab MR link. Handle a successful create with delayed lookup or a lost response without creating duplicates. Distinguish publication, MR creation and merging.
- [ ] Exercise automatic status and diff, worktree inspection inside a verified Container, project isolation, explicit HOST mode and provider failure. Preserve original T3, existing permissions and optional HOST behavior. No silent fallback.
- [ ] Confirm no real push, MR, paid prompt or credential access is required for automated tests. Record any remaining owner-led browser steps separately.

## Blocked by

- [08 — Run Project commands in the correct Inner container](08-inner-checks.md)

## Comments

Existing Lab suppresses repository hooks. A green terminal test alone does not demonstrate Lab parity.
