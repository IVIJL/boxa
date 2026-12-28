# 06 — Offer an explicit emergency stop for one verified Project

Status: in-progress

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Add the host-only command `boxa stop <exact-project> --force` for
a non-responsive Project. Document the exception to ordinary teardown and
the consequences in help. This is a manual last resort. Keep the stopped
outer Container and volumes for inspection. No automatic fallback or T3
button in this issue.

## Acceptance criteria

- [ ] Resolve one exact managed Project and display what will be interrupted, including agents, terminals, services and unsaved writes. Require a deliberate interactive confirmation naming that Project. Reject implicit names, unknown or ambiguous targets, --all, --clean, batch reasons, no TTY, EOF and cancellation with zero stop calls.
- [ ] Bypass unrelated sweeps, Inner discovery and exec before they can block. Require a fresh verified outer ID and start generation, recheck after confirmation, and target by ID. Fail closed on replacement, restart, unknown state or identity mismatch. Document the remaining race if the engine cannot atomically check the generation.
- [ ] Use one bounded [Docker stop](https://docs.docker.com/reference/cli/docker/container/stop/) with short explicit grace and an independent total client deadline including verification. Exclude the user's time at the prompt. No blind kill or retry on timeout. A blocked daemon returns an actionable, unverified outcome.
- [ ] Preserve the stopped outer object and volumes. No rm, prune or implicit restart. Report skipped closeout, including Compose, network windows, Agent-browser and OOM capture. Explain how to inspect, reconcile and resume safely before ordinary cleanup.
- [ ] Prove refusal, exact targeting, generation changes during confirmation, Docker timeout with late success, retained volumes and no cross-Project effects using fakes. A live trial requires the [separate host checks](../host-checks.md).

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
