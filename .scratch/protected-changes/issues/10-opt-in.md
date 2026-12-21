# 10 — Verify compatibility, explicit activation and rollback

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Deliver an optional installation path, preflight report, recovery and
operating guide. Keep current behavior through install and update unless
the owner separately enables the reviewed change.

## Acceptance criteria

- [ ] Use the ADR 0017 provisioning registry where applicable. Compare current and proposed behavior on fresh install, upgrade, repeat update, doctor and removal in disposable WSL and native Linux environments. Do not enable through update, discovery or noninteractive defaults.
- [ ] Show affected accounts, login refresh, history, hooks, worktrees, Git destinations, running Containers, Compose, MCP, T3 and rollback steps without secrets. Unsupported or mixed writable access prevents activation. Existing user settings and services remain intact.
- [ ] Require explicit informed owner consent before any change in established behavior, including restarts and migration. Exercise interruption and rollback without silently downgrading an enabled protection or losing newer data.
- [ ] Record redacted host proof of Windows and Linux review delivery, privilege separation, parity of the ordinary terminal and T3 flows, session continuity and refresh for both agents. Keep unverified platforms and live-account checks visibly pending.
- [ ] Review the complete feature against ADR 0040. Record gaps and resolve blocking findings before recommending activation. Update the glossary, documentation and decision status only to match verified behavior and the owner's decision.

## Blocked by

- [06 — Share user skills across Containers and review host promotion](06-shared-skills.md)
- [09 — Verify the same publication checks in T3 Lab](09-t3-parity.md)

## Comments

Host verification is separate from development. Surface operations that need a host and their side effects before asking the owner. No permission to alter the live installation is implied.
