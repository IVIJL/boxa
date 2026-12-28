# Results of the issue 08 trial

2026-12-28 · [Issue 08](../issues/08-admit-one-owned-run.md) · [P0](../P0.md) · [Lock lifetime](../evidence-wsl.md#lock-lifetime) · [H7](../host-checks.md)

A prototype under `.scratch/`. Nothing is installed or shipped, and no existing
command, Job, service or T3 file uses it. It was tested **only against a fake
engine**. It has never made a container on a real one.

## Decision

| Question | Answer |
| --- | --- |
| Can one Project admit only one explicitly requested heavy run, also after its launcher dies? | Yes, against the fake engine. The slot is a record on disk bound to one Inner container. Neither a dead launcher nor a free lock frees it. |
| Can a lost reply lead to a second run? | Not in the tested cases. `create` and `start` are separate, each is recorded before it is sent and never sent twice. |
| Does it protect the memory? | No. It estimates free room at the start and keeps a second *cooperating* run out. The only enforced limit is the Memory limit of the Box. |
| Ready to ship? | No. The rules rest on how Docker answers, and that needs the real engine (H7) first. |

## Use

Run it inside the Box. The image must exist locally, nothing is pulled. The same
command works in a terminal and in the shell tool of an agent, also under T3.

```bash
A=.scratch/memory-pressure-livelock/trial-08/admit.py
$A measure --demand 3G                      # compare only, reserves nothing
$A run --demand 3G --image golang:1.22 --bind "$PWD:/src" --workdir /src -- go test ./...
$A status                                   # the record, no engine call
$A recheck --wait 500                       # ask the engine, wait at most 500 s
$A withdraw --token <at least 12 characters> # give up a run that has not started
```

- `--demand` is your estimate of the peak. `--reserve-percent` is the share of the
  Memory limit that must stay free, 20 by default.
- `run` answers busy at once. `--wait S` gives one common deadline for the slot and
  the capacity, and measures again after each wait.
- `run` follows the work for 500 s (`--follow`), below the 600 s limit of an agent's
  shell call. After that the work goes on and `recheck` waits for it.
- The container has no network unless you pass `--network`. A `--bind` that contains
  the engine socket is refused, because such a run could start work that outlives it.
- The output of the run is shown at its end, the last 200 lines (`--tail`).

The first word after `admit:` on stderr decides. A finished run returns the exit
code of its own command, which can be the same number.

| Outcome | Exit | Slot | Example |
| --- | --- | --- | --- |
| `ADMITTED`, later `FINISHED exit code N` | N | free | `FINISHED exit code 0, the Inner container ended and was removed` |
| `FINISHED exit code unknown` | 85 | free | the container is gone and its exit code was never read |
| `BUSY` | 75 | unchanged | `BUSY the slot of this Project is held by run 83b0… in phase running, Inner container cccc…` |
| `NO-CAPACITY` | 76 | given back | `NO-CAPACITY before-start: limit=… raw=… deductible=… effective=… headroom=… demand=… reserve=… (20%) missing=…` |
| `MEASUREMENT-MISSING` | 77 | given back | `memory.stat has no slab_reclaimable` |
| `MEASUREMENT-INCONSISTENT` | 78 | given back | `deductible cache … is above raw usage …` |
| `UNLIMITED` | 79 | given back | `this Box has no Memory limit, there is nothing to compare with` |
| `UNCERTAIN` | 80 | **held** | reason, then the commands `recheck` and `withdraw` with the token |
| `ENGINE-UNAVAILABLE` | 81 | given back | `nothing was requested: no answer to docker container ls in 30 s` |
| `RUNNING` | 82 | **held** | the time to follow is over, the work goes on |
| `NOT-STARTED` | 83 | given back | the engine refused, or the run was withdrawn |
| `STATE` | 84 | unchanged | lock not free in 5 s, damaged record, unknown Container run id |
| `INTERRUPTED` | 128 + signal | as recorded | only the client ended |

`status` returns 0 for a free slot and 75 for a held one. `recheck` and `withdraw`
return 0 when the run no longer holds the slot, whatever the exit code of the work.
Wrong arguments end with 2 before anything is read or sent.

## Capacity

Effective memory usage is `memory.current` minus `inactive_file`, `active_file` and
`slab_reclaimable`. Headroom is the Memory limit minus Effective memory usage. A run
fits when `demand + reserve <= headroom`, all in bytes, the reserve rounded up. An
exact fit is admitted, one byte more is refused.

The files are read again at each of three points: before the reservation (so after
every wait), after it before anything is sent to the engine, and right before
`start`. A refusal at the last point removes the container that never started.

With 60 % Effective memory usage and a demand of 512 MiB:

| Memory limit | 10 % | 20 % | 30 % |
| --- | --- | --- | --- |
| 2 GiB | fits | refused | refused |
| 64 GiB | fits | fits | fits |

A share is strict on a small Box and generous on a large one. 20 % is only the
example from P0. No measurement here supports it as a final value.

**An estimate is not a limit.** The check says how much room there was at one moment.
A reservation takes no memory away from anything else. Another process can use the
reserve a second later, and the run can use more than its `--demand`. On this
topology the Inner engine does not enforce a limit per container either (ADR 0020).

## The slot

`~/.local/state/boxa/admit-trial/<hash of the Project key>/slot.json`, separate from
the Jobs store. The home comes from the user database, so different `HOME` or
`XDG_STATE_HOME` values in a terminal and under T3 still meet at one record.

Each run has a random token, the Container run id, the ID of the engine and one
container with the token in its name and labels. A short lock with a 5 s limit
protects single state changes only. Every write and every release compares the token
under it.

```
free → reserved → creating → created → starting → running → cleaning → free
          └──────────┴──────────┴─────────┴→ withdrawn → free
```

The launcher moves to `creating` or `starting` **before** it sends that request, and
only when the record still carries its token, the expected phase and the same
Container run id. `withdrawn` is a fence. No launcher can move such a run on.

What frees the slot:

- The engine shows the container ended, and after its removal answers that this full
  ID does not exist.
- The engine answers that a known full ID does not exist. An ID never comes back.
- The run was withdrawn, and either no request was ever allowed, or its container
  that never started is confirmed removed, or no container has an ID on record. In
  that last case nothing can send a start any more, so a late `create` leaves only a
  container that never runs. The next `run` names it, `recheck` removes it.

An answer that nothing exists counts only when the ID of the engine matches the
recorded one. Never enough on its own: the death of the launcher, a PID, a name, a
free lock, passed time, a new Container run id, a Job record, or a missing record.

### After a crash

First `status`, then `recheck`. The last column is for a held slot.

| Launcher died in | Slot | `recheck` says | Way on |
| --- | --- | --- | --- |
| `reserved` | held | no request was allowed yet | `withdraw`, needs no engine |
| `creating` | held | the engine does not know a container yet, or it exists and has not started | `withdraw` |
| `created` | held | the container exists and has not started | `withdraw` |
| `starting` | held | still may start, or `RUNNING`, or `FINISHED` | `recheck` later, or `withdraw` |
| `running` | held | `RUNNING`, or `FINISHED` and free | `recheck --wait` |
| `cleaning` | held | removal in progress, or `FINISHED` and free | `recheck` |
| `withdrawn` | held | finishes the withdrawal | `recheck` |

- `recheck` never gives up a run, so it is safe beside a live launcher. `withdraw`
  does, and also takes the slot from a healthy launcher that has not started yet.
- `withdraw` of a run in `starting` removes its container **without force**. The
  engine decides the race. If the start came first, it refuses the removal and the
  result is `RUNNING`. If the removal came first, a late start finds no container.
- A `run` never does recovery on its own. After a crash it says `BUSY` until somebody
  runs `recheck`, even when the work has already ended.

To check by hand, read only:

```bash
docker container ls -a --no-trunc --filter label=boxa.admit.project=<hash> \
  --format '{{.ID}} {{.State}} {{.Label "boxa.admit.token"}}'
```

**Do not delete the record to get out of trouble.** A `run` without a record still
finds a container of this Project that runs, or one it does not know that has not
started, and answers `BUSY`. For a damaged record make sure no launcher works, let
running containers of the list end, remove the others with `docker container rm <ID>`
without `-f`, and only when the list is empty move the file aside.

## What stays outside

- Ordinary commands, builds, browsers, language servers, Jobs, Compose services and
  other Inner containers. They neither ask nor get asked.
- Another process that uses the reserve during the run, and a wrong `--demand`.
- Other Projects and the whole host. Projects together can exceed the VM.
- Another user inside the Box has another record. The list by label then still
  catches a run, but not two starts at the same moment.
- A run nobody ends. Issue 08 stops nothing, that is issue 09. A run that never ends
  holds the slot, and its owner has to end it.
- A human who starts, stops or removes the container by hand. The next look follows
  what the engine says.
- Reading the cgroup files has no time limit. A read that does not return (seen as a
  risk in [trial 07](../trial-07/RESULTS.md)) holds this client. Others get `BUSY`.

## Tests

`run.sh [CASE...]` starts one offline container `memp0-08-*` with `--rm`, without a
Docker CLI and socket. `docker` in it is `fake_docker.py`, which separates the effect
of a request from its reply. The test lands late effects itself. Clients and started
work are real processes. Never start `admit_test.py` in the shell of the Box.

Cases compare the complete list of engine calls of their clients. Repeated identical
looks of one polling loop count as one. Clients whose calls are not the subject of a
case are not compared, but in every case all calls are checked for forbidden verbs,
force, and the unrelated service, and the Jobs store must stay unchanged.

| Criterion | Cases in `admit_test.py` |
| --- | --- |
| 1 Capacity | `capacity_boundary_10_20_30_percent`, `capacity_at_the_command_line`, `bad_readings_are_distinct`, `live_reading_in_this_container`, `limit_drops_while_waiting`, `limit_changes_during_setup` |
| 2 Reservation | `race_of_two_clients_1` and `_2`, `another_project_proceeds`, `terminal_and_agent_shell_share_the_decision`, `waiting_has_one_deadline`, `lock_is_bounded_and_proves_nothing`, `refused_arguments`, `stale_generation_and_unknown_run_id` |
| 3 Lost replies and crashes | `killed_*` (3), `worker_outlives_its_launcher`, `interrupted_client_keeps_the_slot`, `follow_time_ends_before_the_work`, `lost_*` (4), `withdrawal_beats_a_late_start`, `late_start_beats_the_withdrawal`, `cleanup_in_progress` |
| 4 Races, old records, engine | the above, `old_holder_*` (3), `damaged_or_deleted_record`, `deleted_record_while_a_start_is_pending`, `absence_from_another_engine_is_no_proof`, `engine_unavailable_or_silent`, `engine_goes_silent_while_the_work_runs`, `refused_requests_give_the_slot_back`, `normal_end_permits_the_next_run` |
| 5 Documentation | this file |

| Run | Result | Wall |
| --- | --- | --- |
| 1, all | 33 of 36 | 17.6 s |
| 2, all, after the changes below | 36 of 37 | 20.4 s |
| 3, only `interrupted_client_keeps_the_slot` | 1 of 1 | 0.9 s |

Total 38.9 s of 720 s. **No single run has all 37 cases green.** Between runs 2 and 3
only that test changed.

- First failure, verbatim: ``AssertionError: 'no answer to `container create`' is
  missing in``. The program prints `docker container create`. The other two failures
  of run 1 were the same wrong text in the test.
- Changed before run 2: the three texts, a doubled full stop in one message, a failed
  write of the record is reported as `STATE`, and a container that has not started and
  has no record now blocks a new run. The last one closes a gap found in a read-through:
  after a deleted record a pending start could have overlapped with the next run.
- Failure of run 2: the test sent its signal before the client had looked at the
  engine for the first time, so one expected call was missing. The test now waits.

The live reading came from the cgroup files visible inside the test container. They
show the limit of the outer Box: limit 10902528000, raw 1154473984, deductible
818710912, effective 335763072.

## Not proven

- Anything on a real engine: that `rm` without force and a late `start` exclude each
  other, the wording `Error response from daemon`, the states of `container ls`, the
  behaviour after a restart of the engine or of the Box, real timing.
- Real T3. The agent entry is a shell without a terminal, the interruption is a
  signal to the client or its process group.
- Behaviour under real memory pressure, when `docker` itself hardly runs.
- That any reserve is enough for a real workload.
- macOS, native Linux and the real image with the user `node`.
