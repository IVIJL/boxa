# 05 — Review host-only checks and stop risky collaborations

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Enable the original verify → fix → verify flow on a disposable case.
Use a structured result and [the review research](../host-script-review-research.md).
Keep ordinary Project development in Boxa. Only the HOST agent may
assess whether a requested host-specific check fits the owner's scope.

## Acceptance criteria

- [ ] Accept only an outcome for the matching request, selected context, evidence, changed paths and a link. Bound data size and report omissions. No returned instructions or attachments grant host execution.
- [ ] Prepare a deterministic input and dependency summary. Bind review to the actual inputs used. Recheck authorization every time. Show reuse across sessions for unchanged inputs and invalidation on content, dependency, environment or policy changes. Pause if coverage or identity is uncertain.
- [ ] Use inert fixtures to demonstrate a safe case and an uncertain one. Show the T3 and OS warnings, reason, thread link, affected work paused, interruption confirmation or missing confirmation, user decision and deliberate resume. Keep unrelated work running.
- [ ] Preserve owner-only operations and independent protected approvals from ADR 0042. Explicitly document enforceable checks and reliance on agent judgment. A Boxa result cannot authorize HOST actions.
- [ ] Record incremental tokens, latency, context size and missing usage fields against an inert baseline. Ordinary Inner container tests incur no extra HOST review. No automatic host-only exception or additional reviewer model.

## Blocked by

[04](04-prove-host-to-boxa.md) and the owner's decision to proceed.

## Comments

2026-12-27 — No change to standalone Boxa, terminal hooks, Jobs or exceptional host-only repositories.
