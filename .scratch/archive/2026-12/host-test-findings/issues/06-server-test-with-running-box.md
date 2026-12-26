# 06 — The review tests do not see the machine's own Containers

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [18](../../../../protected-changes/issues/18-rebase-approval.md)

## What to build

`Server.test_the_guard_starts_one_and_it_stays_while_the_command_waits` in
`tests/test_review_approval.py` waits for the review server to end because no
protected Container runs. The server asks the real engine for every Container
with the label `boxa.git-protection=1`. While the owner's own protected box runs,
the server rightly stays and the test times out. Once the protection is in daily
use, that is always the case on the host.

## Acceptance criteria

- [x] All `tests/test_review_*.py` pass while a foreign Container with the label `boxa.git-protection=1` runs on the engine, and while none runs. Shown here with a disposable container.
- [x] The tests also do not pause, stop or change such a foreign Container.
- [x] The label and the query of the real server stay as they are. No switch for tests in production code that a user or a Container could set by accident.
- [x] The test still proves that the server stays because of the waiting command and ends after it (shown by mutation).
- [x] Host run while a protected box runs.
  Passed 2026-12-25 on `f5404d9`, see the comment.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 18, step 1 (`.scratch/tmp/handoffs/host-test-18-result.md`, `approval-tests.log` in `.scratch/tmp/host-test-logs-2026-12-25/13-16-17-18/`). The server is a real process that the guard starts with a clean environment, so a patched function in the test does not reach it; its `docker` comes from the `PATH` it is given.

**2026-12-25, implementation (not reviewed):** Tests only, no production code changed.

- The `docker` stand-in of `tests/guard_support.py` is the `docker` the guard hands to the server through `PATH`. It passes the server's real query on and adds a filter for the fixture's own mount, so only Containers of the test count. Every other `docker ps` (the guard's own) still sees the whole machine.
- Two more tests failed next to a foreign protected Container, both in `tests/test_review_lifecycle.py`. `RealEngine` waited for the same end; its server now gets a `docker` that adds a label unique to the test, while the test itself still asks the real engine with the unchanged query. `test_the_status_command_is_wired` patched a function that was already bound as a default argument, so it asked the real engine; it now uses the stand-in on `PATH`.
- New: `WithContainer.test_the_server_sees_no_protected_container_of_the_machine` starts a foreign protected container itself, so the finding shows without the owner's box.
- Mutations: without the filter, the server test and the new one fail. A server that ignores the waiting command fails at "stays", a server that never ends fails at "the end of the server".
- All review tests, once with a foreign labelled container and once without: 536 passed, 0 failed, 0 skipped each time (`tests.test_review_approval` 72, `tests.test_review_broker` 7, `tests.test_review_lifecycle` 20; the total holds 25 of `tests.test_host_python`). The foreign container had no engine event during the run, and the same `docker inspect` before and after.
- Own commit with the same id: `Pause.test_nothing_the_agent_writes_after_the_pause_reaches_git` once saw `pause, pause, unpause`. Cause proven: the stand-in ended with `ProcessLookupError` when a process was gone between the listing and the signal, and the guard rightly paused again. With a container that starts short processes all the time, 9 of 40 pauses and 2 unpauses failed before, none after. The guard is unchanged.
- Not changed: `test_missing_or_foreign_csrf_refused` in `tests/test_review_session.py` stays a known flake (about 1 run in 16), outside this batch.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 1. `test_review_approval` 72 and `test_review_lifecycle` 20 pass, 0 skipped, next to a foreign Container with the label. It was `Up` at every check, never paused. `docker events` showed nothing for it, but that the listener worked was not checked. Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
