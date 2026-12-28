# 08 — Reserve capacity for one explicitly managed heavy run per Project

Status: ready-for-agent

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0037](../../../docs/adr/0037-container-owned-jobs-replace-codex-mcp-server.md)

## What to build

Trial admission for an opt-in disposable heavy step, usable in a terminal
or under T3. Fix the [launcher lifetime gap](../evidence-wsl.md#lock-lifetime).
The owner is the actual run. A launcher lock may serialize transitions but
cannot serve as proof the step ended. Preserve existing independent Jobs,
ordinary tools and services. No cancellation in this issue.

## Acceptance criteria

- [ ] Check live outer cap, Effective usage, proposed demand and reserve before setup, admission and after waits. Use the existing Project limit. Compare example reserves of 10/20/30% with small and large fixture limits. Never assume 8 GiB or substitute system RAM. Handle missing readings, unlimited cgroups and a changed limit explicitly.
- [ ] Atomically reserve a unique run before expensive setup and launch. Bind it to one dedicated disposable Inner ID and generation with a run-specific handle. Return busy promptly or wait only within an explicit budget. A separate Project proceeds independently.
- [ ] Handle a lost create/start reply, concurrent contenders, parent exit or SIGKILL, T3 interruption and cleanup in progress. A stale PID, name, timer, file lock or terminal Job record cannot free the slot. Confirm absence or completion of the actual workload. An uncertain result holds the slot and gives a bounded reconciliation path.
- [ ] Demonstrate the two-contender race, controller failure, stale and replaced records, limit reduction during wait, unavailable Docker and unrelated ongoing services using deterministic fakes. No interference with other Projects or Jobs. Prove a normal completion permits the next run.
- [ ] Document opt-in entry points, visible refusal and safe recovery. No blanket agent restrictions, hard-coded CPU IDs, host socket, broad process cleanup, service changes or automatic enrollment of existing commands.

## Blocked by

[03 — pressure report](03-report-pressure-on-return.md) for metric semantics.

## Comments

2026-12-28 — A Job may outlive the launcher and its tracked process tree excludes daemon-started Inner workers. Do not copy the existing T3 guard's user-wide cleanup semantics.
