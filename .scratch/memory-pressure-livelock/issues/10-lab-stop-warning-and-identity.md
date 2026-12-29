# 10 — Carry the stop warning and the verified identity across the Lab boundary

Status: ready-for-agent

## Parent

[P0 plan](../P0.md) · [Issue 05](05-bound-normal-stop.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## Problem

Found by the independent review of issue 05 on `1bd1260`. T3 Lab stops a Project
through [`stop_box`](../../../scripts/t3-host-lab/controls.py#L84). Two things
of `boxa stop` do not cross that boundary:

- **The warning.** `boxa stop` writes to stderr when the configured stop grace
  can outlast Lab's 480 s wait, and it names every unknown result there with a
  check command. Lab runs the CLI with stdout and stderr discarded, so its user
  sees neither. After a timeout or a non-zero exit Lab prints one generic line.
- **The identity.** Lab checks the Container ID before the call and after it,
  but it passes only the Project name. The CLI then picks its own target by
  that name. Lab's check and the CLI's check are two separate readings.

Issue 05 proved the CLI side with fakes: the constant of 480 s, the note, and a
main process killed the way Lab's timeout does it. That is not a proof that Lab
delivers anything. The integration is unverified.

## What to build

A stop of a Project from T3 Lab tells its user what `boxa stop` said, and stops
only the Container that Lab looked at. Lab keeps the output of the CLI and shows
the warning about a long stop grace and every result that is not a plain
success, with the check command of the CLI. Lab passes the full ID and the start
time that it read, and the CLI refuses when its own reading differs. Without
these arguments `boxa stop` behaves as today.

Open at triage: whether Lab waits longer than 480 s when the CLI announces it,
and who owns the change. Lab code belongs to the T3 collaboration feature, the
arguments of the CLI belong here.

### Owner decisions, 2026-12-29

These answer the questions above and bind the implementation.

- The change belongs to Boxa, with the Lab controls. `controls.py`,
  `exit_lab.py`, `picker.py` and `picker.js` under `scripts/t3-host-lab/` are
  the shared panel, also for RC1. No change of the T3 client, no web build, no
  upstream T3. Other readers of the inventory formats keep their pairs and
  triples.
- Lab keeps its limit of 480 s for one Container. It is not extended when the
  CLI announces a longer stop. The warning is shown at once, with the Project,
  the reason and a readable time. No grace is shortened, no `--force` is added.
  A timeout means the result is not known, Docker may finish later.
- No automatic Restart after an error or an uncertain result. No next action
  starts by itself after an unclear result.
- The priority is a short answer, about 30 s for an ordinary stop of a healthy
  Project. That is a goal, not a wait and not a forced end. The result is
  verified and delivered as soon as the CLI returns. No fixed sleep, no wait
  for the next refresh of the panel, no reading of unrelated Projects at every
  step, no periodic Docker query for the progress.
- Both bulk buttons stop Containers at the same time, at most three, one
  internal constant without a setting. The public `boxa stop --all` keeps its
  scope and its own parallel workers. Lab never runs a bare `--all`: the
  command would pick its targets again. The list is never extended while it
  runs. An empty list is zero stops.
- Every started target has its own 480 s. Waiting in the queue does not use it
  up and the activity of another target does not renew it. A timeout of one
  Container does not interrupt the other workers.
- "Zastavit všechny" works on the confirmed Projects of the catalog only and
  goes on with the remaining valid targets after a local error, each with its
  own check and its own result.
- "Ukončit T3 a Boxy" verifies the whole confirmed list and today's conditions
  before the first change, takes no further target after the first known error
  or uncertainty, waits for the started ones within their limits and leaves Lab
  and the window open. It shows what ended and what it did not touch. A plain
  success needs no extra click. The server, keep-awake and the window end only
  after a full success and the final check, in today's order, each once.
- One coordinated final cleanup of the shared Traefik and DNS after the started
  work ended and the idle state was verified again. No competing cleanup from
  every process. An unclear state keeps the shared services and says so.
- No nested lock with issue 11 that could wait on itself, and no global lock
  that makes the workers serial.
- This is the last planned implementation batch of P0. The release candidate is
  02–06 with 11 and 10. Nothing of 07–09 is installed. No new daemon, no
  monitoring, no change of permissions or limits, no update of agent CLIs.

## Acceptance criteria

- [ ] After a stop from Lab that is not a plain success, Lab's user sees the outcome of the CLI and its check command. A fake CLI that prints a known note and exits 1 proves it.
- [ ] The warning about a stop grace beyond Lab's wait reaches Lab's user before the wait ends.
- [ ] `boxa stop` takes an expected full ID and start time. With another ID or start time under the same name it does nothing and exits non-zero, proven with a fake `docker`.
- [ ] Lab passes the ID and the start time of its own reading. A Container replaced between Lab's reading and the call is not stopped.
- [ ] Lab's timeout still ends the CLI and its Docker clients, and Lab reports that the result is not known.
- [ ] `boxa stop` without the new arguments keeps its output and exit status. No live Lab, no real Project stop in the proof.
- [ ] The preview before the confirmation carries the full ID and the exact `StartedAt` with its fraction next to the name, the path and the activity, for stop, restart, "Zastavit všechny" and the snapshot of quit. The server is the authority: another ID, or another start of the same ID, before the confirmation needs a new preview. No ID, argv or option from the web is trusted.
- [ ] The CLI verifies the full ID and `StartedAt` against what it pinned before the first change of that target, also before the earlier sweeps. On an error, a missing value, a bad shape or a mismatch there is no stop by name, no picker, no `--all`, `--clean` or `--force`, and no fallback with a mixed version.
- [ ] `stop_box(strict=False)` loses no error. Lab tells apart a confirmed end with a cleanup error, still running, another identity, an unverified result and a success. A missing or malformed result is not a green success.
- [ ] The outcome crosses the boundary as allowed states and numbers, bounded in size and time, apart from the free output of Docker and the helpers. No raw stream, no command from a log, no secret, no ANSI. The check command is text from a fixed template with the verified ID and is never run.
- [ ] The Czech message is visible during the wait and survives a refresh of the list after an error. A second tab, a retry or a lost connection starts no second stop and repeats no restart. A proof holds the fake CLI open and reads the message before it is released.
- [ ] The limit of 480 s is proven with simulated time. On its expiry Lab's own CLI clients end, nothing in a foreign process group is touched, and the user is told how to check the state.
- [ ] Both bulk buttons stop at most three Containers at once. Barriers show that two stop processes for different targets are inside their work before the first is released, the upper bound, more targets than workers and a completion out of order.
- [ ] After a failure with another target still waiting, "Zastavit všechny" goes on and "Ukončit T3 a Boxy" takes no further target. Started work ends its ordinary way, no request is sent twice, a new or replaced Container is not touched, an empty list sends nothing, and the shared services get one cleanup.
- [ ] The strict checks of quit stay: working agents, Jobs, unknown Projects, PID, keep-awake, the window closed only after success. `test_exit_lab.py` changes only its assumption of a serial order of Projects.
- [ ] One small comparison against `ce03330` with the same fakes gives the ratio of times for one and for several confirmed Projects. It is not a measurement of a real Docker.
- [ ] The new files reach an installation and an update, proven by reading the rules and by a test with fakes. `host-checks.md` has the later measurement from the confirmation to the result.

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md) and its independent check.

## Comments

2026-12-28 — Opened by the orchestrator from the review handoff. Not part of the
current batch: Lab is not changed in the fixes of issue 05.

2026-12-28 — What to build and criteria written after the second review of 05,
which asked for them. No T3 code was changed. Still `needs-triage`.

2026-12-29 — Triaged by the owner through the handoff `memory-p0-11-10`. The
decisions are in "Owner decisions" above, the criteria below the original six
were added from them. The owner asked for the parallel shutdown of both bulk
buttons in this issue. Status `ready-for-agent`, second of the batch 11 then
10. It starts only after the targeted tests of 11 pass with no open risk of a
data loss.
