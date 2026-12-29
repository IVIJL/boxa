# 11 — Coordinate the start of a Container with `stop --clean`

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 05](05-bound-normal-stop.md) · [ADR 0035](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## Problem

Left open by the two reviews of issue 05 as a decision before a release.
`boxa` holds no lock while it creates a Container. `boxa stop --clean` checks
that the name is free before every deletion, but a start of the same Project can
come between that check and the deletion after it. The new Container then loses
a volume, its routes or its HTTPS files. Docker refuses to delete a volume in
use, the local files have no such guard. The same short window is between every
check of the identity and the action after it.

Issue 05 documents this limit in `docs/docker-in-docker.md` and does not close
it: a global lock or a change of the start was out of its scope.

## What to build

A start of a Project and a deletion of its data cannot run at the same time. A
start during `stop --clean` of the same Project waits or refuses with a clear
message, and `stop --clean` deletes nothing of a Project whose start is under
way. Other Projects are not held up. A lock that its owner left behind does not
block the Project for good.

Open at triage: one lock per Project or a marker of the deletion, how long a
start waits, and whether `boxa remove` takes part.

### Owner decisions, 2026-12-29

These answer the three questions above and bind the implementation.

- One mutual exclusion per resource of a Project, keyed by the names that share
  data. The hash of the absolute path alone is not enough: two paths with the
  same last name, normalisation, older names and the double mapping in
  `resolve_removal_target` are part of the key. With more than one lock the
  order is stable. An unclear key refuses before the destructive step.
- The second operation is refused at once, with the reason and the advice to
  repeat it by hand. No queue, no automatic retry, no deferred deletion.
- `boxa remove` takes part with the same protection as `stop <project> --clean`:
  name, path, the picker, `--purge` and the guard of a changed mapping.
- Two ordinary starts of one Project do not create a second Container. The
  coordination of a wake after the first message stays.
- The lock covers the first real change up to the last change of a resource:
  the restart of an exited Container, the replacement, routes, HTTPS and the
  registry. It is free before the `exec` of the interactive shell. It is not
  held for the life of the Container, during a human's choice or by a
  background process. After the choice and the lock the original target is
  verified again.
- The lock lives in private host storage. Never in the checkout, in a directory
  shared with an agent or inside what is deleted. No user-supplied name is used
  as a path.
- No new mandatory Python, GNU `flock` or `timeout` in the base CLI. Linux, WSL
  and macOS stay supported, a platform that is not at hand is deferred by name.
  A lock that cannot be taken safely is never skipped silently.
- A dead owner leaves no permanent block. Work that still runs does not lose
  the protection because its wrapper ended. After an uncertain result nothing
  is deleted and success is never guessed from the age of a lock.
- The ordinary stop, attach, ordinary use and other Projects behave as today.
- Entries to check: `auto`, `attach`, `restart_exited_container`, `--t3-start`,
  `stop_single_container`, `delete_stopped_project_data`, `remove_target` in
  `docker-run.sh`, `scripts/t3.py`, `scripts/t3-host-lab/projects.py` and the
  temporary `docker start` of a non-catalog install in `scripts/mcp-cli.sh`.
  `ensure_container` creates the T3 history volume before `--t3-start`, so a
  lock around `docker run` alone is too late.
- If a reproducible loss of data under ordinary concurrent work remains, the
  work stops there with the reproduction and a decision for the owner.

## Acceptance criteria

- [x] A start of a Project during the data deletion of `stop --clean` for the same Project does not end with a Container that misses a volume, a route or an HTTPS file. Proven with fakes that hold the deletion.
  Until 2026-12-29 open, because HTTPS is off in the fakes of the repo and no certificate was created in a proof. Closed by two things outside the suite: a one-off run of Codex on `4de4096` with HTTPS on and a held `volume rm` (refused start, complete repeat with a new certificate, key 0600 and the websecure route), and H4b on the host with a certificate of a private mkcert CA after the repeat through Lab. The repo still has no case with HTTPS on.
- [x] A new shell, `boxa t3` or Lab does not enter a running Container while a living `stop --clean` or `remove` holds the lock of its data. An attach without a deletion, during a start and next to a dead owner works as before.
  Added on 2026-12-29 after H4b. Proven with fakes at a barrier before the outer stop. The repeat on the host is planned in `host-checks.md` and not run.
  Open again on 2026-12-29: the check by Codex on `60ea96c` entered through the list when the following `docker ps` failed or said nothing. Fixed, the three answers of Docker are a case in the repo now. Left open until Codex has checked the fix.
  Closed on 2026-12-29: Codex checked the fix on `cd287fa` with fakes, and the repeat of H4b on the host refused the new CLI by directory and by name and the candidate Lab function during a living clean, see [the result](../host-checks-cd287fa.md). The scope is an entry while the deletion already holds the lock, not a deletion that starts after the look.
- [x] `stop --clean` deletes no data of a Project whose start has begun, and says so with a non-zero exit.
- [x] A start or a stop of another Project is not delayed.
- [x] A `boxa` process that was killed while it held the lock does not block the next start or stop.
- [x] The ordinary start and the ordinary stop keep their output and exit status.
  The existing suites pass unchanged. A comparison of 30 scenarios against `ce03330` by the coding agent showed the same output, exit status and changing Docker calls. That comparison is not a test in the repo. One visible difference only when a question is shown: it comes before the "Memory limit" line.
- [x] `boxa remove` of a Project whose start has begun deletes nothing and exits non-zero, by name, by path and from the picker, with and without `--purge`. A start during `remove` is refused the same way.
  Proven by name and by path, a start during `remove` is refused, and after the fixes of 2026-12-29 a choice in the picker that was made before or during another command is refused. There is no `--purge` flag, the choice of all paths stands for it.
- [x] The refused operation has no side effect: no Docker call that changes anything, no file removed, no route or registry entry changed. The message names the Project, the reason and the manual retry.
  Open again on 2026-12-29: the check by Codex on `60ea96c` showed that the refused entry still changed the Memory limit of the Container being deleted, through the limit check at the start of every command. Fixed, with a case in the repo. Left open until Codex has checked the fix.
  Closed on 2026-12-29: Codex checked the fix on `cd287fa` with fakes, in both directions of the limit and with `boxa mem set` and `unset`. The side effects are meant for the protected Container. The ordinary limit change of another Project and the read-only `exec` of `boxa ls` for the MEM column stay.
- [x] Two starts of one Project at the same time end with one Container.
- [x] Two names or paths that map to the same data take the same lock, two Projects with different data do not. Proven with a same last name in two paths and with the alias of `resolve_removal_target`.
- [x] The lock is free before the interactive shell is `exec`ed and during a blocked choice in a picker. The target chosen before the lock is verified again after it.
- [x] The T3 history volume and the temporary start of `mcp-cli.sh` are inside the protection or documented with their limit.
- [x] Proofs use barriers, not blind waits. Fakes only, no Docker socket, no live start, stop or removal.

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md) and its independent check.

## Comments

2026-12-28 — Opened by the orchestrator from the second review handoff of 05.
Not part of the current batch.

2026-12-29 — Triaged by the owner through the handoff `memory-p0-11-10`. The
decisions are in "Owner decisions" above, the criteria below the original five
were added from them. Status `in-progress`, coding by native Opus 5.6 at high
effort, first of the last planned batch 11 then 10. The issue stays
`in-progress` until the independent check by Codex.

2026-12-29 — Implemented, in the commit of this issue on top of `ce03330`. Coding
by native Opus 5.6 at high effort, read from its transcript, in three steps: a
map with a design, the implementation after the orchestrator's corrections, one
fix after the review of the diff.

What it is. A new `lib/project-lock.sh`, one lock for the sanitized name that the
Container, the volumes, the routes and the HTTPS files are named after, in
`~/.local/state/boxa/project-locks/p-<name>/`. An entry is a symbolic link with
the owner in its text: operation, PID, process group when the owner leads it, boot
and start time. A start, `boxa stop <project> --clean`, `boxa remove` and the
temporary start of `boxa mcp install` take it. The second operation is refused at
once with exit 1, `--t3-start` with 75, and names the Project, the running command
and the command to repeat. Nothing waits. `_boxa::with_pid_lock` was not used: it
waits about 10 s, gives the lock of a dead owner away while its children still
work, and clears foreign traps. No SHA-256 tool is needed for the key.

- Start: lock after the check for a running Container, state read again, then the
  restart or the creation up to the last connection step, released before the
  shell. Questions about hook files and old SSH keys are asked with the lock free
  and before any resource step, the state is verified again afterwards.
- `stop --clean`: the guarded worker takes the lock before the first change and
  holds it to the last deleted file. A plain stop and `stop --all` take none,
  `--all --clean` is refused as before.
- `remove`: the choice first, then the lock of every name it resolves to in
  sorted order, then everything is resolved again and compared with what was
  shown. A difference deletes nothing.
- T3: the history volume is created by the launcher under the lock, with the
  same label, `scripts/t3.py` checks the label before and after. Lab shows a
  Czech message for the refusal.
- MCP: the temporary `docker start` is under the lock, and the later stop only
  hits the Container it started, by ID and start time.

Corrections by the orchestrator: no new refusal of a foreign T3 volume in a
terminal start, `sha256sum` with the `shasum` fallback in the launcher, no hash
tool as a new dependency of a start.

Proof, fakes only, offline `golang:1.22` containers without a `docker` binary,
files on stdin, 194 s of the 720 s batch budget (181 s by the coding agent, 13 s
by the orchestrator): `tests/project-lock.sh` 39 of 39, `tests/test_project_lock.py`
with barriers on FIFOs, `tests/remove.sh` 143, `tests/ssh.sh` 219, `tests/naming.sh`
97, `tests/stop-all.sh` 95, `tests/auto-mode-args.sh` 50, `tests/test_t3.py` 11,
`test_remove_pty.py` 20, `test_stop_name_pty.py` 26, Lab `test_routing.py` 7, an
excerpt of `tests/stop-bounds.sh` 265. The first failure was a test that waited
for a zombie nobody reaped, fixed in the test and with `--init`. One real
finding: a refactor lost one of five prints of the SSH status, restored.
`bash -n` and `shellcheck -x` are clean. The orchestrator repeated the lock suite
and four flows, all passed.

Limits that stay, all in `docs/docker-in-docker.md`:

- A start that waits for an answer holds no lock. A deletion confirmed in that
  time wins, the start then verifies again and creates the Container anew with
  empty volumes. This follows the owner's rule that no lock is held during a
  choice. It is named here for the owner.
- Docker used without `boxa`, an IDE, another account or home directory, an
  older `boxa`, and a request that the engine finishes after its client is gone.
- A command that did not lead its process group and is killed with SIGKILL
  leaves no lock for its children.
- `boxa port` and a switch of HTTPS take no lock and can leave a stale route or
  certificate. `boxa uninstall` and the devbox migration take none.
- An attach during `--clean` works as before and ends with the Container.
- Not run: the rest of `tests/stop-bounds.sh`, the forge and MCP suites, the T3
  client, anything on a real engine, macOS (`ps`, `kern.bootsessionuuid`, a file
  system that ignores case, the real `shasum`) and native Linux. H4b in
  `host-checks.md` is planned and not run.

The status stays `in-progress` until the independent check by Codex.

2026-12-29 — Independent check of `9fcb4d1` by Codex, from `git archive`, four
own reproductions on `ProjectLockTest` in one offline Inner, 5.84 s. They are
not tests in the repo. All four showed unwanted behaviour, the handoff is
`memory-p0-11-review`. The owner approved the fixes A to D. They were made after
issue 10 was committed (`5c7feea`), by the same native Opus 5.6 at high effort.

- A. An old choice of `remove` deleted new volumes. Name, path and owner were
  equal again after a removal, a new start and a plain stop, and no Container
  existed at either moment. Fix: a link `generation` in the directory of each
  lock, with a text that never repeats. It changes after all locks are taken and
  before the first change, and again before the release. `boxa remove` notes
  the marks before it looks anything up and compares them under the lock. A
  difference deletes nothing and asks for a new choice. A mark of a command
  that still works is not noted, and one that cannot be read or written
  refuses. Cases: the reproduction, "Remove all", a picker opened during a
  start, a control run where only another Project changed.
- B. A child of a killed holder deleted a new route. The command did not lead
  its process group, so the lock was free while its `rm` was still pending.
  Fix: the locked part of `remove` runs through `_boxa::run_guarded` in a group
  that boxa creates, takes the lock in there, and checks before each deletion
  step that the main process lives. `stop --clean` already led its group in
  every call and got a case. The `sudo` password for the agent-browser logs is
  asked before the deletion now, under the same condition as before. Cases: a
  held `rm`, only the parent killed, PID unequal to PGID, for both commands.
- C. After a question another checkout of the same name was opened. Fix: both
  attach branches of `take_start_lock` read the ID and the Project path of the
  running Container first. Another or an unknown path is refused with exit 1
  and no shell, also for `--t3-start`, and the shell opens by ID. The ordinary
  attach by name and the first check before the lock are unchanged.
- D. The MCP cleanup stopped a replacement. Fix: it calls the verified stop of
  issue 10 with the ID and the start time read after its `docker start`, then
  `stop --shared-if-idle` once, and never a stop by name.

Proof, fakes only, offline `golang:1.22` containers: 107 s by the coding agent
and 70 s by the orchestrator, who ran `tests/project-lock.sh` and all 29 cases of
`tests/test_project_lock.py` on the final tree, all passed. Also green once:
`test_remove_pty.py` 20, `tests/remove.sh` 143, `tests/oom-sweep.sh` 75,
`test_review_launch` 41. The first failures were in new test code. No expected
result of an existing test changed, one barrier pattern of an MCP test was
widened. Static checks are clean. The batch stands at 531 s of 720 s.

Limits that stay:

- A start or an MCP install that does not lead its process group leaves no lock
  for its children after SIGKILL. By reading, they delete no volume, route or
  HTTPS file. No case proves that.
- Between the path check and the shell, limits and connections still go by
  name. An attach by name does not compare the path.
- The `sudo` prompt before `remove` has no case.
- A plain `boxa stop` takes no lock and changes no mark, so a choice of `remove`
  stays valid across it, as before.
- macOS and native Linux, a real engine, H4b.

### Check by Codex on `da38702`, a start with a directory took over another checkout

Codex confirmed the fixes A to D and found one more case
(`.scratch/tmp/handoffs/memory-p0-11-10-review-da38702.md`): `boxa <directory>`
attached to a running Container of another checkout with the same last name before
the lock, and restarted an ended one by its name. It does not claim that this batch
introduced it. The owner approved the refusal. Coded by native Opus 5.6 high.

- `check_container_path` compares the Project path of a Container of the name in any
  state. A running one is checked as the first step of the attach, before limits and
  connections. One that does not run is checked under the start lock, before Traefik,
  DNS, `docker start` and `docker rm`. Without a verified ID the restart is not
  entered, so a foreign Container is never deleted and replaced.
- The refusal is exit 1, also for `boxa t3 <path>`, where 75 stays for a busy lock.
  It names the other path, the command that opens it, and `boxa stop <name>` with the
  note that the data stays. No advice leads to a deletion.
- `boxa <name>`, the list, and the usual use of the same path are unchanged.
- Containers without the record: `BOXA_PROJECT_HOST_PATH` and the bind of the path at
  the same path are both in the first public release (`09eb61f`), so no published
  boxa made a Container without them. When the record is missing, a bind of exactly
  this directory at the same path or at `/workspace/<name>` counts, otherwise the
  start is refused and the message names `boxa <name>`.
- Created, dead and removing: a foreign Container was never deleted there, the start
  prepared Traefik and DNS and then failed on the name. The same check refuses first
  now. The own path still ends on the name conflict, as before.

Proof, fakes only, offline containers without a `docker` binary:
`test_a_start_does_not_take_over_another_checkout` (running, exited and created, all
without the shared-config mount, so a restart would have replaced the Container) and
`test_a_container_without_a_recorded_path`, with eleven existing cases, 13 passed in
10 s by the coding agent. The orchestrator ran the 13 other cases with a start once,
13 passed in 33 s, and parsed the `inspect` template with Go `text/template`
without an engine. A first run of the orchestrator failed and cost 100 s: its copy of
`jq` had no loader, so the fake registry could not be read. That was an error of the
run, not of the code. `shellcheck -x`, `bash -n` and `git diff --check` are clean.

Limits that stay: the `inspect` template was not read from a real engine, paused,
restarting, dead and removing are covered by reading only, `-ef` on macOS, a real T3
or Lab start. Two directories with the same last name still share their volumes
after `boxa stop`, as before.

The status stays `in-progress` until the next independent check by Codex.

### Check by Codex on `419cd63`, the advice for an unverifiable path named a command

Codex confirmed the refusal of another checkout on fakes, running and exited, and
found a wrong hint (`.scratch/tmp/handoffs/memory-p0-11-10-419cd63.md`). When the path
of the Container could not be verified, the message ended with "open it by its name:
boxa <name>". For a directory `work/update` that is `boxa update`, the update command.
`remove` and `uninstall` collide the same way. Codex ran none of the printed commands.
The owner approved the fix. Coded by native Opus 5.6 high.

- Only the two hint lines changed. The parser, the start, the ERROR line, the exit
  status 1 and the branch for another path are as they were. This corrects the bullet
  above that says the message names `boxa <name>`.
- The new text:
  `Check that this is the directory you mean and that Docker answers.` and
  `Then start it again from there: cd <directory> && boxa`, the directory printed with
  `%q`. The name of the Project never follows `boxa`.
- `docs/docker-in-docker.md` now says that `boxa <name>` does not open a Project whose
  name is a command of boxa.
- Older hints of other commands that put a name after `boxa` are not part of this
  batch, they stay for triage.

Proof, fakes only, one offline container per run: the new case
`test_an_unverified_path_does_not_advise_a_command_of_boxa` with the names `update`,
`remove` and `uninstall` reads only the text, asserts exit 1, no changing Docker call,
an unchanged tree and no shell. It failed against a copy with the old hint. With
`test_a_container_without_a_recorded_path`, 2 of 2 in two runs of the coding agent,
8.9 s. The whole suite runs once in the wider regression of this batch, see the
comment of issue 10.

The status stays `in-progress` until the final check by Codex.

2026-12-29, the wider regression. `tests/stop-all.sh` failed in one case, "attach to a
running Container exits successfully": its fake `docker` did not answer the `inspect`
of the path check that `da38702` added, so the start refused an unverifiable
Container, as designed. The suite had not run since then. It was the fake, not the
change. The fake now gives the ID and the recorded path for that case, the suite ran
once more alone, 95 of 95 in 9 s. The whole `tests/test_project_lock.py` passed, 32
of 32 in 73 s, with the six cases of `remove` that had not run after `419cd63`, and
`tests/project-lock.sh` 49. The table of the whole regression is in the comment of
issue 10. Still open: the criterion about HTTPS, no certificate was created in any
proof, and H4b.

## Host trial H4b on `4de4096`, a new caller entered a Container that was being deleted

2026-12-29. H4b ran on WSL, see [host-checks-result.md](../host-checks-result.md). The
exclusion of a start and a deletion, the repeat and HTTPS passed there. One case was
reproduced twice: a confirmed `stop --clean` held the lock and shut the Inner services
down, the outer Container still ran, and a new `boxa <directory>` got a shell while
`projects.regular_container(root, wake=True)` of Lab returned the ID as ready. In one
run the command in that shell got exit 137 after 13.57 s at the shutdown. No OOM, no
delivered prompt and no unintended loss of data was shown. The owner approved one
targeted fix.

The fix: a new entry looks once at the lock and takes none.

- `boxa::project_lock_deleting` in `lib/project-lock.sh` reads only. It says yes when
  the highest entry has an owner that still holds by the existing rules, its process
  group included, and its work is `clean` or `remove`. Also when the entry is not
  understood or the directory cannot be read. A living `start` or `mcp`, a dead owner
  and no entry say no. No directory, entry or `generation` is created or changed.
- `docker-run.sh` asks before anything is changed or connected: in the attach with a
  directory, in `boxa <name>` and for a running Container picked from the list. Exit
  1 with the reason and the command to repeat, exit 75 for the launcher of T3.
- `scripts/t3.py` asks the same function through bash and has no rules of its own:
  `ensure_container` for a running Container of `boxa t3`, and
  `projects.regular_container` of Lab before its identity probe, for every caller.
  Without an answer nothing is promised. Lab shows its existing Czech refusal. The
  overviews of the state do not ask.
- Nothing waits, repeats or queues, no shell holds a lock, no open shell is ended, and
  `boxa stop`, the start and the ordinary attach are unchanged. One expectation of
  `test_ordinary_commands` went away: it asserted the shell during a clean, which was
  this fault.

The boundary, also in `docs/docker-in-docker.md` and in ADR 0035: the look is one
moment. A `stop --clean` that takes the lock after it stops the Container with the new
shell in it, like any stop. Between the look and the shell the limits and the
connections are still set. After a restart or a creation the start releases its lock
and opens the shell without a second look. Not covered: shells opened earlier,
`docker exec` without boxa, and the commands that only work in a running Container
(`boxa port`, allow and deny, `boxa mcp install` and reload, the Compose buttons and
the worktree overview of Lab, the update check of T3).

Proof, fakes only, offline containers, 127 s of the 180 s for tests:

| Run | Result | Time |
| --- | --- | --- |
| The new case against the four old code files, then both new cases on the fix | 5 failures on the old code, then 2 of 2 | 8.2 s |
| `tests/project-lock.sh` whole (twice by mistake), `tests/test_t3.py` 12, `test_routing.py` and `test_lab.py` 33, seven existing lock cases | all passed | 28.6 s |
| Four existing attach and checkout cases | 4 of 4 | 9.0 s |
| `tests/stop-all.sh` whole | all passed | 9.9 s |
| `shellcheck -x docker-run.sh lib/project-lock.sh tests/project-lock.sh` | clean | 67.9 s |
| Tools and the helper of the offline run | | about 3 s |

`test_a_container_that_clean_shuts_down_is_not_entered` holds the clean at its inner
cleanup with the fake Container running: `boxa <directory>`, `boxa <name>`, the
launcher of T3 (75), the picked Container, `t3.ensure_container` and
`projects.regular_container` are refused against the real lock files, without a shell,
an identity probe or a changing Docker call. The entries, the mark and the volumes are
the same afterwards, another Project opens, the clean ends, and the repeated start and
the T3 open work. `test_a_running_container_is_entered_next_to_a_start_or_a_dead_clean`
is the control. `tests/project-lock.sh` has the living `remove`, the rest of a group,
an unknown entry and the unchanged mark. `boxa remove` refuses a running Container, so
there is no end-to-end case of `remove` with one.

Not run: the other 21 of the 34 cases of `tests/test_project_lock.py`, the pty suites of stop
and remove, `stop-bounds.sh`, any wider regression. The exit status of `boxa t3` on the
refusal was read, not tested. No case has HTTPS on. Not verified: a real engine, a real
Lab, the WezTerm tab that gets the refusal itself, macOS, the repeat of the finding on
the host.

The status stays `in-progress` until the targeted check by Codex.

## Check by Codex on `60ea96c`, the list and the limit check went past the refusal

2026-12-29. Codex read `4de4096..60ea96c` and ran the commit in one-off offline
containers with fakes. The direct paths of H4b were refused by name, by path and
without an argument, `boxa t3 <directory> --json` ended with 1, the hidden launcher
with 75, `wake.prepare` gave the Czech refusal without an identity exec, and the entry
could be repeated after the clean. Two cases were reproduced, both with the lock held
the whole time. Nothing of this is evidence from the host. The owner approved both
fixes.

- **A, the list.** After the choice in the list of `boxa <name>` the look sat inside
  the branch "Docker says the Container runs", and the attach followed without it. A
  `docker ps` that failed or printed nothing led to a shell during the clean. The
  look now comes right after the choice, before Docker is asked. After the refusal
  there is no Docker call. The advice repeats what the person typed, which leads back
  to the list.
- **B, the Memory limit.** The limit check at the start of every command (ADR 0020)
  ran before the entry check. A refused `boxa <directory>` or `boxa <name>` sent one
  `exec` and one `update` to the Container being deleted when its limit differed from
  the config. `_boxa::sweep_running_resource_limits` now has the same look for each
  Container, before any Docker call for it, and leaves it alone. The rule is the one
  of the entry on purpose: a living `clean` or `remove`, or a lock that cannot be
  verified. A living `start` or `mcp`, a dead owner and no lock do not stop the check,
  and other Projects are checked in the same pass. Nothing waits, no lock or mark is
  taken. `boxa ls` names the Container in one new line on stderr, `boxa stop` stays
  silent about it, as for its other unfinished checks. The next ordinary command
  checks the limit again.

The boundary is the same one look: a deletion that takes the lock after it is not
excluded, in the list and in the limit check. Written down in
`docs/docker-in-docker.md`, `docs/memory.md`, ADR 0020 and ADR 0035.

Known and left as it is: `boxa mem set` and `boxa mem unset` use the same pass and skip
such a Container without a line, like their other unfinished checks. `boxa ls` still
sends its read-only `exec` for the MEM column to a Container being deleted. With a
lock directory that cannot be read at all, every running Container is skipped and
only `boxa ls` says so.

Proof, fakes only, offline containers, about 80 s of the 180 s for tests:

| Run | Result | Time |
| --- | --- | --- |
| The two new cases on the unchanged code | 6 subtests failed: a shell for the failed and the empty `docker ps`, an `exec` and an `update` on the deleted Container from `boxa <directory>`, `boxa <name>`, `boxa ls` and `boxa stop other`, no line in `boxa ls` | 3.8 s |
| The two new cases, `test_a_running_container_is_entered_next_to_a_start_or_a_dead_clean`, `test_a_container_that_clean_shuts_down_is_not_entered`, `test_ordinary_commands` on the fix | 5 of 5 | 9.8 s |
| `tests/resource-convergence.sh` 25 and `tests/project-list.sh` 225, whole | all passed, 1 skip (`BOXA_TEST_NOEXEC_DIR` not set) | 10.1 s |
| `shellcheck -x docker-run.sh lib/project-lock.sh`, then `tests/project-list.sh` | clean | 52.2 s, the second a few seconds, not timed |
| Tools and the helper of the offline run | | 1.4 s |

`test_a_picked_container_is_refused_whatever_docker_says_about_it` first opens a
shell from the list without a deletion, then holds the clean at its inner cleanup and
picks the Container three times: with an answer, with exit 1 and with an empty answer
of the following `docker ps`. Each ends with 1, no shell and no changing Docker call
after the choice, the entries of the lock and the clean are still there, and the clean
ends afterwards. `test_a_container_that_clean_shuts_down_keeps_its_memory_limit` runs
a second Project next to it, configures 2 GiB against 4 GiB and 1 GiB that Docker
reports, and counts the calls from the barrier: none on the ID of the deleted
Container from `boxa <directory>`, `boxa <name>`, `boxa ls` and `boxa stop other`, the
normal `update` on the other one, the new line only in `boxa ls`. The control case
now also asserts the `update` by ID next to a living start and next to a dead clean.

Not run: the other cases of `tests/test_project_lock.py`, `tests/project-lock.sh`,
`tests/test_t3.py`, the Lab suites, the pty suites, `stop-bounds.sh`, any wider
regression. The lock rules did not change. No case of the limit check with a lock that
cannot be read. No `remove` with a running Container, that state does not occur. Not
verified: a real engine, a real Lab, macOS, anything on the host.

Both criteria that this check opened again stay open, and the status stays
`in-progress`, until Codex has checked this fix.

## Check by Codex on `cd287fa` and the repeat of H4b on the host, the issue is done

2026-12-29. Codex accepted both fixes of `cd287fa` and found no further reason to
change code in this scope. The owner approved the closure. This is not a release
approval.

The check with fakes, in one-off offline containers on the commit, with scenarios of
its own that start from the barrier and the fake of `tests/test_project_lock.py`. They
overlap with the cases of the repo and are not a second independent suite.

- **A.** The list opened a shell before the clean. During the inner cleanup of a
  living clean the probe after the choice got an answer, an error and an empty
  answer: each time exit 1, no shell, no Docker call, the probe was not sent, the lock
  and the mark were unchanged. After the owner was gone the list opened the shell.
- **B.** Two Projects, 2 GiB configured against 4 GiB and 1 GiB reported. The entry by
  directory and by name ended with 1 in both directions, without a shell, an `exec` or
  an `update` on the deleted Project, and the other Project got its update each time.
  `boxa ls` updated only the other one, named the first on stderr and sent it one
  read-only `exec` for MEM. `boxa mem set` and `boxa mem unset` during the clean ended
  with 0, left the limit of the deleted Project alone and changed the other one.
- With the owner group ended and its entry left behind, both were updated again. With
  mode 000 on the lock directory of the first Project only the first was skipped. With
  000 on the whole lock directory both were skipped, `boxa ls` named them, and the
  entry into the first was refused. With the modes restored both were updated.
- `tests/project-list.sh` with `BOXA_TEST_NOEXEC_DIR=/dev/shm` 229 of 229 without a
  skip, four cases of `tests/test_project_lock.py` 4 of 4, 14.33 s. Two runs of its own
  scenarios, 2.18 s and 2.11 s.

The repeat of the finding of H4b on WSL, see
[host-checks-cd287fa.md](../host-checks-cd287fa.md). One disposable Project, an Inner
Compose service that marks TERM, waits 13 s and marks its end. With the outer
Container running and the living clean holding the lock:

| Attempt during the clean | Time | Result |
| --- | --- | --- |
| New CLI by directory in a second pty | 0.400 s | exit 1, the deletion named, the manual retry, no shell |
| New CLI by name from another directory | 0.404 s | exit 1, the same refusal, no shell |
| `projects.regular_container(root, wake=True)` of the candidate Lab in another process | 0.261 s | the Czech refusal, no ready ID, no identity exec |

No exec, update, start or removal by these callers, the lock entries and the mark were
the same before and after. The clean ended with 0 in 17.286 s and removed all six
volumes, the routes, the TLS files and the Container. The repeated wake through Lab
took 11.652 s, with all six volumes, a new certificate, the key at 0600 and both
routes. An ordinary attach took 1.322 s. Controls: a shell during a held start, and
three attaches each on `4de4096` and on `cd287fa` with the same median of 1.284 s.

One error of the test preparation is on record there: the driver waited for a prompt
that a named `stop <project> --clean` does not show, and its first trial is excluded.
The plan in `host-checks.md` said "and confirm" and is corrected.

Not covered, as before: a deletion that takes the lock after the look, shells that
were open before, `docker exec` without boxa. No real model, message, browser or live
Lab. Not run on this revision: the other steps of H4b, macOS, native Linux.

## Final review of the feature on `8e253d4`, a failed query under the lock of an MCP install

2026-12-29. The one closing review by Codex over `3c4e46d..8e253d4`, 41 commits, found
one defect, in this issue. `boxa mcp install` into a stopped Container takes the lock
and asks again whether the Container runs. A `docker ps` that failed gave an empty list
and counted as "not running". When another caller had started the Container before the
lock was free, `docker start` succeeded on the running Container, the install took that
start for its own, and its end stopped and removed a Container that somebody else
started. Codex reproduced it with a fake in 2.965 s, the control with an answered query
left the Container alone.

Fixed: under the lock only an answer of Docker allows the start. A failed query
releases the lock, says "Could not read whether container '<name>' is running. Nothing
was started or installed." and ends with 1. The same `docker ps` call as before, no new
call, limit, flag or variable. `_stop_install_container` and the lock did not change.

| Run, fakes in an offline container | Result | Time |
| --- | --- | --- |
| The new case `test_an_mcp_install_leaves_a_container_started_before_its_lock_alone` on the unchanged script | the error variant failed: `start boxa-app` and the stop were sent. The control passed | 4.5 s |
| The new case and the two older MCP cases of `tests/test_project_lock.py` | 3 of 3 | 12.9 s |
| `shellcheck -x scripts/mcp-cli.sh` | clean | 4.1 s |

Not changed and still so: the queries before the lock treat a failed `docker ps` as an
empty list. They start and stop nothing, only their message can be wrong. A plain
`docker start` by hand between the query and the start of the install takes no lock of
boxa and still counts as started by the install. The other 30 cases of the file did
not run again. Nothing ran on a host. The status stays `done`.
