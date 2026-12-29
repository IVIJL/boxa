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
Container is stopped and removed too, but `boxa stop` reports that the cleanup
failed and ends with 1.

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

The time that a person takes has no limit. This is the picker and the typed name for
`--clean`. The target is chosen before that and checked again after it. `boxa stop`
never asks for a password.

| Step | Limit |
| --- | --- |
| Work before the command: Memory limit check, shared config check | 10 s together, from the start of the command |
| `docker ps`, `docker inspect`, `docker volume ls` | 3 s |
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
| [Recovery window](#recovery-window), only when a step inside could not finish | 120 s for a person, a new look every 15 s |

The limits are not added up to one fixed wait. The recovery window starts only after a
step inside could not finish, and the 120 s in it do not depend on the 120 s of the inner
cleanup, on the time a Quit preview of T3 Lab stays valid, or on the 480 s below.

The configured grace is the largest sum of stop grace periods in one group. A
group is one Compose project, or all unmanaged Inner containers together. A
container without a configured grace counts as 10 s. If one has an unlimited
(negative) stop timeout, no finite limit is known, so the cleanup does not start
and the Container is not stopped. This counts for an Inner container that has
already ended too, although nothing would have to wait for it: `boxa stop` does
not read the state of the Inner containers here. Stop and remove it yourself
first. Without Inner containers the grace is 0. The list and the details of the
Inner containers must both be read without an error and in full. They are read a
second time within the same 10 s, because an Inner container can end in between.
If the grace is still not known, the cleanup does not start and the Container is
not stopped.

No step is cut short for a caller that waits less. T3 Lab waits 480 s for
`boxa stop`. When the stop of one Container can take longer than that, a note
with both numbers is printed on stderr before the inner cleanup starts. T3 Lab then
waits for the longer time, only a Restart ends its wait after 480 s. The time
counts from the start of the command, so it includes the time of a person.

T3 Lab shows that note and the result of every stop in its panel. It passes the
full ID and the start time that its user confirmed, and `boxa stop` leaves a
Container with another ID or start time alone. The details are in the seventh
amendment of [ADR 0035](adr/0035-compose-aware-inner-shutdown.md).

An outer Container with an unlimited stop timeout is not stopped either. Boxa
creates its Containers with 45 s, so such a one was not made by `boxa`. A direct
`docker stop` skips the inner cleanup, so `boxa stop` does not suggest it. One that
has already ended gets no `docker stop`. Its identity and its state are checked as
for every other one, and then it is only removed. A Container without a stop
timeout has Docker's default of 10 s.

### Result of the steps inside

The status of `docker exec` does not say whether the work inside ended or only the
Docker client was lost. The check of the inner Docker, the check for the shutdown
helper and the cleanup itself therefore acknowledge their own end to `boxa stop`.
This works with a Container of any age.

If the cleanup says that it failed, the outer stop and the removal go on with an
error. Exactly one complete and valid message counts. An invalid one or a second
one, also with the same result, is the same as none.

If the client ends without that message, `boxa stop` looks once at the same
Container. If it has ended, is paused or is restarting, the stop goes on as it does
for these states. If it still runs, the result is `UNKNOWN`: the step may still
run inside, so nothing more is done to the Container, no data is deleted and the
cleanup is not run a second time. The client statuses 123 and 124 are reserved for
"no answer in time", so with them the result is `UNKNOWN` also after a complete
message. When you typed the stop yourself, the [recovery window](#recovery-window)
comes instead of that end.

The helper of the Boxa checkout is used only for a Container that has none, as
with an image from before the helper. Only a proven absence counts: nothing is at
the path, and its directory can be searched. If the helper is there but cannot be
used, for example because it is empty or not executable, or if there is none at
all, no cleanup ran. That is not a failed cleanup: the Container is not stopped
or removed and no data is deleted. The message has a command to check it. A stop that
you typed yourself opens the recovery window here too.

### Checks of the target

`boxa stop` reads the name and the full ID of the Containers in its first listing
and the start time of each right after it. This is the target. It is chosen
before the picker and the typed name. `--all` and "Stop all"
work only on the Containers of that listing. One that is created later is not
stopped.

Before each of these steps the name must still have the same ID and the same
start time:

1. the start of the work, after any wait for a person,
2. the teardown of an open Allow-for window,
3. the Agent-browser closeout,
4. the inner cleanup,
5. the outer stop,
6. the removal, which also needs the state `exited`, `created` or `dead`.

Only a complete answer without an error counts. The listing for a named Project
must be empty or have exactly one row with exactly its name. For a name that has to be
converted it can also have the Container with exactly the typed name, see
[Other names](#other-names). In the listing of all
Projects no name and no ID may come twice, every name must begin with `boxa-`, and
every row must be one that Docker can give. If the listing does not fit, nothing is
done to any Container and no picker opens. One name that Boxa does not give to a
Project is no such misfit, see [Other names](#other-names).

The details of each listed Container are read one by one. The start time must be a
real RFC 3339 time, the state one that Docker knows, and the stop timeout a number
or not set. If the details of one target do not fit, only that target is left
alone. With `--all` the healthy ones go on.

A Container counts as gone only when Docker successfully lists nothing under its
ID and nothing under its name.
Every step uses the full ID. The state of an Agent-browser session has only the
name of the Container, so the closeout gets the verified ID for its work inside
the Container.

Docker cannot tie an action to a name or a start time, so a short time between a
check and its action stays:

- A Container that is started again with the same ID in that time can still be
  stopped. Docker refuses to remove a running one.
- A Container that takes over the name in that time is not stopped or removed,
  because it has another ID. If it also opens an Agent-browser session in that
  time, the host part of that session can be closed.

### Other names

Boxa names a Container `boxa-` and the name of the Project: letters, digits and single
dashes inside ([ADR 0005](adr/0005-project-naming-from-sanitized-basename.md)). Docker
allows more, for example `boxa-a_b` or `boxa-foo.bar`. Such a name concerns only that
one Container. `boxa stop --all` and the picker stop the others as always. They never
turn it into `boxa-a-b`, which is another Container.

A Container with such a name is stopped only when all its marks prove that it is a Boxa
of exactly that name: the hostname, one `BOXA_PROJECT_NAME`, one
`BOXA_PROJECT_HOST_PATH` whose directory has that name, that path mounted at itself, and
the volume `boxa-<name>-docker` for the inner Docker. The full ID and the start time
must be the ones of the first check. Then it gets the ordinary stop, and its volumes
stay. In WSL2 with Docker Desktop the path also needs the proof of the
[emergency stop](#emergency-stop). No released version of Boxa makes such a Container,
so in most cases it is one that somebody else made.

Everything else is left alone and named with its exact name, its state, the reason and
the commands to look at it and to stop or remove it yourself:

| Case | Exit status |
| --- | --- |
| `--all` or "Stop all", and it has not ended | 1, with `INCOMPLETE` and its name. Traefik and DNS stay, because it may be a Project |
| `--all` or "Stop all", and it has already ended | a `NOTE` only, it does not change the status |
| the picker | it is named above the list and cannot be chosen. The choice of another one or a cancel has its usual status |

`--clean` finds the data by the name of the Project, so its picker never offers a
Container with such a name, also not a proven one.

`boxa stop <name>` always means a Project. It makes `a-b` from the folder name `a_b`, so
it never stops the Container `boxa-a_b`. For that one use the picker. When `boxa-a_b` and
`boxa-a-b` both exist, in any state, `boxa stop a_b` stops nothing and ends with 1, with
and without a terminal, and with `--clean` no data is deleted either. It names both and
how to go on:

- the Project: `boxa stop a-b`,
- the other Container: `boxa stop`, and choose `boxa-a_b`. The proof above is needed
  there, and `--clean` cannot be used for it.

Both names are asked in one question. Without a usable answer nothing is stopped. When
only `boxa-a-b` exists, `boxa stop a_b` stops it. A name that needs no conversion is
never ambiguous.

A valid name is no proof that Boxa made the Container.

### Data with `--clean`

1. The ID must be gone and the name must be free.
2. Docker lists the volumes. One that does not exist is skipped.
3. The volumes are deleted one after another. Before each one the name must
   still be free.
4. The name is checked once more, then the routes and after them the HTTPS files
   are deleted one after another. One that does not exist is fine. Before each one
   the main `boxa` process must still run.
5. Only then, and if the main `boxa` process still runs, `Stopped + data removed:`
   is printed. If that process ended meanwhile, no success is reported and idle
   Traefik and DNS are left alone. A deletion that had already started is not
   taken back by this check.

The first missing answer or error in steps 2 to 4 ends the deletion. Then stdout
has the plain `Stopped:` line, because the Container is gone. Stderr says
`INCOMPLETE` and which data was deleted, which is not confirmed and why, and which
was not touched. After an error in steps 2 and 3 the routes and the HTTPS files
stay. After an error of one of these files the message says that all volumes are
deleted but not all of the files, for example because their directory is
read-only. It has a command that checks exactly these paths. Remove the cause and
delete the files yourself. `boxa remove <project>` is another option, but no sure
one: it also deletes the forge and SSH settings of the Project, and it deletes
these files without reporting an error.

No `boxa` command starts the Project during these steps, see the next section.
Docker also refuses to delete a volume that a Container already uses.

### A start and a deletion of the same Project

A start of a Project, `boxa stop <project> --clean` and `boxa remove` exclude each
other. The second one is refused at once with exit 1. It has changed nothing by
then, and it says which command is running and what to run again when that has
finished. Nothing waits, repeats itself or is deleted later.

| Command | The Project is locked |
| --- | --- |
| `boxa`, `boxa <path>`, `boxa <name>`, a start from T3 or Lab | from the first change to the last one: the restart or the creation of the Container, routes, HTTPS files, registry. It is free before the shell opens |
| `boxa stop <project> --clean` | from the shutdown to the last deleted file |
| `boxa remove`, by name, by path or from the list, also for all | during the removal of each Project |
| `boxa mcp install` that starts a stopped Container | while the Container starts |

`boxa stop` without `--clean` and other Projects are not affected. An attach to a
running Container takes no lock. It only looks once, right before it, whether a
deletion holds the lock. `boxa stop --clean` first shuts the Inner services down, and
the Container still runs then. A new shell in it is refused with exit 1, also from the
list of `boxa <name>`, and so is opening the Project in T3 or Lab. The same holds when
the entry of the lock cannot be read or understood. The list looks right after the
choice, before it asks Docker anything. The check of the
[Memory limits](memory.md#changes-apply-live) at the start of a command looks at the
lock in the same way and leaves such a Container alone until the next ordinary command.
An attach during a start works as before. Two starts of one Project create one
Container. The later one attaches when the Container already runs, or is refused.

Two directories with the same last name have one Container name. A start with a
directory, also `boxa` without an argument, first checks the Project path of an
existing Container of that name, in any state. If it belongs to another directory, or
the path cannot be verified, the start ends with exit 1: no shell, no restart, and the
Container is not replaced or deleted. The message says which directory it belongs to.
`boxa <name>` opens the Container by its name, whatever its path is, unless the name
is a command of boxa such as `update` or `remove`. The message therefore never puts
the name after `boxa`.

The lock belongs to the name that the data has. Two directories with the same
last name share their data, so they share the lock. `boxa remove` locks every name
that it deletes data or settings of. For a typed name that has to be converted, it locks
both the typed and the converted name, see
[A name that fits two](#a-name-that-fits-two).

While a command waits for a person to choose or confirm something, it holds no
lock:

- `boxa remove` and `boxa stop --clean` look again after the answer. If the name
  stands for another Container, start, name or path than the one shown, nothing is
  deleted.
- `boxa remove` also deletes nothing when another command had the lock of the Project
  since the list was made, or still had it then. The name and the path can be the same
  and the data new, for example after a removal and a new start. Choose again. Changes
  of other Projects do not matter.
- A start asks its questions (host files of hooks, the SSH keys of an old
  configuration) before it creates the Container. A deletion that is confirmed in
  that time wins. The start then checks everything again and creates the Container
  anew, with empty volumes.
- A start can ask for a password of `sudo` or of an SSH key while it holds the lock.
  Other operations on that Project are refused until then. `boxa remove` and
  `boxa stop` never ask for a password.

The locks are in `~/.local/state/boxa/project-locks`, in one directory for each
name. No Container mounts it, unless you open your home directory as a Project. An
entry names the process, its start time and the boot. A killed `boxa`, a reused
process number or a restart of the host therefore never blocks a Project. If a part
of a killed command still runs in its process group, for example a Docker client,
the lock holds until that ends, and the message has the number of the group. If the
lock cannot be taken safely, the command is refused and names the directory. Never
delete an entry of a running command.

`boxa remove` and `boxa stop --clean` delete in a process group of their own, also
when a script runs them. If only the main process is killed, the rest of the group
ends the one step it is at, starts no other one, and holds the lock until then. Run
the command again to delete what is left.

The entry `generation` in each directory is not a lock. It changes with every
operation and shows `boxa remove` that a choice is old. It stays when the Project is
deleted. If it cannot be read or changed, the operation is refused.

Limits:

- Docker commands without `boxa`, also `docker exec`, an IDE that starts a Container,
  another account or home directory, and an older `boxa` do not know the lock.
- The engine can finish a request after its client is gone. After `INCOMPLETE` or a
  killed command check `docker ps -a` and `docker volume ls` first.
- A start or a `boxa mcp install` that does not lead its own process group, for
  example one in a script, leaves no lock for its children when it is killed with
  SIGKILL. They delete no volume, route or HTTPS file.
- An attach by name does not compare the path.
- The look before an attach is one moment. A `boxa stop --clean` that takes the lock
  after it stops the Container with the new shell in it, like any stop does to an open
  shell. Shells that were opened earlier are not ended early, and no lock is held
  while a shell is open. The look before the check of a Memory limit is one moment too.
- `boxa port` and a switch of HTTPS take no lock. At the same time as a deletion
  they can leave a route or a certificate behind, but not delete one.
- `boxa uninstall` and `scripts/migrate-from-devbox.sh` take no lock.
- Someone who attaches to a Container that `boxa mcp install` started temporarily
  loses it when the install ends. The stop compares the full ID and the start time
  itself, so another Container, or another start of it, is left alone.
- Proven with a stand-in for Docker on Linux. The checks on macOS, where `ps` and
  `sysctl` replace `/proc`, and on native Linux are deferred.

### A name that fits two

`boxa remove <name>` asks for no confirmation. It makes `a-b` from the folder name `a_b`
like the other commands. It first looks what exists for exactly `a_b` and for `a-b`: a
Container in any state, a volume, a path in `projects.json`, a route file or an HTTPS
file. A missing Container alone does not make a name free.

| `a_b` has something | `a-b` has something | `boxa remove a_b` |
| --- | --- | --- |
| yes | yes | deletes nothing and ends with 1, without a picker. It lists what each name has |
| a Container, a volume or a file | only paths in `projects.json`, and each of these folders is named exactly `a_b` | removes `a_b` and these paths with their settings and ssh-agents. It is one folder whose data has the old name |
| yes | no | removes exactly `a_b` |
| no | yes or no | removes the Project `a-b` |
| Docker gives no answer | | deletes nothing and ends with 1 |

After a refusal:

- the Project: `boxa remove a-b`,
- the other name: `boxa remove`, and choose `a_b` in the list. The list has every name
  with a volume or a path in `projects.json`. If `a_b` has only a Container, a route or
  an HTTPS file, it is not there. Then look at what the message names and delete it
  yourself.

Do not repeat `boxa remove a_b` after that: when `a_b` is gone, it means the Project
`a-b`. The check runs once more under the lock, and a result that differs deletes
nothing.

An entry of the list, also with "* Remove all", is exactly that name. It is never
converted, so `a_b` and `a-b` are two entries and two removals. A path means the name
that `projects.json` has for it, or else the converted name of its folder. A name that
needs no conversion is never ambiguous.

If Docker does not list the volumes or the Containers, `boxa remove` ends with 1 before
the first deletion and says which answer is missing. Agent-browser logs do not count as
something that a name has, because it can need `sudo` to list them.

### Outcomes

This is the end without a [recovery window](#recovery-window).

| Situation | What happens | Exit |
| --- | --- | --- |
| Ended and removed | `Stopped:` | 0 |
| The inner cleanup of a verified Container said that it failed, or the Container is paused or restarting | outer stop and removal go on, with an error | 1 |
| The configured stop grace of the Inner containers cannot be read in full | `UNKNOWN`: no inner cleanup, no outer stop, no removal | 1 |
| The Container or an Inner container has an unlimited stop timeout | an own error, nothing is done to it. If the outer Container has already ended, it is only removed, without a `docker stop` | 1, or 0 if ended |
| The shutdown helper of the Container cannot be used or started, or neither the Container nor the checkout has one | an own error, no cleanup ran: no outer stop, no removal, no data deleted | 1 |
| The Docker client of a step inside ended without one valid result of that step, and the Container still runs | `UNKNOWN`: no outer stop, no removal, no data deleted, no second cleanup. The step may still run inside | 1 |
| Docker answers a check of the target with an error or with unusable data | `UNVERIFIED`: nothing more is done to it, also not by its name. The healthy ones of a batch go on | 1 |
| The Container or the inner cleanup gives no answer in time | `UNKNOWN`: no outer stop, no removal, no data deleted. The cleanup may still run inside | 1 |
| The outer stop gives no answer in time | if the same Container has ended, the removal goes on. Otherwise `UNKNOWN`, nothing is removed | 0 or 1 |
| Docker answers the outer stop with an error | if the same Container has ended, the removal goes on. Otherwise an error, nothing is removed | 1 |
| The OOM archiving or the removal gives no answer in time | `UNKNOWN`, no data deleted | 1 |
| Docker answers the removal with an error | an error: the removal is not confirmed. No `Stopped:`, no data deleted | 1 |
| With `--clean` the removal or the free name is not proven | `UNKNOWN` or `UNVERIFIED`, no data deleted, no `Stopped:` | 1 |
| With `--clean` a step after that proof fails or gives no answer | `Stopped:` and `INCOMPLETE`: the deletion ends there | 1 |
| The result of a step got lost, for example its process was killed | `UNKNOWN`: nothing more is done to that Container | 1 |
| Somebody else removed the Container meanwhile | a note. With `--clean` its data stays and the exit status is 1 | 0 |
| The Container was replaced or started again meanwhile | it is left alone, with an error | 1 |
| Docker gives no answer to the first question | "Docker did not answer in time" and a command to check it, nothing is stopped | 1 |
| Docker answers the first listing with an error or with rows that were not asked for | "Docker answered with an error or with unusable data", nothing is stopped, also no healthy Container of a batch. It does not count as "no such Container", and no picker opens | 1 |
| The listing of all Containers has a name that Boxa does not give to a Project | only that Container is left alone, unless it is proven to be a Boxa, see [Other names](#other-names) | 1, or 0 if it has ended |
| Docker gives no answer about idle Traefik or DNS | they are left as they are and named | 1 |

`UNKNOWN` does not mean that Docker cancelled anything. Check the Container with
the command that `boxa stop` prints, for example
`docker inspect -f '{{.State.Status}}' <full ID>`, and run `boxa stop <project>`
again. Outside of the recovery window nothing is forced and nothing is tried again by
itself. An Allow-for or
Agent-browser closeout without an answer is named and does not change the
outcome. With `--all` every Container has its own worker, so a silent one costs
its own limits. A Container that failed does not go on to its next step, and the
others are still stopped and reported.

### What is verified

On a real engine (Docker CLI and server 29.10.2) only the reading of the stop
timeout was checked, on the metadata of throw-away Containers.
`{{json (index .Config "StopTimeout")}}` gives `null` when it is not set, and `45`
and `0` for these values. `{{.Config.StopTimeout}}` in the outer template failed
when it was not set. The template of the inner check gave `<nil>` there, without an
error.

Everything else in this section about limits, lost answers, the checks of the
target and the deletion of data is proven only with a fake `docker`, in
`tests/stop-bounds.sh`, `tests/stop-all.sh` and `tests/test_stop_name_pty.py`.

### Signals

Ctrl+C, and also TERM, INT or HUP to the main `boxa` process alone, ends the
running Docker clients at once and starts nothing after them. SIGKILL of the main
process leaves a running client to its own limit. Nothing is started after it and no
success is reported. At the end of its wait T3 Lab sends TERM to its own `boxa stop` and,
two seconds later, SIGKILL to what is left of that run. In all these cases
work that Docker already got may still finish: the inner cleanup can go on in the
Container.

### Cleanup on the host without a password

`boxa stop` closes the Agent-browser session of the Container with the permissions
that are there: your own ones and what `sudo -n` allows now, for example after
`sudo -v` in the same terminal. It never waits for a password, and the Container
stops whether that cleanup is complete or not. Without a session there is no such
work. macOS needs no `sudo` here.

What stays on the host is named, each kind on its own: a process of the session, the
access of `boxa-agent` to your X display, the firewall rule for the browser port, log
and profile files, or files that could not be checked. The state file of the session
stays then. `boxa agent-browser status <project>` shows it, and this command, which
may ask for the password, finishes the work:

```bash
boxa agent-browser stop <project>
```

`boxa remove` also deletes the Agent-browser logs of the Project in
`/var/log/boxa/agent-browser`. If you can read that directory, `sudo` is
used only when the Project has logs there. Logs that could not be deleted, and a
directory that could not be read, get a warning. To delete them, run
`sudo -v && boxa remove <project>`. For a name that has to be converted, such as `a_b`,
that could mean another Project, so the warning has a command to look at the files
instead.

## Recovery window

When you type `boxa stop <project>`, `boxa stop` or `boxa stop --all` at the prompt of a
terminal on the host, a shutdown that cannot finish inside a Container does not end
with an unknown result. It says why, and the last line counts down 120 s:

```
Emergency stop in: boxa-app 118 s  [r] check again  [s] stop now  [c] cancel
```

It opens when the check of the inner Docker, the check for the helper or the cleanup got
no answer in its limit or lost its result, when the stop grace of the Inner containers
cannot be read, and when no helper can run. A healthy stop, also a slow one within its
limit, never shows it. A cleanup that says that it failed goes on as described above.

- **r** looks again now. Boxa also does that every 15 s. When the Container answers, has
  ended, or the cleanup has left its result, the ordinary stop goes on at once. No cleanup
  is run a second time.
- **s** sends the emergency stop now. With several Projects press the number of one.
- **c**, `q` or Ctrl+C cancels the whole command, also for the Projects that were still
  going on. It says for each one what was already sent. Nothing is started again.
- **No answer** in 120 s sends the [emergency stop](#emergency-stop) to that Container:
  one `docker stop` with a grace of 10 s, never a second one. The Container and all volumes
  are kept. The exit status is 0 only when the end is confirmed.

If only the connection to a running cleanup was lost, its services keep the rest of their
time limit first, and the 120 s come after it. With several Projects the healthy ones go on
meanwhile, and each waiting one has its own countdown.

Before the window and again right before the stop the Container must pass all checks of the
emergency stop, with the same ID, the same start time and the same Project directory. If
one does not fit or Docker does not answer, there is no emergency stop and the message
says why.

T3 Lab has the same window in its own panel for a stop, a stop of all and a quit, see
[Ending a Lab session](t3.md#ending-a-lab-session).

There is no window for `--clean`, `--reason`, `boxa remove`, a command in a script,
in a pipe or in the background, a command in a shell that you started inside another
shell, `ssh <host> boxa stop`, and on macOS, which has no monotonic clock that `boxa` can
read. These end as before and name the check and the rerun. Closing the terminal or
killing `boxa` never sends an emergency stop.

## Emergency stop

```
boxa stop <project> --force
```

This is the last resort for the running Container of one Project that does not
answer, when `boxa stop <project>` ends with `UNKNOWN` again and again. It does not
prevent anything, and it needs a Docker that still answers. Only the
[recovery window](#recovery-window) of a stop that you typed yourself, or confirmed in
T3 Lab, uses the same stop.

It works only on the host and on a terminal. Where `/etc/boxa/identity.json` exists,
it is a Boxa Container and not the host. The name must be the exact name of the
Project, as `boxa ls` shows it after `boxa-`. A path, a missing name, a second name
and any other flag are refused. Before anything is done it shows the Container, its
full ID, its start time and the Project path, and you type the name of the Project
again. Any other answer, Ctrl+C and the end of the input cancel.

Then Docker gets one `docker stop` with a grace of 10 s, by the full ID:

- Agents, terminals and services in the Container end. Inner containers get no
  Compose shutdown and not their own stop grace. Writes in progress can be lost.
- Skipped are the inner cleanup, the closeout of an Allow-for window and of an
  Agent-browser session, the archive of OOM events, the removal of the Container,
  and the cleanup of routes and of idle Traefik and DNS.
- The Container and all volumes are kept.

It refuses a Container that only has the right name. The hostname, the name and the
path of the Project in its environment, the mount of that path and the volume of its
inner Docker must fit too, and the last folder of that path must give the name of the
Project. A Container that was never started, or that Docker would remove when it ends
(`--rm`), is refused. One that is not running, or that was replaced, started again or
changed while you typed, is left alone.

Docker Desktop in WSL2 shows the mount of the Project path with a translated source
below `/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/`. The command accepts
it only when the mount table of your WSL distribution says that this is a mount of
the Project path, and both are the same directory on the device in that table. It
looks before the question and again right before the stop, and the second look must
find the same directory as the first. So run it in the distribution where the Project
is. A Project that is not on the root file system of that distribution, for example
under `/mnt/c` or on another mounted disk, is refused, and so is one on btrfs.

Exit status 0 means only that this command sent its stop and the same run of the
Container has ended. Everything else is 1 and says what was not done, also for a
Container that had already ended. Docker can still finish a stop that it did not
confirm in time. The printed command reads the state. Nothing is tried again, so
look at the state before you do anything else.

### After an emergency stop

1. Look at the stopped Container while it is there. The report prints two commands
   with its full ID. The first reads only the state, the exit code, the OOM mark and
   the end time, the second the last 200 lines of the log:

   ```
   docker inspect --type container -f '{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}} {{.State.FinishedAt}}' <full ID>
   docker logs --tail 200 <full ID>
   ```

2. Go on in one of two ways. Both keep the volumes.
   - To start the same Container again, check that the Project path shown at the
     confirmation is still the folder of this Project. Open that folder and only
     there run plain `boxa`, with no argument. Do not give it the name of the
     Project: a Project can have the name of a command, like `uninstall`. If the
     Container lacks a mount that Boxa needs now, or Docker cannot start it, Boxa
     removes it and creates a new one. In the state `dead` it cannot be started
     again.
   - `boxa stop <project>` archives OOM events, closes an Agent-browser session that
     is left on the host and removes the Container. The inner cleanup is not
     possible any more, so the records of the Inner containers stay in the Project's
     Docker volume.
3. After the next start look at the Inner containers (`docker ps -a` in the
   Container) and at their data, for example databases. They were not shut down
   cleanly.

### Limits of the emergency stop

Each of the three queries has 3 s and the `docker stop` call has 25 s. All of them
together, with 0.5 s for the end of each Docker client, have 36 s. The time at the
prompt does not count. If the total is used up before the stop, no stop is sent. In
WSL2 each of the two looks at a translated Project path has 0.4 s in the same total,
for all that it does, and 0.5 s for its end. If the path cannot be verified in that
time, no stop is sent. A mount that changes after the second look is not seen.

Docker cannot tie the stop to a start time. A Container that is started again with
the same ID between the last check and the stop is stopped.

Ctrl+C after the stop was sent ends only `boxa`. Docker goes on with the stop.

All of this is proven only with a fake `docker`, in `tests/test_stop_force_pty.py`,
and not under memory pressure. Only the query was also run on real engines, Docker
29.10.2 inside a Boxa Container and Docker Desktop 29.10.1 in WSL2. The check of the
translated path is not verified on a host yet. Nothing is known about other
installations, remote contexts, native Linux and macOS. If Docker shows the mounts of
the Container in any other form, the command refuses it. The decision is in the
fifth amendment of
[ADR 0035](adr/0035-compose-aware-inner-shutdown.md#fifth-amendment-2026-12-28-the-manual-emergency-stop).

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
