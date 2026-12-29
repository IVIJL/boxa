# Results of the issue 08 trial

2026-12-28 · [Issue 08](../issues/08-admit-one-owned-run.md) · [P0](../P0.md) · [Lock lifetime](../evidence-wsl.md#lock-lifetime) · [H7](../host-checks.md)

A prototype under `.scratch/`. Nothing is installed or shipped, and no existing
command, Job, service or T3 file uses it. It was tested **only against a fake
engine**. It has never made a container on a real one.

## Decision

| Question | Answer |
| --- | --- |
| Can one Project admit only one explicitly requested heavy run, also after its launcher dies? | Yes, against the fake engine. The slot is a record on disk bound to one Inner container, and the container name is the same for every run of the Project, so the engine refuses a second one too. Neither a dead launcher nor a free lock frees it. |
| Can a lost reply lead to a second run? | Not in the tested cases. `create`, `start` and the removal are recorded before they are sent. `create` and `start` are never sent twice. When it is not known whether the command ran, the result says so. |
| Does it protect the memory? | No. It estimates free room at the start and keeps a second *cooperating* run out. The only enforced limit is the Memory limit of the Box. |
| Ready to ship? | No. The rules rest on how Docker answers, and that needs the real engine (H7) first. |

## Use

Run it inside the Box, as its normal account. The image must exist locally, nothing is
pulled. The same command works in a terminal and in the shell tool of an agent.

```bash
A=.scratch/memory-pressure-livelock/trial-08/admit.py
$A measure --demand 3G                      # compare only, does not look at the slot
$A run --demand 3G --image golang:1.22 --bind "$PWD:/src" --workdir /src -- go test ./...
$A status                                   # the record, no engine call
$A recheck --wait 500                       # ask the engine, a budget of 500 s for waiting
$A withdraw --token <at least 12 characters> # give up a run that has not started
```

- `--demand` is your estimate of the peak. `--reserve-percent` is the share of the
  Memory limit that must stay free, 20 by default.
- `measure` only measures. It does not read the reservation, so `FITS` does not say that
  the slot is free, and a damaged record does not change its answer.
- `run` makes one attempt and answers busy at once. `--wait S` gives one common
  deadline for the slot and the capacity, and measures again after each wait.
- `run` follows the work for 500 s (`--follow`), below the 600 s limit of an agent's
  shell call. After that the work goes on and `recheck` waits for it.
- 500 is a budget for waiting, **not an absolute end of the client**. A finite number of
  engine calls can run past it, see [Time](#time). Before a real integration the total
  time, including the single calls, must be checked against the limit of T3.
- The container has no network unless you pass `--network`. A `--bind` that contains
  the engine socket is refused, because such a run could start work that outlives it.
- The output of the run is shown at its end, the last 200 lines (`--tail`). A missing
  end of line is added, so that the output cannot join a line of admit.

## How to read the result

**Read only the last line on stderr.** It is always there and nothing follows it:

```
admit: RESULT outcome=FINISHED slot=free token=83b0… container=cccc… command-exit=0
```

Not the first word: `FITS`, `RESERVED`, `ADMITTED`, `WAITING`, `LOST-REPLY`,
`RECOVERED`, `GIVEN-BACK`, `HINT` and the others are progress. Not the exit code alone:
a finished run returns the code of its command, which can be 75 too. Not any earlier
line: the command can print the same words. Only a client that was killed with SIGKILL,
`--help` and a crash of the program itself have no such line. Then use `recheck`.

| `outcome=` | Exit | `slot=` | Meaning |
| --- | --- | --- | --- |
| `FINISHED` | the command's own | `free` | the command ended, `command-exit=N` |
| `FINISHED`, `command-exit=unknown` | 85 | `free` | it ran and is gone, its exit code was never read |
| `RESULT-UNKNOWN` | 86 | `free` | a start was requested and the container is gone. **The command may have run.** Check its effects, do not just repeat it |
| `NOT-STARTED` | 83 | `free`, `unknown` | proven that the command did not run |
| `BUSY` | 75 | `unchanged` | another run holds the slot, or the record is in use right now |
| `BUSY` | 75 | `held` | answer of `status`: a run holds the slot |
| `BUSY` | 75 | `unknown` | the engine shows a container of this Project without a record here |
| `NO-CAPACITY` | 76 | `unchanged`, `free` | too little room, the line before it has the numbers |
| `MEASUREMENT-MISSING` | 77 | `unchanged`, `free` | a cgroup value cannot be read |
| `MEASUREMENT-INCONSISTENT` | 78 | `unchanged`, `free` | the values contradict each other |
| `UNLIMITED` | 79 | `unchanged`, `free` | this Box has no Memory limit |
| `UNCERTAIN` | 80 | `held` | not proven what happened, or the engine refused the removal. The text says what was sent. Use `recheck` |
| `UNCERTAIN` | 80 | `unknown` | the record no longer carries this run, or there is a container without a record |
| `ENGINE-UNAVAILABLE` | 81 | `free`, `unknown` | no answer before anything was requested |
| `RUNNING` | 82 | `held` | the time to follow is over, the work goes on |
| `STATE` | 84 | `held`, `unknown`, `unchanged` | damaged or contradicting record, unknown Container run id, no usable account home |
| `NOT-HOLDER` | 87 | `unchanged` | `withdraw` with a token that does not hold the slot. Nothing was done |
| `FREE` | 0 | `free` | `status` or `recheck` found no run |
| `FITS` | 0 | `unchanged` | `measure` only |
| `INTERRUPTED` | 128 + signal | `held`, `unchanged`, `unknown` | only the client ended |
| `USAGE` | 2 | `unchanged` | wrong arguments, nothing was read or sent |

`slot=` speaks about the record of this Project:

- `free`: this command gave it back, or found it free.
- `held`: a run holds it. `run` answers `BUSY` until it is resolved.
- `unchanged`: this command changed nothing in it.
- `unknown`: this client cannot say. It has released nothing that is not its own.

After the slot was reserved, a refusal has `free` instead of `unchanged`, or `unknown` when
the record no longer carries the run. `FINISHED`, `RESULT-UNKNOWN` and `NOT-STARTED` have
`unchanged` when another client gave the slot back a moment earlier.
`status` returns 0 for a free slot and 75 for a held one. `recheck` and `withdraw`
return 0 for `FINISHED` and `NOT-STARTED`, whatever the exit code of the work, and the
codes of the table for the rest.

`NOT-STARTED` needs a proof: the record shows that no start was ever allowed, or the
engine itself refused the start. The removal of a container is no such proof once the
start was allowed. The late start can have run and ended just before it.

A record that disappears or changes hands under a watching client is no end either. Its
answer is `UNCERTAIN slot=unknown`. This also happens when another client proved the end
and gave the slot back first, then the answer is in the RESULT line of that client.

## Capacity

Effective memory usage is `memory.current` minus `inactive_file`, `active_file` and
`slab_reclaimable`. Headroom is the Memory limit minus Effective memory usage. A run
fits when `demand + reserve <= headroom`, all in bytes, the reserve rounded up. An
exact fit is admitted, one byte more is refused.

The files are read before the reservation (again after every wait), before the first
question to the engine, after its answers right before `create` is recorded, and before
`start`. The steps to `creating` and to `starting` both rely on a sample. A sample counts for 1 s from the start of its
reading, for one immediate attempt to change the record. When that attempt meets another
client, or the reading itself was slow, the sample is dropped and everything is measured
again, until `--settle` is over. Too little room before `create` gives the slot back, and
the engine has seen no more than `info` and `ls`. The last step is: read, verify the identity of the container, read again, record
the start, send it. The write of the record to disk lies after the last check of the age,
so that write is not covered.

Each decision line ends with `pressure=not-measured swap=not-measured
later-growth=not-known`. A decision here is one look at a moment. It is not an
observation of the run: [trial 07](../trial-07/RESULTS.md) refuted sampling inside
PID 1, so there is no sampler here, and raw usage or CPU is not presented as pressure.

With 60 % Effective memory usage and a demand of 512 MiB:

| Memory limit | 10 % | 20 % | 30 % |
| --- | --- | --- | --- |
| 2 GiB | fits | refused | refused |
| 64 GiB | fits | fits | fits |

A share is strict on a small Box and generous on a large one. 20 % is only the
example from P0. No measurement here supports it as a final value.

**An estimate is not a limit.** A reservation takes no memory away from anything else.
Another process can use the reserve a second later, and the run can use more than its
`--demand`. On this topology the Inner engine does not enforce a limit per container
either (ADR 0020).

## The slot

`~/.local/state/boxa/admit-trial/<hash of the Project key>/slot.json`, separate from
the Jobs store. The home comes from the user database, so different `HOME` or
`XDG_STATE_HOME` values in a terminal and under T3 still meet at one record. Nothing in
the environment moves it. The test variables of Jobs that change the Project or the
Container run id are refused with `STATE`.

Each run has a random token, the Container run id, the ID of the engine and one
container. The token, the Project and the run id are in its labels. Its name is
`boxa-admit-<hash of the Project key>`, the same for every run. The engine accepts a
name once, so it also decides between callers that do not share a record. The loser does
not touch the container of the winner, answers `BUSY` and gives its own reservation back.

```
free → reserved → creating → created → starting → running → cleaning → free
          └──────────┴──────────┴─────────┴→ withdrawn → free
```

The launcher moves to `creating` or `starting` **before** it sends that request, and
only when the record still carries its token, the expected phase and the same
Container run id. `withdrawn` is a fence. No launcher can move such a run on. A phase
never goes back. A watching client that sees one go back ends with `UNCERTAIN`.

The record is checked against a closed list of phases with the fields of each, and the
fields must agree with each other. Anything else is `STATE` for every verb that reads the
record (all but `measure`), counts as held, leaves the file as it is and leads to no engine
call. For example:

- Withdrawn from `reserved`: no request was allowed, so there is no engine, ID, refusal,
  removal or exit code.
- A refused `create`: it is only on record while no container of the run is known, so no
  ID, removal or exit code.
- Withdrawn from `creating` without a refusal: the engine is known. An ID can have been
  found late, and a removal needs that ID.

Only the first one frees the slot without a question to the engine, and only without an ID.
This finds a contradiction, not a record that somebody rewrote into another consistent one.

**A refused `create` does not prove on its own that there is no container.** The refusal is
recorded, the run sends neither `start` nor a second `create`, and the run is withdrawn. Then
one look by its token decides, with the same identity rules as always:

- A verified empty listing: `NOT-STARTED slot=free`.
- The container of this run exists: it goes the way of a late `create`, verify, record the
  ID with the intent, one removal without force, look. The write of the ID drops the refusal,
  because it proved nothing. This is the only case in which a field of a record may disappear.
  The slot is free after the confirmed removal, not earlier.
- No answer, another engine, a mismatch or an unsupported state: `UNCERTAIN slot=held`. The
  token and the refusal stay on record, and a later `recheck` finishes it either way.

When another client has already recorded the ID, a later refusal of `create` is not recorded.
And when a client has an empty listing, but another one recorded an ID since, the empty
listing is too old and frees nothing.

After the refusal the launcher also lists the Project once. A container of another run there
means `BUSY`, and it is not touched. When that listing fails, the launcher says that another
container of this Project is possible.

| Phase | Holds the slot until |
| --- | --- |
| `reserved` | its launcher goes on, or `withdraw`. No engine is needed, nothing was sent |
| `creating`, also when withdrawn | the engine refused `create` and then shows no container of this run, or the container appeared and its removal is confirmed |
| `created` | the start, or `withdraw` and a confirmed removal |
| `starting` | the engine shows the end and confirms the removal, or `withdraw` and a confirmed removal |
| `running`, `cleaning` | the container ended and its removal is confirmed |

A confirmed removal means: the engine with the recorded ID answers that this full ID does not
exist. An ID never comes back. Never enough: the death of the launcher, a PID, a name, a
free lock, passed time, a new Container run id, a Job record, or a missing record.

### Identity

Every look compares the engine ID, the full ID, the name and the labels for Project,
token and generation with the record. The same look comes right before `start` and right
before the removal. When anything differs, nothing is started or removed, no output is
read, the slot stays held, and the text names what differs. A new Container run id of the
Box itself is only a note for `recheck`, but it stops a launcher.

What a look proves and the state of a container are two things. Only an empty listing from
the recorded engine means that the container does not exist. The known states are `created`,
`running`, `paused`, `restarting`, `removing`, `exited` and `dead`. Any other word in a row,
also `absent` or an empty one, is no usable answer: the slot stays held, the phase is not
moved to `running` or `cleaning`, no output is read, nothing is started or removed. A
later look with a known state goes on as usual.

Between that look and the request there is a short gap that no client can close.

### One removal

There is one way to remove, without force: verify, record the intent, send one request,
look. Only the client that wrote the intent sends it. After a lost reply every client
only watches, also a later `recheck`. The answer says when it was requested, that it is
not confirmed, and how to look by hand. A launcher that dies between the record and the
request looks the same as a lost reply.

If the engine definitely **refused** it, one client that starts later, `recheck` or
`withdraw`, may ask again, recorded first again. Every other client has nothing left to do
once the run has ended or has not started: it answers `UNCERTAIN slot=held` at once and
names the later `admit.py recheck` that finishes the cleanup. It does not wait for the end
of `--follow` or `--wait`. When the refusal came from a late start, the run is `RUNNING`, the
slot stays held and the client keeps following. After the end of that run it does the same
as above: it shows the output and the exit code, and leaves the removal to a later `recheck`.
A refusal that could not be recorded, because the lock was busy, counts as a lost reply.

### After a crash

First `status`, then `recheck`. The slot is held in all these cases.

| Launcher died in | `recheck` says | Way on |
| --- | --- | --- |
| `reserved` | no request was allowed yet | `withdraw`, then `NOT-STARTED` |
| `creating` | no answer to `create` yet, or the container exists and has not started | `withdraw`. It stays held until the container appears and is removed |
| `created` | the container exists and has not started | `withdraw`, then `NOT-STARTED` |
| `starting` | still may start, or `RUNNING`, or `FINISHED` | `recheck` later, or `withdraw`, then `RESULT-UNKNOWN` |
| `running` | `RUNNING`, or `FINISHED` and free | `recheck --wait` |
| `cleaning` | the removal is not confirmed or was refused, or `FINISHED` and free | `recheck`, or see below |
| `withdrawn` | finishes the withdrawal, also after a refused `create` whose look failed | `recheck` |

- `recheck` never gives up a run, so it is safe beside a live launcher. `withdraw`
  does, also for a healthy launcher that has not started yet. It acts only on the token
  it was given. It never stops a run.
- `withdraw` of a run in `starting` removes its container **without force**. If the
  start came first, the engine refuses the removal and the result is `RUNNING`.
- A `run` never does recovery on its own. After a crash it says `BUSY` until somebody
  runs `recheck`, even when the work has already ended.

To look by hand, read only:

```bash
docker container ls -a --no-trunc --filter label=boxa.admit.project=<hash> \
  --format '{{.ID}} {{.State}} {{.Label "boxa.admit.token"}}'
```

- **A removal without an answer.** Look by hand. If the container is still there and has
  ended, a person decides, for example `docker container rm <ID>` without `-f`. When it
  is gone, `recheck` frees the slot.
- **A `create` without an answer, and no container ever appears.** The trial cannot go
  on safely. Nothing here can prove that the request will not land later, not even a
  refused connection. The slot stays held, each `recheck` is bounded.
- **A foreign container or one without a record.** It blocks a `run` and is not touched.
- **Another engine ID**, for example after a wiped Inner store. Nothing is released
  automatically, and there is no built-in way out.
- **A damaged record.** Every verb answers `STATE`. The trial has no repair.

Deleting the record is not a way to recover. It loses the only link to the run. A `run`
without a record still finds a container of this Project in any state and answers `BUSY`.

## Time

Every phase has one deadline on the monotonic clock, and every sleep ends with it at the
latest: `--wait` for the slot (default 0) and for `recheck` and `withdraw` (10),
`--settle` (5) for the time before a start, after a lost reply and for giving up,
`--follow` (500).

- The lock covers one change of the record, never a reading or an engine call. A step
  that relies on a sample tries it once. Other steps retry for at most 0.5 s, less when
  the deadline is nearer, and then report it. `run --wait 0` is exactly one attempt.
- The deadline does not cut an engine call. One call has at most `--engine-timeout`
  (30 s) plus 1 s to end the client. A `run` passes several phases, each with its own
  deadline. A look is two calls. The last look begins at the
  deadline at the latest. If it finds the end of the work, seven more calls follow: exit
  code, output, look, removal, look. So with a slow engine a verb can end up to nine
  calls after its deadline. With an engine that does not answer it is one call.
- A request that was sent keeps its full time, because cutting it only adds a lost reply.
- No absolute end: reading the cgroup files and writing the record have no time limit. A
  read that does not return (a risk seen in trial 07) holds this client. If it holds a
  reservation, others get `BUSY`.

## What stays outside

- Ordinary commands, builds, browsers, language servers, Jobs, Compose services and
  other Inner containers. They neither ask nor get asked.
- Another process that uses the reserve during the run, and a wrong `--demand`.
- Other Projects and the whole host. Projects together can exceed the VM.
- **Supported is one account of the Box, the normal one.** Another account has another
  record. The engine still admits only one run, if both use the same engine. But a
  `recheck` of that account sees only a container of this Project without a record, and
  touches nothing. An account without a usable home gets `STATE`.
- A caller that talks to another engine with `DOCKER_HOST` and has another record.
- A run nobody ends. Issue 08 stops nothing, that is issue 09. A run that never ends
  holds the slot, and its owner has to end it.
- A human who starts, stops or removes the container by hand. The next look follows
  what the engine says.

## Tests

`run.sh [CASE...]` starts one offline container `memp0-08-*` with `--rm`, without a
Docker CLI and socket. `docker` in it is `fake_docker.py`, which separates the effect
of a request from its reply and refuses a name that is taken. The test lands late effects
itself. Clients and started work are real processes. They start through
`admit_under_test.py`, which replaces the account home, the cgroup directory and the
refusal of the test identity, and nothing else. Never start `admit_test.py` in the shell
of the Box. `run.sh` asks for a count of two CPUs (`--cpus 2`) only if the engine has a CPU
quota. The one of this Box reports none, so the option was left out. No CPU IDs are used.

Cases compare the complete list of engine calls of their clients and the RESULT line of
every client. Repeated identical looks of one polling loop count as one. Clients whose
calls are not the subject of a case are not compared, but in every case all calls are
checked for forbidden verbs, force, a second start of one container and the unrelated
service, and the Jobs store must stay unchanged.

| Criterion | Cases in `admit_test.py` that exercise it |
| --- | --- |
| 1 Capacity | `capacity_*` (2), `bad_readings_are_distinct`, `live_reading_in_this_container`, `a_slow_reading_is_not_used`, `limit_*` (5), `budget_*` (2) |
| 2 Reservation | `race_*` (2), `two_records_still_meet_at_the_engine`, `different_home_and_xdg_meet_at_one_record`, `callers_without_a_usable_identity_are_refused`, `another_project_proceeds`, `terminal_and_agent_shell_share_the_decision`, `waiting_has_one_deadline`, `contended_record_is_answered_promptly`, `refused_arguments`, `stale_generation_and_unknown_run_id`, `changed_target_*` (2) |
| 3 Lost replies and crashes | `killed_*` (3), `worker_outlives_its_launcher`, `interrupted_client_keeps_the_slot`, `follow_time_ends_before_the_work`, `lost_*` (5), `unresolved_create_holds_the_slot`, `withdrawal_beats_a_late_start`, `start_that_ran_and_ended_before_the_removal`, `late_start_beats_the_withdrawal`, `cleanup_in_progress`, `concurrent_clients_send_one_removal`, `refused_removal_*` (3), `refusal_ends_the_look_of_every_watcher`, `refused_create_*` (5), `an_old_empty_look_does_not_free_a_container_seen_since`, `unsupported_state_*` (2), `state_words_are_not_outcomes_of_the_look` |
| 4 Races, old records, engine | the above, `old_holder_*` (3), `record_shapes`, `unusable_record_is_answered_without_the_engine`, `contradicting_record_frees_nothing`, `impossible_change_of_the_record_ends_the_look`, `an_old_look_is_judged_by_the_record_of_now`, `withdraw_acts_only_on_its_own_token`, `deleted_record_while_a_start_is_pending`, `absence_from_another_engine_is_no_proof`, `engine_*` (2), `refused_requests_give_the_slot_back`, `normal_end_permits_the_next_run` |
| 5 Documentation | this file, `the_last_line_is_the_result_whatever_the_command_prints` |

### First version, `324b26a`

| Run | Result | Wall |
| --- | --- | --- |
| 1, all | 33 of 36 | 17.6 s |
| 2, all, after the changes below | 36 of 37 | 20.4 s |
| 3, only `interrupted_client_keeps_the_slot` | 1 of 1 | 0.9 s |
| Later independent run by Codex, all | 37 of 37 | 16.79 s |

- First failure, verbatim: ``AssertionError: 'no answer to `container create`' is
  missing in``. The program prints `docker container create`. The other two failures
  of run 1 were the same wrong text in the test.
- Changed before run 2: the three texts, a doubled full stop in one message, a failed
  write of the record is reported as `STATE`, and a container that has not started and
  has no record now blocks a new run.
- Failure of run 2: the test sent its signal before the client had looked at the
  engine for the first time, so one expected call was missing. The test now waits.
- Codex also ran three sets of its own reproductions, 3.26, 4.52 and 4.11 s. With its
  full run that is 28.68 s in four offline containers, against the fake engine only. The
  37 green cases did not cover the faults it found: a possibly executed command
  reported as `NOT-STARTED`, `FINISHED` after a lost record, a start and a removal without
  a check of the target, repeated removals, a stale sample after a wait for the lock,
  waits past the deadline, a crash or a loop on a damaged record, two runs from two
  records, and a slot given back during an unresolved `create`.

### Second version, `be2e532`

| Run | Result | Wall |
| --- | --- | --- |
| 4, all | 55 of 55 | 26.1 s |
| Later independent run by Codex, all | 55 of 55 | 26.10 s |

No case failed, so there is no first failure to quote and no corrective run. The 55 cases
were written together with the new rules, by the same agent. They reproduce the scenarios
of the review, but they are not an independent check.

Codex also ran two sets of its own reproductions, 3.85 and 6.42 s, together 36.37 s in
three offline containers. The 55 green cases did not cover what it found: a `create` on a
reading from before slow engine answers or a wait for the lock, a contradicting record that
freed the slot without a question, the state text of a row read as an outcome of the look,
and a client that kept looking for up to 500 s after a refused removal.

### Third version, `1b1e069`, after the second review

| Run | Result | Wall |
| --- | --- | --- |
| 5, all | 66 of 66 | 30.9 s |
| Later independent run by Codex, 16 selected cases | 16 of 16 | 8.39 s |

No case failed, so there was no corrective run. 11 cases are new, and
`refused_removal_waits_for_a_later_recheck` became `refused_removal_ends_the_look_at_once`.
They were written together with the change, by the same agent, and were not run against
`be2e532`. That the old version fails in these situations is known from the reproductions
of the review. The end of the watch after a refusal is shown by counting engine calls under
the default `--follow` and `--wait 300`, not by waiting.

Codex also ran three sets of its own reproductions, 7.16, 2.77 and 0.98 s. With the 16
cases that is 19.30 s in four offline containers. They confirmed the fixes of the second review and found one more
fault: after a refused `create` the launcher freed the slot although the fake engine had made
the container, so the only link to it was lost.

### This version, after the confirmation

| Run | Result | Wall |
| --- | --- | --- |
| 6, only the 20 cases below | 20 of 20 | 12.3 s |
| Later independent run by Codex on `fdea9ac`, 7 scenarios | 7 of 7 | 9.24 s |

**The whole suite was not repeated, on purpose.** The other 51 of now 71 cases last ran on
`1b1e069`, before this change.

- New (5): `refused_create_removes_its_own_container`,
  `refused_create_is_cleaned_up_by_a_later_recheck`,
  `refused_create_without_proof_keeps_the_record`,
  `refused_create_without_a_container_needs_one_verified_look`,
  `an_old_empty_look_does_not_free_a_container_seen_since`.
- Changed (3): `refused_requests_give_the_slot_back` and `two_records_still_meet_at_the_engine`
  now expect the look by the token, `record_shapes` checks the one allowed change.
- Unchanged (12): `refused_create_beside_a_container_another_client_saw`,
  `killed_before_any_request`, `killed_during_create`, `lost_create_reply_found_in_time`,
  `unresolved_create_holds_the_slot`, `old_holder_with_a_late_create`,
  `old_holder_with_a_late_release`, `refused_removal_of_a_run_that_never_started`,
  `engine_unavailable_or_silent`, `contradicting_record_frees_nothing`,
  `impossible_change_of_the_record_ends_the_look`, `an_old_look_is_judged_by_the_record_of_now`.

No case failed, so there is no first failure to quote. The new cases were written together
with the change, by the same agent, and were not run against `1b1e069`. That it fails there is
known from the reproductions of the review.

Codex confirmed the change on `fdea9ac` in one offline container, 9.24 s with setup and the
check of the cleanup, six scenarios of its own and the repository case
`an_old_empty_look_does_not_free_a_container_seen_since`: the container made in spite of the
error answer is removed once and the next run passes, also when a second client only saw it
first. A recorded ID with a lost `rm` reply holds the slot without a second `rm`. Failed
listings keep the link and a later `recheck` cleans up. Beside a live run of another client,
a failed look by the own token gives `UNCERTAIN slot=held` and a failed Project listing with
a working own look gives `NOT-STARTED slot=free` with the warning, and the other client is
not touched in either order. Its scenarios and the 20 cases of run 6 overlap.

**No run has all 71 cases green on one commit.** 66 of 66 ran on `1b1e069`, then 20 targeted
cases and these seven scenarios on `fdea9ac`.

The live reading of run 5 came from the cgroup files visible inside the test container. They
show the limit of the outer Box: limit 10902528000, raw 1283600384, deductible
956616264, effective 326984120.

## Not proven

All evidence above is synthetic. After the confirmation on `fdea9ac` the five criteria of
the issue count as met for this isolated prototype against the fake engine, and for nothing
more. That is no approval to install or ship it.

- Anything on a real engine: that a taken name is refused also for two requests at the
  same moment, that `rm` without force and a late `start` exclude each other, the wording
  `Error response from daemon` that tells a refusal from a lost reply, the state after a
  refused start, the states of `container ls` and that no other word appears there, a restart of the engine or of the Box,
  real timing.
- An error answer to `create` together with an existing container. This comes from the
  scenario of this prototype and its fake engine. Nothing here claims that a particular
  version of Docker behaves so. That is a point for H7, which was not run.
- That a refused `create` cannot make its container even later, after the verified empty
  look. The slot is free then. By the rules for a container without a record, the next `run`
  would answer `BUSY slot=unknown` and touch nothing.
- That a client ends within the limit of a T3 shell call. `--follow` and `--wait` do not
  include the last engine calls, and no total time was measured against that limit.
- Real T3. The agent entry is a shell without a terminal, the interruption is a
  signal to the client or its process group.
- Behaviour under real memory pressure, when `docker` itself hardly runs.
- That any reserve is enough for a real workload.
- macOS, native Linux and the real image with the user `node`. The tests run as user
  65534 with a replaced account home.
