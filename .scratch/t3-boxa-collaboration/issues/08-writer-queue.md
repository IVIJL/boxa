# 08 — Queue conflicting writers and allow independent protected worktrees

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Serialize writers to one checkout across all collaborations. Allow
parallel read-only review. Keep the one-writer rule from the first test.
Only this slice may introduce additional writers.

## Acceptance criteria

- [ ] Resolve checkout identity across Project aliases, concurrent sends, restarts and busy attached threads. Queue unclear or overlapping edits. Avoid duplicate dispatch. Surface blockers and support owner cancellation.
- [ ] Allow separate protected worktrees only for independent edits with a credible merge and test plan. Verify protection before use. Account for shared Container, stack, ports, service state and space. Do not start a competing stack implicitly.
- [ ] Demonstrate successful local integration, a conflict, interrupted work and cleanup limited to safely merged owned worktrees. Retain unfinished and user-owned work and report what remains. No automatic push.

## Blocked by

[07](07-boxa-grants.md). Parallel writes also depend on [protected worktrees](../../protected-changes/issues/11-worktrees-nested-repos.md).

## Comments

2026-12-27 — If protection is unavailable, keep the writer queue.
