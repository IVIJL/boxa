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

2026-12-28 — Independent check by Codex on `3996c8e`, three findings, all taken in by a native Opus 5.6 agent at high effort and checked by the orchestrator. The owner agreed with both no-go verdicts, they stay. No new monitor variant, no change of the classifier's behaviour, of thresholds or of the shipped hook. The issue stays `in-progress` and its criteria stay open until the targeted check.

What the check confirmed: the replay 85 of 85 with all 37 rows equal, the four missed alarms, that the rearm rule of issue 03 reports the second incident, the delivery part 25 of 25 with the warning in the file at 2.71 s and taken over at 2.91 s, a full standard output holding both copies at TERM, the end by SIGPIPE outside PID 1, the duplicate for a new generation with the old label, and that a faked read through a FIFO held the sampling copy while the ordinary one relayed its notice. Not repeated by Codex: cost, the full live part, signals to PID 1, H6.

Fixes, all under `trial-07/`:

- A, ownership of the launcher. `run.sh` of `3996c8e` removed a container by name after a refused create, so also one that it had not created (reproduced with a fake only). Now every run has a random token as name part, label and environment value, `--rm`, and a private cidfile outside the checkout. A leftover is removed only after a failed run and only with the full ID from the cidfile and the token read back for that ID, by full ID. Without proof it reports `UNVERIFIED` and does nothing. The exit status is always that of the run. `rt.py pid1` signals PID 1 only when PID 1 has the exact command line of the loop copy, carries the token of this run and is its parent, otherwise exit 3 before any signal.
- B, a short spike. Criterion 1 is **not met** in the part "short spikes stay quiet". The same 2 s spike at 80 % full and raw 99 % warns at 51 of 100 offsets between two samples, exactly 250–750 ms. The 0 false warnings hold for the original scenarios only, whose spikes start on a sample. This is a refuted property of the prototype, not an estimate of false alarms in real use.
- C, the second level. It does not prove ten continuous seconds: the trace 3 s stall, 4 s healthy, 3 s stall escalates at second 20 with `TRIAL_RUN_US` 10 s. That timer is the age of the incident with healthy intervals in it. It must not be taken over into 08 or 09 and no ending of work may be derived from it. The inconclusive side probe read `cpu.pressure`, not `memory.pressure`.

Proof, 31.2 s of the 720 s budget, offline containers without Docker inside: the launcher with a fake `docker` and the refusals of `pid1` with a fake proc directory and a recorder of signals, 78 of 78 (21.8 s), then one replay through the fixed `run.sh`, 90 of 90 (9.4 s), the original 37 rows byte-identical. `bash -n`, `shellcheck -x`, `py_compile` and `git diff --check` are clean. Cost, live and the PID 1 runs were not repeated.

Limits: the rescue cleanup ran only against the fake, never against a real leftover. An interrupted `run.sh` does no rescue. The checked `pid1` ran only with fake data, the three PID 1 runs in the results are older than the check.
