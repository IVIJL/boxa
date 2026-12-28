# 09 — Cancel only a verified disposable run under its agreed contract

Status: in-progress

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md)

## What to build

Build a scoped recovery path on top of managed admission. At explicit
enrollment record a cancellation policy, the specific owned target, allowed
triggers, grace period and permitted escalation. Keep all other work
warning-only. Project-wide memory readings cannot identify a culprit.

## Acceptance criteria

- [ ] Exercise a deterministic cancellation contract on one enrolled run, for example a pre-agreed runtime deadline or measured task-specific budget. For pressure, require independent run-specific evidence and an agreed trigger. Without attribution, warn and refuse new heavy work. A Project threshold, PSI, max growth, lost sample or high CPU alone never authorizes termination.
- [ ] Use a bounded run-local supervisor or dedicated disposable Inner. Validate run handle, immutable identity, generation and exclusive ownership before every action including escalation. Respect a bounded graceful stop first. A Job is eligible only when explicitly enrolled, disposable and verified including its actual workers.
- [ ] Record a bounded diagnostic before acting, with the run identity, reason, evidence and outcome. No prompt, command line, private environment or uncontrolled log content. After loss of control show unconfirmed cleanup, stop destructive retries and retain the reservation until reconciled.
- [ ] Use fakes to demonstrate a valid cancellation, uncontrolled bystander consuming the reserve, ambiguous attribution, quiet recovery, stale ID, PID reuse, shared container, interrupted launcher, hung control call, independent Job and concurrent service. Every bystander remains untouched. No user-wide signals, outer stop, host action or cancellation merely because T3 was interrupted.
- [ ] Document limits of best-effort recovery in the same cgroup and what the user sees. Preserve defaults. No live destructive tests or release without [host validation](../host-checks.md).

## Blocked by

[08 — owned admission](08-admit-one-owned-run.md). The optional continuous observation trial is independent.

## Comments

2026-12-28 — Owner approved automatic cancellation exclusively for opted-in disposable work with an agreed trigger and proven ownership. A running agent or shared stack is ineligible.

2026-12-28 — Prototype built by a native Opus 5.6 agent at high effort, checked by the orchestrator. Program, fake engine, tests and results: [trial-09](../trial-09/RESULTS.md). Everything is under `.scratch/memory-pressure-livelock/trial-09/`. Nothing is installed or shipped, no file of `trial-08/`, `scripts/`, the image, T3, Jobs, docs or an ADR changed. The issue stays `in-progress` and its criteria stay open until the independent check by Codex.

What it is: `enrolled.py run … --max-runtime S --grace S --after-grace kill|leave -- COMMAND`, the admission of 08 by import plus one contract, with `status`, `recheck` and `withdraw`. All three options are required and have no defaults. A plain `admit.py run` has no contract and is never stopped, also not by `enrolled.py recheck`.

- One trigger: the agreed maximum runtime of this one run has passed. One function decides, from the contract, the bound start and the clock. Memory, PSI, CPU, a lost sample, a lost connection, a dead launcher and an interrupted client cannot reach it. Pressure on the Project gives one warning line and one calm line, and new heavy runs are refused by the admission of 08.
- Time: runtime counts on the monotonic clock from the launcher's first verified look at the running work, stored with the kernel boot ID. Waiting for the slot or capacity, setup, a lost `start` reply, `--follow`, `recheck --wait` and call limits are not runtime. Another boot ID, another Container run id or a mark in the future make the start stale: warn only. A start that its launcher never bound is never stopped.
- Target: token, Project, Container run id, engine ID, full Inner ID, `.Created` and `.State.StartedAt`. A second start of the same ID is another run. Before each request the look of 08, a fresh inspect and, under the lock of the slot, the record and the contract are checked again.
- Stages: one `docker container kill --signal TERM`, never `docker stop`. After an accepted TERM and the grace, with `kill` and a new verification, one `--signal KILL`. Each is written before it is sent and sent at most once per run by anybody. No answer means control is lost: nothing is repeated and nothing harder follows, `UNCERTAIN slot=held`, a bounded `recheck` is offered. A refusal with the run still going is final. The slot is free only after the removal that 08 confirms, then the next run is admitted.
- Result: one new outcome `CANCELLED` (88) with `stop=` and `stop-reply=`, when the run ended and a request may have had an effect. It does not claim that the stop ended the work.
- Diagnostic: `enrolled.json` beside the slot record, closed shape, under 4 KiB, the latest enrolled run and the last earlier run with a stop decision. No command, image, bind, working directory, environment or output. An intent that cannot be written sends nothing.
- There is no permanent watcher. Only a running client acts: the launcher during `--follow` or a later `enrolled.py recheck`.

Proof, 24.7 s of the 720 s budget, in offline containers `memp0-09-*` without a Docker CLI or socket, against the fake engine only: run 1 gave 35 of 36 in 19.4 s, run 2 the failed case and one new one, 2 of 2 in 2.6 s, run 3 one more new case, 1 of 1 in 2.7 s. **No run has all 38 cases green together.** The first failure, verbatim: `assert run["graceful"]["reply"] == "refused" and "is not running" in run["graceful"]["error"]`. It was a fault of the program: the stored start of the engine's error text ended before the reason, IDs in it are now cut to 12 characters. Run 3 belongs to a fault the orchestrator found by reading: a client with an old look at a run that had moved to `lastDecision` would have ended with a `KeyError` and no RESULT line. The guard and its case came after runs 1 and 2, and the case was not run against the program without the guard. The suite of 08 was not run, its files are byte-identical. `shellcheck -x`, a Python syntax check and `git diff --check` are clean. The orchestrator read the program, the fake, the test entry, the harness, the key cases and the results, and repeated nothing.

Points for the reviewer:

- `enrolled.py` replaces three names inside the imported `admit` module at run time (`say`, `parser`, `Admission`). No 08 file changed for it.
- Enrolled runs are created with `--init`, so that TERM reaches the command. That is the only difference to the `create` of 08, and it is untested on a real engine.
- After an ignored TERM with `leave`, and after a refused stop, every later `recheck --wait` answers at once.
- A damaged `enrolled.json` is `STATE` for every verb of `enrolled.py` but `measure`, also for the cleanup of 08 through it. `admit.py recheck` still works, stops nothing and calls a cancelled run `FINISHED`.
- If the wait of a client ends while its look is held, it answers `RUNNING slot=held` for a run that may be over. That comes from `settle` of 08.
- If a fault of the directory also blocks the slot record while the run ends, the last line is `STATE slot=unknown` without the `stop` fields.
- No case covers: a failed write of the final outcome alone, a refused KILL, a KILL with a silent or absent engine, an interruption of the client past the deadline.
- Each of the two coding agents ran one read-only `docker` command in the shell of the Box outside the allowed two (`docker image inspect golang:1.22 --help`, `docker images golang:1.22`). Nothing was changed by them.

Not proven: anything on a real engine, mainly how Docker answers `kill` for TERM, for KILL and for a container that is not running, whether KILL answers before the end, `--init`, `.Created` and `.State.StartedAt` as identities, a start by hand before the binding look, the gap between verification and request. Real T3, real memory pressure, a suspended or rebooted machine, macOS, native Linux, the real image. A Job cannot be enrolled here and no Job record is read. The simulation does not protect the machine: client, engine and run share one Memory limit and stall together. H7 was not run.
