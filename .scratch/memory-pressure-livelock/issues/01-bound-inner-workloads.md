# 01 — Keep the Project responsive during memory-heavy Inner workloads

Status: needs-triage

## Parent

[Memory-pressure livelock PRD](../PRD.md) ·
[ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) ·
[Issue 11 measurements](../../t3-boxa-collaboration/proof/fork-send/README.md)

## What to build

Extend the existing design discussion with a second measured failure.
Protect the agent session and unrelated Project work when ordinary Inner
workloads collectively reach the outer Container's Memory limit. Decide
which protections can apply to all Projects, including ones without T3.

### Incident on 2026-12-27, WSL local time

At 14:45 the issue 11 agent ran a code check and browser tests in parallel
in `send-0.1.16`. Oxlint held about 6.8 GiB RSS, Vitest 2.3 GiB, with
Chromium and other processes in the same Project. The outer Container
reached 10.15 GiB with swap disabled. Inner Docker reported
`CgroupDriver=none`. Its requested 9 GiB and four CPUs did not provide
separate containment here.

The Project reported sustained memory PSI `full` above 90% and the
`memory.events` counter `max` approached two million. Both `oom` and
`oom_kill` stayed zero. CPU usage exceeded five cores. A Claude version
check timed out at nine seconds. Interrupting the T3 turn at 15:37 left
the Inner processes alive. Ordinary Docker control calls timed out.
At 15:45 the owner-approved stop of that one test container released
the pressure. The Project Container and Lab stayed running. Claude CLI
responded in under half a second and both T3 providers returned to ready.

The August incident involved growth in the Inner Docker daemon. Bounding
the daemon heap alone would not have contained these application processes.
The existing Memory limit held in both incidents. It did not guarantee
prompt recovery. Record this distinction in the PRD and propose any needed
ADR 0020 and glossary corrections during triage.

### Decisions and proof to prepare

- Separate prevention, warning, evidence collection and recovery. Compare
  the [bounded test runner](../../t3-boxa-collaboration/proof/fork-send/run.sh)
  with reusable per-task limits, agent instructions and the PRD options.
  Account for the user's existing `boxa mem` settings, smaller systems
  and other running work. A fixed 8 GiB threshold is specific to the T3
  experiment.
- Combine sustained pressure and changes in counters with Effective memory
  usage. Distinguish a warm cache or short peak from prolonged loss of
  progress. Define a useful warning and recovery action if the agent or
  Docker control plane cannot respond.
- Identify who owns a task before stopping it. Consider work that survives
  T3 interruption and terminal jobs intended to outlive their caller.
  Never infer ownership from a process name or high CPU alone. Preserve
  unrelated Containers, Compose services, persistent data and other sessions.
- Present the owner with trade-offs before choosing automatic termination,
  a new daemon, host access, additional privileges or changes to defaults.
  ADR 0020 explicitly rejected a standing watcher. Keep the existing PRD's
  design review and host feasibility decision open.

## Acceptance criteria

- [ ] Account for both measured incidents and describe the response when no OOM kill occurs.
- [ ] Propose a bounded, observable intervention with explicit ownership, cancellation, fallback and rearming rules. Record which decisions require owner approval.
- [ ] Define safe tests for synthetic pressure traces, normal peaks, stalled control calls, an interrupted task, concurrent unrelated work and a healthy recovery.
- [ ] Agree on the design and split implementation work only after triage. Document any residual risk and a separate host verification plan.

## Blocked by

Owner design discussion and any necessary feasibility checks under the
existing PRD. Do not reproduce exhaustion on a working machine. No change
to live limits, swap, agent instructions or shutdown behavior in this issue.

## Comments

2026-12-27 — A second incident was observed during normal project tests.
This is a tracking and design issue. It does not approve any of the
proposed PRD layers or a permanent watchdog.
