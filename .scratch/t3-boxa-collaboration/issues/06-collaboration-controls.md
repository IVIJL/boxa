# 06 — Manage delegated work in an optional T3 thread panel

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Add an optional Spolupráce control to the thread header. Keep automatic
coordination functional when closed. Show the real relationship, owner,
Project, active permissions, queue, links, provider, effort, limits and
current outcome. Use the same host-owned settings for a future dashboard.

## Acceptance criteria

- [ ] Seed configurable defaults once with boxa t3 install --lab and retain user changes across updates. Show effective settings and unsupported options. Do not silently change a selected provider, model, effort or mode.
- [ ] Demonstrate the ADR 0042 effort table and configurable 3 active, 3 levels, 10 new per assignment including descendants, 5 repair rounds and 3 repeated failures without progress. Define waiting-parent accounting and test that queues make progress. Pause for owner confirmation at limits.
- [ ] Exclude genuine /cr internal steps from the outer repair counter. Do not reset counters for retries, reconnects or a new /cr request. Messages, status updates and waits are not repair rounds. Mentioning /cr grants no privilege.
- [ ] Queue busy sends. A user message pauses automation for that thread, informs its parent and requires deliberate return. Show owner stop, safety stop, unknown delivery, restart and explicit resume without duplication.
- [ ] Auto-Settle only a new owned successful child after result collection. Preserve waiting, failed and attached threads and all history. Keep links across restarts without restoring expired permissions.

## Blocked by

[05](05-host-verification.md).

## Comments

2026-12-27 — The panel is an optional view over server policy. Ordinary T3 usage must work with it closed.
