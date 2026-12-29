# Detecting memory stalls with existing Boxa processes

2026-12-28 · WSL 2, Docker Desktop · [P0 plan](P0.md) · [Baseline and incidents](evidence-wsl.md) · [Prototype criteria](issues/07-trial-live-pressure-warning.md)

## Recommendation

Use the existing agent hook for evidence on the next tool return. For progress
**during** an arbitrary command, trial an additional read in the unprivileged,
post-drop loop of the [Boxa entrypoint](../../../../scripts/boxa-entrypoint.sh#L360).
Keep it a warning-only experiment outside the shipped entrypoint. A standing
poll, even in an existing process, changes [ADR 0020](../../../../docs/adr/0020-per-project-memory-limits.md).
A separate decision is needed before enabling that. The first implementation batch
does **not** change PID 1.

Target a confirmed warning within five valid seconds of a sustained local stall
while the sampler can run. This is a target for fake-clock tests. The kernel
can stall the sampler too. No design here guarantees delivery while Docker or
the VM is unresponsive. Keep [host recovery](issues/06-manual-emergency-stop.md)
independent of any sensor.

## What is already running

| Candidate | Coverage and cost | Use |
| --- | --- | --- |
| [Memory hook](../../../../scripts/hooks/boxa-memory-context.sh#L408) | SessionStart and PostToolUse. Per-session state, quiet builtin fast path, no interval while a command hangs. | First ship evidence on return. Preserve the existing OOM and 80/90 bands. |
| [Job monitor](../../../../scripts/jobs/worker.py#L179) | Roughly every 2 s while a Job lives. A plain terminal or T3 tool can run without a Job. Multiple Jobs duplicate work. | Good for enrolled runs if measurements remain outside the spawn gate and heartbeat critical path. A Job tree does not establish Inner ownership. |
| [Claude refresher](../../../../config/claude/hooks/agent-awake.sh#L315) and [Codex monitor](../../../../scripts/hooks/boxa-codex-awake.py#L49) | Session-specific, 90 s default refresh. Disabled or absent sessions and multiple agents give gaps or duplicates. | Keep sleep prevention independent. No extra tokens, model probes or lease traffic. |
| [T3 Lab picker](../../../../scripts/t3-host-lab/picker.py#L200) with [awake guard](../../../../scripts/t3-host-lab/lab_awake.py#L93) | The guard waits 10 s between ticks. When enabled it looks for Jobs when otherwise idle, normally every 30 s, with [per-Container exec](../../../../scripts/t3-host-lab/lab_activity.py#L75). T3 can be off. | Optional presentation only. Never do Docker exec per second or put blocking I/O on the keep-awake thread. |
| [Host sweeps](../../../../docker-run.sh#L3988) and [notification dispatcher](../../../../scripts/deliver-allow-for-notification.sh#L24) | Run on CLI entry, specific events or a temporary Allow-for watch. OOM archival misses both known stalls. | Reuse the host's fixed notification rendering if a safe signal reaches it. No use of the Allow-for inbox or a new writable host path. |
| [PID 1 after privilege drop](../../../../scripts/boxa-entrypoint.sh#L315) | One per running Container even without a session. Already relays a Claude setup notice and waits on a 60 s sleeper. | Only general-purpose in-Container candidate found with this coverage. Failure here could interrupt shutdown or end the Container. Prove isolation before adoption. |

The running Project had PID 1 owned by UID 1000, a single sleep child at
inspection and the local Docker log driver. The other persistent children
serve DNS, MCP, rootless Docker and relaying. Do not mix monitoring with those
privilege or service boundaries. The usual Docker cgroupfs and systemd paths
for this outer ID were absent in the user's WSL distro. This does not establish
a universal limitation on native Linux.

## Can it be event-driven?

- [Linux PSI](https://docs.kernel.org/accounting/psi.html) publishes cumulative
  stalled microseconds. Kernel threshold notifications require writing a trigger
  to a pressure descriptor. The Project cgroup is mounted read-only here. Keep
  that boundary. The system-wide PSI file describes a different scope.
- [cgroup v2 memory events](https://docs.kernel.org/admin-guide/cgroup-v2.html#memory)
  can notify on changes. A rising max counter includes successful reclaim and
  gives no elapsed stall time. Events alone miss system-wide contention. If a
  future reader already has an event loop, coalesce wakeups and cap the sample
  rate. Never process one alert per counter increment.
- [Docker stats](https://docs.docker.com/reference/cli/docker/container/stats/)
  gives useful host context with different cache accounting. It lacks per-Project
  PSI and local max deltas. A busy CPU, a high raw reading or an OOM event
  subscription cannot distinguish the two observed incidents from normal work.

## Bounded timing probe

One disposable Inner on this healthy Project, local Debian bookworm-slim image
`88200866dfff`, Bash 5.2.15 as PID 1, UID 65534, no network, read-only root,
all capabilities dropped, no mounts into the checkout. No real memory load,
daemon configuration change or signal to any running Boxa. Exit 0, removed.
The existing Project entrypoint was untouched.

| Read loop | Iterations | Wall | Bash user + system CPU | CPU per read set |
| --- | ---: | ---: | ---: | ---: |
| Fast | 500 | 128.231 ms | 127 ms | 0.254 ms |
| Fast plus detail | 500 | 797.218 ms | 797 ms | 1.594 ms |

Fast reads uptime, memory.current, memory.max, local max and oom_kill,
and the two memory PSI full totals. Detail also walks memory.stat and
MemAvailable / SwapFree from meminfo. This timed file reading and basic parsing
only. The test read file and shmem as example detail fields. Production must
use Boxa's [Effective memory usage](../../../../scripts/hooks/boxa-memory-context.sh#L139)
calculation. No classifier, alert delivery or incident handling was timed.

At 1 Hz this projects to about **0.025% of one core** per running Project
for the fast loop, about 0.16% for detail on every tick. These are arithmetic
estimates from a single warm run. Idle wakeups, battery use, many Projects
and latency under real contention were not measured. Read detail on suspicion
or for admission. Do not suppress PSI because a raw or effective reading is low.

### Reproduce the timing shape

In a disposable offline Inner only, use Bash builtins under
`set -euo pipefail` with C locale. Measure deltas of `times` and
`EPOCHREALTIME` around each 500-iteration block. Read scalars with
`read -r` and tables with redirected `while read -r key value rest` loops.
Break the meminfo walk at SwapFree. For the timer, the following is a
**fixture sketch**, without production signal or error handling.

```bash
exec {timer}< <(exec sleep 3.4)
sleeper=$!
while :; do
    if IFS= read -r -t 1 -u "$timer" line; then break; else rc=$?; fi
    (( rc > 128 )) || break
    # Read the fast sample here. Record $EPOCHREALTIME and child IDs.
done
exec {timer}<&-
wait "$sleeper"
```

[Bash read and process substitution](https://man7.org/linux/man-pages/man1/bash.1.html)
let the existing sleep keep an idle pipe open. Three read timeouts returned
142 at +1.002, +2.004 and +3.006 s, followed by EOF at +3.402 s.
The same single child (PID 7) appeared at all three snapshots. No external
command is needed per sample. This proves neither trap safety nor correct
handling of early EOF. In production, interrupted reads and timer errors must
be handled separately. Use monotonic elapsed time for decisions.

### Time to the first synthetic warning

A separate 6.4 s disposable replay used the same timer at 1 Hz with a
synthetic trace. No live cgroup was changed. The test evaluated the first
complete five-interval window, using elapsed time from /proc/uptime. It
did not implement the production rolling window or recovery rules.

| Sample after baseline | 1 | 2 | 3 | 4 | 5 | 6 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetic raw usage, % | 99 | 99 | 97 | 98 | 99 | 96 |
| Delta of local max | 0 | 3 | 3 | 4 | 4 | 4 |
| Delta of full stall time, ms | 0 | 0 | 300 | 300 | 300 | 300 |

Using raw ≥90%, full share ≥20% and rising max in at least three out
of the first five intervals, the fixture printed its first local marker
**5.008 s after start**, about three seconds into the synthetic stall.
The two cache-like samples, including one rising max, contributed no hits.
Six ticks completed, the sleeper ended at 6.402 s, exit 0, no container left.
This shows the cost of waiting for corroboration on an otherwise healthy
scheduler. It does not measure under-pressure latency, rearming, host
delivery, signal handling or whether a real incident can be prevented.

## Detection and delivery are separate

1. Fast local sampling could detect sustained stalls while an arbitrary command is
   still running. One bounded incident and one recovery notice are enough. Keep
   the existing quiet hook as an independent fallback, including when PID 1 has
   no sampling support. No log or disk writes on every tick.
2. Trial a compact fixed-format, untrusted diagnostic in a disposable fixture.
   A host Lab could subscribe only while interested and hand a validated event
   to the existing host notification backend. Test disconnects, no Lab, a
   stalled reader, Docker replacement and duplicates. Do not accept Container
   commands, paths, URLs, markup, process selectors or permission changes.
3. Docker logs are an option to evaluate. [Logging can block](https://docs.docker.com/engine/logging/configure/#configure-the-delivery-mode-of-log-messages-from-container-to-log-driver).
   Reject any path that can hold PID 1 on a stalled sink or requires a new
   always-on relay. If no bounded route works, keep the hook and optional Job
   sampling. Mark immediate desktop delivery unproven. No Windows toast or T3
   event has been tested. A timeout is a loss of visibility, never permission to
   stop a Project.
