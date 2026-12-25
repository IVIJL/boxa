# 06 — The review tests do not see the machine's own Containers

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [18](../../protected-changes/issues/18-rebase-approval.md)

## What to build

`Server.test_the_guard_starts_one_and_it_stays_while_the_command_waits` in
`tests/test_review_approval.py` waits for the review server to end because no
protected Container runs. The server asks the real engine for every Container
with the label `boxa.git-protection=1`. While the owner's own protected box runs,
the server rightly stays and the test times out. Once the protection is in daily
use, that is always the case on the host.

## Acceptance criteria

- [ ] All `tests/test_review_*.py` pass while a foreign Container with the label `boxa.git-protection=1` runs on the engine, and while none runs. Shown here with a disposable container.
- [ ] The tests also do not pause, stop or change such a foreign Container.
- [ ] The label and the query of the real server stay as they are. No switch for tests in production code that a user or a Container could set by accident.
- [ ] The test still proves that the server stays because of the waiting command and ends after it (shown by mutation).
- [ ] Host run while a protected box runs. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 18, step 1 (`.scratch/tmp/handoffs/host-test-18-result.md`, `approval-tests.log` in `.scratch/tmp/host-test-logs-2026-12-25/13-16-17-18/`). The server is a real process that the guard starts with a clean environment, so a patched function in the test does not reach it; its `docker` comes from the `PATH` it is given.
