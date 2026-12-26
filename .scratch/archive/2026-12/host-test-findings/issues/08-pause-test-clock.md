# 08 — The pause test measures with a clock that cannot be set

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [17](../../../../protected-changes/issues/17-safe-continue.md)

## What to build

`test_a_job_in_a_paused_container_stands_still_and_goes_on` in
`tests/test_review_guard.py` failed once on the host: the second largest gap
between two ticks was 1.92 s, the limit is 1 s. The ticks are `date +%s%N`, the
wall clock. On that host the wall clock is set by about -1.6 s and +4.9 s, a pair
roughly every 34 s, so a step inside the test looks like a second pause. The test
has to measure with a clock nobody sets.

## Acceptance criteria

- [x] The ticks come from a clock that is not stepped (for example the first field of `/proc/uptime`), and the limits allow for its resolution. The test still shows both halves: one long gap while the Container is paused, no other.
- [x] It still fails when the Container is not paused, and when it is paused twice (shown by mutation).
- [x] The other tests of `tests/test_review_*.py` and the production code in `scripts/review/` are searched for durations, deadlines and expiries measured with the wall clock. Each one is either changed to a monotonic clock or listed in Comments with the reason why it stays. The two minutes of a launch link and the wait of the guard are among them.
- [x] A change in production code comes with a test that steps the clock through a stand-in, not the machine's clock.
- [x] Host run: the class `Pause` passes five times in a row on the host whose clock jumps. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.
  Passed 2026-12-25 on `f5404d9`, without clock jumps (the owner had corrected the clock), see the comment.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 22, step 1. Evidence: `.scratch/tmp/handoffs/host-test-22-result.md` (the finding on the clock) and `22-tests-guard.log` in `.scratch/tmp/host-test-logs-2026-12-25/20-22/`: `AssertionError: 1922065610 not less than 1000000000.0`. The test passed 6 times of 6 afterwards.

- The clock steps are measured (`CLOCK_REALTIME` against `CLOCK_MONOTONIC`, and negative durations in the log of VS Code). That one of them caused this failure is likely, not proven.
- Cause of the steps, measured on the host on 2026-12-25: the Windows clock is 5 s behind NTP. Something outside the distribution pulls the WSL kernel clock towards Windows time, `systemd-timesyncd` steps it back to NTP every 32 s. The kernel runs with `tick` 9000 instead of 10000, so `CLOCK_MONOTONIC` is 10% slow too (0.900 of `CLOCK_MONOTONIC_RAW`). The owner corrects Windows; the test must not depend on that. The host run needs a clock that still jumps, otherwise note that it was run without jumps.
- Wall clock in production code today (a first `grep`, not a judgement): `approval.py` (creation, expiry), `cli.py` (garbage collection, ages), `guard.py` (age of a record from its `st_mtime`). Times that several processes share through a file cannot simply become monotonic.
- The owner corrected the clock on 2026-12-25 (Windows synchronizes every 30 minutes, `systemd-timesyncd` is off in WSL): no step in 70 s, `tick` 9999. The host run of this issue therefore runs without jumps; the proof against a stepped clock has to come from the tests in the Container.

**2026-12-25, implementation (not reviewed):** The ticks are the first field of `/proc/uptime` (resolution 0.01 s); the limits stay 1.4 s and 1 s. With a stand-in `date` in the Container that jumps by 5 s the old test fails (`5022399868 not less than 1000000000.0`), the new one passes.

Changed in production, because a step was a fault for the user:

- The two minutes of a launch link (`store.py`): a step forward ended the link early, a step back made it live longer. Its end is now `ends`, seconds since boot (`CLOCK_BOOTTIME`, on macOS `CLOCK_MONOTONIC`). The command and the server are two processes of one boot, and a link is bound to one running server, so no reboot lies between them. The cleanup of links follows the same end. `expires` (wall clock) is still written only for a server that runs from before an update.
- The browser session (`server.py`, 30 minutes idle, 8 hours at most): lives in the memory of the server, now on the same clock.

Already right: the wait of the guard (`Request.expired`, `CLOCK_BOOTTIME`; a test for a stepped clock is new) and every other wait, retry and lock in `guard.py`, `danger.py`, `lifecycle.py`, `submit.py` and `cli.py` (`time.monotonic`).

Stays on the wall clock:

- `approval.py`, `created` and `expires` of a request: shown to the owner as a time. `is_waiting` also compares `expires`, so with a time limit a step could refuse a decision too early or leave the end to the guard. The installation sets no limit, so `expires` is empty there.
- `approval.py`, `prune` (a day) and `store.py`, `gc` (30 days), also the 30 days of a restore in `service.py`: files that outlive a reboot. A waiting request is never removed. Seconds do not matter; a step of a day or a month would remove an ended request or a record too early.
- `store.py`, `prune_tickets` for links of another server: they open nothing, and the file may be from an earlier boot.
- `guard.py`, `orphans`: the age of a record is its `st_mtime` and it outlives a reboot. A step only matters when a guard was killed during `docker pause` and the clock jumps by more than a minute in that moment.
- `cli.py`, the hourly cleanup: a step moves one cleanup, nothing is lost. The ages in `boxa review list`: for reading only; after a step back a new proposal can show -1 min.
- `cli.py` `started_at`, `service.py` and `gitlayout.py` `created_at` and `decided_at`: times of day for a reader and for the order of the list.
- Tests: `time.time()` in `test_review_approval.py`, `test_review_danger.py` and `test_review_guard.py` is only the start of a clock the test moves itself, or an `st_mtime` it sets. No other test measures a duration with the wall clock.

Tests: 4 new (three in `SteppedClock`, one in `Ends`), 2 changed. Each fails by mutation: the link, its cleanup, the session and the guard's limit back on the wall clock, `expires` left out, the Container not paused, paused twice. All review tests and `test_host_python.py`: 534 of 535 pass, 0 skipped; the class `Pause` alone then 5 times 20 of 20. The one failure is not about the clock: `test_nothing_the_agent_writes_after_the_pause_reaches_git` saw `pause` twice. Likely cause, not proven: the `docker` stand-in ends with an error when a process is gone between its listing and the signal, and the guard pauses again. Not changed here.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 1. The class `Pause` passed 5 times, 20 tests each, 0 skipped, with the real `docker pause`. The proof against a stepped clock stays with the tests in the Container. Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
