# 11 — Coordinate the start of a Container with `stop --clean`

Status: in-progress

## Parent

[P0 plan](../P0.md) · [Issue 05](05-bound-normal-stop.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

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

- [ ] A start of a Project during the data deletion of `stop --clean` for the same Project does not end with a Container that misses a volume, a route or an HTTPS file. Proven with fakes that hold the deletion.
  Left open: the refused start leaves the volumes, the route and the HTTPS files alone and the repeated one is complete, but HTTPS was off in the fakes, so no certificate was created in a proof.
- [x] `stop --clean` deletes no data of a Project whose start has begun, and says so with a non-zero exit.
- [x] A start or a stop of another Project is not delayed.
- [x] A `boxa` process that was killed while it held the lock does not block the next start or stop.
- [x] The ordinary start and the ordinary stop keep their output and exit status.
  The existing suites pass unchanged. A comparison of 30 scenarios against `ce03330` by the coding agent showed the same output, exit status and changing Docker calls. That comparison is not a test in the repo. One visible difference only when a question is shown: it comes before the "Memory limit" line.
- [ ] `boxa remove` of a Project whose start has begun deletes nothing and exits non-zero, by name, by path and from the picker, with and without `--purge`. A start during `remove` is refused the same way.
  Left open: proven by name and by path, and a start during `remove` is refused. A start that begins while the picker of `remove` waits is not a case, the picker leads to the same locked function. There is no `--purge` flag, the choice of all paths stands for it.
- [x] The refused operation has no side effect: no Docker call that changes anything, no file removed, no route or registry entry changed. The message names the Project, the reason and the manual retry.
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
