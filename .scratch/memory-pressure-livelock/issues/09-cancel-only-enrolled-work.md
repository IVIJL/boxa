# 09 — Cancel only a verified disposable run under its agreed contract

Status: ready-for-agent

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md)

## What to build

Build a scoped recovery path on top of managed admission. At explicit
enrollment record a cancellation policy, the specific owned target, allowed
triggers, grace period and permitted escalation. Keep all other work
warning-only. Project-wide memory readings cannot identify a culprit.

## Acceptance criteria

- [ ] Exercise a deterministic cancellation contract on one enrolled run, for example a pre-agreed runtime deadline or measured task-specific budget. For pressure, require independent run-specific evidence and an agreed trigger. Without attribution, warn and refuse new heavy work. A Project threshold, PSI, max growth, lost sample or high CPU alone never authorizes termination.
- [ ] Use a bounded run-local supervisor or dedicated disposable Inner. Validate run handle, immutable identity, generation and exclusive ownership before every action including escalation. Respect a bounded graceful stop first. A Job is eligible only when explicitly enrolled, disposable and verified including its actual workers.
- [ ] Record a bounded diagnostic before acting, with the run identity, reason, evidence and outcome. No prompt, command line, private environment or uncontrolled log content. After loss of control show unconfirmed cleanup, stop destructive retries and retain the reservation until reconciled.
- [ ] Use fakes to demonstrate a valid cancellation, uncontrolled bystander consuming the reserve, ambiguous attribution, quiet recovery, stale ID, PID reuse, shared container, interrupted launcher, hung control call, independent Job and concurrent service. Every bystander remains untouched. No user-wide signals, outer stop, host action or cancellation merely because T3 was interrupted.
- [ ] Document limits of best-effort recovery in the same cgroup and what the user sees. Preserve defaults. No live destructive tests or release without [host validation](../host-checks.md).

## Blocked by

[08 — owned admission](08-admit-one-owned-run.md). The optional continuous observation trial is independent.

## Comments

2026-12-28 — Owner approved automatic cancellation exclusively for opted-in disposable work with an agreed trigger and proven ownership. A running agent or shared stack is ineligible.
