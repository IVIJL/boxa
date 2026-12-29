# 08 — Reserve capacity for one explicitly managed heavy run per Project

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0037](../../../../../docs/adr/0037-container-owned-jobs-replace-codex-mcp-server.md)

## What to build

Trial admission for an opt-in disposable heavy step, usable in a terminal
or under T3. Fix the [launcher lifetime gap](../evidence-wsl.md#lock-lifetime).
The owner is the actual run. A launcher lock may serialize transitions but
cannot serve as proof the step ended. Preserve existing independent Jobs,
ordinary tools and services. No cancellation in this issue.

## Acceptance criteria

Checked for the isolated prototype against a fake engine only. This is not an approval to ship or install it, see the closing comment.

- [x] Check live outer cap, Effective usage, proposed demand and reserve before setup, admission and after waits. Use the existing Project limit. Compare example reserves of 10/20/30% with small and large fixture limits. Never assume 8 GiB or substitute system RAM. Handle missing readings, unlimited cgroups and a changed limit explicitly.
- [x] Atomically reserve a unique run before expensive setup and launch. Bind it to one dedicated disposable Inner ID and generation with a run-specific handle. Return busy promptly or wait only within an explicit budget. A separate Project proceeds independently.
- [x] Handle a lost create/start reply, concurrent contenders, parent exit or SIGKILL, T3 interruption and cleanup in progress. A stale PID, name, timer, file lock or terminal Job record cannot free the slot. Confirm absence or completion of the actual workload. An uncertain result holds the slot and gives a bounded reconciliation path.
- [x] Demonstrate the two-contender race, controller failure, stale and replaced records, limit reduction during wait, unavailable Docker and unrelated ongoing services using deterministic fakes. No interference with other Projects or Jobs. Prove a normal completion permits the next run.
- [x] Document opt-in entry points, visible refusal and safe recovery. No blanket agent restrictions, hard-coded CPU IDs, host socket, broad process cleanup, service changes or automatic enrollment of existing commands.

## Blocked by

[03 — pressure report](03-report-pressure-on-return.md) for metric semantics.

## Comments

2026-12-28 — A Job may outlive the launcher and its tracked process tree excludes daemon-started Inner workers. Do not copy the existing T3 guard's user-wide cleanup semantics.

2026-12-28 — Prototype built by a native Opus 5.6 agent at high effort, checked by the orchestrator. Program, fake engine, tests and results: [trial-08](../trial-08/RESULTS.md). Everything is under `.scratch/memory-pressure-livelock/trial-08/`. Nothing is installed or shipped, no file of `scripts/`, the image, T3, Jobs, docs or an ADR changed, and the program only imports `jobs.identity` and `jobs.procs`. The issue stays `in-progress` and its criteria stay open until the independent check by Codex.

What it is: `admit.py run --demand SIZE --image IMAGE -- COMMAND`, the same command in a terminal and in the shell tool of an agent, plus `measure`, `status`, `recheck` and `withdraw --token`. The slot of a Project is one record on disk, outside the Jobs store, bound to a random run token, the Container run id, the ID of the engine and one dedicated Inner container. Phases: `free → reserved → creating → created → starting → running → cleaning → free`, with `withdrawn` as a fence for a run that has not started. `create` and `start` are separate requests, each is recorded before it is sent and never sent twice. Every write and release compares the token under a lock bounded to 5 s. Every engine call has a time limit, and a call without an answer is an unknown result.

- Capacity: Effective memory usage by the glossary, raw usage and deductible cache shown apart, `demand + reserve <= headroom` in bytes, an exact fit is admitted. Read again before the reservation and after every wait, before setup and right before `start`. Missing, inconsistent and unlimited are three distinct refusals, with no substitute value.
- What frees the slot: the engine shows the container ended and confirms its removal by full ID, or a known full ID is absent on the engine with the recorded ID, or the run was withdrawn and provably never started. A dead launcher, a PID, a name, passed time, a free lock, a new Container run id, a Job record or a deleted record do not.
- After a crash every phase but `free` holds the slot. `run` does no recovery itself and answers `BUSY` until `recheck` proves the end. `withdraw` gives up only a run that has not started and removes only its own never started container, without force.
- 08 stops nothing: no kill, stop, forced removal, timer or sampling.

Proof, 38.9 s of the 720 s budget, in offline containers `memp0-08-*` without a Docker CLI or socket, against the fake engine only: run 1 gave 33 of 36, run 2 after the fixes 36 of 37, run 3 only the one failed case 1 of 1. **No single run has all 37 cases green.** The first failure was a wrong expected text in the test (`'no answer to `container create`' is missing`). Before run 2 the program changed too: a container that has not started and has no record now blocks a new run. The failure of run 2 was a race in the test, which alone changed before run 3. `shellcheck -x`, `bash -n` and a Python syntax check are clean. The orchestrator read the program, the fake and the tests and did not repeat the suite.

Points for the reviewer:

- After a lost `create` reply the slot stays held. An explicit `withdraw` then frees it on the fence although a container may still appear late. No launcher can start it, the next `run` names it and `recheck` removes it. Holding the slot instead would be the stricter choice.
- `withdraw` also takes the slot from a healthy launcher that has not started yet.
- A container of this Project that has not started and has no record blocks admission until a person removes it.
- An engine with another ID, for example after a wiped Inner store, keeps the slot held with no automatic way out.
- "Setup" in the prototype is only the engine work before `start`. There is no separate preparation command.

Not proven: anything on a real engine, mainly that `rm` without force and a late `start` exclude each other, the wording `Error response from daemon`, a restart of the engine or of the Box. Real T3, the agent entry is a shell without a terminal. Behaviour under real memory pressure. That any reserve is enough. macOS, native Linux, the real image. H7 was not run. Outside the protection: ordinary tools, Jobs, services, other Projects, the whole host, a process that eats the reserve, a wrong `--demand`, a run that never ends, a cgroup read that does not return.

2026-12-28 — Independent check by Codex on `324b26a`: the whole suite passed 37 of 37 in one run (16.79 s), three sets of its own reproductions (3.26, 4.52 and 4.11 s, 28.68 s over four offline containers, fake engine only) found faults in four groups, A–D. The green cases did not cover them. The owner agreed with the fixes and with holding the slot more strictly when a result is not verified. The earlier points for the reviewer about `withdraw` after a lost `create` and about leftovers no longer describe the program.

2026-12-28 — Fixes of A–D by a native Opus 5.6 agent at high effort, checked by the orchestrator, in [trial-08](../trial-08/RESULTS.md) only. The issue stays `in-progress` and its criteria stay open until the targeted check by Codex.

- A, result against slot against proof. Every verb ends with one last stderr line `admit: RESULT outcome=… slot=…`, and only that line is the result. `NOT-STARTED` needs a proof: the record never allowed the start, or the engine itself refused it. A removal after an allowed start gives the new `RESULT-UNKNOWN` (86), the command may have run. A record that is gone or replaced under a watching client gives `UNCERTAIN slot=unknown`, never `FINISHED`, and a newer reservation is not touched.
- B, ownership and cleanup. Every look compares the engine ID, full ID, name and the labels for Project, token and generation with the record, right before `start` and before the removal. On a mismatch nothing is started, removed or read. A removal is recorded under the lock before it is sent and sent once. After a lost reply every client only watches. After a definite refusal one later `recheck` or `withdraw` may ask again. `withdraw` acts only on its own token (`NOT-HOLDER`, 87) and cleans nothing else.
- C, time and state. The lock covers one change of the record, a step that relies on a sample tries it once, other steps retry at most 0.5 s. A sample counts for 1 s, after contention everything is measured again. One monotonic deadline per phase, every sleep clipped to it. The record is a typed value checked against a closed list of phases and fields, anything else is `STATE` for every verb with no engine call.
- D, one reservation. The container name is the same for every run of a Project, so the engine refuses a second one for callers that do not share a record. The loser does not touch the winner. The record follows the account home from the user database, the test overrides left `admit.py` for a test-only entry file, the Jobs test variables are refused. An unanswered `create` holds the slot, also after `withdraw`, until the engine refuses it or the container appears and its removal is confirmed. The leftover list is gone.
- Smaller: no `taskset`, `--cpus 2` only when the engine reports a CPU quota (this Box reports none, so it was left out), the guessed sleep in the tests is replaced by a wait for `WAITING`, each capacity line says `pressure=not-measured swap=not-measured later-growth=not-known`.

Proof: one run of the whole suite, 55 of 55 in 26.1 s of the 720 s budget, in one offline container `memp0-08-*` without a Docker CLI or socket, against the fake engine only. No failure, no corrective run. The cases were written by the same agent together with the new rules, so they reproduce the review but are not an independent check. `shellcheck -x`, `bash -n`, a Python syntax check and `git diff --check` are clean. The orchestrator read the program, the test entry, the fake, the key cases and the results, and did not repeat the suite.

Points for the reviewer:

- After a removal the engine refused, the client that sent it keeps looking until its deadline (`--follow`, 500 s by default) although only a later `recheck` may ask again. The first version ended after three looks.
- When a `withdraw` loses against a late start, its removal is on record as refused. A live launcher that follows that run cannot remove the container at the end, a later `recheck` does.
- With a slow engine a verb can end up to nine engine calls after its deadline, because a deadline does not cut a call. With an engine that does not answer it is one call.
- Any container of the Project without a record now blocks `run`, also an ended one. The trial has no way out but a person.
- Slots that stay held with no built-in way out: an unanswered `create` whose container never appears (also after a refused connection), another engine ID, a damaged record. Deleting the record is not offered.
- Supported is one account of the Box. Another account has another record, the engine name still admits only one run, and its `recheck` touches nothing.
- Between the identity check and the request there is a gap no client can close.

Not proven: anything on a real engine, mainly that a taken name is refused for two requests at the same moment, that `rm` without force and a late `start` exclude each other, the wording `Error response from daemon`, the state after a refused start, a restart of the engine or of the Box. Real T3. Real memory pressure. That any reserve is enough. macOS, native Linux, the real image with the user `node`. H7 was not run.

2026-12-28 — Targeted check by Codex on `be2e532`: the whole suite passed 55 of 55 in one run (26.10 s), two sets of its own reproductions (3.85 and 6.42 s, 36.37 s over three offline containers, fake engine only) confirmed the fixes of A–D and found three more faults and one needless wait. The green cases did not cover them. The owner agreed with all four fixes.

2026-12-28 — Fixes of the four points by a native Opus 5.6 agent at high effort, checked by the orchestrator, in [trial-08](../trial-08/RESULTS.md) only. The issue stays `in-progress` and its criteria stay open until the targeted confirmation by Codex.

- 1, a fresh reading before `create`. The early `before-setup` refusal stays. After `info` and `ls` the launcher measures again (`before-create`) and the step `reserved → creating` relies on that reading: one attempt on the lock, the age checked under it, a new reading after any contention, all inside the one `--settle` deadline. Too little room there gives the slot back as `NO-CAPACITY slot=free`, and the engine saw `info` and `ls` only. No cgroup read and no engine call under the lock.
- 2, a record must agree with itself. Withdrawn from `reserved` allows no engine, ID, refusal, removal or exit code. A refused `create` allows no ID, removal or exit code. `running` without a withdrawal allows no removal. Such a record is `STATE slot=held` for every verb that reads the record, the file stays as it is, no engine call. The two releases without a question to the engine also need a record without an ID. Withdrawn from `creating` with a late ID and a recorded removal still works. When another client already recorded the ID, a later refusal of `create` is not stored as a proof and the engine decides. `measure` only measures and does not read the reservation.
- 3, the state of a row. The outcome of a look (unknown, mismatch, absent, present) and the state word of the engine are two fields. Known are `created`, `running`, `paused`, `restarting`, `removing`, `exited`, `dead`. Any other word, also `absent` or an empty one, is no usable answer: the slot stays held, the phase is not moved, no output is read, nothing is started or removed. Only an empty listing from the recorded engine means absence. A later look with a known state goes on as usual.
- 4, a refused removal. A client that may not ask again answers `UNCERTAIN slot=held` at once and names the later `admit.py recheck` that finishes the cleanup. A late start keeps `RUNNING`, the slot and the follow, and after that run ends the client shows output and exit code and leaves the removal to a later `recheck`. No removal is repeated. A lost reply is still only watched by everybody. `recheck --wait 500` is described as a budget for waiting, not an absolute end of the client.

Proof: one run of the whole suite, 66 of 66 in 30.9 s of the 720 s budget, in one offline container `memp0-08-*` without a Docker CLI or socket, against the fake engine only. No failure, no corrective run. 11 cases are new and one is renamed, written by the same agent together with the change and not run against `be2e532`, so they are not an independent check. The end of the watch after a refusal is shown by counting engine calls under the default `--follow` and `--wait 300`. A Python syntax check and `git diff --check` are clean, `run.sh` did not change. The orchestrator read the whole diff of the program, the fake, the tests and the results, and did not repeat the suite.

Points for the reviewer:

- A refusal of the removal that cannot be recorded because the lock is busy counts as a lost reply, so nobody may ask again. Unchanged, now stated in the results.
- Two new cases wait `FRESH + 0.1 s` on purpose so that a reading grows too old, as one older case already does. Every other order is driven by gates.
- The earlier point about looking until the deadline after a refused removal no longer describes the program. The points about engine calls past a deadline, slots held with no built-in way out, one account and the gap before a request still stand.

Not proven: as above, plus that the engine never shows another state word in `container ls`, and that a client ends within the limit of a T3 shell call, because `--follow` and `--wait` do not include the last engine calls. H7 was not run.

2026-12-28 — Confirmation by Codex on `1b1e069`: all four points of the second review are confirmed (its own reproductions 7.16 s, 16 selected cases 16 of 16 in 8.39 s, two race variants 2.77 and 0.98 s, 19.30 s over four offline containers, fake engine only, the whole suite not repeated). One finding is left in criterion 3: after an error answer to `create` the launcher freed the slot although the fake engine had made the container of this run, so the only link to it was lost. No work started and no two runs met. The owner asked for a fix of this finding only.

2026-12-28 — Fix by a native Opus 5.6 agent at high effort, checked by the orchestrator, in [trial-08](../trial-08/RESULTS.md) only. The issue stays `in-progress` and its criteria stay open until Codex confirms this one case.

- A refused `create` is recorded as before, but it no longer frees the slot without a question. The withdrawn run is looked up by its token with the usual identity rules. A verified empty listing gives `NOT-STARTED slot=free`. A container of this run goes the way of a late `create`: verify, record the ID with the intent, one removal without force, look, and the slot is free only after the confirmed removal. The write of the ID drops the recorded refusal, the one field of a record that may disappear. A failed listing, another engine, a mismatch or an unsupported state give `UNCERTAIN slot=held` and leave token and refusal on record, so a later `recheck` finishes it either way. The run sends no `start` and no second `create`.
- Beyond the finding, needed by it: an empty look frees nothing when another client recorded an ID of this run since (`Slot.release` gets the ID the proof is about).
- After the refusal the launcher still lists the Project once. A container of another run there is `BUSY` and is not touched. When that listing fails, the launcher says that another container of this Project is possible.
- The control case stays: when another client recorded the ID first and its removal is unanswered, the launcher holds `UNCERTAIN slot=held`, a `recheck` does not repeat the removal and `run` stays `BUSY`.

Proof: one targeted run, 20 of 20 in 12.3 s of the 720 s budget, in one offline container `memp0-08-*` without a Docker CLI or socket, against the fake engine only. No failure, no corrective run. 5 cases are new, 3 changed, 12 directly affected ones unchanged. The whole suite was not repeated on purpose, so the other 51 of 71 cases last ran on `1b1e069`. The new cases were written by the same agent together with the change and were not run against `1b1e069`. A Python syntax check and `git diff --check` are clean, `run.sh` and the fake did not change. The orchestrator read the whole diff and did not repeat the run.

Points for the reviewer:

- Two orders are not tested: the own look fails while another run's container is listed (the result is then `UNCERTAIN slot=held`, `BUSY` is only a progress line), and the Project listing fails while the own look then works (`NOT-STARTED slot=free` with the warning).
- A refused `create` with a failed look and no container holds the slot until a `recheck` gets a verified empty listing from the recorded engine. With another engine ID it stays held, as before.

Not proven: an error answer to `create` together with an existing container comes from the scenario of this prototype and its fake engine. Nothing claims that a version of Docker behaves so, that is a point for H7, which was not run. Also not proven: that a refused `create` cannot make its container after the verified empty look, when the slot is already free. The next `run` would then answer `BUSY slot=unknown` and touch nothing.

2026-12-28 — Confirmation by Codex on `fdea9ac`, closing comment. `git diff --check 1b1e069..fdea9ac` is clean. 7 of 7 targeted scenarios passed in 9.24 s including setup and the check of the cleanup, in one offline container (local `golang:1.22`, UID 65534, tmpfs, no Docker CLI or socket), against `fake_docker.py` only. Six are its own, one is a case of the repository. H7 was not run.

1. An error answer to `create` with the container of this run already made, launcher alone: one removal without force, absence verified, `NOT-STARTED slot=free`, and a new run passed.
2. The same with a second client that only saw the container through `recheck` before the error came back. No start of the first run and no second `create` in either.
3. Another client recorded the ID and the reply to `rm` was lost: `UNCERTAIN slot=held`, no second `rm`, the next `run` is `BUSY`. After the container was gone a check gave the slot back and the following run passed.
4. Listings fail after the refusal while the container exists in the fake. The link survived, a `recheck` after the recovery removed it, and the next run passed.
5. A live run of another client on the same engine, the Project listing works and the look by the own token fails: `UNCERTAIN slot=held`, after the recovery `recheck` confirmed that no container of this run exists. The other client ran on and cleaned up itself.
6. The same collision with the failures the other way round: the Project listing fails, the look by the own token works, `NOT-STARTED slot=free` with the warning. In 5 and 6 a further `run` during the other client's run refused the work without a `create` or `rm`. Both orders the last comment named as untested are now checked against the fake.
7. `an_old_empty_look_does_not_free_a_container_seen_since` passed. The change of `Slot.release` is justified for this race: an older empty look does not free the slot after a second client recorded the ID.

The orchestrator ran the 20 targeted cases on `fdea9ac`, Codex these seven scenarios, and the two sets overlap. No run has all 71 cases green on one commit: 66 of 66 ran on `1b1e069`, and 51 of the 71 did not run again after the last change. Together with the earlier evidence the owner and Codex take the five criteria as met **for the isolated prototype**, and the issue is `done` in that scope. No test ran for this closing.

Open on purpose, before anything of this is installed: H7 and every claim about a real Docker, real T3 and the time limit of its shell tool, and whether a container can still appear after a refused `create` and a verified empty listing. The limits stay as written above: an unknown engine, a damaged record, orphaned containers and an unanswered request hold the slot with no built-in way out.
