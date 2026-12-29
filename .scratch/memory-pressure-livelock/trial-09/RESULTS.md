# Results of the issue 09 trial

2026-12-28 · [Issue 09](../issues/09-cancel-only-enrolled-work.md) · [P0](../P0.md) · [Trial 08](../trial-08/RESULTS.md) · [H7](../host-checks.md)

A prototype under `.scratch/`. Nothing is installed or shipped, and no existing
command, Job, service or T3 file uses it. It was tested **only against a fake
engine**. The current design is described first. The first design, its runs and the
review that refuted it are in [History](#history-the-first-design), the second check by Codex and what
it changed in [Check of `b7a9ad8`](#the-check-by-codex-on-b7a9ad8), the last one in
[Check of `2f7372c`](#the-check-by-codex-on-2f7372c).

The program is that of `2f7372c`. Later commits change only this text, the issue and the dashboard. "This revision"
below means `2f7372c`.

## Decision

| Question | Answer |
| --- | --- |
| May a client stop an enrolled run with a request for its container ID? | **NO-GO.** The engine resolves the ID when the request lands. No check before it and no lock among our clients binds it to one start, and a request whose reply was lost cannot be recalled. The review showed a TERM and a KILL that hit a second start. `enrolled.py` has no such request any more. |
| What may end the run instead? | Only a supervisor that is part of this one start from its creation, by its own clock. It is a **model**: the decision is real code (`limit.py`), the processes are simulated. |
| Does that work on a real system today? | **No.** No image has the supervisor and Docker offers nothing that replaces it. That no client sends a stop is a safe refusal. It is no proof of a working authorised cancellation. |
| What does the client do? | It observes, warns, and reads the result and cleans up for a start that it can prove. Without that proof it holds the slot and leaves the rest to a person. |
| Can memory pressure, CPU, a lost sample, a dead launcher or an interrupted client stop work? | Not in the tested cases, and nothing of it reaches the decision function. |
| Does it protect the memory or the machine? | No. A deadline says nothing about memory. The only enforced limit is the Memory limit of the Box. |

## How the experiment ended

2026-12-29. The owner closed issue 09 as a finished experiment, like 07. `done` there means that the question is answered. It is no
consent to production code, and nothing here may be deployed. The state of each criterion is in [the issue](../issues/09-cancel-only-enrolled-work.md).

| | What |
| --- | --- |
| **Refuted** | A stop from outside by container ID, with two counterexamples on `90acc07`. That the client can always give the outcome again after the slot is free, see [the limit below](#the-outcome-after-the-slot-is-free). That `FINISHED` after the loss of every sign of 09 proves a result |
| **Shown in the model only** | The supervisor bound to one start: runtime from the start of the work, TERM on the boundary, the grace from the TERM that was sent, one KILL, nothing harder after anything unclear. The client that holds the slot without a proof of the start or without the contract. Warnings only for pressure, CPU, unusable readings and interrupted clients. All of it against the fake engine, with simulated processes and signals that are files |
| **Not verified** | Any real cancellation. A real supervisor, a real engine, H7. The check of the identity right before `rm` as airtight, [the window](#what-the-client-proves-before-it-reads-or-removes) stays. The whole suite of 52 cases on `2f7372c`. A real failure of a disk or a real kill of a client. Real T3, real pressure, macOS, native Linux |

A real Box therefore has no runtime limit for a task and no protection against running out of memory from this trial. A stop that no contract
governs is not allowed, and pressure of the whole Box alone decides nothing.

## The supervisor model

The contract reaches the start at `create`, and nothing can add it later:

```
docker container create <options of 08> --label boxa.admit.contract=required --volume <report directory>:/run/boxa-limit IMAGE \
    /usr/local/libexec/boxa-limit --max-runtime S --grace S --after-grace kill|leave -- COMMAND...
```

A run of `admit.py` gets none of this and is never stopped. `--init` of the first design is
gone, in the model the supervisor is the first process.

- **Clock.** The runtime counts in this one process, on its own monotonic clock, from the reading right
  after the command was started. A slow first record, waiting, setup, a late start, `--follow` and `--wait` are not runtime.
- **TERM** for its own child once, when `elapsed >= max-runtime`. One nanosecond earlier nothing.
- **KILL** once, when the child still lives, the contract says `kill` and `elapsed - sent >= grace`. `sent` is read
  after the call that delivers TERM has returned, so a slow record does not shorten the grace. With `leave` never anything harder.
- **Clock fault.** An unreadable reading, or one lower than an earlier one, ends every decision for
  the rest of this start. It writes `fault: clock` if it can.
- **Record first.** The intent is in the report, synced, before the signal. If it cannot be written,
  nothing is signalled, and a later step may try again. After the write the clock and the child are checked
  again. A child that ended meanwhile gets no signal.
- **Unclear means nothing harder.** If the clock fails between the intent and the signal, or the signal call fails, the
  intent stays on file without `sent`. The stage is not repeated and no KILL follows. If only the record of `sent` fails, the
  process still knows it, counts the grace and writes it at a later step.
- **No file decides.** It reads no file, also not its own report.
- **One contract, one start.** The report is created exclusively. If it exists, an earlier start used the contract:
  the command does not run, a file `again` is left (best effort), the exit code is 125. If the report
  cannot be created for another reason, the command does not run either, also 125.
- An ended child gets nothing, whatever the clock says.

### Why its authority would end with the start

Reasoning, **not proven by this trial**, each point:

- It signals only its own child. The kernel does not give the PID of a child to another process before
  the parent has reaped it, so the signal cannot reach a stranger.
- It is the first process of the container. When it ends, the kernel ends all other processes of that
  start. No part of start 1 is left that could act on start 2.
- A new start gets new processes, with a new clock beginning and nothing in memory.
- No request crosses from outside, so no late or lost one can arrive at a later start.

### Simulated assumption and today's Docker

| The model assumes | Docker today |
| --- | --- |
| A runtime limit bound to one start | It has none. `docker stop --time` is the grace of a stop sent by ID |
| A stop that is conditional on the start | It has none. `kill` and `stop` take an ID or a name. The fake got no such condition |
| A program at `/usr/local/libexec/boxa-limit` in every image | No image has it. It would have to come from the image or a read-only bind, and neither exists. A real `start` would fail |
| The supervisor is the first process | Only without an `ENTRYPOINT` in the image. With one, Docker would hand it the supervisor as arguments. A real version would have to set `--entrypoint`, and then decide what happens to that of the image |
| It starts, reaps and signals the child, forwards its output and exit code | Not written. In the fake the worker of a start plays it, TERM and KILL are files |
| The child is the whole work | TERM and KILL go to one process. Whatever that leaves running is ended only when the first process ends |
| The report directory can be written inside and read outside | Untested: user IDs, the mode 0700, hard links and `fsync` on the bind, macOS file sharing |
| The report is honest | It is written inside the run, so the run could falsify it. That can only change the words and the cleanup of its own run. No stop comes from it |

## The report

One directory per run beside the slot record, named after the token, made by the client before `create`.
`report.json` has a closed shape and less than 4096 bytes: version, contract, wall time of the beginning,
`graceful` and `forced`, `fault`, `end`. A stop has the time of its intent (`elapsed`, nanoseconds since the start of the work, and
the wall time `at`) and `sent`, the same clock after the signal call returned, or null. **Without `sent` it is an intent and nobody
may call it a signal**: the client says so in words, and such a run is not `CANCELLED`. If the clock fails right after the signal, `sent` is
the last good reading. `began` is taken before the first record is written, so it is earlier than the start of the work. It is
used for the warning about a late supervisor only, which can therefore come too early after a very slow first write.
No command, image, path, environment, output or text of the engine.

The client follows no link and waits for no pipe there. It checks the shape, that the contract is the enrolled one,
`graceful >= max-runtime`, `sent` never before its intent, `forced` only after a TERM that was sent, only with `kill` and only after the grace. A report that does not
fit is `STATE slot=held` and nothing is removed. After the outcome is on file the directory is deleted. It stays
when the outcome could not be stored, or when `admit.py` finished the run.

## What the client proves before it reads or removes

One start is: token, Project, Container run id, engine ID, full container ID, `.Created`, the `.State.StartedAt` that the
launcher bound, and no file `again`. Only the launcher binds, at its first verified look after its own `start`, also after a lost
reply and also when the work has already ended. Nobody else ever does.

A fresh `inspect` checks this at each look at working or ended work, so before the output and the exit code are read, and once more
right before `rm`. Times of the engine must be real calendar times from 1970 on and are compared with all nine digits. The zero time, in any
spelling, means "never started" and is accepted only for a container in the state `created`. If the report has an exit code and the
engine shows another one, the report is not about this start.

**The exit code of the command is the one in the report.** That of the container is only a cross-check, because a container also ends with 125
when its supervisor did not run the command. A proven start without a report, or with one that has no `end`, is `RESULT-UNKNOWN command-exit=unknown` in the last
line, in `enrolled.json`, in `status`, for a late client and as the code 86. It is never `FINISHED`, and nothing claims that the command did not run.
`slot.json` has no `exitCode` then.

| What the client finds | Result |
| --- | --- |
| Another start, `again`, another `.Created` or ID, another exit code than the report | `UNCERTAIN slot=held`. No output, no exit code, no `rm`, no release. A flag in `enrolled.json` keeps it so for this token |
| The same, but the result was already read | The same, and the text says that the output just shown and the exit code on record cannot be trusted. `status` does not show that code either |
| An ended run whose start was never bound | The same without the flag |
| No answer, a refusal or an unusable time from `inspect` | `UNCERTAIN slot=held`, a later look may succeed |
| Its report has no end of the command, or there is no report | `RESULT-UNKNOWN slot=free command-exit=unknown` after the normal cleanup, the output is replayed |
| No contract on file for the token in the slot, but a sign that the run was enrolled | `STATE slot=held`, see below |
| The container is gone, but no client had requested its removal after a check | `RESULT-UNKNOWN slot=free command-exit=unknown` |

`recheck` and `withdraw` repeat the answer and change nothing, with one exception: on a run that is still in the phase `starting`
without the flag, `withdraw` first writes its fence of 08 into `slot.json`. The answer stays the same and nothing is released. Codex verified it on `b7a9ad8`:
after the launcher was ended behind the gate of `start`, the phase `starting` really became `withdrawn`, `withdraw` and `recheck` both gave
`UNCERTAIN slot=held`, the object stayed, and both clients only did `ls`, `info` and `inspect`. This is not a blocker. The hints give one read-only `docker container inspect` line, the
values to compare, and say that this trial has no built-in way out. When a person has removed the container, `recheck` gives the slot
back with `RESULT-UNKNOWN`.

**The window that remains** lies between the last check and `rm`. The removal goes by ID and without force, so the engine refuses it for a working
container and it cannot end work. A second start that began *and* ended inside that window would lose its evidence.

### A run whose contract is missing

`enrolled.json` can be gone or can name another run. The rules of 08 then apply only to a run that shows no sign of 09. Two signs are independent of that
file, and one of them is enough:

- the report directory `<slot directory>/<token>`. It exists from before `create` until the outcome is on file, and needs no answer of the engine
- the label `boxa.admit.contract=required` on the container, for its whole life. A client without a contract reads it once per container with its
  own `inspect`, before it reads or removes anything

With a sign the answer is `STATE slot=held` for `recheck` and `withdraw`, again and again. No `logs`, no exit code, no `rm`, no release. If the engine does not give a usable
answer about the label, it is `UNCERTAIN slot=held`, also for a real plain run. `status` asks no engine: it names the missing contract when the
directory is there, and otherwise says that only the engine can tell. A plain run of 08 works as before, with that one more `inspect`. There
is no built-in way out of this `STATE`, a person decides.

**What cannot be told apart:** when the contract, the directory and the container are all gone, nothing says that the run was enrolled. Codex simulated that on `2f7372c`: the work
had finished, the object vanished from the fake, the contract and the report directory were put out of sight. `recheck` followed the rules of 08 after `ls` and `info` and said
`FINISHED slot=free command-exit=unknown`, exit 0. That is the loss of every sign of 09 at once, not the deletion of `enrolled.json` alone. **`FINISHED` is no proof of a result there.**

When only the label is left and the run is still in the phase `starting`, `withdraw` writes its fence before it asks. Codex ran that too on `2f7372c`: the test launcher was ended behind the gate
of `start`, the work ended, the contract and the directory were put away. `withdraw` really changed the phase to `withdrawn`. `withdraw` and a new `recheck` both answered `STATE slot=held` (84), each
with `ls`, `info` and `inspect` only. No `logs`, no `rm`, no exit code taken over.

Both are one-off scenarios of Codex outside the suite. The repo has no case for them.

### A lost or refused answer to `create`

The slot record then has no container ID. The client works with the ID of the look, which has verified the name, all labels and the engine. The
object must show the state `created` and no start before it is removed. `create` and `start` are never repeated, and a container that differs in one part is not touched.

Codex added a failing `inspect` on `2f7372c`, outside the suite: after the lost answer to `create` the object appeared late, and `withdraw` got `UNCERTAIN slot=held` (80). When the fake
answered again, a new `recheck` removed the right object once, verified that it was gone and stored `NOT-STARTED` with `exitCode` null. Nothing was started.

## Use

```bash
E=.scratch/memory-pressure-livelock/trial-09/enrolled.py     # against the fake only, see above
$E run --demand 3G --image IMAGE --max-runtime 1200 --grace 30 --after-grace kill -- COMMAND...
$E status                # the slot, the contract, the last outcome and the last stop, no engine call
$E recheck --wait 500    # ask the engine, clean up a proven end
$E withdraw --token <at least 12 characters>   # as in 08, never stops a run
```

The three options are required and have no defaults: `--max-runtime` 1 to 604800 whole seconds, `--grace` 1 to 3600, `--after-grace`
`kill` or `leave`. `limit.py` defines these bounds once for the command line, `enrolled.json`, the arguments of the supervisor and the report.

**Enroll only disposable work.** A running agent, a shared stack, a Compose service or a Job does not belong here.

The last line on stderr is the result, with the words and codes of 08 and one more. `CANCELLED` (exit 88, also from `recheck`) has
`stop=graceful` or `stop=forced`. It means: the run ended, its start is proven, its removal is confirmed, and its supervisor recorded a stop. It
cannot be told whether the command had finished by itself. "Recorded a stop" means a signal that was sent, not an intent.

```
admit: RESULT outcome=CANCELLED slot=free token=83b0... container=cccc... stop=graceful command-exit=143
```

## When the run ends and when there is only a warning

"Ends" always means: in the simulation.

| Situation | The run | What a person or an agent sees |
| --- | --- | --- |
| `--max-runtime` is over | ends by TERM of its supervisor | `CANCELLED slot=free stop=graceful` |
| It ignores TERM, `kill`, the grace is over | ends by one KILL | `CANCELLED slot=free stop=forced` |
| It ignores TERM, `leave` | goes on | `RUNNING slot=held` at once, a person decides |
| KILL was recorded, no end 30 s later | goes on | `RUNNING slot=held` at once, a person decides |
| No client is there (`--follow` over, launcher dead) | ends at its deadline all the same | the next `recheck` tells it |
| T3 or a person interrupts the client | goes on, and still ends at its deadline | `INTERRUPTED slot=held`. The text says that the interruption stops nothing and the deadline stays |
| Overload: the reserve is in use, raw usage at the limit, high CPU | goes on, also when this run is the cause | one `WARNING`, one `CALM` afterwards. New heavy runs get `BUSY` or `NO-CAPACITY` |
| A cgroup value is missing, contradicts itself, or there is no limit | goes on | one `WARNING` per kind |
| The supervisor hangs, or its report shows no stop 30 s after the time | goes on | one `WARNING` that it has not acted and nothing is sent from here |
| Its clock is faulty | goes on without a deadline | one `WARNING` |
| Only the intent of a stop is on file and the grace is over | goes on | `RUNNING slot=held` at once: not known to be sent, a person decides |
| The supervisor cannot create its report | the command never runs, the container ends with 125 | `RESULT-UNKNOWN slot=free command-exit=unknown` |
| The command itself returns 125 | ended | `FINISHED slot=free command-exit=125` |
| The engine is silent | not affected, the supervisor needs no engine | `UNCERTAIN slot=held` |
| The container was started a second time | the second start does no work and ends with 125 | `UNCERTAIN slot=held` |
| A plain run of `admit.py` | is never stopped | as in 08 |

The warnings use the wall time of the client. They decide nothing. The memory warning speaks about the whole Project and cannot say which process it is
(ADR 0020). It has no timer and no second level, [trial 07](../trial-07/RESULTS.md) refuted those.

## The contract file

`enrolled.json`, mode 0600, under 4 KiB, closed shape, written under the lock of the slot: the latest enrolled run (contract, identity, bound
start, the flag, stops copied from the report at the end, outcome) and `lastStop`, the last earlier run that was sent a stop. The file has version 3 and the
report version 2 since a stop has `sent`, older ones are refused. Nothing in
it can permit a stop. A damaged file, or one that contradicts the slot record, is `STATE` for every verb but `measure`.

**Text of the engine.** None is in `enrolled.json` or in a line that the code of 09 writes, and a failed `inspect` has fixed descriptions. That is not the same as "none in
the output of `enrolled.py`". Codex put a harmless synthetic marker into the error answers of `create`, `rm` and `logs` on `b7a9ad8`: through the inherited paths of 08 it showed up in the
output of `enrolled.py` all three times, for `rm` also in `slot.json`, and never in `enrolled.json`.

What this revision changes is `logs` of an enrolled run: its error answer is not output of the work, so the client says only that the engine refused it or did not answer, and shows no output. The cleanup
goes on as in 08, so that output is lost with the container. Everything else is inherited from 08 and still quotes the engine:

- `UNCERTAIN` after a failed `ls` or `info`, or after an answer with another identity
- `NOT-STARTED` after a refused `create` or `start`, `LOST-REPLY`, `ENGINE-UNAVAILABLE`
- `logs` of a plain run of 08
- a refused `rm`: its text is in the last line before the result, and up to 300 characters of it are in `removal.refused` of `slot.json`

The output of a proven run is replayed on purpose.

**Two clients at the end.** The client that gives the slot back stores the outcome. Another one with an old look reports that same word and
exit code with `slot=unchanged`, also when a newer run has moved it to `lastStop`. It waits up to 0.5 s for an outcome that is just being written.
If the file has nothing for its token, it gives its own answer, which is `RESULT-UNKNOWN` when it cannot read a report with an end any more.

### The outcome after the slot is free

A proven limit, from two simulations of Codex on `2f7372c` outside the suite. A fixture let the model end after TERM with 143. Inside the process of the test client `recheck`, at the last
`Contracts._store`, it was verified that the reservation was already gone, and then:

| At the last write of the outcome | That client | `enrolled.json` | A later `status` and `recheck` |
| --- | --- | --- | --- |
| the write raised `NotWritten` | named the failed write and said `CANCELLED slot=free command-exit=143`, exit 88 | `outcome` null | only `FREE slot=free`, exit 0 |
| the process ended itself with 79 | no RESULT line | `outcome` null | only `FREE slot=free`, exit 0 |

Both left the report with its end on disk and no container of the run. No later client gave `CANCELLED` again or sent another cleanup. That the report is still there and that the
outcome can be had again are two different things. A real version would have to store the outcome together with the release, or reconcile it afterwards. Neither exists here.
The failures were made inside the test process. No real disk failed and no real client was killed. The earlier attempt on `b7a9ad8` stays without a result.

## Limits of a plain client of 08

`admit.py recheck` knows no contract and no start identity. On an enrolled run it reads, attributes and removes after a restart, so it
shows the output and the exit code of the second start under the old token. It calls a cancelled run `FINISHED`, and it leaves the report
directory and an open entry in `enrolled.json`. It also takes a container that ended with 125 for a command that returned 125, and it does not read the new
label. Its files were not changed for 09. This limit **blocks a deployment** beside a plain client. Use `enrolled.py` for enrolled runs.

## Limits of recovery inside the same cgroup

Client, `docker`, engine, supervisor and command share one Memory limit and stall together. A stalled supervisor acts late or never, and then
there is at most a warning. A stop frees memory only if this run used it, and KILL cannot help a process that is stuck in the kernel. This is no way out of
a livelock. The way out from outside is `boxa stop`, which a person decides.

## What blocks a deployment

This is an experiment with a negative answer for stops from outside and a limited proof for a model. There is no consent to deploy it, and **no claim of any protection against a
lack of memory**. Each of these alone blocks a deployment:

- **There is no supervisor.** How it would reach a start (the image, a read-only bind), an `ENTRYPOINT`, and a real process that starts, reaps and signals are all open. This trial does not design them.
- **The window between the last check and `rm`**, described above.
- **The original `admit.py` of 08**, which knows neither the contract nor the label.
- **The client cannot reliably give the outcome again after the slot is free**, see [the limit above](#the-outcome-after-the-slot-is-free).
- **Nothing ran on a real engine**, and H7 was not run.

Nothing is decided about a bind or an image.

## Tests of `2f7372c`

These are the runs of its author. `run.sh` was used once, with 26 of the 52 cases by name: the 10 new ones and those that the change touches most directly.

```
RUN a_slow_first_record_does_not_shorten_the_run a_slow_intent_does_not_shorten_the_grace a_child_that_ended_during_the_write_gets_no_signal an_unclear_signal_is_never_followed_by_a_harder_one an_intent_alone_is_no_cancellation a_missing_contract_never_means_the_rules_of_08 a_late_create_is_cleaned_up_by_its_verified_id a_refused_create_that_made_its_container_is_cleaned_up work_that_returns_125_differs_from_a_start_without_a_report a_failed_logs_call_is_no_output_of_the_run decision_table_of_the_supervisor supervisor_records_first_and_signals_each_stage_once clock_fault_ends_every_decision one_report_permits_one_start cancellation_on_the_exact_boundary_and_the_next_run ignored_term_gets_one_kill_on_the_grace_boundary ignored_term_is_left_to_a_person plain_run_of_08_is_never_stopped a_forged_report_grants_no_stop container_that_vanished_has_an_unknown_result lost_removal_reply_keeps_the_proven_result a_late_client_repeats_the_outcome_on_file a_late_client_leaves_a_newer_run_alone the_files_are_closed_bounded_and_without_content shapes_of_the_contract_file no_start_without_a_stored_contract_and_a_verified_target: exit 0, wall 19.5 s
```

26 of 26, no case failed, so there is no first failure to record. No program or test file changed after it. **The whole suite did not run on this revision, and no run covers all cases at once.** The other
26 cases passed on `b7a9ad8` and were not repeated, although all of them that start a client go through changed code. The suite of 08 was not run, its files did not change. The new cases were written together
with the fixes by the same agent and did not run against the program without them. That `b7a9ad8` failed there is the proof of Codex below.

| Subject | New cases |
| --- | --- |
| 1, real time | `a_slow_first_record_does_not_shorten_the_run`, `a_slow_intent_does_not_shorten_the_grace`, `a_child_that_ended_during_the_write_gets_no_signal`, `an_unclear_signal_is_never_followed_by_a_harder_one`, `an_intent_alone_is_no_cancellation` |
| 2, missing contract | `a_missing_contract_never_means_the_rules_of_08` |
| 3, answer to `create` | `a_late_create_is_cleaned_up_by_its_verified_id`, `a_refused_create_that_made_its_container_is_cleaned_up` |
| 4, result | `work_that_returns_125_differs_from_a_start_without_a_report` (replaces `a_start_that_cannot_write_its_report_does_no_work`), `a_failed_logs_call_is_no_output_of_the_run` |

## Tests of `b7a9ad8`

These are the runs of its author. "Present suite" and the names below are those of that commit.

`run.sh [CASE...]` starts one offline container `memp0-09-*` with `--rm`, without a Docker CLI and socket. `docker` in it is `fake_docker.py`. It has no
`kill`, `stop`, `restart`, `pause` or `update`, and `close()` asserts for every case that no client sent one. It also compares the complete list of
TERM and KILL files, the unrelated service and the Jobs store. Most clients have their whole list of engine calls compared.

```
RUN all: exit 0, wall 22.2 s
RUN lost_removal_reply_keeps_the_proven_result container_that_vanished_has_an_unknown_result clock_fault_is_one_warning_and_no_stop a_start_that_cannot_write_its_report_does_no_work: exit 0, wall 2.8 s
```

| Run | Cases | Result |
| --- | --- | --- |
| 1 | the whole suite as it was then | 39 of 39 |
| 2 | only the four cases added after run 1 | 4 of 4 |

No case failed, so there is no first failure to record. `enrolled.py`, `limit.py` and `fake_docker.py` did not change between or after the runs. **Run 1 has all of its 39 cases
green together. No single run has all 43 cases of the present suite**, the four new ones ran alone.

The cases were written together with the program by the same agent and **none of them ran against a program without its fix**, neither the program of `90acc07` nor a version of this one
with a rule taken out. The proof that the old program failed is that of the review below. The suite of 08 was not run, its files did not change.

| Subject | Cases in `enrolled_test.py` |
| --- | --- |
| The supervisor alone | `decision_table_of_the_supervisor`, `supervisor_records_first_and_signals_each_stage_once`, `clock_fault_ends_every_decision`, `one_report_permits_one_start`, `arguments_of_the_supervisor_are_strict` |
| Contract and time | `cancellation_on_the_exact_boundary_and_the_next_run`, `ignored_term_*` (2), `the_supervisor_acts_without_any_client`, `work_that_ends_just_before_the_deadline_is_finished`, `waiting_setup_and_a_late_start_are_not_runtime`, `a_hung_supervisor_gets_one_warning_only`, `clock_fault_is_one_warning_and_no_stop`, `plain_run_of_08_is_never_stopped` |
| A, one start | `second_start_*` (3), `result_of_a_second_start_is_not_taken_over`, `start_that_changes_between_the_result_and_the_removal`, `unbound_start_is_not_taken_over`, `work_that_ended_before_the_first_look_is_bound`, `changed_target_gets_nothing`, `container_that_vanished_has_an_unknown_result`, `lost_removal_reply_keeps_the_proven_result`, `a_start_that_cannot_write_its_report_does_no_work`, `no_start_without_a_stored_contract_and_a_verified_target` |
| B, times and bounds | `the_contract_has_no_defaults_and_the_same_bounds_everywhere`, `a_forged_report_grants_no_stop`, `times_of_the_engine`, `unusable_times_bind_and_start_nothing`, `unusable_report_of_a_container_that_is_gone` |
| C, content | `text_of_the_engine_stays_out_of_09`, `the_files_are_closed_bounded_and_without_content`, `shapes_of_the_contract_file`, `damaged_contract_file_stops_every_client` |
| D, late and interrupted clients | `a_late_client_*` (2), `interrupted_clients_stop_nothing_and_the_deadline_stays` |
| Warn only, bystanders | `pressure_warns_once_and_refuses_new_work`, `unusable_reading_warns_and_stops_nothing`, `silent_engine_changes_nothing`, `launcher_pid_of_an_unrelated_process`, `bystanders_survive_a_valid_cancellation` |

## Not proven

All evidence is synthetic.

- Everything on a real engine: the whole table of assumptions above, `.State.StartedAt` and `.Created` as identities, their format, that every start changes the
  first one, the zero time of a container that never started, what `inspect` prints for a label that is not there, and the words that tell a refusal from a lost answer.
- That a real supervisor behaves like the model. There is none.
- A second start that replaced the first one before the launcher looked, left no `again`, and whose first start wrote no exit code. The launcher would
  bind it. In the model it did no work, and without an exit code in the report the result is `RESULT-UNKNOWN`.
- A failed write of the final outcome and the death of a client right after it gave the slot back, as real failures. Codex simulated both on `2f7372c` inside the test process and found
  [a limit](#the-outcome-after-the-slot-is-free). No case of the suite reaches either, and the earlier attempt on `b7a9ad8` was interrupted without a result.
- A real cancellation of any work, and the whole suite of 52 cases together on `2f7372c`.
- Real T3, real memory pressure, a suspended or rebooted machine, macOS, native Linux, the real image.
- **H7 was not run.**

## History: the first design

Commit `90acc07`. The client counted the runtime from the first look of the launcher and sent `docker container kill --signal TERM <full ID>`, after the grace one
`--signal KILL`. Before each request it verified the ID, `.Created` and `.State.StartedAt`, wrote the intent under the lock, and sent each stage at most once. Its full
description is in `RESULTS.md` of that commit.

### Its three runs

24.7 s together. They say nothing about the present program.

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

### The check by Codex on `90acc07`

The whole suite once, 38 of 38 in 21.94 s, and fourteen own scenarios in four runs, 42.36 s together with the suite, in disposable offline containers against the fake. **These are results
of `90acc07`, not of this revision.** What it found, with the steps:

**Counterexamples against a stop that is sent by ID**

- **A1, before the first look.** `hold`, `plan(start={'reply': 'gate'})`, `run`. The start has taken effect and nothing is bound yet. Restart the container in the fake, then open the gate. The first
  start was `.000000002Z`, the second `.000000003Z`. The launcher bound the second one and sent it TERM at 100 s: `TERM-<id>-2`, result 88, `command-exit=143`.
- **A2, after the check and the request.** `left(box)`, TERM ignored at 100 s, its reply accepted. At 110 s `plan(kill={'effect': 'pending', 'reply': 'eof'})` and `recheck --wait 0`, correctly
  `UNCERTAIN slot=held`. Restart the container in the fake, see the second start work, and only then `engine.land('kill')`. The request that was already on its way made `KILL-<id>-2` and ended the second
  work with 137. No client had sent anything twice.

These two decided the NO-GO. The first is a wrong binding. The second is no fault of an order of checks: the client had done everything right.

**The other findings**

- **A3, after the end.** `left(box)`, restart, far past the deadline. `recheck` warned about another run. Then exit code 29 and the output `SECOND-START-ONLY` for the second start, `finish`, `recheck`:
  `FINISHED slot=free command-exit=29` under the original token, the output replayed, `rm --volumes` sent. Two cases of the first suite even expected that cleanup.
- **B, times.** TERM accepted at 1100 s, grace 10 s. With only `graceful.graceMark` in the file set to `graceful.clock` minus 12 s, a `recheck` at the same time sent KILL. `StartedAt`
  `0001-01-01T00:00:00.000000000Z` and `2026-02-31T12:00:00Z` were bound, and TERM followed at 100 s. The grace was at most 3600 s on the command line and 604800 s in the file.
- **C, content.** A TERM refused with the text `MARK-fixture /sample/unused MARK-run-arg` put that text into `enrolled.json`, the output and a later `status`.
- **D1, late reply.** X waited for the reply to TERM (`ended`, `gate`), the work had ended by itself, Y finished the cleanup as `CANCELLED`, unanswered, `command-exit=0`. X then got the refusal and said
  `FINISHED slot=unchanged command-exit=unknown`, while `status` still said `CANCELLED`.
- **D2, interruption.** TERM with `reply='gate'`, the work ended with 143 before the reply. SIGINT to the client gave `only this client ended`, although its earlier request had already worked.

| Finding | In this revision |
| --- | --- |
| A1, A2 | no stop by ID. A second start does no work, or is seen and held |
| A3 | the start is verified before the result is read and again before the removal |
| B | no time in a file permits a stop. Reports, contract and engine times are checked, one source for the bounds |
| C | fixed descriptions only |
| D1 | a late client repeats the outcome on file |
| D2 | the text tells the interruption from the deadline that stays |

## The check by Codex on `b7a9ad8`

Independent, on that same commit and not on this revision. The whole suite of 09 once: 43 of 43 in 26.42 s. The suite of 08 did not run. Then 13 scenarios of its own outside the suite in two runs, 3.23 s
and 5.48 s. 35.13 s in total, with the preparation and the check of the cleanup. All in offline one-off Inner containers from the local `golang:1.22`, UID 65534, tmpfs, without a Docker CLI or socket. Clock,
signals and containers were simulated. No live action, no H7.

One more attempt, at two simulations of a failure right after the slot was given back, was interrupted after 1.43 s with exit 143 and **has no result**. It shows no fault of the program, and it verifies nothing.

Four findings, with the counterexamples. Contract of 1: 100 s, grace 10 s, `kill`.

| Finding | Counterexample on `b7a9ad8` | In this revision |
| --- | --- | --- |
| 1a, runtime too short | Writing the first record took 103 s. The command started at 108 s and got TERM at 108 s | the runtime counts from the reading after the start, TERM at 208 s |
| 1b, no grace | The start was at 5 s, writing the intent of TERM took 12 s. TERM at 117 s and KILL in the same second, and the report looked right | the grace counts from the reading after TERM was sent, KILL at 127 s |
| 1c, signal to an ended child | The child ended with 0 while the intent was written, and was signalled all the same | checked again after the write, no signal. An intent and a sent signal differ on file and in words |
| 2, missing contract | `left(box)`, a plain second start with another output and exit code 29, its end, then `enrolled.json` was missing or its `run.token` was another one. A fresh `recheck` printed the output of the second start, removed the container and said `FINISHED slot=free command-exit=29` under the old token | two signs of an enrolled run that do not need the file. `STATE slot=held`, or `UNCERTAIN` when the engine does not say |
| 3a, late `create` | The answer to `create` was lost and `run` gave `UNCERTAIN`. The object appeared later, and `withdraw --token` ended with a `TypeError` traceback and no RESULT line, the slot `withdrawn` | the verified ID of the look is used. `NOT-STARTED slot=free` after the confirmed removal, the next run gets the slot |
| 3b, refused `create` | The engine refused `create`, although the object existed. The same traceback in `run`, a regression against the end of 08 | the same |
| 4, two meanings of 125 | A command that worked and returned 125, and a start that never ran it because the report directory was not writable, both gave `FINISHED slot=free command-exit=125`, the same outcome on file and the same `logs` | the code comes from the report. The second one is `RESULT-UNKNOWN` everywhere |

It also described the case of `withdraw` and the marker in the engine text, both quoted above.

## The check by Codex on `2f7372c`

Independent and targeted, on that commit. `git diff --check b7a9ad8..2f7372c` is clean, the changes of the program and the cases that belong to them were read. The four fixes are
confirmed within the bounds of this trial. No further round of code or tests of 09 follows.

| Run | What | Result | Wall |
| --- | --- | --- | --- |
| 1 | 15 cases of `enrolled_test.py` by name | 15 of 15 | 15.65 s |
| 2 | 7 scenarios of its own: five timings in memory and two simulated failures | all as described below | 4.16 s |
| 3 | 3 more scenarios of its own | all as described below | 4.24 s |

24.05 s in total, with the preparation and the check of the cleanup. Three one-off offline Inner containers in the running development Box, from the local `golang:1.22`, UID 65534, tmpfs,
without a Docker CLI, a socket or a shared folder inside the test. The inputs came from `git archive 2f7372c`, no source changed. The target engine, the process of the work and the signals were
fakes. All three containers were gone afterwards. No H7, no stress, no live stop. **The whole suite of 09 and the suite of 08 did not run on this revision.**

The 15 cases cover all 10 new ones, both paths of a contract lost after a second start (also the label alone), both cases of `create`, 125 with and without a report, the outcome for a late client, the
failed `logs`, a run of 08 and work that takes no part:

```
a_slow_first_record_does_not_shorten_the_run a_slow_intent_does_not_shorten_the_grace a_child_that_ended_during_the_write_gets_no_signal an_unclear_signal_is_never_followed_by_a_harder_one clock_fault_ends_every_decision ignored_term_is_left_to_a_person a_missing_contract_never_means_the_rules_of_08 plain_run_of_08_is_never_stopped a_late_create_is_cleaned_up_by_its_verified_id a_refused_create_that_made_its_container_is_cleaned_up work_that_returns_125_differs_from_a_start_without_a_report an_intent_alone_is_no_cancellation a_failed_logs_call_is_no_output_of_the_run a_late_client_repeats_the_outcome_on_file bystanders_survive_a_valid_cancellation
```

**Do not add the numbers up.** These 15 overlap with the 26 of the author, so the two runs are not 41 cases. The 10 scenarios of Codex are one-off scripts outside the repo. They are not
cases of the suite, nobody can repeat them from this checkout, and they are no ten green tests of a production solution.

What they showed:

1. **Slow write and slow delivery together**, five variants, contract 100 s with a grace of 10 s. The work started at 108 s after 103 s of preparation. At 208 s minus 1 ns no signal. From 208 s
   the write of the intent took 12 s and the simulated delivery 7 s more, so TERM was sent at 227 s. Just before 237 s no KILL, exactly at 237 s one KILL, with `kill` and a living child. With
   `leave` and with a failed delivery no KILL. A child that ended during the write of the TERM intent got nothing, one that ended during the write of the KILL intent got only the earlier TERM.
2. **The outcome after the slot is free**, two simulated failures: [the limit above](#the-outcome-after-the-slot-is-free).
3. **Every sign of 09 lost**: `FINISHED slot=free command-exit=unknown` by the rules of 08, [described above](#a-run-whose-contract-is-missing). No proof of a result.
4. **The label alone in the phase `starting`**: `withdraw` wrote its fence, both clients said `STATE slot=held`, [described above](#a-run-whose-contract-is-missing).
5. **A late `create` with a failing `inspect`**: `UNCERTAIN slot=held`, later one removal and `NOT-STARTED`, [described above](#a-lost-or-refused-answer-to-create).
