# 04 — Prove authorized HOST WSL to Boxa work in real T3 threads

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Only after supported authorization is available, use one disposable
registered Project and isolated Lab. Start with a harmless exchange,
without running any returned code on HOST. Verify actual providers and
Container identity. Approval of this design does not cover paid turns,
real credentials or any test on the owner's Lab.

## Acceptance criteria

- [ ] Record creation and an explicitly attached existing thread separately for Claude → Claude, Claude → Codex, Codex → Claude and Codex → Codex. Check the effective mode before and after each operation. Labels and mock results do not count as real turns.
- [ ] Show child lineage where supported. Preserve attached history, parent, model, effort and mode. Show progress, bounded context, selected attachment, result, follow-up, busy queue, interruption and confirmed final state. Do not disclose raw histories or credentials.
- [ ] Verify Project key, checkout, provider, running Container and source session for each request and at dequeue. Cover stopped Project with Compose on and off, stale routing and unavailable providers. Never fall back to HOST or Jobs.
- [ ] Check unattached threads, HOST targets, Plan, provider changes, unregistered folders, linked environments and missing permissions. Show No project and cross-Project outcomes separately. Mark untested cases explicitly.
- [ ] Stop on unsupported authorization, ambiguous delivery or routing. Record evidence and a go/no-go for owner review before extending the prototype. Leave production disabled.

## Blocked by

[02](02-port-lab-0-1-18.md) or an independently verified compatible build, plus positive evidence and approval from [03](03-upstream-authorization.md).

## Comments

2026-12-27 — The offline test covered the mode checks only. The real four-way matrix remains unrun.
