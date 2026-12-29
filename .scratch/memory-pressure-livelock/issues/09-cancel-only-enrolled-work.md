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

2026-12-28 — Independent check by Codex on `90acc07`: the suite passed 38 of 38 in 21.94 s, and fourteen scenarios of its own found faults in four groups. A: a stop that is sent by container ID is not bound to one start. A TERM hit a second start that the launcher had bound by mistake, a KILL whose reply was lost landed on a second start later, and after a restart the output and exit code of the second start were shown under the old token and the container was removed. B: a time in the file could permit a KILL, and engine times that are no calendar times were bound. C: a refusal text of the engine went into the file and the output. D: a late reply left result and status in disagreement, and an interruption was not told apart from an earlier request that had worked. Steps and results: [history in RESULTS.md](../trial-09/RESULTS.md#history-the-first-design).

2026-12-28 — Rework by a native Opus 5.6 agent at high effort, checked by the orchestrator. The issue stays `in-progress`, every criterion stays open, this is not a claim that any of them is met.

Decision on A, by the orchestrator after reading the review and the program: **a stop sent by ID is a no-go.** The engine resolves the ID when the request lands, no check before it and no lock among our clients binds it to one start, and a request whose reply was lost cannot be recalled. `enrolled.py` now sends no stop at all, and the fake of 09 has no `kill`. That no request is sent is a safe refusal, not a proof of a working authorised cancellation.

Beside that, a model of the alternative the review proposed: a supervisor that belongs to one start from its creation (`limit.py`). The contract reaches the start at `create`, the supervisor counts on its own clock, requests TERM for its own child at the agreed runtime and one KILL after the grace if the contract says `kill`, records each intent before it signals, reads no file to decide, and a second start with the same contract does no work. Its authority would end with the start because it signals only its own child, its end is the end of the start, and no request crosses from outside. That is reasoning, not proven. The decision is real code, the process side is simulated: no image has the supervisor, Docker has no runtime limit per start and no conditional kill.

The client only observes, warns, attributes and cleans up. Before it reads a result and again before `rm` it verifies the start by a fresh `inspect`: full ID, `.Created`, the `.State.StartedAt` that its launcher bound, no marker of a second start, a usable report. A changed start, an identity contradiction or an ended run whose start was never bound gives `UNCERTAIN slot=held`: no output, no exit code, no `rm`, no release, and a read-only procedure for a person. B: no time in any file can permit a stop, the report and the contract file are checked for order and bounds and a contradiction is `STATE` with no cleanup, engine times must be real calendar times, the zero time counts only before a start, the bounds of the contract have one source (`grace` 1 to 3600). C: only fixed descriptions, no text of the engine in a file or line of 09. D: a late client repeats the outcome on file with `slot=unchanged`, and `INTERRUPTED` says that the interruption stops nothing and the deadline stays.

Proof, 25.0 s of the 720 s budget, against the fake engine only, in offline containers without a Docker CLI or socket: run 1 the whole suite as it was then, 39 of 39 in 22.2 s, run 2 only the four cases added after it, 4 of 4 in 2.8 s. No case failed. **No run has all 43 cases together.** The cases were written by the same agent as the program and none ran against a program without its fix, so the only proof that the first design failed is the review. The suite of 08 was not run, its files are unchanged. Syntax check, `shellcheck -x` and `git diff --check` are clean. The orchestrator verified the model from the transcript (41 calls of `claude-opus-5-6`, none in the background, two `run.sh` calls), read `limit.py`, `enrolled.py`, the fake, the harness, the cases for A to D and the results, and repeated no test.

Points for the reviewer:

- A container that vanished before any client had verified its start and requested its removal gives `RESULT-UNKNOWN`, where 08 would say `FINISHED command-exit=unknown`.
- One more identity check than asked: an exit code in the report that differs from the one of the engine counts as a changed start.
- A failed `inspect` before the start now holds the created container (`UNCERTAIN`) until a `recheck` can verify it, it is not removed blind.
- A start whose supervisor could not create its report ends with 125 and the result word is `FINISHED command-exit=125` with a note that the command did not run.
- `withdraw` on an ended, unbound run in the phase `starting` still writes the fence of 08 into `slot.json`. The answer is the same and nothing is released. Found by reading, no case.
- A plain `admit.py recheck` on an enrolled run knows no start identity. It reads, attributes and removes after a restart, and a removal it requested makes a later `enrolled.py` trust that start.
- Between the last check and `rm` a second start that began and ended would lose its evidence. `rm` goes without force, so it cannot end work.
- A second start that replaced the first before the launcher looked, left no marker and whose first start wrote no exit code would be bound by the launcher.
- `IMAGE <supervisor> ...` makes the supervisor the first process only for an image without `ENTRYPOINT`.
- The wall-clock margin of the client warnings is 30 s. `enrolled.json` is version 2. The report directory is deleted once the outcome is on file.
- No case covers a failed write of the outcome alone or a client that dies right after it gave the slot back.
- After the agent returned, the orchestrator listed containers named `memp0-` once with a read-only `docker ps` to confirm that none was left. The agent itself ran no `docker` command beside `run.sh`.

Open for the owner: where a real supervisor would come from (the image, or a read-only bind of one program), and whether 09 should end as a negative result for stops from outside. Not proven: anything on a real engine or with a real supervisor, real T3, real memory pressure, a suspended or rebooted machine, macOS, native Linux. H7 was not run.

2026-12-29 — Second independent check by Codex, on `b7a9ad8`: the whole suite of 09 once, 43 of 43 in 26.42 s, the suite of 08 not run, then 13 scenarios of its own in two runs (3.23 s and 5.48 s), 35.13 s in total, offline Inner containers without a Docker CLI or socket, everything simulated. One more attempt at two failures right after the slot was given back was interrupted after 1.43 s without a result, so **a failed write of the final outcome and the death of a client right after the release are not verified on any revision**. It confirmed the no-go for stops by container ID and found four faults. 1: the supervisor counted the runtime from before its first record and the grace from before the intent was written, so a slow write gave TERM at the start of the work, KILL in the same second as TERM, and a signal to a child that had ended. 2: with `enrolled.json` missing or naming another token, a fresh `enrolled.py recheck` used the rules of 08, printed the output of a second start, removed the container and said `FINISHED slot=free command-exit=29`. 3: a lost or refused answer to `create` ended in a `TypeError` traceback although the look had found the object. 4: a command that returned 125 and a start that never ran its command gave the same `FINISHED command-exit=125`.

2026-12-29 — Fixes by a native Opus 5.6 agent at high effort, checked by the orchestrator. The owner agreed with the recommended decision: the no-go for stops from outside by ID stays, the client gets no way to end work, the supervisor stays a model, its delivery by an image or a bind is not designed here, and pressure of the whole Box permits nothing. The issue stays `in-progress`, every criterion stays open.

- 1: the runtime counts from the clock reading after the command was started, the grace from the reading after the TERM call returned. After the intent is on disk the clock and the child are checked again. A stop in the report has `sent`, without it it is an intent: no KILL follows it, the client never calls it a signal and such a run is not `CANCELLED`. A failed signal call or a clock fault before the signal is never repeated or followed by anything harder. Report version 2, `enrolled.json` version 3.
- 2: an enrolled run has two signs that do not need `enrolled.json`: its report directory and the label `boxa.admit.contract=required` on its container. With a sign and no contract for the token: `STATE slot=held`, no `logs`, no exit code, no `rm`, also on a repeated `recheck` and on `withdraw`. No usable answer about the label: `UNCERTAIN slot=held`. A plain run of 08 works as before with one more read-only `inspect` per client. No file of 08 changed.
- 3: the client works with the ID of the look, which verified the name, all labels and the engine. `create` and `start` are never repeated. The late container is removed only in the state `created` without a start, then `NOT-STARTED slot=free` with one RESULT line.
- 4: the exit code of the command is the one in the report, that of the container is only a cross-check. A proven start without a report or without an `end` is `RESULT-UNKNOWN command-exit=unknown` in the last line, in `enrolled.json`, in `status`, for a late client and as exit code 86. When `logs` fails, the error of the engine is not replayed as output of the work.

Proof: one run of 26 of the 52 cases by name, the 10 new ones and the 16 existing ones touched most directly, 26 of 26 in 19.5 s of the 720 s budget, against the fake engine only, in one offline container. No case failed, nothing ran twice. **The whole suite did not run on this revision.** The other 26 cases passed on `b7a9ad8` only, and all of them that start a client go through changed code. The new cases were written by the same agent as the fixes and did not run against the program without them, the failures on `b7a9ad8` are the proof of Codex. The suite of 08 was not run. The agent ran no `docker` command beside the one `run.sh`, the orchestrator ran none.

Correction of an earlier claim here ("no text of the engine in a file or line of 09"): no text of the engine is in `enrolled.json` or in a line that the code of 09 writes. Through the paths inherited from 08 a marker in the error answer of `create`, `rm` and `logs` showed up in the output of `enrolled.py`, for `rm` also in `slot.json`. This revision changes only `logs` of an enrolled run.

Points for the reviewer:

- With the directory sign the client answers `STATE` before any engine call, so its call log is empty, not `ls`, `info`, `inspect`. With the label alone it is those three.
- If `enrolled.json`, the report directory and the container are all gone, nothing says the run was enrolled and the rules of 08 release the slot. By reading, no case.
- With only the label left in the phase `starting`, `withdraw` writes its fence of 08 before it asks. Nothing is released. By reading, no case.
- The `STATE` for a missing contract has no built-in way out, a person decides.
- If the clock fails right after TERM was delivered, `sent` holds the last good reading, the run counts as cancelled and no KILL follows.
- `began` is read before the first record, so the warning about a late supervisor can come too early after a very slow first write. It is a word only.
- When `logs` of an enrolled run fails, the cleanup goes on as in 08 and that output is lost with the container.
- Unchanged limits: the window between the last check and `rm`, and the original `admit.py` of 08, which knows neither the contract nor the label.

Blocking a deployment, each alone: no supervisor exists (image or bind, `ENTRYPOINT`, a real process), the window before `rm`, the `admit.py` of 08, nothing ran on a real engine and H7 was not run. No protection against a lack of memory is claimed.

Proposed end, for the owner after the targeted check: close 09 as a finished experiment with a negative answer for stops from outside, a limited proof for the model of a supervisor bound to one start, and no consent to deploy. The criteria that need a working cancellation on a real system stay unchecked and say so.
