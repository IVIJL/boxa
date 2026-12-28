# Docker-in-Docker (rootless)

Every boxa container includes a **full rootless Docker daemon**. It starts
automatically on container launch and supports `docker build`, `docker run`, and
`docker compose`. This is what lets you "install nothing, anywhere": venvs,
Vite, npm, Postgres and the like all run in nested throwaway containers, so
neither the host nor the box itself gets polluted.

```bash
# Inside boxa:
docker run hello-world
docker compose up -d
docker build -t myapp .
```

## How it works

Docker runs as the `node` user via `dockerd-rootless.sh` — **no `--privileged`
flag, no host socket mounting**. The daemon uses `fuse-overlayfs` as the storage
driver and `slirp4netns` for networking.

**Security:** the container runs with `seccomp=unconfined`,
`apparmor=unconfined`, `systempaths=unconfined`, and `CAP_SYS_ADMIN` (all
required by rootless Docker for user namespaces and sysctl access). Devices
`/dev/net/tun` and `/dev/fuse` are exposed for networking and storage. The
container is **not** privileged — an escape would require a kernel exploit.

The image itself is **built locally from a Dockerfile you can read** — there is
no prebuilt registry image to pull, no opaque binary blob, and no supply-chain
surface beyond the upstream `node:22-trixie` base that boxa audits and pins. See
[ADR 0018](adr/0018-local-first-no-prebuilt-image.md) for the local-first
rationale.

## Docker data persistence

Docker data is stored in a per-project named volume (`boxa-<project>-docker`).
Images, Compose volumes, anonymous volumes, and bind-mounted data persist across
`boxa stop`. Use `boxa stop --clean <project>` or `boxa remove` when the
Project's Docker data should be removed explicitly.

## UID and GID mapping

The inner daemon uses an identity subordinate-ID map with a hole at `U`, the
actual runtime UID of the Container's `node` user. The entrypoint regenerates
both `/etc/subuid` and `/etc/subgid` on every start; Project Compose files do
not participate in the mapping.

| Mapping | Subordinate ranges | Host owner for inner UID `N` |
| ------- | ------------------ | ---------------------------- |
| Old fixed map | `node:100000:65536` | `100000 + N - 1` |
| Identity map | `node:1:(U-1)` and `node:(U+1):(65536-U)` | `N` below `U`; `N+1` at or above `U` |

Inner container root is separate from those ranges and maps to host UID `U`,
not host root. Consequently inner UID `U` maps to `U+1`. The ranges deliberately
contain neither host UID 0 nor `U`; for `U=1`, the empty first range is omitted,
and for `U` of 65536 or higher the single range `node:1:65535` is used.

The per-Project Docker volume carries a `.boxa-subid-map` stamp. On the first
start after upgrading from the old fixed map, Boxa detects an unstamped,
non-empty data-root and remaps UID and GID ownership throughout it before
starting the daemon. Progress and final counts are printed, and the stamp is
written only after success. If the walk fails, an old owner cannot be
represented, or the stamp is unknown, the daemon refuses to start and directs
the user to run `boxa stop --clean <project>` on the host. A fresh empty volume
is stamped without a walk.

The data-root remains `/home/node/.local/share/docker` in the
`boxa-<project>-docker` volume. Moving it onto the Container's overlay rootfs
would introduce nested overlayfs and has been observed to fail with `EINVAL`.

## Bind-mount ownership repair

The host engine can still write Project state as host root, which the inner
rootless engine cannot modify. At Container startup Boxa scans the Project root
to depth three on the same filesystem, pruning well-known heavy directories.
The global policy is read from `~/.config/boxa/shared/ownership.conf` (mounted
at `/etc/boxa-shared/config/ownership.conf`):

```text
ownership_fix=auto
```

`auto` (the default) changes each root-owned subtree to the Container user's
UID and GID. Large subtrees are repaired in the background, with completion
logged to `/var/log/boxa-ownership.log`. `warn` reports candidates and changes
nothing; `off` skips the check. A startup scan over 500 ms automatically acts
as `warn` for that start. Old fixed-map owners (`100000+`) are remapped to the identity map at startup under `auto`,
which is what turns a Project written under the pre-ADR-0038 engine into a
working one without a manual step.

Run `boxa doctor --fix ownership [project|path]` on the host for an unlimited-
depth repair, including remapping old `100000+` owners. The Project Container
must be running. Doctor follows the same global policy, refuses a path outside
the resolved Project root, prints a summary, and returns non-zero when `warn`
leaves action pending.

## Graceful shutdown

Explicit `boxa stop` discovers running and exited inner containers before it
stops the outer Container. Each Compose project is brought down with Compose's
dependency ordering, its configured service grace periods, and orphan removal.
Unmanaged inner containers are gracefully stopped and removed in parallel.
This recreates container writable layers and Compose-owned networks on the next
`docker compose up`; it does not remove images, bind mounts, or named volumes.
Anonymous volumes that no container references any more (the ones a removed
container leaves behind for every image `VOLUME` or bare `- /path` Compose
entry) are removed at the end of the shutdown, so they no longer accumulate in
the Project's Docker volume across restarts.

A Container that has already ended, for example after `docker stop` or a WSL
restart, is removed without this cleanup and without an error. The records of
its inner containers stay in the Project's Docker volume. A paused or restarting
Container is removed too, but `boxa stop` reports that the cleanup failed and
ends with 1.

The container also uses `boxa-entrypoint.sh` as PID 1, which traps `SIGTERM` and
provides a deliberately simpler emergency fallback when the outer Container
receives a direct signal. It discovers only currently running inner containers,
starts their graceful stops concurrently, and waits best-effort for all of them.
It does not inspect Compose metadata or remove containers, networks, or volumes,
so stopped container records remain for the next start.

The outer Container is configured with `--stop-timeout 45`. Normal `boxa stop`
uses that configured deadline rather than shortening it; direct Docker or
`SIGTERM` shutdown remains bounded by the same outer deadline even if an inner
stop fails or stalls.

### Time limits

Every step of `boxa stop` has its own limit, so a frozen Container or a silent
Docker cannot block it forever. There is no total limit. Each limit has another
0.5 s to end the Docker client. The constants are in `lib/deadline.sh`.

| Step | Limit |
| --- | --- |
| Work before the command: Memory limit check, shared config check | 10 s together, from the start of the command |
| `docker ps`, `docker inspect` | 3 s |
| Short check in the Container | 2 s |
| Allow-for teardown | 15 s |
| Agent-browser closeout | 20 s |
| Check of the inner Docker, also reads the configured stop grace | 10 s |
| Inner cleanup | 120 s, or the configured grace plus 60 s if that is longer |
| Outer `docker stop` | the Container's own stop timeout (45 s) plus 15 s |
| Archiving of OOM events before the removal | 10 s |
| `docker rm`, `docker volume rm` | 10 s each |
| Stop of idle Traefik and DNS | 25 s each |
| Closeout notification of `--all --reason` | 10 s |

The configured grace is the largest sum of stop grace periods in one group. A
group is one Compose project, or all unmanaged Inner containers together. A
container without a configured grace counts as 10 s.

No step is cut short for a caller that waits less. T3 Lab waits 480 s for
`boxa stop`. When the stop of one Container can take longer than that, a note
with both numbers is printed before the inner cleanup starts.

### Outcomes

| Situation | What happens | Exit |
| --- | --- | --- |
| Ended and removed | `Stopped:` | 0 |
| The inner cleanup failed, or the Container is paused | outer stop and removal go on, with an error | 1 |
| The Container or the inner cleanup gives no answer in time | `UNKNOWN`: no outer stop, no removal, no data deleted. The cleanup may still run inside | 1 |
| The outer stop gives no answer in time | if the same Container has ended, the removal goes on. Otherwise `UNKNOWN`, nothing is removed | 0 or 1 |
| The OOM archiving or the removal gives no answer in time | `UNKNOWN`, no data deleted | 1 |
| The deletion of a volume gives no answer in time | `UNKNOWN`, the volume is named, the other data is deleted | 1 |
| Somebody else removed the Container meanwhile | a note. With `--clean` its data stays and the exit status is 1 | 0 |
| The Container was replaced or started again meanwhile | it is left alone, with an error | 1 |
| Docker gives no answer to the first question | "Docker did not answer in time", nothing is stopped | 1 |
| Docker gives no answer about idle Traefik or DNS | they are left as they are and named | 1 |

`UNKNOWN` does not mean that Docker cancelled anything. Check the Container with
the command that `boxa stop` prints, for example
`docker inspect -f '{{.State.Status}}' <full ID>`, and run `boxa stop <project>`
again. An Allow-for or Agent-browser closeout without an answer is named and does
not change the outcome. With `--all` every Container has its own worker, so a
silent one costs its own limits and the others are still stopped and reported.

### Signals

Ctrl+C, and also TERM, INT or HUP to the main `boxa` process alone, ends the
running Docker clients at once and starts nothing after them. SIGKILL of the main
process, which is what the timeout of T3 Lab does, leaves a running client to its
own limit. Nothing is started after it either. In all these cases work that
Docker already got may still finish: the inner cleanup can go on in the
Container.

The closeout helpers have no terminal input. If a Container to stop has an
Agent-browser session and `sudo` needs a password for its closeout, `boxa stop`
asks for it on the terminal before it stops anything, without a time limit; macOS
needs no `sudo` here. Without a terminal or without the password the stop goes on
and only that closeout fails.

## Windows shutdown hook

When Windows shuts down or restarts, WSL2 is terminated abruptly without sending
`SIGTERM` to processes inside. This causes containers to exit with code 255
instead of a clean shutdown.

To fix this, install the Windows shutdown hook that stops all Docker containers
**before** WSL2 terminates:

```powershell
# Run as Administrator in PowerShell
powershell -ExecutionPolicy Bypass -File scripts\windows\install-shutdown-hook.ps1
```

This registers a shutdown script via the Windows registry (works on Home edition
without `gpedit.msc`). The script runs automatically during shutdown, stops all
running containers in parallel with a 15s timeout, and logs to
`C:\Scripts\boxa\shutdown.log`.

To uninstall:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall-shutdown-hook.ps1
```

## Reaching another box from an inner container

Inner containers run on their own nested network and cannot resolve other
boxes on `devproxy` directly. To let an inner compose service reach a published
TCP port in *another* box, use `boxa connect` and dial `10.0.2.2:<local-port>`
from the inner container. See
[Cross-boxa connections](networking.md#cross-boxa-connections).

## See also

- [Cross-boxa connections](networking.md#cross-boxa-connections) — reach a TCP
  service in another box from an inner container.
- [ADR 0003](adr/0003-privileged-entrypoint-no-sudo-in-container.md) — privileged
  entrypoint instead of in-container sudo.
- [ADR 0018](adr/0018-local-first-no-prebuilt-image.md) — local-first: no
  prebuilt registry image.
