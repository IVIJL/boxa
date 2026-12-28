# 07 — Test a low-cost warning while an ordinary command is stuck

Status: ready-for-agent

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md)

## What to build

Build a warning-only fixture outside the shipped entrypoint. Evaluate the
[measured existing-loop design](../monitoring.md) and a Job-only fallback.
Distinguish time to detect, time to notify and time until a hook can report.
The experiment must work without changing a running Project, PID 1, keep-awake,
T3, host permissions or the default no-polling policy.

## Acceptance criteria

- [ ] Replay the classifier while an unrelated synthetic tool never returns and no Job is registered. For sustained local pressure aim for one warning within five valid seconds at 1 Hz. Quantify false positives, missed intervals and recovery. Confirm ordinary warm cache and short spikes stay quiet. A clock gap or lost reader must degrade to unknown.
- [ ] Use one existing sleeper in a disposable copy of the node-phase loop. No per-tick forks, external probes, network, Docker exec, model requests or hot-path writes. Measure elapsed time, CPU per tick, child count, wakeups and bounded state against an idle baseline. Verify an existing Job heartbeat remains independent.
- [ ] Simulate early EOF, interrupted read, file failure, missing PSI, malformed input, repeated timer failure and shutdown at different phases. Preserve notice relay cadence, prompt TERM/INT handling, child reaping, no busy loop and fallback to ordinary idle behavior. Reject the design if monitoring can strand or end PID 1.
- [ ] Use a stub sink to test deduplication, bounded output, absent or blocked reader, reconnect and a replacement Container. Treat input as untrusted. No Container-supplied host action, path or URL. Keep an existing hook fallback. No new permanent process, privileges, writable host mount, Docker socket or new network listener.
- [ ] Publish evidence and a go/no-go for detection and delivery separately. Include the option of per-Job monitoring only. No cancellation. A standing poll, host notification transport or activation requires a separate owner decision and review of ADR 0020.

## Blocked by

[03 — pressure report](03-report-pressure-on-return.md) for shared signal semantics.

## Comments

2026-12-28 — The cheap reader was measured only on a healthy system. Keep this prototype isolated. A local warning cannot guarantee a timely desktop alert under actual pressure.
