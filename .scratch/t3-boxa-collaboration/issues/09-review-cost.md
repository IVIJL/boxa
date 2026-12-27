# 09 — Decide whether an additional reviewer is worth its cost

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Evaluate the stable T3 workflow on comparable inert examples. Compare
deterministic preparation and the existing HOST review with an optional
second reviewer only if measurements and the owner justify the trial.

## Acceptance criteria

- [ ] Record per-task and incremental input, output, cached tokens, parent context and end-to-end delay. Distinguish provider reporting gaps from zero usage. Use the same cases and keep mandatory checks intact.
- [ ] Report missed findings, false alarms, reuse across sessions and cases that need the owner. A model does not grant authorization. Keep the default unchanged until the owner decides.
- [ ] Document a recommendation for T3. Consider an optional standalone Boxa proposal separately after the owner has seen real overhead. No automatic expansion to Jobs, hooks or CLI.

## Blocked by

[08](08-writer-queue.md), a stable T3 workflow, measurements from [05](05-host-verification.md) and owner agreement on any extra model calls.

## Comments

2026-12-27 — This issue permits no additional reviewer calls by itself.
