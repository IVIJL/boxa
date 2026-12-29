# Memory limits

Every boxa Project runs under a hard **Memory limit** and **Memory+swap
limit**, enforced on its outer container's cgroup. Everything inside counts
against it — the agent, its subprocesses, and every nested Docker-in-Docker
workload. At the limit the kernel first tries to reclaim memory, and that can
take minutes without any kill. When it does kill, it selects the victim inside
the container (observed: the largest process, with the container still
running). Neither the agent session nor the container is guaranteed to survive.
There is no boxa daemon anywhere: the kernel enforces the limit, and boxa's
warnings and records piggyback on normal `boxa` invocations.

Why this exists: a single runaway process (a `ugrep` run with multi-GiB RSS)
once dragged the entire WSL2 VM into swap thrashing until it was unusable —
and the VM restart that recovered the host wiped the only evidence of what
happened. The limit keeps that damage inside one Project: the runaway is held
at its limit and cannot push the VM into swap. What follows is either an OOM
kill, which boxa records when the next `boxa` command can still read the kernel
log, or a long stall without a kill (see
[Memory stall reports](#memory-stall-reports)). Neither is guaranteed to be
fast. Design rationale: [ADR 0020](adr/0020-per-project-memory-limits.md).

## Semantics: Memory limit vs Memory+swap limit

- **Memory limit** — the hard ceiling on the Project's RAM use.
- **Memory+swap limit** — the **total** RAM-plus-swap the container may
  consume. It is *not* an amount of swap: `memory_swap = 6g` with
  `memory = 5g` grants exactly 1 GiB of swap, not 6.

How the two combine:

| Configuration | Effect |
|---|---|
| `memory_swap = memory` (**boxa default**) | Swap off. The Memory limit is a hard cap and nothing spills to swap. An OOM kill can follow a breach, but not necessarily at once (see [Memory stall reports](#memory-stall-reports)). |
| `memory_swap > memory` | Swap allowance of exactly the difference. The Project can spill that much to swap before the kill. |
| `--memory` without `--memory-swap` (raw Docker) | **Silent footgun:** Docker grants 2× the memory value as the swap total. Measured: `docker run -m 100m` alone → `memory.swap.max = 104857600` (another 100 MiB of swap you never asked for). |
| No limits at all | Unlimited — the original incident. One process can take the whole VM into swap thrashing. |

Boxa always passes **both** `--memory` and `--memory-swap` explicitly, so the
silent-2× footgun cannot happen through boxa. It matters when you run raw
`docker run -m …` yourself, or when reasoning about other tooling.

Swap is off by default on purpose: the motivating incident harmed the host by
swap thrashing, not by the OOM kill — the kill was the relief. A runaway is held
at its limit without using swap. A kill can follow, but the kernel may first
spend a long time reclaiming memory.

## Configuration

Limits live on the **host** in `~/.config/boxa/resources.conf`, keyed by the
project's absolute host path — never in the project repo. Sandboxed content
must not configure its own sandbox; a hostile repo would simply raise its own
limit.

The file accepts only `memory` and `memory_swap` keys (globally or under an
`[/absolute/path]` section), `#` comments, and Docker-style sizes: `512m`,
`5g`, `6GiB` — binary multiples, case-insensitive, minimum 6 MiB (Docker
refuses less). It is parsed, never sourced.

```ini
# Global default for every Project without its own section
memory = 8g

[/abs/path/to/media]
memory = 5g
memory_swap = 6g   # 5 GiB RAM + 1 GiB swap allowance (total, not amount)
```

The `[/abs/path/to/media]` section pins the `media` project to a 5 GiB Memory
limit with a 1 GiB swap allowance — remember `memory_swap` is a total, so the
allowance is the difference.

Use `boxa mem set` to make the same host-owned configuration without editing
the file by hand:

```bash
# Current Project, or an explicit Project name/path:
boxa mem set 5g
boxa mem set 5g /abs/path/to/media

# Set both limits in the same project scope (1 GiB swap allowance):
boxa mem set 5g /abs/path/to/media --swap 6g

# Global defaults for Projects without their own values:
boxa mem set --global 8g
boxa mem set --global 8g --swap 9g
```

Remove both durable values from a Project scope, or from the global scope, to
expose the next configured or derived fallback:

```bash
boxa mem unset
boxa mem unset /abs/path/to/media
boxa mem unset --global
```

If removing the two keys leaves a Project section empty, the section is
removed too. Comments, unrelated keys, and other sections are preserved.

Project sections are always keyed by the absolute host path. When given a
Project name, `mem set` reads that path from its running or stopped Container;
if the Container no longer exists, pass the path explicitly. The command
preserves comments, unknown keys, and unrelated sections. It validates the
complete resulting Memory/Memory+swap pair before touching the file, warns for
limits above host RAM or unsafe running-Container totals, and converges running
Containers immediately through the same `docker update` path described below.

### Precedence

For each of the two values independently, highest wins:

1. One-shot CLI flag: `boxa --memory 4g ~/app` (and `--memory-swap SIZE`)
2. Project section in `resources.conf` (including `boxa mem set`)
3. Global key in `resources.conf` (including `boxa mem set --global`)
4. Derived default: **65 % of host RAM** (`MemTotal`)

If nothing sets `memory_swap`, it equals the Memory limit (swap off).
`memory_swap` below `memory` is rejected.

Every start prints the effective value and where it came from. `boxa mem`
shows the sources of both effective limits and points to `boxa mem set` for a
durable change:

```
Memory limit: 6.5g (derived from 10g host RAM; override in ~/.config/boxa/resources.conf)
```

A one-shot flag prints `(CLI flag; one-shot only; set
~/.config/boxa/resources.conf for a durable setting)` instead — the flag
applies to this invocation and is not remembered.

### Changes apply live

Any `boxa` invocation converges running containers to their configured limits
via `docker update` — no restart, no recreate, volumes untouched. Each change
prints one notice:

```
Memory limits updated for boxa-media: memory 8g -> 5g; memory+swap unlimited -> 6g.
```

Lowering a limit below the container's *current* usage additionally warns:

```
WARNING: boxa-media currently uses 5.6g, above its new 5g Memory limit; an immediate OOM kill may follow.
```

This same path migrates pre-feature containers that were created without
limits.

A container is left alone while `boxa stop --clean` or `boxa remove` deletes the
data of its Project, or when the lock of the Project cannot be read. `boxa ls` says
so, and the next ordinary `boxa` command checks its limits again. This is one look
before the check, so a deletion that starts after it is not excluded. See
[A start and a deletion of the same Project](docker-in-docker.md#a-start-and-a-deletion-of-the-same-project).

## The warning that matters

A Memory limit **above host RAM voids the protection entirely** — the VM will
swap-thrash before the cgroup limit is ever reached, which is exactly the
original incident. Boxa warns but does not refuse (the host user is trusted):

```
WARNING: Memory limit exceeds host RAM; protection is void.
```

If you see this, lower the limit below host RAM or accept that this Project is
effectively unlimited.

## VM-level backstop (.wslconfig)

Per-project limits are **caps, not reservations**. There is no global budget:
N Projects with individually sane limits can still *jointly* exhaust the VM.
When starting a container would push the sum of running containers' Memory
limits above host RAM, boxa warns once:

```
WARNING: Running boxa Containers can jointly exhaust host RAM; use the .wslconfig VM backstop.
```

The warning is a mitigation, not a guarantee. On WSL2, the last-resort
complement is a VM-level cap in `%UserProfile%\.wslconfig` on Windows:

```ini
[wsl2]
memory=12GB   # cap the WSL2 VM's RAM
swap=8GB      # cap (or 0 to disable) the VM's swap file
```

Apply with `wsl --shutdown` (stops everything running in WSL) and restart.
This bounds the whole VM so that even a joint exhaustion cannot take down
Windows itself.

## What happens at the limit

When the Project's memory usage hits its Memory limit (with swap off — the
default — or its Memory+swap limit otherwise), the kernel OOM-kills a
**kernel-selected victim** inside the container. The victim is chosen by the
kernel's `oom_score` heuristic — observed on the target host to be the largest
process, with PID 1 surviving and the session and DinD databases living on —
but that is a heuristic, **not a guarantee**. The victim is not necessarily
the command you just ran; it may be a background process or a nested Docker
workload. In the observed kills the container kept running.

All usage figures below are **effective memory usage**: `memory.current`
minus the reclaimable share the kernel evicts before resorting to an OOM
kill — page cache (`inactive_file` + `active_file`) and reclaimable slab,
read from `memory.stat`. Raw `memory.current` counts a warm file cache as
usage, so a healthy Project that just ran a big test suite or database
workload would read nearly full and trip warnings for no reason. Effective
usage grows only with real demand (anonymous memory plus unreclaimable
kernel memory), so a warning means memory is genuinely being consumed. The
limit itself needs no such correction: under pressure the kernel drops the
cache first, and an OOM kill happens only when real demand reaches the
limit.

Where the story surfaces:

- **`boxa ls`** — the `MEM` column shows `usage/limit percent` (for example
  `1.2g/6.5g 18%`) and appends a `!oom×N` marker when OOM kills happened
  during the container's lifetime. Exited containers whose lifetime flag is
  set are marked `oom seen during run — see 'boxa mem <project>'`. The
  command has a [time limit](#a-bounded-boxa-ls), so a value can be missing.
- **`boxa mem [project|path]`** — the deep dive: live effective usage
  against both limits (plus raw `memory.current` and its reclaimable
  share), the cgroup's `memory.events` counters (`oom_kill` is the
  authoritative per-Project kill count), top processes by RSS as a **project
  aggregate** (nested DinD containers cannot be attributed individually — see
  troubleshooting below), the most recent **OOM archive** entries, and
  concrete recovery commands (one-shot raise, durable `resources.conf` edit).
- **Desktop notification** — the first `boxa` invocation after the event
  raises one: *"Project media hit its 5 GiB memory limit. Killed by the
  kernel: ugrep, 4.6 GiB RSS. The project keeps running."*
- **Agent hook message** — inside the container, a PostToolUse hook (Claude
  Code and Codex) tells the agent at the next tool call that a process was
  OOM-killed, with the victim's name and RSS, and warns it not to retry the
  killed work as-is. The same hook raises a **Memory warning** when
  effective usage enters the 80 % or 90 % band of the Memory limit — once
  per band entry,
  re-arming only after usage falls back below 75 %, so hovering at a threshold
  warns once, not continuously. If the kill counter (`oom_kill`) cannot be
  read, the hook keeps its last valid value: old kills are not reported again,
  and kills found after such a gap are reported as possibly older than the last
  tool call. Without an earlier valid value, the first one read becomes the
  baseline silently.
  It also gives a **Memory stall report** when a tool returns
  after the Project was frozen waiting for memory without any kill (see
  [below](#memory-stall-reports)).
- **The OOM archive** — a durable per-event record under `/var/log/boxa/oom/`
  (one file per event, named `<container>-<kernel-timestamp>.log`), written by
  the sweep that runs detached alongside every `boxa` invocation. It carries
  the project name, the Memory limit in force, the kernel-selected victim and
  its RSS, and the kernel timestamp — so the evidence survives container
  removal *and* a VM restart, which the kernel ring buffer does not.

Two honest caveats:

- **`.State.OOMKilled` is a lifetime flag.** `docker inspect` reads it `true`
  if *any* OOM kill happened during the container's lifetime — even after a
  clean exit — and `false` while the container keeps running after a kill. It
  does **not** mean "the container died of OOM". Live truth is the cgroup's
  `memory.events`; post-mortem detail is the OOM archive.
- **The warning/archive layer is best-effort and eventual.** There is no
  daemon: events are archived by the next `boxa` invocation. If the VM dies
  before any invocation sweeps, that event is lost (the ring buffer does not
  survive a restart). Enforcement is unaffected — only the reporting is
  eventual.

### A bounded boxa ls

A Container frozen by a memory stall does not answer. `boxa ls` still returns
within 15 seconds, however many Projects there are. One Container gets at most
2 seconds for its `MEM` value, so a frozen one does not hide the others. Name,
URL and status stay in the list, and a value that could not be read is marked,
never shown as zero:

| `MEM` cell | Meaning |
|---|---|
| `unknown (no answer)` | No answer in 2 seconds. The Container may be frozen by memory pressure. |
| `unknown (not checked)` | The 15 seconds ran out before its turn. |
| `unknown (read failed)` | The Container is up, but reading its memory failed, or no time was left to ask Docker why. |
| `unknown (Docker unavailable)` | Docker failed or stopped answering during the list. |
| `not running now` | The Container stopped after Docker listed it. |
| `removed meanwhile` | The Container was removed or replaced after Docker listed it. |

Notes on stderr name the affected Containers and the reason. Missing values
alone do not change the exit status, which stays 0. When Docker itself fails or
stops answering, `boxa ls` exits nonzero and says so. Rows it already has are
kept, and an empty list is never printed for a Docker that did not answer.

Work before the list ends within 7 of the 15 seconds. That is the
[limit update](#changes-apply-live) and, once after an upgrade, the check for
old shared-config mounts. What it could not finish is reported on stderr with
exit status 0, and the list follows:

| Note | Meaning |
|---|---|
| `Memory limits were not checked, Docker failed to list the running Containers` | Docker returned an error for the listing that this check starts from. No Project was checked and no update was sent. The list itself is a separate question to Docker, so it can still be complete. |
| `Memory limits were not checked, Docker did not answer in time` | The same, but the listing got no answer within 3 seconds. |
| `Memory limits were not checked, no time was left to ask Docker for the running Containers` | The same, but the listing was never sent. |
| `Memory limits were not checked or updated in the time for this list` | No update was sent. |
| `Docker got a Memory limit update but did not confirm it in time` | The result is open, the update may still take effect. |
| `Docker failed to update the Memory limits` | Docker returned an error for the update. |
| `Memory limits were not checked, Docker reported an error or the Container was removed or replaced meanwhile` | No update was sent. A replacement never gets the limits of the old Container. |
| `Incomplete: shared config moved to ~/.config/boxa/shared/` | Docker did not say which running Containers still hold the old file mounts and would miss allowlist changes. |

The next `boxa` command tries the limits again. The open mount check is
finished by the next `boxa ls`, which then names the Containers that need
`boxa stop && boxa`. Boxa does not restart them. Other commands have no such
time limit and do not print these notes about limits.

Ctrl+C ends `boxa ls` and the Docker client that it is waiting for. Docker may
still finish what it already received, so the result of a limit update
interrupted this way is open until the next `boxa` command checks it.

### Memory stall reports

At the limit the kernel can also keep reclaiming memory for minutes without
killing anything. Tools hang, `oom_kill` stays at 0, and effective usage can
sit below the 80 % band. The agent hook detects this afterwards: it compares
its previous run in the session with the current one and reports how much
stalled time was added in between, even if usage has already fallen.

"Stalled" is the kernel's PSI `full` total: time in which every active task
waited for memory. The hook reads it for the Project (`memory.pressure`) and
system-wide (`/proc/pressure/memory`), along with new hits on the Memory limit
(`max` in `memory.events.local`; if that file is missing, the hierarchical
`memory.events`, which the report says). The report says that no process was
OOM-killed only when a valid kill counter value covers the whole interval of the
stalled time and is unchanged at its end. A value read before the interval began
is enough when the counter could not be read at the start itself (2, unreadable,
2). Without such a value, or with an unreadable counter at the end, the report
calls this not measurable. If there were kills, the stall
report makes no statement about them: each has its own OOM message, now or at an
earlier tool return. When the clock or PSI cannot be read at one tool return,
the interval continues from the last usable run. The rules, constants
`MEMHOOK_STALL_*` in `scripts/hooks/boxa-memory-context.sh`:

| Rule | Value |
|---|---|
| Minimum stall, less never reports | 3 s between the two runs |
| Reports from the minimum up when it fills at least | 20 % of the interval |
| Reports at any share from | 30 s |
| Interval is discarded when longer than | 2 h (possible suspension) |
| Interval is discarded when a stall exceeds it by more than | 3 s (PSI totals lag about 2 s) |
| After a report, quiet until stalls stay below | 5 % for 15 s in total |

A stall that meets these rules is *severe*. The probable cause:

| Report says | Evidence |
|---|---|
| Probable local contention | Severe stall in the Project, new hits on its Memory limit, and system-wide stall not severely above it |
| Wider pressure | Severe system-wide stall while the Project's own is small, or while its Memory limit had no new hits |
| Mixed evidence | Severe system-wide stall beyond a severe local one, or signals that contradict each other |
| Cause unknown | Severe stall, but a signal needed to tell the two apart is missing |

Things that never report on their own: a warm page cache, new limit hits
without a stall (cheap cache reclaim causes them), a busy CPU, and old totals,
because only growth between two runs counts. A first run, a counter that went
backwards, unusable data, or no elapsed time gives no report either. Without
PSI only the OOM and Memory warning messages remain. `MemAvailable` and
`SwapFree` appear in the report as context and do not decide the cause; swap
is not required.

Limits of this signal:

- **A hung tool cannot receive the report.** The hook runs when a tool
  returns, so the report always comes after the fact.
- Two samples give a total. They cannot show whether it was one stall or
  several, when it happened, or which process caused it.
- Several short tools in a row, each with less than 3 s of stall, do not add
  up to a report. A new incident that begins before 15 healthy seconds have
  been seen counts as the previous one.

## Troubleshooting

### No OOM archive entries appear

The best-effort/eventual archive and desktop notification require the host
`dmesg` command to read the kernel log. Run `dmesg` as the same unprivileged
host user that runs boxa. If it fails with `Operation not permitted`, check
`kernel.dmesg_restrict`; a value of `1` blocks the sweep on native Linux.
Boxa deliberately leaves its cutoff untouched when `dmesg` fails so a later
sweep with readable access can still archive the old kernel-selected victim.

This path is verified on WSL2/Docker Desktop, where host `dmesg` exposes the
shared Linux VM ring buffer. macOS Docker Desktop does not expose its Linux
VM kernel log through host `dmesg`, so it gets no OOM archive entries or
desktop OOM notifications. The live surfaces remain available on either
kind of host: `boxa ls`, `boxa mem`, and the agent hook read cgroup files and
`docker inspect` rather than the kernel log.

### A single process with runaway RSS

The ugrep-style incident: one process grows without bound until it hits the
Memory limit and the kernel kills it. You will see the desktop notification
and (for an agent) the hook message naming the victim and its RSS; `boxa mem
<project>` shows the archive record and the `oom_kill` count.

If the process legitimately needs more memory, raise the limit — the running
container converges live, no restart:

```bash
# One shot, this invocation only:
boxa --memory 12g /abs/path/to/project
```

```ini
# Durable: ~/.config/boxa/resources.conf
[/abs/path/to/project]
memory = 12g
```

If it does not legitimately need more, the limit did its job: the kill was
local to the Project and the host never noticed. Do not retry the killed work
unchanged — at the same limit it will likely be killed again.

### Exhausted swap / sluggish VM

If you granted a swap allowance (`memory_swap > memory`), a Project sitting at
its Memory limit spills into swap up to the allowance — and swapping is disk
I/O, so the Project (and, under a large allowance, the VM) gets sluggish
*before* any kill happens. Check `boxa mem <project>`: `Swap usage` near the
allowance plus memory usage at the limit means the Project is living in swap.

Fixes: remove the allowance (`memory_swap = memory` — the default) so the
runaway is held at its limit without swap (a kill can follow, not necessarily
at once), or raise `memory` so the
working set fits in RAM. Keep swap allowances small (the worked example grants
1 GiB); a large allowance recreates the original incident in slow motion.
Also cap the VM's own swap file via `.wslconfig` `swap=` (see the backstop
section above).

### OOMKilled outer container

`boxa ls` shows an exited container marked `oom seen during run`, or `docker
inspect` shows `.State.OOMKilled: true`. Read that flag correctly: it is a
**lifetime flag** — at least one OOM kill happened while the container ran. It
does *not* say the container died of OOM; it reads `true` even after a clean
`boxa stop`. `boxa mem <project>` on an exited container prints exactly this
distinction, plus the archived events.

To find out what actually happened: check the OOM archive entries in `boxa mem
<project>` for what was killed and when, and the container's exit code
separately. PID 1 surviving a kill is the observed behavior, not a guarantee —
if the kernel's heuristic ever selects PID 1 or the kill cascades, the
container itself can die. If the archive shows repeated kills before the exit,
raise the limit; if there are no archived events near the exit, the OOM flag
is likely old history and the exit had another cause.

### Nested DinD workload hitting the project limit

Nested Docker workloads (your `docker compose` databases, builds, test
runners) count against the Project's limit **in aggregate**. The inner
rootless dockerd runs without cgroups (`CgroupDriver=none`), so
per-nested-container attribution is impossible *in principle* — no tool can
tell you "postgres used 2 GiB of it"; `docker stats` inside the container
shows no memory accounting either.

Symptoms: a nested database or build dies unexpectedly; the hook/notification
names a victim like `postgres` you did not start directly. Diagnose with
`boxa mem <project>` — the top-processes list is sorted by RSS across
everything in the container, nested workloads included, so the heavy nested
process is visible there even though it cannot be attributed to a specific
nested container.

Fixes: bound the nested workload itself (compose `mem_limit`, JVM `-Xmx`,
`--max-old-space-size`, …) so a runaway dies inside its own bounds first, or
raise the Project's limit to fit the aggregate working set.

### Disk I/O saturation vs swap thrashing

Both look like "everything is slow". To tell them apart:

- With the default (swap off), a Project **cannot** swap-thrash: `boxa mem`
  will show `Swap usage: 0`. Slowness then is real I/O load or CPU, not swap.
- With a swap allowance, check `boxa mem <project>`: swap usage near the
  allowance while memory sits at the limit means swap thrashing — fix per the
  exhausted-swap section above.
- At the VM level, run `vmstat 1` in any WSL shell and watch the `si`/`so`
  columns (swap-in/swap-out): sustained non-zero values mean the *VM* is
  swapping (check `.wslconfig` `swap=` and the joint-exhaustion warning);
  zero `si`/`so` with high `wa` (I/O wait) means genuine disk I/O saturation —
  look for the I/O-heavy process instead of touching memory limits.

## Safe trial

Try the whole pipeline harmlessly — tiny limit, bounded allocation, no real
Project involved. The container name starts with `boxa-`, so the sweep treats
it like a Project (the same pattern the repo's opt-in integration test uses):

```bash
# 1. A throwaway container with a 64 MiB Memory limit, swap off,
#    allocating a bounded ~128 MiB (2x the limit, then stops):
docker run --name boxa-oom-trial -m 64m --memory-swap 64m alpine \
    sh -c 'head -c 128m /dev/zero | tail'
# -> killed at ~64 MiB; the host never noticed.

# 2. The kernel recorded it (memcg OOM, visible in the shared WSL kernel log):
dmesg | grep -i 'oom-kill' | tail -n 2

# 3. Any boxa invocation sweeps the event into the OOM archive and raises
#    the desktop notification:
boxa ls
ls /var/log/boxa/oom/          # boxa-oom-trial-<timestamp>.log

# 4. The deep dive shows the lifetime flag semantics and the archive entry:
boxa mem oom-trial

# 5. Clean up (keep the container until after step 3 - the sweep needs it
#    to resolve the name):
docker rm boxa-oom-trial
rm /var/log/boxa/oom/boxa-oom-trial-*.log   # optional: drop the trial record
```

Safety properties: the limit is 64 MiB, the allocation is bounded to 128 MiB
by `head -c`, swap is off, and nothing outside the throwaway container is
touched.
