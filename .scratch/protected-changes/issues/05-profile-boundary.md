# 05 — Keep shared sessions while protecting automatic startup

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Implement the proven profile layout for an opt-in test installation.
Start Claude and Codex from two Containers and from the host without
letting a Container rewrite startup code on the host.

## Acceptance criteria

- [ ] Pass issue 02's refresh, history, absolute-path and concurrent-session suite. Preserve existing authentication and account selection across restarts without copying credentials into backups, pending proposals or logs.
- [ ] Protect automatic instructions even when stored under skills, agent hooks, managed policy, plugin and executable paths and status lines. Keep Container setup, wrappers, existing guard hooks and updates working. Verify CLI, T3 and Job launch paths independently.
- [ ] Reject cross-mount aliases and mixed old and new writable layouts before activation. Never silently stop another Container. Provide actionable compatibility findings and a reversible migration plan.
- [ ] Exercise an out-of-date Container and an unsupported profile layout. The existing installation remains usable. Document residual access to shared accounts and history.
- [ ] Demonstrate on opt-in fixtures that a rollback preserves the latest credentials, session state and user changes. No real account migration in this issue.

## Blocked by

- [02 — Prove login refresh and history survive protected profiles](02-profile-proof.md)
- [03 — Review a proposed change in a host-only browser](03-host-review.md)

## Comments

Preserve ADR 0025's per-path consent, ADR 0028's launch-time injection and the existing Container identity and management hooks.

**2026-12-21:** The opt-in here means a voluntary test installation. The released default is protection for all Projects (issue 10). The approval of L3 covers Git only. The profile layout comes from issue 02.

**2026-12-21, later:** Issue 02 gives a conditional go for candidate P2 only. Do not start this issue before the host answers HP1 (how real host clients write protected names). A rename at the name makes P2 a no-go and returns the trade-off to the owner. The owner also has to accept that Container clients lose settings, plugin, agent and Codex config writes.
