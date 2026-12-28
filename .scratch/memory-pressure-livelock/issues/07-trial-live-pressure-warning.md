# 07 — Test a low-cost warning while an ordinary command is stuck

Status: in-progress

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

2026-12-28 — Trial built and measured by a native Opus 5.6 agent at high effort, checked by the orchestrator. Fixture and results: [trial-07](../trial-07/RESULTS.md). Nothing outside `.scratch/memory-pressure-livelock/trial-07/` was added, no production code, image, configuration or ADR changed. The issue stays `in-progress` and its criteria stay open until the independent check by Codex.

What ran, only in disposable offline containers `memp0-07-*` without Docker inside, 154.1 s of the 720 s budget: the replay on a virtual clock 85 of 85, the real-time part 63 of 63, the cost part 16 of 16, and three runs with the loop copy as PID 1. The first replay run failed on an error of the test script (`bad substitution`), kept in the results, one corrected run followed. The classifier uses the functions of the shipped hook of issue 03 unchanged and adds the five-sample window.

The two answers, separately:

- Detection: no-go for activation in PID 1. With clean samples a sustained local stall is reported in 2.25–5 s with 0 false warnings, also when the tool never returns and no Job exists. But the sampler lives in the stalled cgroup: at one sample per 2 s the warning takes 6 s, above 3 s between samples it never comes, and a file read that does not return held the loop copy with no samples and no notice relay. TERM still ended it in 1–4 ms. Whether reads stay short under a real stall is not known, that is H6 on a disposable host target.
- Delivery: no-go. A warning on standard output held the loop copy and its TERM until the reader read again. A fixed one-record file of 64 bytes never held anything, but nothing outside the Container reads it, and a host transport does not exist and was not built.
- Sampling only while a Job runs costs about 0.007 % of a core without a Job, and does not see an ordinary command, a terminal or a T3 tool.

Measured cost of 1 Hz sampling: about 1.1 ms CPU per sample, 0.11 % of a core, about one wakeup per second (voluntary context switches as a substitute), always one child, no fork and no write per tick, bounded state. TERM and INT end every variant within 2 ms on an idle machine. The notice relay keeps its 60 s. The heartbeat of a real Job worker and the loop copy do not depend on each other.

Findings for later decisions:

- The rearm rule of P0, "no new max hits", hides a second incident while a warm cache raises `max`. The rule of the shipped hook reports it.
- The original loop cannot finish TERM either when standard output is full, because its handler prints first. Existing behaviour, not changed.
- A new Container generation must be labelled from the host side, otherwise the receiver drops the new warning as a duplicate.

Not tested: real memory pressure, a wait in the kernel that cannot be interrupted, a real Docker log driver, real sleep/wake, several Projects at once (the figure for ten is an estimate), the real image, any desktop notification. The traces are made up. A standing poll, a host transport or any activation needs a separate owner decision and a review of ADR 0020.
