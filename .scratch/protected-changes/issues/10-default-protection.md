# 10 — Verify compatibility, default protection, opt-out and migration

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Deliver the installation path, preflight report, opt-out, recovery and
operating guide. The released product protects every Project by default.
An existing installation keeps its behavior until the owner has seen the
impact and agreed. Keep a voluntary test installation separate from both.

## Acceptance criteria

- [ ] Use the ADR 0017 provisioning registry where applicable. Compare current and proposed behavior on fresh install, upgrade, repeat update, doctor and removal in disposable WSL and native Linux environments. A fresh install of a released version protects all Projects without a per-Project choice. An update, discovery or a noninteractive default never changes an existing installation.
- [ ] For an existing installation run a compatibility check that writes nothing. Show affected accounts, login refresh, history, hooks, worktrees, submodules, Git destinations, running Containers, Compose, MCP, T3, editor access and rollback steps without secrets. Ask once for the whole installation. Unsupported or mixed writable access is reported per path with the reason and the fix.
- [ ] A user may turn the protection off after one prominent warning about the risk. Remember that explicit choice and do not repeat prompts or start-up warnings within its scope. Show the state and offer to restore protection. The opt-out covers this protection only and no other Boxa safeguard. The agent cannot write or forge the stored choice. The scope is decided (see Comments, 2026-12-22): the Git protection can be turned off per Project, the profile protection only for the whole installation. A Project with Git protection off runs as today except for the profile limits U01–U04. Prove that a Project with Git protection off leaves the profile pins of every other Container intact and that preflight still refuses a mixed profile installation.
- [ ] A missing or failed protection is never treated as an opt-out. In the default protected state Boxa stops with the concrete reason and remedy. No silent switch to unprotected operation, no silent downgrade during interruption, rollback or update, and no loss of newer data, login or history.
- [ ] Verify the supported matrix with more than one user and platform: submodules, newly added gitlinks, missing and nested submodules, renamed paths, several worktrees, new and already running Containers, concurrency, interruption and return. Compare how changes show in the terminal, an editor and T3. Cover a Windows UI with Git in WSL, an editor attached to the Container, a standalone Dev Container and Windows Git over a UNC path. A commit from a graphical editor works in at least one supported path. Report unsupported paths. Record redacted host proof of review delivery, privilege separation, terminal and T3 parity, session continuity and refresh for both agents. Keep unverified platforms and live-account checks visibly pending.
- [ ] Review the complete feature against ADR 0040. Record gaps and resolve blocking findings before recommending release. Update the glossary, documentation and decision status only to match verified behavior and the owner's decision.

## Blocked by

- [06 — Share user skills across Containers and review host promotion](06-shared-skills.md)
- [09 — Verify the same publication checks in T3 Lab](09-t3-parity.md)
- [11 — Manage worktrees and nested repositories under protection](11-worktrees-nested-repos.md)
- [12 — Stop a Container from running code through host rebase state](12-rebase-state.md)
- [13 — Mount the Git protection from the launcher](13-launcher-wiring.md)
- [14 — Start and stop the review service with protected Containers](14-review-service-lifecycle.md)
- [15 — Measure the Git in-progress states that issue 12 left unverified](15-rebase-state-measurements.md)
- [16 — Keep the Git protection in the MCP broker's view](16-mcp-broker-view.md)

## Comments

Host verification is separate from development. Surface operations that need a host and their side effects before asking the owner. No permission to alter the live installation is implied.

**2026-12-21:** Rewritten after the owner's decisions Q23 and Q24. The earlier text made the mode opt-in for new installations as well. The file was `10-opt-in.md`.

- Decided by the owner: default protection for all Projects after compatibility is verified, an opt-out after one prominent warning that is remembered and reversible, no change to an existing installation without explanation and consent, a defect is no consent.
- Recommended by the host session, not decided: store the opt-out on the host outside the agent's reach, one consent for a whole existing installation, do not release a version to ordinary use before compatibility is proven.
- Open until 2026-12-22: the scope of a remembered opt-out. Decided below.
- Known from issue 01: macOS has no evidence, and Windows Git 2.56.0 over a UNC path cannot read configuration through the pinned link.

**2026-12-22, owner decision on the opt-out scope:** Two scopes, because the two protections differ in what they share.

- Git protection (L3) is per repository, so it can be turned off per Project. That Project's checkout then behaves as it does today.
- Profile protection (P2) covers `~/.claude` and `~/.codex`, which every Container shares. Issue 02 measured that one unprotected Container removes the pins of the protected ones (K19, K22, M00–M09), and preflight refuses a mixed installation. So the profile protection can be turned off only for the whole installation.
- Consequence: a Project with Git protection off still cannot change Claude settings, plugins, agent definitions or Codex config from its Container (U01–U04). Running fully as today, profile included, needs the installation-wide opt-out.
- Each opt-out keeps the rules already decided: one prominent warning, remembered, reversible, stored on the host outside the agent's reach, and a defect is never an opt-out.

**2026-12-22, from the triage of issue 13:** Issue 13 was split; this issue now waits for 13, 14 and 15. Mounts are fixed when a Container is created, so turning the protection on for an existing installation means every running Container is stopped once and recreated on its next start (the launcher does the recreate, issue 13). That interruption belongs to the single consent of criterion 2.
