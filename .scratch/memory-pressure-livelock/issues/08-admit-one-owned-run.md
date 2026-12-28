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
