# 03 — `boxa stop` reports no error for a Container that already ended

Status: ready-for-agent

## Parent

None — found in host test 14 of `protected-changes`, no ADR covers it.

## What to build

After `docker stop`, a crash or a WSL restart the Container is still there, but
does not run. `boxa stop` then reports "inner Docker cleanup failed" and "had
shutdown or inner cleanup errors" and ends with 1, although it removes the
Container as asked. Nothing runs inside a Container that has ended, so there is
nothing to clean up there. An error from a running Container must stay an error.

## Acceptance criteria

- [ ] `boxa stop NAME` for an exited Container removes it without an error line and ends with 0. The same for one that was created and never started.
- [ ] The same holds for `boxa stop --all`, for the picker and for "* Stop all", also with running and exited Containers together.
- [ ] A running Container whose inner Docker does not answer still gives today's error and exit code.
- [ ] A Container that ends between the check and the cleanup is treated like one that had ended. A paused Container and one that is restarting: what happens is decided, tested and written down.
- [ ] The steps on the host side that do not need the running Container (Agent-browser session, a live Allow-for window) still happen for an exited one, as far as they do today.
- [ ] Host run with a real Container after `docker stop`. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

Issue [02](02-stop-unknown-name.md): the same part of `docker-run.sh` and the same tests, so one after the other.

## Comments

**2026-12-25:** Created on the owner's word from host test 14, finding 1 (`.scratch/tmp/handoffs/host-test-14-result.md`, `s45.log` in `.scratch/tmp/host-test-logs-2026-12-25/14/`). The error comes from `run_inner_shutdown` in `docker-run.sh`, which runs `docker exec` in a Container that does not run. `tests/stop-all.sh` has the stand-in `docker` for these cases; it failed now and then in a parallel run on 2026-12-25 and passed alone.
