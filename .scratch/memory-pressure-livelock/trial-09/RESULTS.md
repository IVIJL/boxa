# Results of the issue 09 trial

2026-12-28 · [Issue 09](../issues/09-cancel-only-enrolled-work.md) · [P0](../P0.md) · [Trial 08](../trial-08/RESULTS.md) · [H7](../host-checks.md)

A prototype under `.scratch/`. Nothing is installed or shipped, and no existing
command, Job, service or T3 file uses it. It was tested **only against a fake
engine**. It has never stopped a container on a real one.

## Decision

| Question | Answer |
| --- | --- |
| Can one enrolled run be stopped under a contract agreed before its start, and nothing else? | Yes, against the fake engine. The only trigger is that the agreed maximum runtime of this run has passed. The only target is its own container, verified right before each request. |
| Can memory pressure, high CPU, a lost sample, an ended launcher or an interrupted client stop work? | Not in the tested cases, and there is no path for it in the program. One function decides, and it gets the contract, the bound start and the clock. |
| Can an uncertain answer lead to a second or a harder stop? | Not in the tested cases. Each stage is recorded before it is sent and is sent at most once per run, by anybody. Without an answer nothing more is sent. |
| Is the deadline enforced when nobody looks? | **No.** There is no permanent watcher. Only a client that is running can act: the launcher during `--follow`, or a later `enrolled.py recheck`. |
| Does it protect the memory or the machine? | No. A deadline says nothing about memory. The warning only warns. The only enforced limit is the Memory limit of the Box. |
| Ready to ship? | No. The rules rest on how Docker answers, and that needs the real engine (H7) first. |

## Use

It is the admission of trial 08 plus a contract. Everything in its
[RESULTS.md](../trial-08/RESULTS.md) about the slot, the capacity, the identity and the
time limits of single calls holds here too. Run it inside the Box, as its normal account.

```bash
E=.scratch/memory-pressure-livelock/trial-09/enrolled.py
$E run --demand 3G --image golang:1.22 --bind "$PWD:/src" --workdir /src \
   --max-runtime 1200 --grace 30 --after-grace kill -- go test ./...
$E status                # the slot, the contract and the last decision, no engine call
$E recheck --wait 500    # ask the engine, follow the contract
$E withdraw --token <at least 12 characters>   # as in 08, never stops a run
```

- `--max-runtime`, `--grace` and `--after-grace kill|leave` are required and have no
  defaults. Without one of them the answer is `USAGE`. They are whole seconds, at least 1,
  at most 7 days and 1 hour.
- **Enroll only disposable work.** Whoever adds these options agrees that the run may be
  ended in the middle. A running agent, a shared stack or a Compose service does not belong here.
- A run of `trial-08/admit.py` has no contract. `enrolled.py recheck` treats it as 08 does
  and never stops it.
- For an enrolled run use `enrolled.py recheck`. `admit.py recheck` still works on it, but
  it does not know the contract: it stops nothing, and it calls a cancelled run `FINISHED`.
- `measure` of 08 is there too, unchanged.

## The contract and the only trigger

The contract is stored right before `create` is allowed. If that write fails, the run ends as
`NOT-STARTED`. The engine ID, the full container ID and its time of creation are added
before the start, and the container must show at that moment that it never started.

The only trigger: `now - mark >= max-runtime` for the bound start of this run. At exactly the
agreed time it acts, one step of the clock earlier it does not. `decide` is the only
function that can say so. The memory reading has no way to reach it and comes after it in
each look. CPU and PSI are not read at all.

| Situation | What happens |
| --- | --- |
| The agreed runtime of the bound start has passed | one graceful stop, then what `--after-grace` allows |
| The reserve is in use, raw usage at the limit, pressure or CPU high | one warning, new heavy runs are refused by the admission |
| A cgroup value is missing, contradicts itself or there is no limit | one warning |
| The engine does not answer, before or after the deadline | `UNCERTAIN`, nothing is sent, because nothing can be verified |
| The launcher is dead, its PID belongs to another process | the run goes on. A later `recheck` follows the contract |
| T3 or a person interrupts the client | only the client ends |
| The start is not bound, or stale | one warning, this trial never stops the run in that state |
| The container was started a second time | one warning. That is another run, the contract does not cover it |
| The container is paused, has another label, name or creation, or another engine answers | nothing is sent |

## Time

Runtime counts from a mark on the monotonic clock. The mark is taken when the launcher sees
the work running for the first time, after that answer has arrived. So it is later than
the real start and the run is not stopped early. The mark is stored with the boot ID of the
kernel, because the number means nothing after a reboot. It is stale, and nothing is stopped, when
the boot ID or the Container run id differs or the mark lies in the future.

Not runtime: `--wait` for the slot or the capacity, the setup, the time after a lost answer
to `start`, `--follow`, `recheck --wait` and the limit of a single engine call. None of them
moves the mark. A suspended machine does not count either, the clock stands still then.

`--follow` (500 s) can end before the deadline. The client then says `RUNNING slot=held` and
stops nothing. **From then on nobody enforces the deadline** until somebody runs `recheck`.
That one acts when it finds the deadline passed. So a run can go on far beyond its time.

## Identity

| What | How |
| --- | --- |
| The run | random token, in the slot record, the contract and a label |
| The container | full ID, engine ID, name and the three labels of 08, and `.Created` |
| One start of it | `.State.StartedAt`. A second start of the same ID gives another value |
| This Box | Container run id and boot ID |

Only the launcher that sent the `start` binds it, also when the answer was lost and
the start turned out to have worked. No later client adopts a start. When the launcher dies
between the two, the runtime is not known, the run is never stopped by this trial, and it holds the
slot until it ends by itself.

Right before each request, the first and the harder one:

1. The look of 08 by full ID says that it is this container and `running`.
2. A fresh `inspect` shows the same ID, creation and start as the contract.
3. Under the lock of the slot: the slot and the contract carry the same token, generation,
   engine and ID, the trigger still holds on the clock read now, and this stage has no entry.
   The intent is written.
4. One request is sent.

Between 1 and 4 there is a short gap that no client can close. When the work ends in it, the
engine refuses the request and the result is `FINISHED`.

## The two stages

1. **Graceful:** `docker container kill --signal TERM <full ID>`. Not `docker stop`, because
   that sends KILL by itself. The container is created with `--init`, so that TERM reaches the
   command and is not ignored by PID 1. That is the only difference to the `create` of 08.
2. **Forced:** `docker container kill --signal KILL <full ID>`, only with
   `--after-grace kill`, only after TERM was accepted and the grace, counted from that answer, is over.

| Answer | What follows |
| --- | --- |
| TERM accepted, the run ends in the grace | the cleanup of 08, `CANCELLED` |
| TERM accepted and ignored, `leave` | nothing. `RUNNING slot=held` at once, a person decides |
| TERM accepted and ignored, `kill` | everything is verified again, then one KILL |
| No answer to TERM or KILL | control is lost. `UNCERTAIN slot=held`. Never repeated, nothing harder, also with `kill` |
| The engine refuses, the run has ended | the request had no effect, `FINISHED` |
| The engine refuses, the run goes on | `RUNNING slot=held`, final. Not asked again, nothing harder |

Two clients at the same deadline end with one request: the one that wrote the intent sends it,
the other watches. An intent without an answer counts as an unanswered request for
everybody, also when the client died before it sent anything. When the intent cannot be written,
nothing is sent (`NOT-SENT`), and a later look may try again.

`--after-grace leave` is final for later clients too: `recheck --wait 500` answers at once and
does not wait for the end.

The program signals no PID. The only process it ever ends is its own `docker` client that
did not answer in time, as in 08. It never calls `docker stop` or a forced removal.

## What a person and an agent see

Read only the last line on stderr, as in 08. The words and codes are those of 08, and one more:

| `outcome=` | Exit | `slot=` | Meaning |
| --- | --- | --- | --- |
| `CANCELLED` | 88 | `free`, `unchanged` | the run ended, its removal is confirmed, and a stop of this contract may have caused it |

`recheck` returns 88 for it too. `RUNNING`, `UNCERTAIN` and `CANCELLED` have two more fields once a
stop was requested: `stop=graceful|forced` and `stop-reply=accepted|unanswered|refused`.

```
admit: RESULT outcome=CANCELLED slot=free token=83b0… container=cccc… stop=graceful stop-reply=accepted command-exit=143
```

`CANCELLED` does not prove that the stop ended the work. It cannot be told from here whether the command had
finished by itself. When every request was refused, or there was none, the result is `FINISHED`.

| What happened | Last line | Is the run stopped? |
| --- | --- | --- |
| `--max-runtime 1200`, after 1200 s the tests still run | `CANCELLED slot=free stop=graceful` | yes |
| The same, the tests ignore TERM, `kill`, 30 s later | `CANCELLED slot=free stop=forced command-exit=137` | yes |
| The same, `leave` | `RUNNING slot=held stop=graceful stop-reply=accepted` | asked, it goes on |
| The Project is full after 300 s, raw usage at the limit | none yet, one line `WARNING the reserve of this Project is in use` | no, also when this run is the cause |
| Another agent wants a heavy run meanwhile | `BUSY`, or `NO-CAPACITY` when the slot is free | no |
| The memory is free again | none, one line `CALM` | no |
| T3 cuts the tool call | `INTERRUPTED slot=held` | no |
| After 500 s of `--follow`, deadline at 1200 s | `RUNNING slot=held` | no, and nobody watches the deadline |
| Docker hangs at the deadline | `UNCERTAIN slot=held` | no |

The warning speaks about the whole Project. It cannot say which process uses the memory (ADR 0020), so
it is not evidence against this run. It is printed when it begins and once when it is over. There
is no timer, no count of samples and no louder second level, because
[trial 07](../trial-07/RESULTS.md) refuted those.

## The file

`enrolled.json` lies beside the slot record, mode 0600, and is written in one step under the lock of the
slot. The slot record keeps its shape of 08. The file is contract and diagnostic in one:

- the latest enrolled run: token, hash of the Project, Container run id, engine ID, container ID, creation,
  contract, bound start, at most one graceful and one forced entry, outcome with exit code
- `lastDecision`: of the runs before it, only the last one that had a stop decision

A client that still watches a run that moved to `lastDecision` stops nothing and ends as `UNCERTAIN slot=unknown`
at its next look. If its `--wait` is over before that look, it still says `RUNNING slot=held` from the old one,
which follows from the code of 08 and was not tested.

An entry has the reason (`deadline`), the time, the clock, the boot ID, the runtime, the answer and
for a refusal the first 200 characters of the text of the engine, with container IDs cut to 12 characters.
It is written **before** the request. The command, image, binds, working directory, environment, prompt
and output are never in it. The largest possible content has about 3 KB, and 4 KiB is refused.

Every read and write checks a closed shape, and that the fields agree with each other. A file that does
not fit is `STATE` for every verb except `measure`: nothing is sent, nothing is removed, the slot stays as it is.
There is no repair. When an answer cannot be written after the request, the client says
`NOT-RECORDED` with the true answer and tries again at each look. For all others it is unanswered until then.
If the same fault also blocks the slot record while the run ends, the last line is
`STATE slot=unknown` without the `stop` fields, and the lines before it say what was sent.

## After a dead launcher

The slot, the contract, the bound start, the decisions and the run itself survive. First
`status`, then `recheck`.

| Launcher died | `recheck` |
| --- | --- |
| before the start was sent | as in 08, `withdraw` gives it up |
| after the start, before it was bound | warns, never stops. Frees the slot when the run has ended |
| later, before the deadline | follows the contract from then on |
| between the intent and the request, or before the answer | `UNCERTAIN`. Never sends that stage again |
| in the grace | sends the KILL if the contract allows it and the grace is over |
| in the cleanup | as in 08 |

After an engine that was gone comes back, `recheck` verifies the run, cleans up one that has ended and
frees the slot. The next run is admitted then. It never repeats a stop.

## Limits of recovery inside the same cgroup

The client, `docker`, the Inner engine and the run share one Memory limit. When the Project stalls, they stall
together:

- The client may not get to run at the deadline, `docker` may not start, the engine may not answer. The
  result is late or `UNCERTAIN`. The run goes on.
- A read of a cgroup file that never returns holds the client, as in 08. The contract is judged first in
  each look, but the next look never comes. Then nobody enforces the deadline.
- A stop frees memory only if this run used it. If something else fills the Project, the stop does not help.
- KILL cannot help a process that is stuck in the kernel.

So this is a time limit for one disposable run, made with best effort. It is no way out of a livelock.
The way out from outside is `boxa stop`, which a person decides.

## What stays outside

- Everything that is not enrolled: agents, terminals, language servers, builds, Jobs, Compose services, other Inner
  containers and other Projects. They get a warning at most.
- Jobs. No Job can be enrolled here, and no Job record is read. Work that an enrolled container starts
  elsewhere, for example with `--network` in a service, is not part of the run.
- Deadlines for a single task by pressure or a memory budget. That needs evidence about one run,
  which this topology does not give.
- The host, the outer Container and T3. Nothing here stops or restarts them.

## Tests

`run.sh [CASE...]` starts one offline container `memp0-09-*` with `--rm`, without a Docker CLI and socket, as in
08. `docker` in it is `fake_docker.py`, the fake of 08 plus `kill`, times of creation and start, and work
that ends on a signal or ignores it. Signals are files, the fake signals no process. The harness of 08 is imported.
`enrolled_under_test.py` replaces what the one of 08 replaces, and the contract clock and the boot ID. Never start the
tests in the shell of the Box.

Every case names the complete list of stop requests that the engine may get, and it is compared at the end
together with an unrelated Compose service and the Jobs store. Most clients have their whole list of engine
calls compared.

| Criterion | Cases in `enrolled_test.py` that exercise it |
| --- | --- |
| 1 Contract | `the_decision_uses_only_contract_start_and_clock`, `valid_cancellation_and_the_next_run`, `one_step_before_the_deadline_nothing_happens`, `work_that_ends_*` (2), `waiting_*` (2), `after_the_follow_time_only_a_later_recheck_acts`, `the_contract_has_no_defaults`, `plain_run_of_08_is_never_stopped`, `pressure_warns_once_and_refuses_new_work`, `unusable_reading_warns_and_stops_nothing` |
| 2 Target and stages | `no_start_without_a_stored_contract_and_a_verified_target`, `unbound_start_is_never_stopped`, `stale_start_is_never_stopped`, `changed_target_gets_nothing`, `second_start_of_the_same_container_is_another_run`, `start_that_changes_before_the_kill`, `ignored_term_*` (2), `two_controllers_send_each_stage_once` |
| 3 Diagnostic and lost control | `the_file_is_closed_bounded_and_without_content`, `shapes_of_the_contract_file`, `intent_that_cannot_be_written_sends_nothing`, `answer_that_cannot_be_written_*` (2), `damaged_contract_file_stops_every_client`, `lost_term_reply_*` (3), `lost_kill_reply_is_never_repeated`, `refused_term_is_not_asked_again`, `launcher_killed_between_the_record_and_the_request`, `old_look_at_a_run_that_moved_to_the_last_decision` |
| 4 Bystanders | `bystanders_survive_a_valid_cancellation`, `launcher_pid_of_an_unrelated_process`, `interrupted_clients_stop_nothing`, `silent_engine_stops_nothing`, and the above |
| 5 Documentation | this file |

| Run | Result | Wall |
| --- | --- | --- |
| 1, all | 35 of 36 | 19.4 s |
| 2, the failed case and one new one | 2 of 2 | 2.6 s |
| 3, only `old_look_at_a_run_that_moved_to_the_last_decision` | 1 of 1 | 2.7 s |

First failure, verbatim, `work_that_ends_between_the_check_and_the_request`:

```
    assert run["graceful"]["reply"] == "refused" and "is not running" in run["graceful"]["error"]
AssertionError
```

It was a fault of the program, not of the test. The engine repeats the full ID twice in its text, so the
first 200 characters ended before the reason. IDs in that text are now cut to 12 characters. The new
case is `answer_that_cannot_be_written_while_the_work_ends`.

The guard for a run that moved to `lastDecision` was added after runs 1 and 2, because a client with an old
look would have ended with a `KeyError` and no RESULT line. That was found by reading, the new case was
not run against the program without the guard. The other 37 cases were not repeated after it.

**No run has all 38 cases green together.** Of the first 37, 35 ran before the change of that text and were not
repeated, on purpose. The suite of 08 was not run, its files did not change. The cases were
written together with the program, by the same agent. They are not an independent check.

## Not proven

All evidence above is synthetic. Whether a criterion of the issue is met is not decided here.

- How Docker answers `kill` for TERM and for KILL, and for a container that is not running. The words
  `Error response from daemon` tell a refusal from a lost answer here, as in 08.
- Whether `kill --signal KILL` answers before or after the end of the container.
- `--init` on the Inner engine, and that TERM reaches the command through it. A command that starts
  children may leave them until the container ends.
- `.State.StartedAt` and `.Created` as identities, their format, that a second start always changes the first one,
  and that a container that never started shows `0001-01-01T00:00:00Z`.
- A start by hand between the `start` of the launcher and its first look. The launcher would bind that one.
- The gap between the verification and the request. A second start inside it would get the signal.
- A failed write of the outcome alone, in the moment after the slot was given back. The program has a line for it
  (`the contract file lacks the outcome`), no case reaches it.
- A refused KILL, and a KILL without any answer (`silent`) or with the engine down. Only a cut connection was tested for
  KILL. All of them share the code of TERM.
- The waiting client was tested against capacity and against another run, not together with a real slow engine.
- Real T3. An interruption is a signal to the client or its process group.
- Behaviour under real memory pressure, when `docker` itself hardly runs.
- A suspended or rebooted machine. The boot ID and the clock were files of the test.
- macOS, native Linux and the real image with the user `node`. The tests run as user 65534 with a replaced
  account home.
- H7 was not run.
