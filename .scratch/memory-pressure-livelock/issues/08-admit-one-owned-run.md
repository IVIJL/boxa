# 08 — Reserve capacity for one explicitly managed heavy run per Project

Status: in-progress

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0037](../../../docs/adr/0037-container-owned-jobs-replace-codex-mcp-server.md)

## What to build

Trial admission for an opt-in disposable heavy step, usable in a terminal
or under T3. Fix the [launcher lifetime gap](../evidence-wsl.md#lock-lifetime).
The owner is the actual run. A launcher lock may serialize transitions but
cannot serve as proof the step ended. Preserve existing independent Jobs,
ordinary tools and services. No cancellation in this issue.

## Acceptance criteria

- [ ] Check live outer cap, Effective usage, proposed demand and reserve before setup, admission and after waits. Use the existing Project limit. Compare example reserves of 10/20/30% with small and large fixture limits. Never assume 8 GiB or substitute system RAM. Handle missing readings, unlimited cgroups and a changed limit explicitly.
- [ ] Atomically reserve a unique run before expensive setup and launch. Bind it to one dedicated disposable Inner ID and generation with a run-specific handle. Return busy promptly or wait only within an explicit budget. A separate Project proceeds independently.
- [ ] Handle a lost create/start reply, concurrent contenders, parent exit or SIGKILL, T3 interruption and cleanup in progress. A stale PID, name, timer, file lock or terminal Job record cannot free the slot. Confirm absence or completion of the actual workload. An uncertain result holds the slot and gives a bounded reconciliation path.
- [ ] Demonstrate the two-contender race, controller failure, stale and replaced records, limit reduction during wait, unavailable Docker and unrelated ongoing services using deterministic fakes. No interference with other Projects or Jobs. Prove a normal completion permits the next run.
- [ ] Document opt-in entry points, visible refusal and safe recovery. No blanket agent restrictions, hard-coded CPU IDs, host socket, broad process cleanup, service changes or automatic enrollment of existing commands.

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
