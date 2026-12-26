# 03 — `boxa stop` reports no error for a Container that already ended

Status: done

## Parent

None — found in host test 14 of `protected-changes`, no ADR covers it.

## What to build

After `docker stop`, a crash or a WSL restart the Container is still there, but
does not run. `boxa stop` then reports "inner Docker cleanup failed" and "had
shutdown or inner cleanup errors" and ends with 1, although it removes the
Container as asked. Nothing runs inside a Container that has ended, so there is
nothing to clean up there. An error from a running Container must stay an error.

## Acceptance criteria

- [x] `boxa stop NAME` for an exited Container removes it without an error line and ends with 0. The same for one that was created and never started.
- [x] The same holds for `boxa stop --all`, for the picker and for "* Stop all", also with running and exited Containers together.
- [x] A running Container whose inner Docker does not answer still gives today's error and exit code.
- [x] A Container that ends between the check and the cleanup is treated like one that had ended. A paused Container and one that is restarting: what happens is decided, tested and written down.
- [x] The steps on the host side that do not need the running Container (Agent-browser session, a live Allow-for window) still happen for an exited one, as far as they do today.
- [x] Host run with a real Container after `docker stop`. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.
  Passed 2026-12-26 on `f5404d9`, see the comment.

## Blocked by

Issue [02](02-stop-unknown-name.md): the same part of `docker-run.sh` and the same tests, so one after the other.

## Comments

**2026-12-25:** Created on the owner's word from host test 14, finding 1 (`.scratch/tmp/handoffs/host-test-14-result.md`, `s45.log` in `.scratch/tmp/host-test-logs-2026-12-25/14/`). The error comes from `run_inner_shutdown` in `docker-run.sh`, which runs `docker exec` in a Container that does not run. `tests/stop-all.sh` has the stand-in `docker` for these cases; it failed now and then in a parallel run on 2026-12-25 and passed alone.

**2026-12-25, implementation (not reviewed):** `boxa stop` reads the state of the Container only after the inner cleanup failed. When it is `exited`, `created` or `dead`, the failure is not an error and its text is not shown. One check after the failure covers both a Container that had ended before and one that ends during the cleanup. All ways to stop (name, `--all`, picker, "* Stop all") share this place.

- Paused and restarting: the Container is stopped and removed, and the error and exit code 1 stay as today. The inner containers of a paused one are only frozen, a restarting one comes back, so the cleanup cannot be verified. Boxa does not unpause it. ADR 0035 and `docs/docker-in-docker.md` say so.
- To be able to leave out the text of a harmless failure, the error output of the cleanup (also its warnings) now appears when the cleanup of that Container ends, not line by line. Progress such as "Stopping Compose project" stays live.
- Host side: the browser session of an ended Container is still closed. An Allow-for window is unchanged: its state is inside the Container and closing it needs a running one, so for an ended Container nothing happens there, as before.
- The records of inner containers of an ended Container stay in the Project's Docker volume, as before.
- After issue 02 `agent-browser-broker.sh stop NAME` fails without the Container. It has two internal callers. The closeout of `boxa stop` runs before `docker stop` and `docker rm` and only with a session file, so it is not affected; `boxa remove` does not call it. The watchdog of the browser could reach the error only when it loses a race with a stop that already removed session and Container; it is detached, nobody reads its exit code, and its log is already deleted. No fix needed.
- Tests: 7 new tests in `tests/test_stop_name_pty.py` (15 in total) on a real pty; the stand-in `docker` now has Container states. With the old code 6 of the 7 fail; the seventh, warnings of a successful cleanup, fails when the held back output is not printed. Mutations: only `exited` accepted, state read before instead of after, paused and restarting accepted, every failure accepted, output not printed, session not closed; each fails at least one test. Passed: `stop-all.sh` 80, `remove.sh` 70, `agent-browser-broker.sh` 532, `help.sh` 48, `picker.sh` 63, `compose-aware-shutdown.sh` 61, `emergency-pid1-shutdown.sh` 7.
- Also run against the real Docker here with small Containers: exited and created end with 0 and no error line; running without inner Docker and restarting end with 1. A Container killed or stopped during a `docker exec` was reported as `exited` right after it in 30 of 30 runs.
- `shellcheck docker-run.sh` still reports only SC2034 for `HOST_PYTHON`, as before this change.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 3. After `docker stop` the Container is removed without an error line, exit 0. After `docker pause` both error lines and exit 1, and the Container is gone, as decided. Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
