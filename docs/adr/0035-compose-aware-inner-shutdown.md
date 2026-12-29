# ADR 0035 — Compose-aware inner shutdown

- **Status:** accepted
- **Date:** 2026-08-27

## Context

Boxa currently stops every running **Inner container** through one flat
`docker stop` operation. That ignores Compose dependency order, misses already
stopped containers, and leaves container records in the Project's persistent
Docker volume. A later `boxa up` therefore exposes stale `Exited` containers,
and concurrently stopping dependencies can make otherwise fast application
shutdowns consume the full timeout.

## Decision

Explicit `boxa stop <project>` and `boxa stop --all` perform a Compose-aware
teardown before stopping each outer **Container**. They discover all inner
containers, including stopped ones, and group Compose-managed containers by
project name, working directory, and config files. Compose projects are brought
down concurrently with `docker compose down --remove-orphans`, preserving each
service's configured shutdown grace period. Unmanaged inner containers are
gracefully stopped and removed concurrently. Images and volumes are preserved.
The existing explicit `boxa stop --clean <project>` behavior remains the
exception and removes the Project's Docker data after shutdown.

After the first teardown pass, Boxa sweeps remaining inner containers and
verifies that `docker ps -a` is empty. Missing Compose metadata or config files
degrade with a visible warning to graceful stop plus removal. If cleanup cannot
be completed or verified, Boxa still stops and removes every requested outer
Container, but the command returns non-zero after the batch finishes.

A Container that has already ended (`exited`, `created` or `dead`) has nothing
running inside, so a failed cleanup there is not an error. Boxa reads the state
after the failure, so a Container that ends during the cleanup counts too. A
`paused` or `restarting` Container has not ended: its inner containers are only
frozen or come back, the cleanup cannot be verified, and the error stays.
Changed 2026-12-25; before, every ended Container gave an error.

The outer stop uses the Container's configured stop timeout instead of
overriding it with fifteen seconds. PID 1 remains a simpler emergency fallback:
on direct SIGTERM it stops running inner containers concurrently but does not
attempt Compose discovery or removal.

## Consequences

`boxa stop` removes inner container writable layers and Compose-owned networks;
the next `docker compose up` recreates them while reusing preserved volumes and
images. Compose projects retain their dependency-aware shutdown semantics, and
parallelism remains between independent Compose projects, unmanaged containers,
and outer Boxa Containers.

## Amendment (2026-12-28) — no answer in time is not a failed cleanup

The decision above assumes that Docker answers. In a Container frozen by a
memory stall `docker exec` may never return, and `boxa stop` then waited
without an end. Every Docker call and helper script of `boxa stop` now has a
time limit. A call without an answer in time has an **unknown** result. It has
neither failed nor "not happened", because the limit ends only the Docker
client: the daemon or the process in the Container may still finish the work.

After an unknown result `boxa stop` does nothing more to that Container. When
the inner cleanup or the checks before it stay unknown, there is no outer stop,
no removal and no deletion of data. When the outer stop stays unknown, Boxa asks
once for the state of the same Container and goes on only if it has ended. After
an unknown OOM archiving or removal no data is deleted. The command says what was
not done, how to check it and how to run it again, and returns non-zero. The
other Containers of a batch are still stopped, removed and reported. Nothing is
forced and nothing is tried again.

The rule "Boxa still stops and removes every requested outer Container" stays
for a cleanup that **failed with an answer**. Behavior for answered calls is
unchanged, except for two more messages: a paused Container is named, and a
configured grace that can outlast T3 Lab's wait is announced.

Boxa also reads the full ID and the start time of the Container first and
addresses that ID afterwards. It reads them again before the inner cleanup, the
outer stop, the removal and the deletion of data. A Container that was replaced
or started again meanwhile is left alone with an error. One that is gone gets a
note.

The limits are constants in [`lib/deadline.sh`](../../lib/deadline.sh). The
inner cleanup gets the configured stop grace of the Inner containers plus a
margin, so no configured grace is cut short, also not for a caller that waits
for less. The limits, outcomes and signals are described in
[docker-in-docker.md](../docker-in-docker.md#graceful-shutdown).

## Second amendment (2026-12-28): nothing without a verified target

The first amendment kept the old behavior for every call that Docker answered,
also with an error. An error in place of the identity then led to a stop and a
removal by name, a refused removal led to the deletion of data, and a Container
that took over a name right after the first listing was stopped instead of the
listed one. The rule for exceptional states is now:

- Nothing is done to a target whose identity is not verified.
- Nothing is removed without a verified end.
- Nothing is deleted without a confirmed removal.
- No success is reported for an action that is not confirmed.

The ordinary successful path keeps its actions, their order, its output and its
exit status. It only asks more often.

A target is the full ID, the exact name and the start time, read right after the
first listing and before any wait for a person. The same ID, name and start time
must be confirmed again before the Allow-for teardown, the Agent-browser
closeout, the inner cleanup, the outer stop and the removal. An error, an empty
answer or a malformed one is **unverified**. Like an unknown result it ends the
work on that target. Only a successful empty list proves that a Container does
not exist. A batch works on the targets of its one listing.

"Boxa still stops and removes every requested outer Container" now holds for one
case only: a confirmed failure of the inner cleanup itself on a verified target.
A result of the cleanup that got lost is not a confirmed failure. An error of
`docker stop` is not a proof of anything, so the removal needs a state of
`exited`, `created` or `dead`. In a batch a target that failed does not enter its
next phase, and the others finish.

If the configured stop grace of the Inner containers cannot be read in full,
their cleanup does not start and the Container is not stopped. A shorter limit in
its place could cut a configured grace.

With `--clean` the data is deleted only after a proof that the ID is gone and the
name is free. The first missing answer or error ends the deletion, and the
command says what was deleted, what is not confirmed and what was not touched.

This replaces these sentences of the first amendment:

- "The rule 'Boxa still stops and removes every requested outer Container' stays
  for a cleanup that **failed with an answer**", which is now the narrower case
  above.
- "Behavior for answered calls is unchanged, except for two more messages".
- "It reads them again before the inner cleanup, the outer stop, the removal and
  the deletion of data", which left out the closeouts and did not say that an
  error is not a confirmation.

Docker cannot make an action depend on a name or a start time, and `boxa` holds no
lock while it creates a Container. A short time between each check and its
action therefore stays. It is described in
[docker-in-docker.md](../docker-in-docker.md#checks-of-the-target).

## Third amendment (2026-12-28): a step inside acknowledges its own end

The exit status of `docker exec` does not say who ended. A client that is killed
returns 137, and one that loses its connection can return 1, while the process
inside goes on. Both looked like a failed cleanup, so `boxa stop` went on to the
outer stop, the removal and with `--clean` to the deletion of data.

The four steps inside the Container are the check of the inner Docker, the check
for the shutdown helper, the installed helper and the helper that is streamed from
the checkout. Each one now runs in a small wrapper that `boxa stop` passes in, so
an image of any age works. As its last act the wrapper writes one line with a
number that is new for every stop, the step, the result and a fixed end. The line
goes to stderr, which was already held back, and is cut out before anything is
shown. Stdout stays live and unchanged.

- **A complete line with success:** the stop goes on, whatever the status of the
  client is.
- **A complete line with a failure:** the failure happened inside a verified
  target. This is the only case for "Boxa still stops and removes every requested
  outer Container".
- **No answer within the limit:** unknown, as before.
- **No complete line:** the result is lost. Boxa looks once at the same Container.
  If it has ended or is paused, the rules above for these states apply. The same
  holds for `restarting`, where no process is left inside between two runs. If
  it is gone, changed or cannot be verified, those outcomes apply. In every other
  state the result is **unknown**: exit status 1, no outer stop, no removal, no
  deletion of data and no second cleanup. The other targets of a batch are
  finished.

The helper of the checkout is used only after the Container has confirmed that it
has none of its own.

Three more rules follow from "nothing without a verified target":

- The first listing must contain exactly what was asked for: for a named Project
  nothing or one row with exactly its name, for a batch only names of Projects and
  no name or ID twice. The start time must be a real RFC 3339 time and the state a
  known one.
- An unlimited stop timeout (a negative one) of the Container or of an Inner
  container gives no finite limit. Boxa does not choose a shorter one, says so and
  does nothing to that target. An outer Container that has already ended is only
  removed and needs no timeout. A stop timeout that is not set is Docker's default
  of 10 s.
- The routes and HTTPS files are deleted one by one, and the first one that stays
  ends the deletion with an error. No file is deleted once the main `boxa` process
  is gone. `boxa remove` keeps its best-effort deletion of these files.

This replaces these sentences of the earlier amendments:

- "The rule 'Boxa still stops and removes every requested outer Container' stays
  for a cleanup that **failed with an answer**" (first amendment). An answer of the
  Docker client is not enough, it must be the acknowledgement from inside.
- "A result of the cleanup that got lost is not a confirmed failure" (second
  amendment) stays true, but it covered only a lost process of Boxa itself. It now
  also covers a lost client and the two checks before the cleanup.
- "The first missing answer or error ends the deletion" (second amendment) did not
  hold for the routes and the HTTPS files, whose errors were ignored. Now it does.

## Fourth amendment (2026-12-28): no other name, no missing helper, one result

- **Names in the listing of all Containers.** Every row must have a name that Boxa
  gives to a Project: not empty and left unchanged by `boxa::sanitize`
  ([ADR 0005](0005-project-naming-from-sanitized-basename.md)). `boxa-foo.bar` is
  not converted to `boxa-foo-bar`, because that is another Project. One other name
  makes the whole listing unusable, also when it is the only row: no picker, no
  action, exit status 1. The message names it. A valid name does not prove that
  Boxa made the Container. A named stop still converts a folder name as before.
- **No helper ran.** A cleanup that never ran has not failed, so this is no case
  for "Boxa still stops and removes every requested outer Container". It ends the
  work on that target with exit status 1: no outer stop, no removal and no deletion
  of data. The other targets of a batch go on. This holds when the Container has no
  helper and the checkout has no readable one, when the helper of the Container is
  there but cannot be used, and when it cannot be started (statuses 126 and 127,
  which the helper itself does not use). An absence is proven only when nothing is
  at the path, also no dangling link, and its directory can be searched.
- **One acknowledgement.** Exactly one complete valid line counts. For the cleanup
  the result is a number from 0 to 255 without leading zeros. An invalid or a
  second line, whatever it says, is a missing result. Errors that were cut short
  are one too. No such line is ever shown.
- **Exception for 123 and 124.** [`lib/deadline.sh`](../../lib/deadline.sh)
  reserves these two client statuses for a call that was not started or gave no
  answer in time. With them the result stays unknown also after a complete line
  with success. This is safer than going on after a real timeout.
- **Ended outer Container with an unlimited stop timeout.** It gets no `docker
  stop`, so no limit is invented for it. The checks of its identity and its state
  stay, and then it is removed. One that has not ended is refused. An Inner
  container with an unlimited stop timeout is refused also when it has ended,
  because its state is not read there.
- **Main process.** Before a success is reported and before the cleanup of idle
  Traefik and DNS, the main `boxa` process must still run. This does not take back
  an action that has already started.

This replaces these sentences of the third amendment:

- "**A complete line with success:** the stop goes on, whatever the status of the
  client is." There must be exactly one line, and 123 and 124 are the exception.
- "**No complete line:** the result is lost." The same holds for an invalid or a
  repeated one.
- "The helper of the checkout is used only after the Container has confirmed that it
  has none of its own." This stays true, but a file that could not be executed
  counted as none. Now only a proven absence does.
- "for a batch only names of Projects" did not say which names these are. The rule
  is the one above.
- "An outer Container that has already ended is only removed and needs no timeout."
  This was not so: it got a `docker stop` with a limit made from 0. Now it holds.

## Fifth amendment (2026-12-28): the manual emergency stop

This ADR says that an explicit stop first shuts down the Inner containers with
the Compose-aware helper and then stops and removes the outer Container.
`boxa stop <project> --force` is the one path that does none of the inner work: no
`docker exec`, no helper, no closeout of Allow-for or Agent-browser, no archive of
OOM events, no removal, and no cleanup of routes, files, volumes, Traefik or DNS.
It sends one `docker stop` with a short grace to the outer Container and leaves the
stopped Container and every volume. Docker ends what is left after the grace. That
is Docker's own escalation and not a second step of Boxa.

The exception exists only after a person typed the name of that one Project on a
terminal. Nothing in Boxa calls it by itself, no ordinary stop falls back to it,
and it has no batch form. The ordinary `boxa stop` does not change.

- **Shape.** One name and one `--force`, in any order, and nothing else. The name
  must be left unchanged by `boxa::sanitize`
  ([ADR 0005](0005-project-naming-from-sanitized-basename.md)) and is never
  converted. An upper-case name is such a name and is its own Project. The command
  is refused in a Boxa Container and without a terminal. A Boxa Container is told by
  the two Project variables, and also by the identity file alone
  ([ADR 0011](0011-boxa-aware-agent-context.md)).
- **Before everything else.** It branches off before the sweeps, the parser and the
  shared config, so nothing of them can block it, and a refusal cannot become an
  ordinary stop or a picker.
- **Identity.** One query by the name must show the state `running`, a full ID, a
  real start time and marks that agree with each other: the hostname is the name of
  the Project, there is exactly one `BOXA_PROJECT_NAME` with it and exactly one
  `BOXA_PROJECT_HOST_PATH` with an absolute path, the name derived from that path
  (ADR 0005) is the typed one, the path is mounted at itself, and the volume
  `boxa-<project>-docker` is mounted for the inner Docker. The zero time that Docker
  has for a Container that was never started is not a start time. `AutoRemove` must
  be false, otherwise the Container would not stay. A Container that has only the
  name is not a target. After the confirmation the same
  query by the full ID must give the same answer as a whole.
- **Translated path on Docker Desktop in WSL2** (2026-12-29, host trial H5). There
  Docker gives the source of the Project mount not as the path but as
  `/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/<distribution>/<64 hex digits>`,
  so every valid Boxa was refused. Exactly this form, with the Project path as the
  destination and no options, counts as the mount of the path, but only with a proof
  in the calling distribution. `/mnt/wsl/docker-desktop-bind-mounts/<distribution>/<64 hex digits>`
  must be a mount point in `/proc/self/mountinfo`, every entry for it must have the
  same device and the Project path as its root, and `stat` must show that it and the
  Project path are the same directory, by device and inode and without following a
  link. The device of `stat` must be the one in the table. Every line of the table
  must have all its fields and its newline, so a table that was cut is no proof. The
  form alone, a variable or the word of the Container is no proof. Missing, different
  or late evidence is a refusal. The proof is made before the prompt and again after
  the second query, right before the stop, because Docker's answer does not change
  when the mount does. The second look must find the device and the inode of the
  first one. The permission bits do not count, so a `chmod` in between changes
  nothing. It is about the target only and is not repeated after the stop: the
  outcome comes from Docker's answer. A path that Docker gives unchanged needs no
  proof, on every platform.
  - One look is one process, `lib/stop-force-proof.sh`, with one limit for all of it:
    the check for WSL2, the mount table and `stat`. It gives one line, and anything
    but the exact form is a refusal.
  - Refused is a Project that is not on the root file system of the calling
    distribution, for example on another mounted disk or under `/mnt/c`, because the
    mount table then has another path. Refused is also a file system where `stat` gives
    another device than the mount table, like btrfs.
  - The last field of a line may have spaces, because 9p in WSL2 does not escape them
    in its options. A line that was cut within that field and still has its newline is
    not noticed.
  - The proof is two moments. A mount that changes after the second one is not seen,
    and neither is one that changed in between and is back at the second.
- **Limits.** 3 s for each of the three queries, 10 s of grace and 25 s for the
  `docker stop` call, and 36 s for all of them together with 0.5 s for the end of
  each client. The time at the prompt does not count. If the total is used up
  before the stop, no stop is sent. Each look of the proof above has 0.4 s as a whole
  in the same total, and also 0.5 s for its end.

One query by the full ID after the stop decides:

| What Docker said to the stop | Last check | Result |
| --- | --- | --- |
| no error, or no answer in time | the same run, ended | confirmed end, exit 0 |
| no answer in time | still running, or no answer | unknown, exit 1, it may still stop later |
| an error | still running | Docker refused, exit 1 |
| an error | the same run, ended | the end is not confirmed as the work of this stop, exit 1 |
| no error | still running, or no answer | not verified, exit 1 |
| any | gone, another start time, unusable answer | not verified, exit 1 |

There is never a second stop, a `docker kill`, a removal or a start.

The advice after a confirmed end never has the name of the Project as the first
argument of `boxa`, because a Project can have the name of a command: for a Project
`uninstall` that would be the uninstall. It says to check and open the Project folder
and to run plain `boxa` there. It has no command with the Project path.

Docker has no "stop this ID only if it is still this run". A Container that is
started again between the second check and the stop is stopped. This is documented
and not solved.

Proven only with a fake `docker`, in `tests/test_stop_force_pty.py`. The query alone
was also run on the Docker CLI and engine 29.10.2 inside a Boxa Container, on an
offline inner container, by name and by full ID, and on Docker Desktop 29.10.1 in
WSL2, where it showed the translated path. The proof of that path is not verified on
a host yet. Not verified either: a real stop, other installations, remote contexts,
native Linux, macOS, how an engine behaves under real memory pressure, and the start
after such a stop. A real engine can also be blocked so
much that no stop works. That is host check H5 of the memory pressure plan.

## Sixth amendment (2026-12-29): a start and a deletion exclude each other

The amendments above check the name before every deletion, but `boxa` held no lock
while it created a Container. A start between the check and the deletion could lose
a volume, a route or an HTTPS file. Now a start, `boxa stop <project> --clean`,
`boxa remove` and the temporary start of `boxa mcp install` take one lock for the
Project, in `lib/project-lock.sh`.

- **Refuse, never wait.** The second operation ends at once with an error and the
  command to repeat. A deletion that runs later than the person expects is worse
  than one more command.
- **The key is the sanitized name**, because that is what the data is named after. A
  hash of the path would give two directories with the same last name two locks for
  the same volumes. `boxa remove` takes the lock of every name it resolves to, in
  sorted order. Since the second amendment of 2026-12-29 of
  [ADR 0005](0005-project-naming-from-sanitized-basename.md) the data
  of only one name is deleted, and for a typed name that is converted it takes the locks
  of both. The base start needs no SHA-256 tool, so the key does not either: a
  name with other characters than `A-Za-z0-9_.-` or longer than 200 is refused.
- **An entry is a symbolic link** with the owner in its text. It is created in one
  step, so there is no lock without an owner after a crash. The lock of
  `lib/resources.sh` has that gap, which is fine for its short config writes and stays.
  `flock` is missing on macOS, and Python must not become necessary for a start.
- **The owner is a process, not an age**: PID, start time and boot, and its process
  group when the owner led it. What cannot be verified counts as held.
- **A deletion works in a process group that `boxa` made for it** and takes the lock
  in there. A command in a script or a pipe does not lead its group, so its own entry
  could not name one, and the group of the caller can live as long as its shell. The
  first version had that gap: a held `rm` of a killed `boxa remove` deleted the route
  of a new start. A worker without its main process starts no other step.
- **No lock while a person decides**, and none in the shell of the Project. The
  target is verified again afterwards. Passwords of a start are the exception.
- **A mark for each name shows an old choice.** Same name, path and no Container
  before and after do not mean the same data: a removal, a start and a stop fit in
  between. The mark is next to the entries, is never deleted, and gets a text that
  does not repeat when the lock is taken and again before it is released. `boxa
  remove` notes all marks before it looks anything up, without those of commands
  that work at that moment, and compares its own under the lock. A clock or a count
  of entries would not do, because both can repeat.
- **A start with a directory does not take over another checkout.** It compares the
  Project path of a Container of the name before it attaches, and under the lock
  before it restarts or replaces it, and opens the shell by its ID. The name alone
  stays enough for `boxa <name>`.
- **A new shell looks at the lock once and takes none.** `boxa stop --clean` holds the
  lock while the Container still runs, and a host trial opened a shell in it. So an
  attach, `boxa t3` and Lab ask right before the entry whether a living `clean` or
  `remove` holds the lock, and refuse. A living start is no reason to refuse, an entry
  that is not understood is. The look changes nothing, also not the mark. A deletion
  that takes the lock after the look stops the Container with the new shell in it. To
  close that gap a shell would have to hold a lock for its whole life. Open shells and
  `docker exec` without boxa are not covered. The list of `boxa <name>` looks right
  after the choice, whatever Docker says about the Container. The convergence sweep of
  the Memory limits (ADR 0020), which runs before the entry, has the same look for each
  Container and skips it, so a refused entry does not change its limit either.
- **The end of `boxa mcp install` uses the verified stop** of the seventh amendment,
  never one by name, and then the cleanup of Traefik and DNS.
- **T3 creates its history volume inside the launcher**, under the lock. It was
  created before the launcher ran, where a deletion could still take it.

Rejected: a queue or a retry, a lock for the life of the Container, one lock for all
Projects, and a marker that only the deletion writes, because a deletion must also
see a start.

The lock covers `boxa` commands of one account on one host. Direct use of Docker,
other accounts, older versions and requests that the engine finishes on its own stay
outside, so the checks of the name stay as well.

Proven only with a fake `docker` that is held at a chosen call, in
`tests/project-lock.sh` and `tests/test_project_lock.py`. Deferred: macOS, native
Linux, and the host check of the memory pressure plan.

## Seventh amendment (2026-12-29): a stop of one verified start for T3 Lab

T3 Lab checked a Container ID, then called `boxa stop <name>`, which chose its own
target by the name. It dropped all output, so its user saw neither the note about a
long grace nor an unknown result. It stopped Projects one after another.

The CLI has two internal forms. They are not in the help:

```
boxa stop <project> --expect-id <64 hex digits> --expect-started <StartedAt of Docker>
boxa stop --shared-if-idle
```

- **Exactly these shapes, in this order.** Everything else with one of the flags, also
  a missing value, `--clean`, `--all`, `--force` or a second name, is refused before any
  Docker call. There is no way back to a stop by name or to a picker.
- **The first Docker call reads the target.** Its ID and start time must be the
  expected ones, to the last digit. The record of the stop holds the expected values,
  so all later checks of the amendments above compare with them.
- **No work on other Projects.** The memory limits, the check of the shared config
  and the background sweeps are left out. The OOM events are still archived right
  before the removal, so the evidence of this Container is not lost. Pending
  notifications stay on the host for the next `boxa` command.
- **Traefik and DNS stay.** Several stops at the same time would compete for them. The
  caller uses the second form once at the end. It stops them only when no Container
  of a Project runs, and nothing else.

Stdout has only the report. Everything that a person reads goes to stderr. A line is
`boxa-stop 1 <full ID>` and one of:

| Rest of the line | Meaning |
| --- | --- |
| `step check`, `prepare`, `inner`, `outer`, `remove` | this step begins |
| `long <s> <s>` | the stop can outlast the 480 s of T3 Lab: longest time, grace of the Inner containers |
| `result <word>` | the last line, once |

| Word | Exit status | Meaning |
| --- | --- | --- |
| `stopped` | 0 | stopped and removed |
| `gone` | 0 | there was no such Container any more |
| `stopped-errors` | 1 | removed, but a step inside or a check failed |
| `changed` | 1 | another ID or start time, left alone |
| `refused`, `no-grace`, `no-helper` | 1 | see the amendments above |
| `unknown`, `unverified` | 1 | not certain what happened |

A wrong shape is refused with 1 or 2 and prints no report. The second form prints
`boxa-stop 1 shared ok` with 0 or `boxa-stop 1 shared unclear` with 1. A caller must
not take an exit status of 0 without a valid last line for a success. A signal or a
lost main process ends without a result line.

T3 Lab runs three of these at the same time at most, each with its own 480 s. Then it
sends TERM to its own run and after two seconds SIGKILL to the processes of the session
that it created for it. The end of a client does not cancel a request that the engine
already has, so the result is unknown then.

Rejected: the free output of the CLI in the panel, because Docker and the helpers
write into it; `boxa stop --all`, because it picks its targets again; and a longer wait
of the Lab.

The gap of the fifth amendment stays: Docker has no "stop this ID only if it is still
this run". A new start of the same Container between the last check and the stop is
stopped.

Proven only with a fake `docker`, in `tests/test_stop_expected.py` and
`scripts/t3-host-lab/test_stopping.py`. Not verified: a real engine, a real browser, a
running Lab, and how long a stop takes there. That is host check H4c of the memory
pressure plan.

## Eighth amendment (2026-12-29): no password in a stop or a removal

`boxa stop` and `boxa remove` asked for the `sudo` password before the guarded work, a
removal even when the Project had no Agent-browser logs. Neither asks any more, also
not on a terminal. They use `sudo -n` for the single actions and go on without it.

- **The stop of the Container does not depend on the cleanup of the browser session.**
  The closeout keeps its limit. After its result line `boxa stop` says again that the
  cleanup is not complete, and names `boxa agent-browser stop <project>`. ADR 0010 has
  the details.
- **`boxa remove` tells three things apart:** no logs of the Project, logs that were
  not deleted, and an archive that could not be read. Only the first one is "no
  agent-browser archives". A readable archive is listed without `sudo`. The exit status
  is unchanged: remaining logs do not make a removal fail.

The report of the seventh amendment has one more line, for each kind that is left:

| Rest of the line | Meaning |
| --- | --- |
| `browser processes` | a browser, relay or proxy of the session still runs |
| `browser display-grant` | `boxa-agent` still has access to the X display |
| `browser firewall-rule` | the rule for the browser port is still there |
| `browser files` | log or profile files are left |
| `browser files-unknown` | they could not be checked |
| `browser unknown` | the closeout did not say what is left |

These lines come before the result and do not change it: `stopped` stays `stopped`. T3
Lab keeps them as `warnings` of the Project. A record with anything else than files does
not expire by time.

This replaces every sentence of the documentation and of the amendments above by which
`boxa stop` or `boxa remove` can wait for a `sudo` password. A start still can.

Proven only with stand-ins, in `tests/test_noninteractive_cleanup.py` and
`scripts/t3-host-lab/test_stopping.py`. Not verified: a real `sudo`, `ufw` and browser.

## Ninth amendment (2026-12-29): one other name does not discard the list

The fourth amendment made the whole listing of all Containers unusable because of one
name that Boxa does not give to a Project. So one such Container kept `boxa stop --all`
and the picker from stopping any healthy Project. Now two things are apart:

- **An unusable listing** still means no action at all, no picker and exit status 1: an
  error, no answer, a row that Docker cannot give, a name without `boxa-`, or a name or an
  ID that comes twice. It is never taken for an empty list.
- **An unsupported name in a usable listing** concerns only its own row. The name stays
  as it is, in every check and message. It is never sanitized to select a Container.

**The proof.** Such a Container is a target of `--all`, "Stop all" and the picker only
when it has all marks that Boxa gives to a Container, each with exactly that name: the
hostname, one `BOXA_PROJECT_NAME`, one `BOXA_PROJECT_HOST_PATH` whose last directory has
the name, this path mounted at itself, and the volume `boxa-<name>-docker` for the inner
Docker. ID and start time must be those of the identity check of the same listing. It is
the reader of the manual emergency stop (fifth amendment), with one difference: the
directory is compared as it is and not after `boxa::sanitize`. The emergency stop itself
is unchanged and still takes only names of Projects. A translated path of Docker Desktop
in WSL2 needs the same look at the mount table, once and not again before the stop, since
the target stays the same ID and start time. A proven Container gets the ordinary stop
with all checks above.

This is what Docker can say. No released version of Boxa makes such a Container: the
rule of ADR 0005 is older than the first release, and the Containers of the older
`devbox` have another prefix. The proof therefore covers a Container whose marks all
agree, and for everything else nothing is guessed.

**No proof.** The Container is left alone and named with its state, the reason and the
commands for a person.

- One that has not ended makes a batch partial: `INCOMPLETE`, exit status 1, and the
  notification of `--reason` names it. Traefik and DNS stay, because it may be a Project.
- One that has ended (`exited`, `created` or `dead`) is a note and changes no status.
- The picker names it above the list and does not offer it. The result of the choice of
  one Container and a cancel do not depend on it.

**Data.** `--clean` finds volumes and files by the name of the Project. No deletion is
derived from another name, so the picker of `--clean` offers no such Container, also not
a proven one. The volumes of a proven one stay after its stop.

A named stop still makes a Project from a folder name: `boxa stop a_b` is `boxa-a-b`. The
messages for `boxa-a_b` say so and never suggest it. When both Containers exist, that stop
is refused since the amendment of 2026-12-29 of
[ADR 0005](0005-project-naming-from-sanitized-basename.md).

This replaces in the fourth amendment: "One other name makes the whole listing unusable,
also when it is the only row: no picker, no action, exit status 1. The message names it",
and in the third one "for a batch only names of Projects".

Proven only with a fake `docker`, in `tests/stop-bounds.sh` and
`tests/test_stop_name_pty.py`. Not verified: a real Container with such a name.

## Tenth amendment (2026-12-29): the recovery window of an interactive stop

An ordinary stop that lost sight of the shutdown inside a Container ended as unknown.
Its owner then had to know `--force` and to type it. Now the stop that an owner typed on
the host goes on to a **recovery window**: it says why it waits, counts down 120 s and
offers a new look, the emergency stop at once, and a cancel. When the 120 s end without
an answer, that Container gets the emergency stop of the fifth amendment. The code is in
[`lib/stop-recovery.sh`](../../lib/stop-recovery.sh).

**What opens it.** Only a step inside whose end is not known, or that could not start:

| Reason in the report | Situation |
| --- | --- |
| `probe-silent`, `probe-lost` | the check of the inner Docker gave no answer in time, or its result got lost |
| `grace-unreadable` | the configured stop grace cannot be read in full |
| `helper-silent`, `helper-lost` | the same as the first row for the check for the helper |
| `helper-unusable`, `helper-missing`, `helper-failed` | no helper can be used, there is none, or it did not start (126, 127) |
| `cleanup-silent`, `cleanup-lost` | the cleanup gave no answer in time, or its result got lost |

No step inside is made shorter for it, so a healthy stop has no prompt, no sleep and no
new wait. A cleanup that acknowledged its failure keeps the outer stop, the removal and
the error. An unlimited stop timeout is refused as before. An unknown result of the
outer stop or of a later step never opens a window.

**Who gets it.** A terminal does not prove a person, because a program can open one. The
rule is the way an interactive shell starts a command that was typed at its prompt:

- on the host, with a terminal for the answer and for stdout
- the process leads its own process group, that group is in the foreground of the
  terminal, and its parent is the leader of the session
- one Project, the picker or `--all`, without `--clean`, `--reason`, `--expect-id` and
  `--force`. The two flags of the seventh amendment never open a window.

So a script, also one with `set -m`, a pipe, a background job, a tool that opens a
terminal for `boxa` alone, `boxa remove`, a restart and the cleanup of MCP keep the end
they had. So do three uses by real people: a shell inside another shell,
`ssh -t <host> boxa stop` and macOS, which has no `/proc/uptime`. This is the safe side.
The limit: a program that drives an interactive shell on a terminal looks like a person.
It could type the name for `--force` just as well, so it gets no new power. There is no
flag and no variable that opens the window or skips a check.

**One decider.** The main shell alone reads the terminal, has the clock and decides, one
event after another. The work runs in jobs without terminal input. Healthy Projects go
on, and each stalled one has its own window. The end of the preparation, a cancel, the
choice and the end of the countdown are taken in this order when they come together, and
only one place starts the emergency stop. So there is one winner and at most one outer
stop for each Container.

- **Proof.** Before the window the target must pass the whole identity of the fifth
  amendment, with the ID and the start time of the first listing. At the end the same is
  asked again, and both looks at a translated path must find the directory of the look
  before the window. Then the confirmed half of `--force` runs unchanged, with its second
  query and its second look. If anything does not fit, no window opens or no stop is sent.
- **Trustworthy end.** A new look comes every 15 s or by hand. It only reads. A probe or a
  helper that answers lets the ordinary stop go on, whose cleanup had not started. After
  a cleanup that started, an answering Container says nothing about it, and it is never
  run again. Its wrapper therefore leaves its status in `/tmp/.boxa-stop-<number>` in the
  Container before it acknowledges, and the look reads that. The helper that is streamed
  from the checkout does not do this, because a stream that was cut could end with a
  status that means nothing.
- **Grace.** After `cleanup-lost` the services keep the rest of the limit of the cleanup,
  which has the configured grace in it. The 120 s come after it.
- **Clock.** Only `/proc/uptime` counts. Of a gap between two samples, as after a
  suspend or Ctrl+Z, only 5 s count. A clock that cannot be read or goes back ends the
  windows without an emergency stop.
- **Keys.** What was typed before the window, a paste and an arrow key are no choice. A
  cancel among several keys counts.
- **Cancel** by `c`, `q` or Ctrl+C ends all work of the command and says for each
  Container what had begun and whether an outer stop was sent. It starts nothing again. An
  emergency stop that was sent is only watched to its end.
- **Lost terminal or process.** A hang-up, TERM, SIGKILL, the end of the input or a move
  out of the foreground is no consent. Nothing is started after it.
- **After an uncertain result** there is no second stop, no `docker kill`, no removal and
  no deletion. After an emergency stop the Container stays, and Traefik and DNS too.

**Separate limits.** The limits of the steps before the outer stop, the 120 s of this
window, the 120 s for which a Quit preview of T3 Lab is valid and the 480 s that T3 Lab
waits for the CLI do not depend on each other and are not one after another.

**Report.** `boxa stop <project> --expect-id <ID> --expect-started <StartedAt>
--report-stalls` prints one more line before its `result`, and changes nothing else:

| Rest of the line | Meaning |
| --- | --- |
| `stalled <reason> <n> <s> <number>` | a reason of the table above, its limit or status, the rest of the limit of the cleanup in s, and the number of the file with a late result |

Without the flag the report is the one of the seventh amendment, because its reader
refuses a line that it does not know. The jobs of the window use these lines too:

| Rest of the line | Meaning |
| --- | --- |
| `eligible <direct or major:minor/inode>` | the evidence is complete, with the directory of a translated path |
| `recheck <same, ready, ended or done-<status>>` | what a new look found |
| `emergency sent` | right before the one outer stop, so from now on it may have reached Docker |
| `emergency <stopped, pending, refused or unknown>` | its end |

The reader takes only exactly these forms for a target that it knows. Anything else, or a
`stalled` after the outer stop, ends all windows without an emergency stop.

**What this replaces**, only for a stop that gets the window:

- First amendment: "After an unknown result `boxa stop` does nothing more to that
  Container. When the inner cleanup or the checks before it stay unknown, there is no
  outer stop", and "Nothing is forced and nothing is tried again". No removal and no
  deletion of data stays true.
- Second amendment: "If the configured stop grace of the Inner containers cannot be read
  in full, their cleanup does not start and the Container is not stopped", and "Like an
  unknown result it ends the work on that target" for the unknown result only. An
  unverified target still ends the work.
- Third amendment: "In every other state the result is **unknown**: exit status 1, no
  outer stop". No second cleanup stays true.
- Fourth amendment: "It ends the work on that target with exit status 1: no outer stop",
  for a cleanup that never ran.
- Fifth amendment: "The exception exists only after a person typed the name of that one
  Project on a terminal. Nothing in Boxa calls it by itself, no ordinary stop falls back
  to it, and it has no batch form". `--force` itself and its typed name do not change.
- Seventh amendment, for its own form: "Exactly these shapes" has the optional last flag
  `--report-stalls`.

**The race that stays.** Docker has no stop that depends on the start time. A Container
that is started again between the last query and the stop is stopped, as with `--force`.
A mount that changes after the last look is not seen.

Proven only with a fake `docker` and a clock from a file, in
`tests/test_stop_recovery_pty.py` and `tests/stop-recovery.sh`. Not verified: a real
engine, a terminal of WSL or of a desktop on a host, and a suspend. If the shell of such a
terminal does not lead its session, there is no window and the stop ends as before.

## Eleventh amendment (2026-12-29): the recovery of a stop from T3 Lab

A stop that was confirmed in T3 Lab and got stuck ended as unknown, and its owner had to
go on in a terminal. A stop, a stop of all and a quit now get the recovery window of the
tenth amendment in the panel of the Lab, with the same 120 s, the same new look every
15 s and the same single emergency stop at the end. A Restart, the Compose stack, power
events, a closed tab and new starts do not.

**Who does what.** The Lab is the controller: it has the consent, the clock
(`CLOCK_MONOTONIC`, 5 s at most for a gap), the window of each Project and the only
decision. Each action on a Container is one run of the CLI, which reads and proves the
target again from the ID and the start time of the confirmation. The internal form of the
seventh amendment has one of these at its end instead of `--report-stalls`:

| Step | Does | Last line of the report |
| --- | --- | --- |
| `--recovery-check` | the whole proof from outside, without a word from inside | `eligible <directory>`, `recheck ended` or `blocked <why>` |
| `--recovery-look <reason> <number> <by hand>` | one new look, only reads | `recheck <state>` |
| `--recovery-resume <ready, ended or done-<status>>` | the rest of the ordinary stop | `result <word>`, also after a new `stalled` |
| `--recovery-emergency <directory>` | the proof again, the same directory, then the confirmed half of `--force` | `recheck ended`, or `emergency <word>` after `emergency sent` |

`blocked docker`, `blocked state` and `blocked owner` are new lines: no usable answer of
Docker, a Container that does not run, for example a paused one, and one that is not
verified as that of the Project. Another run or none gives `result changed` or `result
gone`. The steps are not in the help. Any other shape is refused before a Docker call,
and in a Box all of them are.

**What opens a window.** The reasons of the tenth amendment, and three that only the Lab
can see: the look at the identity inside the Boxa got no answer, the state of Jobs got
lost after the confirmation, and a run of the CLI was over its limit before its outer
stop. A wrong answer about the identity still refuses. If the Boxa turns out to have
ended before its identity was seen inside, it is left as it is and not removed.

**One decision.** The end of the preparation, a cancel, the choice and the end of the
countdown are taken in this order, by one thread for each Project. The start of a CLI run
and a cancel exclude each other, so one of them is first. A cancel ends a run that has not
reported its outer stop. After `step outer` or `emergency sent` it only watches. The Lab
counts a stop as sent also when the report of that run is not usable, and sends no second
one. What it says at the end comes from a new look at the ID and the start time.

- **Without the proof from outside** there is no countdown. The panel says why and looks
  again for 120 s. Then this Project ends as not verified, without a stop.
- **Right before the emergency stop** the lock of the Container is taken and the Lab asks
  for new work and Jobs once more. New work prevents it. A state of Jobs that a silent
  Boxa cannot give does not, because the confirmation or the window has named it.
- **The limit of a run.** 480 s, or the longest time that the run says for itself plus
  30 s. A run over its limit gets a window only when its report is valid and has no outer
  stop. So the budget neither hides a decision nor leads to a second stop.
- **Places.** Three runs at the same time stay the most. A Project in a window has none.
  The rest of a recovery goes before the Projects that have not begun.

**What a process of the same user could do before, and can do now.** Before: anyone who
can run `boxa` on the host as its user can also run `docker stop` and `docker kill`, or
drive a terminal and type the name for `--force`. `boxa` itself had no form that sent an
emergency stop without a terminal. Now: `--recovery-emergency` is such a form. It cannot
check that a person agreed, and it says so in the code. It gives such a process nothing that
`docker stop -t 10 <ID>` did not, and it does less: only a running Container that is
proven to be that of the named Project, with the expected ID, start time and directory,
once, without a removal. It is not for a user or a script, and there is no batch form.
From inside a Box nothing changes: there is no Docker of the host, `boxa` refuses the form,
and no tool of the Lab for agents leads to it. The Lab itself is a trusted host
application (ADR 0039). Its login, origin check and confirmation protect its own path only.

**What this replaces**, only for these three actions of T3 Lab:

- Seventh amendment: "Exactly these shapes" has the four steps above. "T3 Lab runs three
  of these at the same time at most, each with its own 480 s" has the longer limit above.
  "Rejected: ... a longer wait of the Lab" is taken back for a stop that announces it.
- Tenth amendment: "`--expect-id`" and "The two flags of the seventh amendment never open
  a window" stay true for the CLI. The Lab has the window. "There is no flag and no
  variable that opens the window or skips a check" stays true too: no step skips one.
- Fifth amendment, as in the tenth: the typed name is not the only consent. In the Lab it
  is the confirmation of the preview.

**Limits.** The lock for the actions of the picker stays held during a window, so a
start or a stop of another Project from the picker is refused as busy until its end. A Lab that ends loses its windows and
sends nothing more. The race of the tenth amendment stays. New work in T3 is seen at the
last check and not during the countdown.

Proven only with a fake CLI, a fake `docker` and a simulated clock, in
`scripts/t3-host-lab/test_stopping.py`, `test_controls.py`, `test_exit_lab.py`,
`test_picker.cjs` and `tests/test_stop_recovery_pty.py`. Not verified: a real engine, a
real browser, a running Lab and a suspend.
