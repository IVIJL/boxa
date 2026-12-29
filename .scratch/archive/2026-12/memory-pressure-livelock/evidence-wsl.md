# WSL memory evidence, 2026-12-28

[Plan](P0.md) · [Issue 01](issues/01-bound-inner-workloads.md) · Boxa checkout `3c4e46d`

## Two incidents and one live baseline

| Evidence | Observation | Implication |
| --- | --- | --- |
| [August reproduction](PRD.md#problem-statement) | A store scan grew rootless dockerd from about 1.1 to 6.68 GiB RSS with no running Inner containers. 785,939 hits on the outer limit, no OOM. | A short timeout on the client did not stop the work in the daemon. |
| [December incident](issues/01-bound-inner-workloads.md) | Concurrent lint, tests and browser. Oxlint about 6.8 GiB RSS, Vitest 2.3 GiB, outer usage at 10.15 GiB, memory PSI full above 90%, no OOM. Stopping only the identified test container restored service. | Workloads can stall the Project independently of daemon heap growth. RSS is per process and can double count shared pages. |
| Current WSL measurement | Same outer Container started 2026-12-27 11:57:37 UTC. Three one-second samples on Dec 28 at 11:17:14–16 CET and a follow-up at 11:20. No running Inner containers at baseline. | The samples are healthy. Lifetime counters cannot say when a stall occurred or which workload caused it. |

No real pressure was induced. No service stopped, configuration changed, Docker store scanned,
login used or model invoked. Read only the metrics and used an empty disposable Inner container.

### Live measurements

- WSL reported 15,996 MiB total. Outer `memory.max=10902528000` bytes (10.15 GiB),
  `memory.peak=10903945216`, `memory.swap.max=0`, `memory.high=max`, `cpu.max=max 100000`.
  Effective usage fell from 201 to 191 MiB, raw usage from 2,222 to 2,212 MiB.
  The difference of about 2,021 MiB is the file cache and reclaimable slab estimate.
- `memory.events.local` and `memory.events` both showed `max=2985191`, `oom=0`,
  `oom_kill=0`. These counts were stationary. The pressure file showed
  `full avg10=0.00 avg60=0.00 avg300=0.00 total=3687055687`. This is about 61.45 minutes
  of accumulated full memory stalls in this cgroup, not one timed outage.
- Follow-up counters were flat over one second. `pgscan_direct=27502845094`,
  `pgsteal_direct=106098280`, `workingset_refault_file=108437625`. Sample deltas
  on a common clock in future. No single lifetime threshold classifies an incident.
- Rootless dockerd was at 88,136 KiB RSS and 1,308,008 KiB high-water RSS. That maximum
  describes the current process lifetime only. No August-sized daemon footprint now.
- Inner Docker 29.10.2 reported six CPUs, overlayfs, 16,773,124,096 bytes and
  `CgroupDriver=none`. Use the outer cgroup for capacity. The cgroup2 mount is read-only,
  `cgroup.subtree_control` empty. The Boxa shell, dockerd and containerd each saw `0::/`.
- A disposable, non-root, offline Debian container requested `--cpus=1 --memory=128m
  --memory-swap=128m`. Inside it, `memory.max` still read 10,902,528,000 bytes and
  `cpu.max` still read `max 100000`. No allocation test. No child limit was visible.
  Recheck on native Linux. Do not design around an assumed writable subtree.

[Docker rootless resource limits](https://docs.docker.com/engine/security/rootless/tips/#limiting-resources)
document this driver behavior. [Linux cgroup v2](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html)
separates attempts to exceed the limit from entry into OOM and kills.
[PSI](https://docs.kernel.org/accounting/psi.html) measures how much time work stalls.

## Synthetic hook replay

The checkout and installed `boxa-memory-context.sh` were byte-identical (SHA-256
`dca4a1134f0c99b83af7cb099c8615461da5acfee039e11358e98d5850b26f13`).
Ten assertions over the actual shell helpers passed, with no OOM signal. On the fixture
the existing band logic cannot distinguish productive work from a severe stall at
equal Effective memory usage. This is a demonstrated observation gap. We do not have the
exact effective-usage trace of either incident. Neither the full hook dispatch nor a
new detector was tested. The disposable container exited 0 and was removed.

| Fixture | Raw / effective % | Simulated full avg10 | max count | Warning band |
| --- | --- | --- | --- | --- |
| Baseline | 20 / 19 | 0 | 0 | 0 |
| Warm cache | 99 / 69 | 0 | 0 | 0 |
| Three successive stalls | 99 / 69 | 93, 94, 95 | 10000, 20000, 30000 | 0, 0, 0 |
| Enter the two bands | 99 / 84, 99 / 93 | 0 | 30000 | 80, 90 |
| Already warned | 99 / 93 | 95 | 50000 | 0 |
| Recovery then another crossing | 38 / 32, 99 / 93 | 0 | 50000 | 0, 90 |

Reproduce only inside the Project's Boxa from its root, using the existing local image
and no mounts. The numbers below are text fixtures. This loop only exercises the old
helpers, which ignore PSI and max. A future detector needs a real series of monotonic
timestamps and rising PSI totals in its own fixtures.

```bash
test -f /etc/boxa/identity.json || exit 1
{
  echo BOXA_MEMHOOK_NO_MAIN=1
  cat scripts/hooks/boxa-memory-context.sh
  cat <<'REPLAY'
set -eu
printf 'inner view: '
for name in memory.max cpu.max; do
  if test -r "/sys/fs/cgroup/$name"; then printf '%s=' "$name"; cat "/sys/fs/cgroup/$name"; else echo "$name unreadable"; fi
done
mkdir /tmp/metric
d=/tmp/metric
band=0
for row in 'base 20 1 0 0 0' 'cache 99 30 0 0 0' 'stall1 99 30 10000 93 0' 'stall2 99 30 20000 94 0' 'stall3 99 30 30000 95 0' 'above80 99 15 30000 0 80' 'above90 99 6 30000 0 90' 'stall4 99 6 50000 95 0' 'recovered 38 6 50000 0 0' 'again 99 6 50000 0 90'; do
  set -- $row
  printf '%s\n' "$(($2 * 1048576))" > "$d/memory.current"
  printf '%s\n' 104857600 > "$d/memory.max"
  printf 'inactive_file %s\nactive_file 0\nslab_reclaimable 0\n' "$(($3 * 1048576))" > "$d/memory.stat"
  printf 'max %s\noom 0\noom_kill 0\n' "$4" > "$d/memory.events"
  printf 'full avg10=%s.00 avg60=0.00 avg300=0.00 total=0\n' "$5" > "$d/memory.pressure"
  memhook_read_usage "$d"
  memhook_read_oom_kill "$d/memory.events"
  memhook_pct "$MEMHOOK_USAGE" 104857600
  memhook_band_transition "$band" "$MEMHOOK_PCT"
  memhook_oom_action 0 "$MEMHOOK_OOM_KILL"
  band=$MEMHOOK_NEW_BAND
  printf '%s effective=%s max=%s full=%s warn=%s oom=%s\n' "$1" "$MEMHOOK_PCT" "$4" "$5" "$MEMHOOK_WARN_BAND" "$MEMHOOK_OOM_ACTION"
  test "$MEMHOOK_WARN_BAND" = "$6"
  test "$MEMHOOK_OOM_ACTION" = none
done
REPLAY
} | docker run --rm --pull=never --network=none --read-only --tmpfs /tmp:rw,noexec,size=1m \
    --user 65534:65534 --cap-drop=ALL --cpus=1 --memory=128m --memory-swap=128m -i \
    sha256:88200866dfff7ea7f5cbcb6ec7c8a701889efe6fe859fe64d6990e4b07ea4171 /bin/sh -s
```

## Source checks

- [Build summary](../../../../build.sh#L427) still requests a global disk inventory after a
  successful build. This command hits the daemon of its calling environment, ordinarily
  the host. The earlier reproduction involved a build command invoked inside a Boxa.
- [Rootless startup](../../../../scripts/start-rootless-docker.sh#L90) launches the daemon
  without an explicit Go budget. [Go GC guidance](https://go.dev/doc/gc-guide#Memory_limit)
  describes a soft runtime budget, with CPU and latency trade-offs.
- [Hook](../../../../scripts/hooks/boxa-memory-context.sh) runs at SessionStart and PostToolUse.
  There may be no event during the hung command. The existing hook cannot interrupt it.
- [RC1 test guard](../../../../scripts/t3-client/guard.sh) serializes cooperating steps, binds
  two CPUs, sets a timeout and samples effective usage. Its fixed 8 GiB threshold already
  exceeds the August limit. The initial reading is recorded without rejecting a high
  baseline. Cleanup uses Docker calls and a disposable test user. An unavailable Docker
  control channel can also break cleanup. Do not generalize its user-wide kill to other tasks.

## Design review follow-up, 2026-12-28

### Lock lifetime

Confirmed a race using the real `guard_step` from [guard.sh](../../../../scripts/t3-client/guard.sh#L29)
at `3c4e46d` in a disposable offline Inner container. The lock and all outputs lived on a
private tmpfs. The fixture used Bash, the same Debian image as above, no project mounts,
and no Docker socket. Replaced only the usage reader with a constant 20 MiB and the Docker
command with a child that records its own PID and becomes a four-second sleep. No real
workload or other process was signalled.

1. With the wrapper alive, a second non-blocking lock attempt failed as expected.
2. Terminated only the disposable fixture's own wrapper with SIGKILL. A second lock attempt
   succeeded within two seconds. The first sleeper still had the same PID and was alive
   and non-zombie. The test let it finish. Fixture exit 0, no test container left.
3. The shell opens fd 9 and closes it for the background command. A helper can briefly
   inherit it, but the worker holds no lock for its lifetime. The trap cannot cover a
   killed shell. The [Job process tracker](../../../../scripts/jobs/procs.py#L17) explicitly
   excludes daemon-started processes from its ancestry guarantee.

This shows the lock alone cannot attest to completion. The test did not interrupt T3,
reproduce December's process tree or establish which signal T3 used. Test real detached
execution separately in a disposable environment. A Job record alone also needs a
durable link to the specific Inner workload and its verified termination.

### Recovery path and scope

- Before command parsing, the [synchronous resource sweep](../../../../docker-run.sh#L4033)
  can wait on Docker while iterating other Projects. A timeout added only to the shutdown
  helper cannot bound the CLI. [Listing](../../../../docker-run.sh#L3755) reads memory using
  one exec per running Project. Bound the total wait as well as each sample.
- [Normal stop](../../../../docker-run.sh#L2918) runs network window closeout, browser closeout
  and Compose-aware cleanup before the outer Docker stop. The [single-target caller](../../../../docker-run.sh#L6437)
  follows this with an OOM sweep and removal even after an error. Cleanup failure, a
  confirmed stopped target and an unknown Docker result are different outcomes.
  [ADR 0035](../../../../docs/adr/0035-compose-aware-inner-shutdown.md) preserves Compose grace
  periods and defines the current ordinary shutdown contract. Inspect the batched path too.
- The [T3 caller](../../../../scripts/t3-host-lab/controls.py#L84) already puts a 480-second
  timeout on the CLI subprocess and then inspects state. This is separate from the
  deadlines of the individual operations or the whole UI action.
- A healthy-host read of [Docker stats](https://docs.docker.com/reference/cli/docker/container/stats/)
  returned CPU and memory without a Container exec. Its memory calculation differs from
  Boxa's. It does not expose the per-Project PSI and max counters needed here. There is
  no evidence that the Docker API stays responsive during a stall.
- On the same WSL setup both `/proc/pressure/memory` and the local cgroup pressure file
  were readable, with different totals. This allows comparison, not proof of cause.
  No emergency stop, high-load test or host resource change was performed.
