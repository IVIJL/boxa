# ADR 0020 — Per-project memory limits enforced on the outer Container

- **Status:** accepted
- **Date:** 2026-07-17

## Context

A single runaway process inside one Project (a `ugrep` run with multi-GiB
RSS) took down the entire WSL2 VM — not by an OOM kill, but by dragging the
VM into swap thrashing until it was unusable. The OOM kill, when it finally
came, was the *relief*, not the harm. Worse, the evidence vanished: the
kernel ring buffer is memory-only, and the VM restart that recovered the
host also wiped the only record of what had happened.

Boxa's topology makes this a per-Project problem with a single natural choke
point. Each Project runs as one outer Container holding the agent, its
subprocesses, and a rootless Docker-in-Docker daemon (ADR 0018) whose nested
workloads are the memory consumers users actually run. Nothing bounded any
of it.

Options considered for the enforcement mechanism:

1. **`memory.high` (cgroup v2 throttling).** Conceptually ideal — slows the
   offender before the kill — but unreachable on the verified topology:
   Docker exposes no flag for it, the in-container cgroupfs is mounted `ro`,
   and the cgroup tree lives in the `docker-desktop` distro.
2. **A user-space watcher daemon** (or `earlyoom`/`systemd-oomd`).
   Race-prone, adds a standing process boxa deliberately has none of, and
   `systemd-oomd` needs a systemd-owned unified hierarchy that does not
   exist here; `earlyoom` is global, not per-Project.
3. **VM-level caps only (`.wslconfig memory=`/`swap=`).** Protects the host,
   but one Project can still starve every other Project inside the VM.
4. **A hard cgroup limit on the outer Container** via `docker run --memory`
   / `--memory-swap`. Docker supports it directly; cgroup v2 `memory.max`
   triggers a *local* cgroup OOM, not a global one.

All key behaviors were verified by probes on the target Docker Desktop/WSL2
host during the design session (cgroup v2, cgroupfs driver) — the decisions
below cite those measurements rather than documentation.

## Decision

Every Project gets a hard **Memory limit** and **Memory+swap limit**
(CONTEXT.md `### Memory` terms) enforced on its outer Container's cgroup,
with warnings, an **OOM archive**, and live convergence layered on top — and
no daemon anywhere.

- **The enforcement point is the outer Container's cgroup.** The inner
  rootless dockerd runs with `CgroupDriver=none` (verified), so nested DinD
  workloads count against the outer limit automatically — and, for the same
  reason, per-nested-container attribution is impossible *in principle*.
  Everything inside is a project aggregate, and all reporting says so.
- **The default is derived — 65 % of host MemTotal — and printed at
  startup.** A fixed-GB default is wrong on half of all machines. Printing
  the effective value and its origin (`derived from … host RAM; override in
  ~/.config/boxa/resources.conf`) is what makes imposing a default on
  existing projects acceptable. Limits are **caps, not reservations** — not
  a global budget: N Projects can still jointly exhaust the VM (a shared
  parent cgroup is not reachable under Docker Desktop). Two mitigations —
  not guarantees — cover this: a one-line joint-exhaustion warning at start
  when the sum of running Containers' limits exceeds host MemTotal, and the
  documented `.wslconfig` VM backstop.
- **Swap is off by default: `memory_swap = memory`.** The original incident
  killed the VM by swap thrashing, not by OOM — so the runaway must be
  held at its limit rather than allowed to swap. Swap-off bounds swap; it
  does not make the kill immediate (see the 2026-12-28 amendment). Docker
  footgun,
  measured: `--memory` without `--memory-swap` silently grants 2× memory as
  swap total (`-m 100m` alone → `memory.swap.max = 104857600`). Both flags
  are therefore always passed explicitly.
- **The limit kills a process, not the Project.** When it kills, the kernel
  picks an OOM victim by its `oom_score` heuristic — observed on the target
  host as the largest process, with PID 1 surviving and the session and
  DinD databases living on — but that is a heuristic, **not a guarantee**.
  All wording (this ADR, notifications, docs) says "kernel-selected victim
  (observed: largest process)" and never promises PID 1 survival. Docker
  does not expose `memory.oom.group`, so kill-the-whole-cgroup is not an
  available alternative.
- **The kernel log is the source of truth; `.State.OOMKilled` is a lifetime
  flag.** Measured: the flag reads true after a *clean* exit if any OOM kill
  happened during the container's lifetime, and false while the container
  keeps running after a kill. So live truth is the cgroup's
  `memory.events`, and post-mortem detail is the dmesg-fed **OOM archive**:
  host `dmesg` (no sudo) sees container OOM events — the WSL VM shares one
  ring buffer — but a VM restart wipes it, hence each event is copied out to
  a durable archive record at first sighting.
- **`memory.high` is unreachable**, so the 80 %/90 % **Memory warning**
  bands (fire on entering a band, re-arm below it) are the substitute —
  observability in place of throttling, not a workaround pretending to be
  throttling.
- **No daemon.** The kernel enforces the limit with no process of ours
  running. Host-side diagnostics piggyback on the invocation-time sweep
  (the allow-for notification precedent, ADR 0009): any `boxa` invocation
  archives new OOM events and raises the desktop notification. Agent-side,
  a PostToolUse hook (delivery per ADR 0011) reports kills and Memory
  warnings; its silent no-change path measured at ~1.4 ms per tool call.
  This layer is **best-effort and eventual** — it observes; only the cgroup
  enforces.
- **Config lives on the host (`~/.config/boxa/resources.conf`), keyed by
  absolute host path (ADR 0005), never in the project repo.** Sandboxed
  content must not configure its own sandbox: a hostile repo would simply
  raise its own limit. Precedence: one-shot CLI flag > project section >
  global key > derived default.
- **Limit changes converge live via `docker update`** — measured to apply
  `memory.max`/`memory.swap.max` to a running container in place. No
  recreate, and therefore no volume-preservation machinery. The same path
  migrates pre-feature Containers: the sweep converges *all* running
  `boxa-*` Containers to their configured values, with one printed notice
  per change. It skips a Container whose data is being deleted, or whose
  Project lock cannot be verified (ADR 0035, sixth amendment), and the next
  ordinary `boxa` command converges it. This is one look per Container: a
  deletion that starts after it is not excluded.

## Rationale

- **The outer cgroup is the only point that covers everything at once.** It
  bounds agent subprocesses, the inner dockerd, and every nested workload in
  one number, and it acts with zero dependence on any polling process being
  alive — precisely the failure mode of watcher-based designs.
- **Containment over throughput.** Swap-off trades graceful degradation for
  local containment, a stall or a kill inside one Project, because the
  measured harm of the alternative (VM-wide thrashing) dwarfs the harm of
  losing one process — which the kernel-side design then makes visible
  instead of silent when a kill happens and a sweep observes it.
- **Honest observability.** Every reporting surface is built on what was
  actually measured: `memory.events` for live state, dmesg for forensics,
  and wording that matches the kernel's real contract (heuristic victim,
  lifetime flag) rather than the folk model.

## Consequences

**Positive:**

- One runaway Project is held at its own limit, where the kernel may
  OOM-kill a process, instead of swap-thrashing the whole VM; in the
  observed kills the Container — and its DinD databases — kept running.
- OOM events survive Container removal and VM restarts in the OOM archive,
  fixing the exact evidence loss of the motivating incident.
- Zero standing overhead: no daemon, no polling; costs are paid at
  invocation time and per tool call (~1.4 ms silent path).

**Negative / accepted limitations:**

- **Multi-Project sums are unchecked by construction.** Caps are not
  reservations; N Projects can jointly exhaust the VM. Mitigated — not
  solved — by the sum > MemTotal warning at start and the `.wslconfig`
  backstop. Full admission control was considered and rejected: editing
  `resources.conf` is already an explicit act, and a warning suffices.
- **If the VM dies before any `boxa` invocation sweeps, the OOM event is
  lost** — the no-daemon diagnostics layer is best-effort/eventual, and the
  ring buffer does not survive a restart. Enforcement is unaffected.
- **The kernel-log source requires readable host `dmesg`.** Unprivileged
  access to the shared VM ring buffer is verified on the target WSL2/Docker
  Desktop host. macOS Docker Desktop exposes no Linux VM kernel log through
  host `dmesg`, while native Linux hosts with `kernel.dmesg_restrict=1` deny
  an unprivileged sweep; those hosts get no OOM archive or desktop
  notification. Live `boxa ls`, `boxa mem`, and agent-hook surfaces are
  unaffected because they read cgroup files and `docker inspect`, not the
  kernel log.
- **No per-nested-container attribution, ever.** The inner dockerd runs
  without cgroups, so `boxa mem` can only show a project aggregate and top
  processes by RSS.
- **Agent hook parity depends on Codex managed config supporting
  PostToolUse.** If it does not, Codex degrades to a SessionStart summary
  ("N processes were OOM-killed since your last session"); the asymmetry is
  documented in the hook script header.
- Out of scope by design: PID exhaustion, CPU starvation, and disk/IO
  exhaustion are separate features; a trusted host user can always raise or
  void the limit (a limit above host RAM warns that protection is void, but
  is not refused).

## Amendment (2026-07-21) — usage surfaces report effective usage

`memory.current` counts the page cache, so every usage surface built on it
(`boxa ls` MEM, `boxa mem`, the 80 %/90 % Memory warning bands, the
shrink-safety check) read nearly full on cache-heavy but healthy Projects —
agents received Memory warnings whose cause was a warm file cache, not real
demand. All of these surfaces now report **effective memory usage**:
`memory.current` minus `inactive_file` + `active_file` + `slab_reclaimable`
from `memory.stat` (clamped at zero; a missing `memory.stat` degrades to
raw `memory.current`). Subtracting only `inactive_file` (the Docker/
Kubernetes "working set") was considered and rejected: repeated test or
database reads keep large amounts of evictable cache in `active_file`, so
the false warnings would remain. Enforcement is untouched — the kernel
already evicts reclaimable cache before OOM-killing, which is exactly why
effective usage is the honest distance-to-OOM metric. The hook computes the
subtraction with shell builtins, preserving the fork-free silent path.

## Amendment (2026-12-28) — swap-off does not make the OOM kill immediate

The original wording promised an immediate kill, a surviving Container and a
recorded event. Swap-off only bounds swap. At the Memory limit the kernel
first reclaims memory, and it can keep doing so for a long time without a
single OOM kill: tools hang, `oom_kill` stays at 0 and the cgroup's PSI
`full` time grows. This was observed on the target host in 2026-12, about an
hour of accumulated full stalls in one Project with `oom_kill=0`. When a
kill does happen the kernel selects the victim, so the agent session, PID 1
and the DinD databases are not guaranteed to survive, and the OOM archive
record stays best-effort as described under Consequences.

The decision, the limits and the implementation are unchanged. The wording
in Decision, Rationale and Consequences was adjusted to match measured
behaviour. The agent hook now reports such a stall afterwards, see
"Memory stall reports" in [`docs/memory.md`](../memory.md).

## References

- `docker-run.sh` — `DOCKER_ARGS` (`--memory`/`--memory-swap` on create),
  the convergence sweep (`docker update`), the `boxa ls` MEM column, and
  the `boxa mem` subcommand.
- `lib/resources.sh` — size parsing, `resources.conf` resolution, derived
  default (new).
- `scripts/hooks/` — the agent-side PostToolUse hook (new).
- `/var/log/boxa/oom/` — the OOM archive records written by the host sweep.
- `docs/memory.md` — user-facing semantics, configuration, and
  troubleshooting.
- `CONTEXT.md` `### Memory` — Memory limit, Memory+swap limit, OOM archive,
  Memory warning.
- ADR 0005 — absolute-path keying that `resources.conf` sections reuse.
- ADR 0009 — the invocation-time sweep precedent the OOM sweep piggybacks
  on.
- ADR 0011 — the managed-settings hook delivery the agent hook reuses.
- ADR 0018 — the Docker-in-Docker model whose nested workloads this limit
  must (and does) cover.
