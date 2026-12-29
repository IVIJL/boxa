# 06 — Offer an explicit emergency stop for one verified Project

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0035](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Add the host-only command `boxa stop <exact-project> --force` for
a non-responsive Project. Document the exception to ordinary teardown and
the consequences in help. This is a manual last resort. Keep the stopped
outer Container and volumes for inspection. No automatic fallback or T3
button in this issue.

## Acceptance criteria

- [x] Resolve one exact managed Project and display what will be interrupted, including agents, terminals, services and unsaved writes. Require a deliberate interactive confirmation naming that Project. Reject implicit names, unknown or ambiguous targets, --all, --clean, batch reasons, no TTY, EOF and cancellation with zero stop calls.
  Closed on 2026-12-29 in the scope of this evidence. With fakes on a real pty: every refusal of this criterion, `tests/test_stop_force_pty.py` 51 of 51 on `8843f5f`. On a host, WSL2 with Docker Desktop and one disposable Project on the ext4 root of the calling distribution: the refusals with zero Docker calls and three objects made by hand on `cd287fa`, see [that result](../host-checks-cd287fa.md), then on `8843f5f` the prompt with the Project path, the full ID and the warnings, another word that cancelled with one query and no stop, and the typed name that gave one stop by the full ID, see [the repeat of H5](../host-checks-8843f5f.md). Not shown on a host: no TTY, EOF and the refusals on `8843f5f` itself, a Project outside the root file system, another distribution, a remote context, native Linux, macOS, a stalled engine and real pressure.
- [x] Bypass unrelated sweeps, Inner discovery and exec before they can block. Require a fresh verified outer ID and start generation, recheck after confirmation, and target by ID. Fail closed on replacement, restart, unknown state or identity mismatch. Document the remaining race if the engine cannot atomically check the generation.
- [x] Use one bounded [Docker stop](https://docs.docker.com/reference/cli/docker/container/stop/) with short explicit grace and an independent total client deadline including verification. Exclude the user's time at the prompt. No blind kill or retry on timeout. A blocked daemon returns an actionable, unverified outcome.
- [x] Preserve the stopped outer object and volumes. No rm, prune or implicit restart. Report skipped closeout, including Compose, network windows, Agent-browser and OOM capture. Explain how to inspect, reconcile and resume safely before ordinary cleanup.
- [x] Prove refusal, exact targeting, generation changes during confirmation, Docker timeout with late success, retained volumes and no cross-Project effects using fakes. A live trial requires the [separate host checks](../host-checks.md).

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md).

## Comments

2026-12-28 — The owner approved building the explicit host escape hatch. This is not authorization to stop any live Project.

2026-12-28 — Design before coding, by the orchestrator. Issue 05 is `done`, so this is unblocked. The ordinary `boxa stop` does not change: not its parser, its steps, its texts or its exit statuses.

The exception to ADR 0035, exactly. ADR 0035 says that an explicit stop first shuts down the Inner containers with the Compose-aware helper and then stops and removes the outer Container. `boxa stop <project> --force` is the one path that does none of the inner work: no `docker exec`, no helper, no Allow-for or Agent-browser closeout, no OOM archive, no removal, no cleanup of routes, files, volumes, Traefik or DNS. It sends one `docker stop` with a short grace to the outer Container and leaves the stopped Container and every volume. Docker ends what is left after the grace, that is Docker's own escalation and not a second step of Boxa. The exception exists only after a person typed the name of that one Project on a terminal. Nothing in Boxa calls it by itself, no ordinary stop falls back to it, and it has no batch form. ADR 0035 gets a fifth amendment with this text.

Command and refusals:

- The shape is exactly `boxa stop <project> --force`: one name and one `--force`, in any order, nothing else. `--clean`, `--all`, `--reason`, a second name, a second `--force`, any other flag, or no name is refused. `--force` of other commands (`forge remove`) is not touched.
- The name is checked before any conversion: `boxa::is_project_name`, so not empty and unchanged by `boxa::sanitize`. A path, `.`, `_`, an upper-case or dotted name is refused, not converted. No name from the current directory.
- The gate sits before everything that an invocation does on the way to the parser: the detached Allow-for and OOM sweeps, the Memory limit sweep, the shared-config convergence. A `stop` with a literal `--force` among its arguments goes there and ends there. A refusal never becomes an ordinary stop or a picker.
- Host only: refused where the environment says that this is a Boxa Container (`BOXA_PROJECT_HOST_PATH` or `BOXA_PROJECT_NAME` set).
- stdin and the output of the prompt must be a terminal. No terminal, end of input, an empty or a different answer, and an interrupt at the prompt all end with exit 1 and without a stop call. One question, one answer, no second try.

Identity, without going into the target. One bounded `docker inspect --type container` by the name `boxa-<project>`, a template that prints only what is needed, never the whole environment. All of this must hold, otherwise nothing is done:

- the answer is complete and has exactly the expected shape, the ID is 64 hex digits, the name is exactly `/boxa-<project>`, the start time is a real time, the state is `running`,
- the marks that `docker-run.sh` gives to the Container of a Project agree with each other and with the name: `Config.Hostname` is the Project name, exactly one `BOXA_PROJECT_NAME=<project>`, exactly one `BOXA_PROJECT_HOST_PATH=<absolute path>`, the bind `<that path>:<that path>`, and the volume of the Inner Docker `boxa-<project>-docker:/home/node/.local/share/docker`.

A Container that has only the name is not a target. Any other state than `running` is not a target either: an ended one needs no stop, a paused or restarting one is not known to react as expected. After the confirmation the same query runs by the full ID and its whole answer must equal the first one. A new ID, a new start time, another name, another state or other marks mean no stop. The stop then names the full ID. Docker has no "stop this ID only if it is still this run", so the time between the second check and the stop stays, and a Container that is started again in that moment is stopped. This is documented, not solved.

Limits. One `docker stop -t 10 <full ID>`, against the 45 s of the ordinary outer stop. Each query has the ordinary query limit, the stop call has its grace plus the margin of the outer stop, and one total limit covers the first query, the second check, the stop and the last check. The time at the prompt does not count. After the stop, one query by the full ID decides:

| What Docker said | Last check | Result |
|---|---|---|
| stop answered without an error, or no answer in time | same ID, ended | confirmed end, exit 0 |
| no answer in time | still running, or no answer | unknown, exit 1, it may still stop later |
| an error | still running | Docker refused, exit 1 |
| any | gone, another start time, unusable answer | not verified, exit 1 |

Never a second stop, `docker kill`, `rm`, or a start. Every result that is not a confirmed end prints the command that reads the state by the full ID.

What the person sees before typing: the Container, its full ID, its start time and the Project path, that agents, terminals and services in it end, that Inner containers get no Compose shutdown, that writes in progress can be lost, what is skipped, and that the Container and volumes stay. After a confirmed end: how to look at the stopped Container, that `boxa <project>` starts it again, that `boxa stop <project>` removes it in the ordinary way, and what was skipped.

Proof, fakes only: a new suite on a real pty with its own small fake `docker` that records every call, in an offline container without a `docker` binary. The existing suites are not extended and not repeated in full.

2026-12-28 — Implemented with fakes only, by a native Opus 5.6 agent at high effort, checked by the orchestrator. The issue stays `in-progress` and its criteria stay open until the independent check by Codex.

What is there:

- The gate in `docker-run.sh` sits after the definitions and before the first effect of an invocation: the detached Allow-for and OOM sweeps, the Memory limit sweep, the parser and the shared config all come after it. Before it only values and functions are set. A `stop` with a literal `--force` goes to `_boxa::stop_force`, which always ends the process.
- The only Docker calls on any path are the query by name, the query by full ID after the confirmation, one `docker stop -t 10 <full ID>` and one last query by full ID. The query template filters the environment in the Docker client, so only `BOXA_PROJECT_NAME` and `BOXA_PROJECT_HOST_PATH` reach the process, and values come as JSON strings.
- Limits in `lib/deadline.sh`: grace 10 s, 25 s for the stop call, 3 s for each query, 36 s for all Docker calls with their cleanup grace. The time at the prompt does not count. A total that is used up before the stop sends no stop.
- Help, completion, the fifth amendment of ADR 0035, a section in `docs/docker-in-docker.md`, and steps H5a in the host plan.

Corrections of the design comment above:

- An upper-case name is a canonical name for `boxa::is_project_name`, so `App` is not refused by its form. Docker is asked about `boxa-App`, it is never taken for `app`.
- Two outcomes that the table did not have both end with exit 1: the stop answered with an error and the last check sees the end, and the stop answered without an error and the Container is still running.
- Ctrl-C at the prompt is a cancel with exit 1, as in the ordinary stop. HUP and TERM end `boxa` by the signal. After the stop was sent an interrupt ends only `boxa`, so the command that reads the state is printed before the stop goes out.

Proof, an offline container without a `docker` binary, 69 s of the 720 s budget together with the close of 05: `tests/test_stop_force_pty.py` on a real pty, 27 of 27, run by the agent and again by the orchestrator. Every case compares the whole list of Docker calls from the entry and the files under `$HOME` before and after. It covers the refusals without a Docker call, each mark missing or different on its own, every state but `running`, every answer at the prompt but the exact name, signals, a target that was replaced, started again, renamed, changed, ended or paused while the person typed, a silent engine at each query, a refused stop, a silent stop with and without a late end, a last check that sees another run or nothing, an interrupt after the stop, and that `boxa stop app` and `forge remove x --force` do not come here. The ordinary stop was checked with the sections "Cases" and "Work before the command" of `stop-bounds.sh`, 67 of 67. The whole earlier suites were not repeated. `bash -n`, `shellcheck -x`, `py_compile`, `zsh -n` on the completion and `git diff --check` are clean.

Limits and open points for the check:

- The fake prints what the template should give. The template itself ran only in Go's `text/template` with copies of Docker's `json` and `split`, never on an engine. If Docker shows `HostConfig.Binds` in another form than `boxa` passed it, as Docker Desktop may, the command refuses every real Project (H5a).
- A Container from before these marks existed is refused. Nothing was added to recognise it.
- Without parsing Docker's text an absent Container and another error of the first query look the same. Docker's own message is shown.
- An ended Container after a stop that Docker answered with an error is exit 1 and gets no "how to go on" text, the same caution as in 05.
- `boxa <project>` after an emergency stop can remove the kept Container when it lacks a mount that Boxa needs now or cannot be started. The success text says so. That is existing behaviour of the start path.
- The race between the second check and the stop stays. Real engine, real pressure, the restart afterwards, `sudo`, macOS and Lab are not verified. H5 was not run.

2026-12-28 — Independent check by Codex on `3c3c101`, four findings, all fixed with fakes only by a native Opus 5.6 agent at high effort and checked by the orchestrator. The issue stays `in-progress` and its criteria stay open until the targeted check.

What the check confirmed: the suite 27 of 27 on a real pty, an interrupt while the first, the second or the last query hangs ends by SIGINT without a success and without a second stop, `App` from `/work/App` and `foo-bar` from a folder `foo_bar` work, the two extra results with exit 1 and the interrupt after the stop are agreed. Codex also ran the query template on the Docker CLI and engine 29.10.2 inside the development Box against its own throw-away offline inner object, by name and by full ID: identical answers, only the two variables, the bind in the exact `path:path` form, a foreign bind with `&`, a space, a quote and `:ro` printed correctly, `AutoRemove` true and false. That is not Docker Desktop on the host, not the host form of the binds with a named volume, not WSL or macOS, and not the stop.

Fixes:

- Safe way on (AC4). For a Project `uninstall` the report advised `boxa uninstall`, which is the uninstall command, and the same for `prune`. The report and the docs never have the name of the Project as the first argument of `boxa` any more, and no command with the Project path. They say to check that the Project path shown at the confirmation is still the folder of the Project, to open it and to run plain `boxa` there. The warnings stay: a start can remove and create the Container again, `dead` cannot be started, the cleanup was skipped, `boxa stop <project>` stays possible. The state check is a limited query of four fields by the full ID, not the whole `docker inspect`. `boxa stop --help` has the check and the way on now. This corrects the design comment above, which planned `boxa <project>`.
- Membership (AC1, AC2). The name derived from the last folder of `BOXA_PROJECT_HOST_PATH` by `boxa::names_from_path` must be the typed name, so `app` with the path `/work/other` is refused before the prompt. The path is decoded once, in the reader. The name of the Container comes from `boxa::names_from_token` after the unchanged check of the typed name.
- A real run (AC2). The zero time `0001-01-01T00:00:00Z`, also with a zero fraction, is refused before the prompt. `_boxa::stop_valid_time` of the ordinary stop is unchanged.
- The object stays (AC4). The query has one more line, `auto`, from `HostConfig.AutoRemove`, right before `end`. Exactly one `auto false` is required in the first answer. `true`, missing, malformed or doubled is a refusal before the prompt, and a change of it at the prompt is a refusal by the comparison of the whole answer. No new Docker call, the creation of the Container is unchanged.
- Host only (AC1). Besides the two variables, the presence of `/etc/boxa/identity.json` alone, also as a dangling link, is a refusal before any Docker call. The path is a literal, no variable can switch the check off. The test replaces the literal in its own copy of the script.

Proof, an offline container without a `docker` binary, 51 s of the 720 s budget: the new and changed cases 8 of 8 (4.6 s), then the whole `tests/test_stop_force_pty.py` once, 32 of 32 (22.9 s by the agent, 23 s again by the orchestrator after a wording fix in the docs). New cases: the advice for `uninstall`, `prune` and `app` (text only, no printed command was run), the name of the path with both positives, eleven targets that must not be stopped (path of another Project, path in another case, path `/`, both zero times, `auto` true, missing, `null`, quoted, doubled, both values), the identity file as a file and as a dangling link, and the three interrupts of a hanging query with their exact call lists. `bash -n`, `shellcheck -x`, `py_compile` and `git diff --check` are clean. No old suite was repeated, no real Docker was measured again.

Open, not part of this fix:

- The same clash exists outside the emergency stop: the general help, the port 80 message, the listing of exited Containers, `README.md` and `docs/networking.md` advise `boxa <project>` or `boxa <name>`, which is a command for a Project named like one. Not changed here, for triage.
- A zero time written with a `+00:00` offset is refused too, without a test of its own. A `created` Container with the zero time now gets "never started" as its reason, still a refusal.
- H5 and H5a are not run. The host form of the binds and of the volume, the limit at a real stall, the kept volume and the start afterwards stay unverified.

2026-12-28 — Targeted check by Codex of `3c3c101..2391f6a` in the original checkout: all four findings of the earlier check are fixed, no new blocking finding in the scope of 06, `git diff --check` clean. The issue is `done`. The five criteria are ticked for the proof that they ask for, which is fakes: a fake `docker` on a real pty in an offline container. Nothing here is a live emergency stop.

Evidence of the check on `2391f6a`:

- `tests/test_stop_force_pty.py` on a real Linux pty with the fake `docker` in an offline inner container, 32 of 32 in 24.906 s, with Ctrl-C at all three queries.
- Ten more cases on a pty outside the suite. The zero time with `+00:00`, the zero fraction with `-00:00`, `created` with a zero fraction and `+00:00`, another folder, a missing `auto` and `auto true` were all refused after one inspect, with no question and no stop. For `uninstall`, `prune`, `foo-bar` from a folder `foo_bar`, and `App` with spaces, diacritics, quotes, `&` and a backslash in the parent path the calls were exactly the query by name, the query by ID, one simulated stop by ID, the last query by ID, and the advice was plain `boxa` in the verified folder. No printed command was run.
- An eleventh case with a mock file directly at `/etc/boxa/identity.json` in an offline inner container, without both variables and with the unmodified path in the CLI: exit 1, no Docker call.
- The final query template of `2391f6a` on Docker 29.10.2 inside the Box, against its own temporary offline inner object with `--rm`: the same answers by name and by ID, the exact bind and `auto true`, the object was gone afterwards. The `auto false` answer on an engine comes from the check of `3c3c101` with the extended template.

Still open before a release, not part of this issue any more:

- H4a, H5 and H5a in the [host checks](../host-checks.md). Missing: Docker Desktop on the host, the real form of the binds and of the named volume, that the volume stays and the Project starts again after the stop, macOS, and the behaviour at a real stall.
- The short window between the second check and the stop stays, as documented.
- The clash of a Project name with a command in the general help, the port 80 message, the listing of exited Containers, `README.md` and `docs/networking.md` needs its own triage before a release. The parser and the other commands were not changed in this batch.

## H5 on `cd287fa`: Docker Desktop in WSL2 refuses every valid Project, a release blocker

2026-12-29. Codex ran H5 and parts of H5a on WSL with one disposable Project, see
[host-checks-cd287fa.md](../host-checks-cd287fa.md). The owner reopened this issue for
this one finding. The other issues and the trials stay as they are.

On Docker Desktop (client and engine 29.10.1, Ubuntu 24.04 in WSL2)
`boxa stop <project> --force` refused a real Boxa six times before the prompt, three
made by the CLI and three by the candidate Lab function, each in about 0.18 s after
one query by name:

```text
UNVERIFIED: boxa-boxa-p0-check is not verified as the Container of the Project boxa-p0-check: the Project path is not mounted at the same path.
  No stop was sent.
```

`_boxa::stop_force_read` counts only the literal `bind "<path>:<path>"`. Docker Desktop
reports its own translated source, the destination was the expected path:

```text
bind "/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/Ubuntu-24.04/<64-lowercase-hex>:<absolute-project-path>"
```

Every other mark agreed: the ID, the name, the start, the state, the hostname, both
variables, `auto false`, `end` and the named volume of the inner Docker. H5a had
foreseen this as a finding and not as a reason to loosen the check.

Passed on the host: the refusals with zero Docker calls (a path, no name inside the
directory, `--clean`, `--all`, no terminal, the identity file inside a Container), and
three objects with the test name made by hand (no marks, never started, `--rm`), each
refused after one query.

No evidence from the host yet: the cancel and the typed confirmation on a verified
Project, the stop itself and its time, the kept Container and volumes, the skipped
closeout, the Inner services afterwards and the start of the same ID.

Observed by Codex for a possible fix, read only: the counterpart
`/mnt/wsl/docker-desktop-bind-mounts/Ubuntu-24.04/<same component>` was a mount point
in `/proc/self/mountinfo` of the calling distribution, its root field was the Project
path, it was a directory and no link, and it had the device and inode of the Project
directory. The pattern of the path alone proves nothing.

### The fix: the translated path counts only with a proof in the calling distribution

2026-12-29, approved by the owner with the condition that the identity check does not
get weaker. The literal `bind "<path>:<path>"` stays the direct way on every platform
and needs nothing more. One more form counts as the mount of the Project path, and
only with a local proof.

- **Text.** `_boxa::stop_force_read` still reads only text. The source must be exactly
  `/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/<distribution>/<64 lowercase hex>`,
  with one strict component for the distribution, the destination exactly the Project
  path, no options. Direct and translated mounts of the path together must be exactly
  one. No other prefix and no loose replacement of a prefix.
- **Proof**, `_boxa::stop_force_prove_alias`, only for that form. The platform is WSL2,
  as a gate and not as evidence. `/proc/self/mountinfo` is read once, every line must be
  well formed, there is at least one entry whose mount point is
  `/mnt/wsl/docker-desktop-bind-mounts/<distribution>/<hex>` after the octal escapes are
  decoded, all such entries have the same device and root, and that root is the Project
  path. Then one `stat` without following a link on both paths: both directories, the
  same device and inode. The `stat` runs through `_boxa::bounded_call` with 0.4 s, inside
  the total of the command, because a dead path can block it. A timeout, an error or
  anything unexpected is a refusal. No Docker call, no exec, nothing that the frozen
  Boxa has to answer. A variable, the pattern alone, a path in the Container, the name
  and the word of the Container are no evidence.
- **When.** Before the prompt, and again after the second query and before the stop,
  on the counterpart that the first answer named. `_boxa::stop_force_same_run` compares
  Docker's text, which stays the same when the local mount changes. A failure there
  says "is not verified any more" and "No stop was sent." Nothing is repeated after the
  stop. The outcome is judged from Docker's answer as before.
- **Unchanged.** The name, the full ID, StartedAt, the hostname, both variables, the
  volume of the inner Docker, AutoRemove, the typed name, zero Docker calls for an
  invalid form, at most three queries and one stop, the limits of the calls and the
  total of 36 s. No flag, switch or variable that skips or redirects the check: the
  paths are literals, and the suite replaces them in its own copy of the scripts, as it
  does for the identity file. `stat` is needed only where the proof is reached.

Time. The sum of the old worst case was already the total: 3 × 3500 + 25500 = 36000 ms.
A query or a look that needs its cleanup grace before the stop ends the command, so
the longest complete run is 2 × (3000 + 400) + 25500 + 3500 = 35800 ms. That leaves
200 ms for the shell. Past that the last query gets a little less than its 3 s, as it
did before with any overhead. The 0.4 s can be too short on a host under heavy memory
pressure. The result is then a refusal, never a pass. 0.5 s is the most that the
arithmetic allows without a larger total.

Limits, also in ADR 0035 and `docs/docker-in-docker.md`: only this one form. A Project
that is not on the root file system of the calling distribution, for example under
`/mnt/c` or on another disk, is refused, because the mount table then has another
path. A Project folder that was deleted and made again while its Boxa runs is refused.
One malformed line anywhere in the mount table refuses. The proof is two moments, a
mount that changes after the second look is not seen. Nothing is claimed about other
installations, remote contexts, native Linux or macOS.

Proof, fakes only, offline containers, about 96 s of the 180 s for tests:

| Run | Result | Time |
| --- | --- | --- |
| The redacted answer of H5 on the unchanged code | refused before the prompt with "the Project path is not mounted at the same path", one query, no stop | 1.2 s |
| `tests/test_stop_force_pty.py` whole, once: the 32 old cases and 11 new ones | 43 of 43 | 33.5 s |
| `shellcheck -x docker-run.sh lib/deadline.sh` | clean | 59.3 s |
| Tools and the helper of the offline run | | 1.9 s |

The new cases use a fake `stat` on the PATH, a fake mount table and temporary
directories, no real mount. The realistic answer with a valid proof is stopped by its
full ID after the typed name, with two looks, and cancelled with one look and no stop.
Paths with a space, a quote and a backslash pass, the same mount listed twice is no
contradiction. A direct path makes no look. Refused before the prompt: sixteen other
forms of the bind (the wrong direction, another prefix, options, next to a direct one,
doubled, a wrong component), no volume of the inner Docker, no entry, another
distribution, another folder, a deleted folder, entries that disagree, an unknown
escape, a cut line, a missing or unreadable mount table, not WSL2, another inode or
device, files, a failing `stat`, and with the real `stat` a symlink, another directory
and a missing counterpart. A `stat` that hangs, also one that survives its kill, is
refused in under 3 s. After the typed name, with the same answer of Docker: the mount
gone, another folder, another directory and a blocked `stat` each end with "No stop
was sent." and no stop. So does a second look with no time left.

Not verified: any real Docker Desktop mount, the proof on a host, whether Docker
Desktop lists the counterpart once or several times, `stat` of BusyBox, a real
uninterruptible sleep, the 0.4 s under real pressure. The WSL2 gate runs `uname` and
`grep` on `/proc` without a limit of their own. Not run: any other suite, no wider
regression.

### Check by Codex on `d44116d`: three findings in the proof, and their fix

2026-12-29. Codex checked the diff of `d44116d` with 18 scenarios of its own outside the
repo, on fakes in an offline inner container. Kept: a valid translated path with the
typed name gave one stop by the full ID, a cancel gave none, and a missing mount,
another distribution, a lost mount, different directories at the second look and
another source in the second answer were refused. Three findings, all in the local
proof, all approved for a fix by the owner. Nothing ran on a host.

- **A. The two looks were not tied to one directory.** Each look compared the two
  paths only with each other. With the same answer of Docker, another inode behind both
  paths at the prompt, also with another mount ID or another device in the table and in
  `stat`, still ended in a stop. Now the first look gives `<major>:<minor> <inode>`. It
  crosses from the guarded process to the main shell as the first line of that output,
  `look 8:48 77`, or `look direct` for a literal bind. The line is ours and has a fixed
  place, so no text of Docker can be taken for it, and the answer of Docker stays as it
  was. A translated path without a look, or a look with a direct path, is a refusal with
  its reason. The second look must give the same device and inode, otherwise
  "is not the directory of the first look any more" and "No stop was sent." The
  permission bits are no identity: a `chmod` at the prompt still stops once.
- **B. The table and `stat` could disagree, and a cut record passed.** The device of
  `stat -c '%f %d %i'` is decoded by the layout of a device number in Linux and must be
  the `major:minor` of the record in the mount table. A plain division by 256 would be
  wrong, a test has 8:300. The format of `stat` did not change, so no newer coreutils is
  needed. Every record must have all its fields after the separator too, and the last
  line must have its newline. One exception, found by the coder and not in the brief:
  the last field may hold spaces, because 9p in WSL2 does not escape them in its
  options, as in `path=C:\Program Files\...` of a mount that Docker Desktop makes. With
  a stricter pattern every valid Project would be refused there. So a line that was cut
  inside that last field and still has its newline is not noticed.
- **C. Part of the proof ran outside any limit.** The check for WSL2 and the read of
  the table ran in the shell of the command. A slow `uname` held it for 2.9 s. Now one
  look is one process, `lib/stop-force-proof.sh`, run through `_boxa::bounded_call`
  with the 0.4 s that only `stat` had before. The platform, the table, `stat` and the
  comparisons are all inside. It prints one line, `same <major>:<minor> <inode>` or
  `no <word>` from a fixed list, and the command only compares it. Anything else, a
  status, a timeout or no time left is a refusal. No function of `lib/deadline.sh` or
  of another shared library changed.

Unchanged: the literal bind and its direct way without any look or process, every mark
of Docker, the typed name, at most three queries and one stop, zero Docker calls for an
invalid form, the limits of Docker and the total of 36 s, two looks and none after the
stop. No flag or variable that skips a check. The arithmetic of the time is the same,
2 × (3000 + 400) + 25500 + 3500 = 35800 ms. In the shell of the development Boxa the
pattern took 35 ms for a table of 400 lines and 67 ms with very long ones, measured by
the coder outside the suite.

Proof, fakes only, offline containers, about 151 s of the 180 s for tests:

| Run | Result | Time |
| --- | --- | --- |
| New cases of A and B on the unchanged code, by the coder | the three cases of A failed and "other minor" of B at both places, the control with `chmod` passed. The run hit its limit of 40 s, because the old code reached the prompt and the test waited there, so there are marks and no texts | 41.4 s |
| The rest on the code of `d44116d`: the cut records and the slow `uname` | 10 of 10 failed. Each cut record reached the prompt at the first look and sent the stop at the second. The slow `uname` ended after 2.90 s and 2.83 s | 8.1 s |
| `tests/test_stop_force_pty.py` whole, once: 43 old cases and 8 new ones | 51 of 51 | 41.4 s |
| `shellcheck -x docker-run.sh lib/stop-force-proof.sh lib/deadline.sh` | clean | 57.7 s |
| Short `shellcheck` runs of the two small files | clean after one SC2015 was fixed | about 2.3 s |

The new cases: another inode, another mount ID with another inode and another device
in both sources at the prompt are refused with exactly two queries and no stop. A
record with another minor or major number than `stat`, one that fits only a division
by 256, and a device in hex, in octal or longer than 18 digits are refused before the
prompt and at it. So are a record cut after the separator, one without its last field,
an unfinished line after the target and a last line without a newline. Records with no
optional field, with three of them and with the minor number 300 pass. With the file of
the look replaced by a double, an empty output, a status, a second line, no inode, an
unknown word and a refusal followed by a result are all refused, and the exact line
passes. A table of 400 long lines passes within the limit. A `uname` that sleeps 2.8 s
is refused in under 2.0 s at both places, with a total of 1.6 s in that copy. The
double of a mount table has a 9p line with spaces in its options. A run that reaches
the prompt when no step expects it now fails at once.

Not shown red by a run of ours: the other major number, the division, the three odd
devices, the exact form of the result and the long table. For the disagreement of the
devices there is the reproduction of Codex.

Not verified: all of the list above under "Not verified" still holds, apart from the
WSL2 gate, which is inside the limit now. In addition: that 9p in WSL2 really prints
spaces in its options, which comes from memory and not from a table of a host, the
decoded device against a real `stat` on a host, and a Project on btrfs, where `stat`
gives another device than the mount table and the stop is refused. A mount that
changes between the looks and is back at the second one is not seen. A record with an
empty source anywhere in the table refuses the stop. The 0.4 s now covers the start of
a shell and the whole table, which a host under heavy pressure may not manage. The
result is a refusal.

The status stayed `in-progress` until the check of this fix by Codex and the repeat of
H5 on the host, both below. The plan of that repeat is in
[host-checks.md](../host-checks.md) under H5a.

### Check by Codex on `8843f5f` and the repeat of H5: the issue is done

2026-12-29. Codex accepted A, B and C on `8843f5f` and found nothing that blocks the
repeat of H5. Two one-off sets outside the repo, on a real pty in an offline inner
container with the doubles of `tests/test_stop_force_pty.py`: 18 of 18 of its
scenarios from the check of `d44116d` in 3.531 s and 10 of 10 more in 2.575 s. They
overlap with the 51 cases of the suite and are no cases added to it. The whole suite
did not run a second time.

- A: another inode behind both paths at the prompt, with another mount ID or another
  device in both sources too, ended after two queries without a stop. A `chmod` alone
  passed.
- B: a device of the table that differs from `stat` and a cut record were refused
  before the prompt and at it. Six pairs made with `os.makedev` passed, among them
  8:80, 259:65537 and 4095:1048575.
- C: a `uname` that sleeps 2.8 s was refused in 0.498 s and 0.545 s, a read of the
  table that blocks on a FIFO in 0.497 s and 0.545 s, with a total of 1.6 s in those
  copies. A missing `lib/stop-force-proof.sh` refused a translated bind and left the
  literal bind usable.

The owner then approved the repeat of H5. Codex ran it on the host from 14:40:22 to
14:46:09 CET on `8843f5f`, Ubuntu 24.04 on WSL2 with Docker Desktop 29.10.1, one
disposable Project with a 2 GiB limit. The record is
[host-checks-8843f5f.md](../host-checks-8843f5f.md), added to the repo as Codex wrote
it. **Pass for the case that failed on `cd287fa`.**

| Step | Result on the host |
| --- | --- |
| Query and local proof | The answers by name and by full ID agreed, the Project source was the translated one. One matching mount in 123 records with the Project directory as its root, both paths the same directory on ext4, device 8:80, same inode. The `stat` of both paths took 2.981 ms and 3.129 ms |
| Another word at the prompt | Prompt after 0.304 s with the folder, the full ID, the start and the warnings. Exit 1, "No stop was sent.", one query, no stop, the same running ID |
| The typed name | Exit 0 in 2.350 s, about 1.94 s after the confirmation. Inspect by name, inspect by full ID, one `docker stop -t 10` by that ID, inspect by full ID. No exec, kill, removal or retry |
| After the stop | The same ID in `docker ps -a`, exited with code 0, same start time, no OOM kill. All six volumes with their names and creation times, routes and TLS files unchanged |
| Plain `boxa` in the folder | 7.963 s, one start, the same outer ID with a new start time, the sentinel in the history volume and all six volumes as before |
| Inner service | Its record was still there after that start, exited 0 without OOM. The force path ran no Compose cleanup and promises no grace for a service and no unsaved data |
| Ordinary `boxa stop <project>` | 2.773 s, exit 0. It ran the Inner cleanup, stopped the Compose project and removed the outer object and the ended Inner record, as designed. Volumes, routes and TLS files stayed |

Limits of that evidence, as the record states them: one Project in a calm WSL2. The
fixture disabled the detached notification and the OOM sweep in its copy and put a
wrapper in front of `docker` that scoped the calls, so the counts are those of the
candidate. Five lines of 9p in the table of the host, none with a space inside its last
field: the tolerance for such spaces from finding B was never needed there and its
example stays a double. Not run: a Project under `/mnt/c`, a remote context, another
distribution, native Linux, macOS, an engine that does not answer, real pressure, a
real login, the live Lab, a bulk stop and an active Agent-browser session. The last
look and the stop are still two operations, nothing is atomic. H5 does not carry over
to a later change of this path.

All five criteria are checked. The status is `done`.
