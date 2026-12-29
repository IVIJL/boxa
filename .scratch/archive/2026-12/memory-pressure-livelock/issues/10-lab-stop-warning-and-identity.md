# 10 — Carry the stop warning and the verified identity across the Lab boundary

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 05](05-bound-normal-stop.md) · [ADR 0035](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## Problem

Found by the independent review of issue 05 on `1bd1260`. T3 Lab stops a Project
through [`stop_box`](../../../../../scripts/t3-host-lab/controls.py#L84). Two things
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

- [x] After a stop from Lab that is not a plain success, Lab's user sees the outcome of the CLI and its check command. A fake CLI that prints a known note and exits 1 proves it.
- [x] The warning about a stop grace beyond Lab's wait reaches Lab's user before the wait ends.
- [x] `boxa stop` takes an expected full ID and start time. With another ID or start time under the same name it does nothing and exits non-zero, proven with a fake `docker`.
- [x] Lab passes the ID and the start time of its own reading. A Container replaced between Lab's reading and the call is not stopped.
- [x] Lab's timeout still ends the CLI and its Docker clients, and Lab reports that the result is not known.
  The real path ran with a limit of 1.5 s against a fake CLI with children. Lab sends TERM to its own run and after 2 s SIGKILL to the processes of the session it created.
- [x] `boxa stop` without the new arguments keeps its output and exit status. No live Lab, no real Project stop in the proof.
  Closed on 2026-12-29 by the wider regression: the whole `tests/stop-bounds.sh`, 1636 of 1636 with the sections that had not run (lines 1019 to 1594 and 1885 to 2129), and `tests/stop-all.sh`, 95 of 95, pass on the final tree. The suites differ from `ce03330` in the one line that reads the constant and in the fake of `stop-all.sh` for the path check of a start (issue 11). Fakes only.
- [x] The preview before the confirmation carries the full ID and the exact `StartedAt` with its fraction next to the name, the path and the activity, for stop, restart, "Zastavit všechny" and the snapshot of quit. The server is the authority: another ID, or another start of the same ID, before the confirmation needs a new preview. No ID, argv or option from the web is trusted.
- [x] The CLI verifies the full ID and `StartedAt` against what it pinned before the first change of that target, also before the earlier sweeps. On an error, a missing value, a bad shape or a mismatch there is no stop by name, no picker, no `--all`, `--clean` or `--force`, and no fallback with a mixed version.
- [x] `stop_box(strict=False)` loses no error. Lab tells apart a confirmed end with a cleanup error, still running, another identity, an unverified result and a success. A missing or malformed result is not a green success.
- [x] The outcome crosses the boundary as allowed states and numbers, bounded in size and time, apart from the free output of Docker and the helpers. No raw stream, no command from a log, no secret, no ANSI. The check command is text from a fixed template with the verified ID and is never run.
- [x] The Czech message is visible during the wait and survives a refresh of the list after an error. A second tab, a retry or a lost connection starts no second stop and repeats no restart. A proof holds the fake CLI open and reads the message before it is released.
  Until 2026-12-29 open: proven on the server and on a DOM fixture of the panel only. Closed by two things outside the suite of the repo. Codex ran the real `picker.Handler` with two independent clients on `4de4096`: the second read the progress of the first, its confirmation got 409, one stop, one start. H4c on the host ran two real pages of the panel in an isolated Chromium: the second window never got the success of the first, and after a lost request it kept the notice that the result is not certain, also after the list refreshed. Scope: one healthy Project, a lost request and not every loss after delivery, no Windows Chrome, no embedded RC1 window.
- [x] The limit of 480 s is proven with simulated time. On its expiry Lab's own CLI clients end, nothing in a foreign process group is touched, and the user is told how to check the state.
  Until 2026-12-29 open: the repo compares the constant with `lib/deadline.sh` and runs the expiry on the real path with a short limit. Closed by a one-off run of Codex on `4de4096` with a simulated monotonic clock in `stopping._run` and the unchanged `LIMIT`: at 479 s the warning was on record with 1 s left, at 480 s the result was unverified with the check command and the full ID, the fake CLI ended, an independent control process lived on. That run is not a test in the repo. No real wait of 480 s ran anywhere.
- [x] Both bulk buttons stop at most three Containers at once. Barriers show that two stop processes for different targets are inside their work before the first is released, the upper bound, more targets than workers and a completion out of order.
  With threads in `test_stopping.py` and with three real CLI processes in `test_three_cli_processes_are_inside_their_work_at_once`.
- [x] After a failure with another target still waiting, "Zastavit všechny" goes on and "Ukončit T3 a Boxy" takes no further target. Started work ends its ordinary way, no request is sent twice, a new or replaced Container is not touched, an empty list sends nothing, and the shared services get one cleanup.
- [x] The strict checks of quit stay: working agents, Jobs, unknown Projects, PID, keep-awake, the window closed only after success. `test_exit_lab.py` changes only its assumption of a serial order of Projects.
  The fixture of `test_exit_lab.py` also got start times and patches for `targets()`, the record and the shared cleanup, approved by the orchestrator. Every other assertion stays.
- [x] One small comparison against `ce03330` with the same fakes gives the ratio of times for one and for several confirmed Projects. It is not a measurement of a real Docker.
- [x] The new files reach an installation and an update, proven by reading the rules and by a test with fakes. `host-checks.md` has the later measurement from the confirmation to the result.
  Until 2026-12-29 open: read only, and a test imports the picker from a copied tree. Closed by a one-off run of Codex on `4de4096`: `setup_boxa_repo` of `install.sh` for a fresh clone and for an existing one, and the `git pull --ff-only` of the old `docker-run.sh`, against a local Git origin, gave the nine files byte for byte. Not a test in the repo. The measurement is in [host-checks-result.md](../host-checks-result.md), H4c: medians from the click to the result 3.35 s without services and 4.90 s with a small stack, one healthy Project. No full installation, re-exec, build, live update or restart of Lab ran. Lab must be restarted after an update.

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

2026-12-29 — Implemented, in the commit of this issue on top of `9fcb4d1`. Coding
by native Opus 5.6 at high effort, read from its transcript: a map with a design,
the implementation after the orchestrator's corrections, one fix and one more
proof after the review of the diff.

What it is.

- CLI: two internal forms that the help does not show, `boxa stop <project>
  --expect-id <64 hex> --expect-started <StartedAt>` and `boxa stop
  --shared-if-idle`. Exactly these shapes, everything else with one of the flags
  is refused before any Docker call. The first Docker call reads the target, its
  ID and start time must equal the expected ones, and the record of the stop
  holds the expected values for all later checks. The sweeps that read or change
  other Projects are left out on this path, the OOM events of the target are
  still archived before its removal. Traefik and DNS are left to the caller.
- Report: stdout of the verified stop has only lines `boxa-stop 1 <ID> step`,
  `long` and one last `result <word>`, everything a person reads goes to stderr.
  Lab drops stderr, accepts at most 4 kB in this grammar, and takes an exit 0
  without a valid last line for no result.
- Lab: a new `stopping.py`. After the CLI returns, one look at the name decides
  between stopped, removed by somebody else, ended with a cleanup error, still
  running, another identity and unverified. The check command is fixed text with
  the verified ID and is never run. `stop_box(strict=False)` raises instead of
  writing to a log.
- Progress: one bounded record in memory, read through `/progress` on the
  existing port with the same authentication, a long poll without a lock and
  without Docker. `/projects` returns it too, so a reload and a second tab see
  it. A problem stays for ten minutes.
- Confirmation: the preview of stop, restart, "Zastavit všechny" and quit shows
  the full ID and the exact start. The signed snapshot holds them and the ID of
  the last operation, so a token from before an operation is void.
- Both bulk buttons: the same single path, three at once, each run with its own
  480 s, one `--shared-if-idle` after the last one and only when something
  ended. "Zastavit všechny" goes on after a problem and skips a Project whose
  activity changed after the confirmation. "Ukončit T3 a Boxy" verifies the whole
  list first, takes no further target after the first problem and leaves Lab and
  the window open.
- Restart starts the Container again only after a plain stop.

Behaviour that changed for a user of Lab: cleanup errors and an unclear state of
Traefik or DNS are errors now, they were silent before. A user of the terminal
sees no change.

Proof, fakes only, offline `golang:1.22` containers without a `docker` binary,
160 s of the batch budget for this issue (153 s by the coding agent, 7 s by the
orchestrator), 354 s of 720 s for the batch: `tests/test_stop_expected.py` 11,
`test_stopping.py`, `test_controls.py` and `test_exit_lab.py` 35 together, the
panel test with `node`, `tests/stop-all.sh`, sections of `tests/stop-bounds.sh`.
The first failures were wrong expectations of new tests. Static checks are clean.
The orchestrator repeated the Lab suites and the suite of the verified stop on
the final tree.

Comparison with `ce03330`, "Zastavit všechny" from the confirmation to the
result, the same fake `docker` with fixed delays, one run each: one Project
6.51 s against 6.36 s, six Projects 25.99 s against 9.72 s, a ratio of 0.37.
This says nothing about a real Docker.

Limits that stay:

- Docker has no conditional stop. A new start of the same Container between the
  last check and the stop is stopped. Another ID is not.
- The end of Lab's client does not cancel a request the engine already has, so
  the result after 480 s is unknown.
- Lab must be restarted after an update to load the new Python.
- `current()` still compares the name and the ID. The start is compared by the
  fresh snapshot and by the CLI.
- Not run: the named sections of `tests/stop-bounds.sh`, the e2e of the T3
  client with its two changed fakes, a real browser, a real engine, the running
  Lab, H4c in `host-checks.md`.

### Check by Codex on `da38702`, findings 1 to 4

Codex reproduced four problems with one-off tests (`.scratch/tmp/handoffs/memory-p0-11-10-review-da38702.md`).
The owner approved all four fixes. Coded by native Opus 5.6 high.

1. Work that began while a stop waited for the lock of its Container was not seen.
   The check of the activity now runs again in the worker, inside `t3.lock`, after
   `current()` and before the CLI. A quit asks `require_idle` and `require_no_job`
   afresh, a refusal leaves the target untouched and closes the gate. Stop, restart
   and "Zastavit všechny" skip a changed Project, the others go on. Each call opens
   its own database. Cases: `test_work_that_begins_while_a_stop_waits_for_its_lock_prevents_it`,
   `test_a_change_of_activity_while_a_stop_waits_for_its_lock_skips_it`,
   `test_a_worker_at_its_lock_does_not_stop_after_the_failure_of_another`.
2. A quit handed over a new stop after a known failure of another target. One
   `Gate` per operation now holds that decision. The worker records its own result
   and closes the gate under its lock, also while the main thread sits in a slow
   check. A stop has begun when `Popen` of its CLI run is called, under the lock of
   the gate and only while it is open. A run that has begun is never ended and its
   result is always collected. "Zastavit všechny" closes nothing and keeps three at
   once. Cases: `test_a_failure_during_a_slow_check_prevents_the_next_stop`,
   `test_a_failure_during_a_slow_check_of_the_next_target`,
   `test_the_last_look_at_the_gate_is_right_before_the_process`.
3. An old confirmation of a quit survived another stop. The preview now keeps the
   ID of the last operation and any stop that began since voids it, whatever its
   result. No CLI, no `stop_server` and no guard after the refusal. The 120 s and the
   single use stay. Case: `test_any_operation_since_the_preview_voids_the_confirmation`.
4. The record said `done` and `ok` before the action was over. The start of a
   restart and the end of the Lab now run inside the record, which is closed only
   after them, also after an unexpected exception. The notes are fixed Czech texts.
   Each preview returns its own `operation`, signed into the token of `/control` and
   kept by the server for a quit, with no change of the request shapes. After a lost
   connection the panel takes a record only with that ID, otherwise it says that the
   result is not certain. Cases: `test_the_record_is_done_only_with_the_end_of_the_lab`,
   `test_a_failure_after_the_stops_is_in_the_record`,
   `test_the_record_of_a_restart_is_done_only_with_the_start`,
   `test_a_preview_names_its_own_operation`,
   `test_an_unexpected_end_closes_the_record_with_an_error`, and two cases of the panel.

Proof, fakes only, offline containers without a `docker` binary: `test_stopping.py`
17, `test_controls.py` 17, `test_exit_lab.py` 13 and the panel test by the coding
agent in 3 s, `tests/test_stop_expected.py` 11 by the orchestrator in 8 s. The first
failures were two errors of new tests: an sqlite connection used from another
thread, and a fake panel that gave every preview the same ID.

Limits that stay after these fixes:

- A small window stays between the last check of the activity and `Popen`.
- A connection lost during the checks before the first stop gives "not certain",
  also when the operation begins a moment later. A refresh of the list shows it.
- The record keeps one operation, the last, in memory only.
- Not run: `test_lab.py`, a real browser and two real tabs, a real Job, a real engine.

The status stays `in-progress` until the independent check by Codex.

### Check by Codex on `419cd63`, a stop from the panel did not ask about Boxa Jobs

Codex confirmed the four fixes above on fakes and found that only the quit asked for
Boxa Jobs (`.scratch/tmp/handoffs/memory-p0-11-10-419cd63.md`). Stop, restart and
"Zastavit všechny" compared the run in the T3 database alone, and a `boxa-job` can run
without one. In its reproduction all three sent a stop with a live Job and `has_job`
was called zero times. It does not claim a loss of work on a real engine. The owner
approved the wider protection. Coded by native Opus 5.6 high.

- Preview: each item of stop, restart and "Zastavit všechny" has `job`, true, false
  or null for a state that cannot be verified, next to `working`. The existing bounded
  probe `lab_activity.has_job` on the full ID, three at once. No Job names, no command
  contents, no daemon, no periodic question. The list asks nothing, a stop of the
  Compose stack neither, because the Boxa goes on.
- Dialog: a live Job is named in the one confirmation, "V Boxě běží Boxa Job.
  Zastavením skončí i jeho práce." The person can confirm, there is no second dialog.
  For an unknown state: "Stav Boxa Jobs nelze ověřit. Boxa se zastaví, jen když kontrola
  po potvrzení žádný Job nenajde."
- Before the confirmation: the state is in the signed items, so a change voids the
  token with the existing refusal of a stale preview.
- After the confirmation: the worker asks again inside the lock of the Container, after
  the identity check and before the CLI run. No Job, or a Job that the preview named:
  the stop goes on. A Job that the preview did not name: "Vynecháno, po potvrzení začal
  Boxa Job." (after an unknown preview "Vynecháno, v Boxě běží Boxa Job."). A state that
  cannot be verified: "Stav Boxa Jobs nelze ověřit. Boxa zůstala beze změny.", also for
  a confirmed Job, and the request ends as an error. "Zastavit všechny" finishes the
  other targets, a restart does not start a Boxa that was not stopped.
- The serial loop of `stop_many` makes no Job probe for these actions, the check is a
  callable that only `stop_box` runs under the lock. The quit is unchanged and still
  refuses with any Job, also a known one.
- The summary of an operation groups skipped Boxas by their reason, so a Job is not
  called a change of the activity.
- Limits, also in `docs/t3.md` and ADR 0039: yes or no does not notice that one running
  Job was replaced by another without a gap, and a Job that starts between the last
  check and `Popen` is not seen. No record of Job identities.
- H4c in `host-checks.md` now starts the Job after the confirmation and before the
  check under the lock, not after the stop was sent.

Cases in `test_controls.py`, each for the three actions:
`test_a_job_that_begins_while_a_stop_waits_for_its_lock_prevents_it` (the reproduction
of Codex, with exactly three `has_job` calls per target),
`test_a_job_in_the_preview_that_was_confirmed_does_not_prevent_the_stop`,
`test_an_unknown_job_state_after_the_confirmation_prevents_the_stop`,
`test_an_unknown_job_state_in_the_preview_needs_a_clear_check_later`,
`test_a_change_of_the_job_state_voids_the_confirmation`,
`test_job_checks_of_two_targets_run_at_the_same_time`,
`test_the_list_and_a_stop_of_a_stack_never_ask_about_jobs`. One block in
`test_picker.cjs` for true, null, false and a missing field, one assertion in
`test_exit_lab.py`. A control run of the coding agent without the worker check failed.

### The wider regression of 2026-12-29, on the final tree

One run, approved by the owner with a new budget of 720 s for all automatic checks.
Fakes only, one-off offline `golang:1.22` containers without a `docker` binary, a
socket, a network or a mount, user 65534. Python 3.11, `jq` and Node 22 with their own
loader, the SSH tools and a pty were checked first. Two isolated groups ran side by
side, each suite once.

| Suite | Result | Time |
| --- | --- | --- |
| `tests/stop-bounds.sh`, whole | 1636 of 1636 | 110.3 s |
| `tests/stop-all.sh` | 94 of 95, then 95 of 95 after the fix of its fake | 8.5 s, 9.0 s |
| `tests/test_stop_expected.py` | 11 | 6.1 s |
| `tests/test_stop_name_pty.py` | 26 | 41.3 s |
| `tests/test_stop_force_pty.py` | 32 | 22.5 s |
| `tests/test_project_lock.py`, whole | 32 | 73.1 s |
| `scripts/t3-host-lab/test_lab.py` | 26 | 0.4 s |
| `tests/project-lock.sh` | 49 | 1.7 s |
| `tests/test_t3.py` | 11 | 3.1 s |
| `tests/remove.sh` | 143 | 14.0 s |
| `tests/test_remove_pty.py` | 20 | 38.1 s |
| `tests/naming.sh` | 97 | 0.2 s |
| `tests/ssh.sh` | 219 | 8.3 s |

Not run again, because the coding agent ran them whole on the final state of the Lab
files: `test_controls.py` 24, `test_exit_lab.py` 13, `test_stopping.py` 17 and
`test_picker.cjs`. No suite reported a skip, no suite hit its limit.

The first and only failure: `tests/stop-all.sh`, "attach to a running Container exits
successfully". The fake `docker` of that suite did not answer the path check of a
start from `da38702` (issue 11), so the start refused as designed. An error of the
test, not of the change and not of the environment. Fixed in the fake, the suite ran
once more alone.

Time: 410 s of 720 s. The targeted part took 69 s of its 120 s (the tools 9 s, the
agent of 11 9 s, `shellcheck -x docker-run.sh` 46 s, the agent of 10 6 s), the two
groups 140 s and 190 s, about 190 s on the clock, the repeat of `stop-all.sh` 9 s.

Criteria that stay open, by the evidence that exists:

- The second tab and the lost connection: proven on the server and on a DOM fixture.
  No real browser and no two real tabs ran.
- The 480 s with simulated time: the constant is compared and the expiry ran on the
  real path with a short limit. No simulated clock of 480 s.
- Installation and update: read only, and a test imports the panel from a copied tree.
  No real update ran, the Lab must be restarted after one.

Not verified by anything in this batch: a real engine, a real `docker exec` of the Job
probe, a real Boxa Job, the running Lab, the e2e of the T3 client, more than two
targets for the limit of three probes (it comes from `stopping.each`), macOS, H4c.

The status stays `in-progress` until the final check by Codex.

## Closed on 2026-12-29 in the scope of the evidence

The owner agreed to close this issue after the host trial of `4de4096`. The three
criteria that were open are checked above, each with where its proof is and what it
does not cover. Two kinds of evidence are kept apart:

- **Fakes.** The suites of the repo, and one-off runs of Codex on `4de4096` that are
  not tests in the repo (`.scratch/tmp/handoffs/memory-p0-11-10-final-4de4096.md`, local
  and ignored): seven targets with at most three Job probes at once in each phase, the
  simulated clock of 480 s, two HTTP clients, the delivery of the files.
- **Host.** H4c in [host-checks-result.md](../host-checks-result.md), WSL, one disposable
  Project, real T3 0.1.18, real Boxa Jobs, two real pages in an isolated Chromium:
  identity and progress, a changed `StartedAt` needs a new confirmation, a Job that
  begins after the confirmation and one before the preview, restart with a second
  window, a lost request. Twelve timed stops, all under the goal of 30 s. H4c asked for
  no change of the panel.

Not verified, and `done` does not claim it: a live bulk stop, the quit, the embedded
RC1 window, Windows Chrome, a real update, a real wait of 480 s, more than one Project
on a host, macOS and native Linux. The known limits stay: the Job check is yes or no,
the window between the last check and the start of the CLI, and the identity of a
restart with the same ID in Docker. The release stays open, see the dashboard.
