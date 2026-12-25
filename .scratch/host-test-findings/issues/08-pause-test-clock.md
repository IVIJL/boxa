# 08 — The pause test measures with a clock that cannot be set

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [17](../../protected-changes/issues/17-git-guard-wrapper.md)

## What to build

`test_a_job_in_a_paused_container_stands_still_and_goes_on` in
`tests/test_review_guard.py` failed once on the host: the second largest gap
between two ticks was 1.92 s, the limit is 1 s. The ticks are `date +%s%N`, the
wall clock. On that host the wall clock is set by about -1.6 s and +4.9 s, a pair
roughly every 34 s, so a step inside the test looks like a second pause. The test
has to measure with a clock nobody sets.

## Acceptance criteria

- [ ] The ticks come from a clock that is not stepped (for example the first field of `/proc/uptime`), and the limits allow for its resolution. The test still shows both halves: one long gap while the Container is paused, no other.
- [ ] It still fails when the Container is not paused, and when it is paused twice (shown by mutation).
- [ ] The other tests of `tests/test_review_*.py` and the production code in `scripts/review/` are searched for durations, deadlines and expiries measured with the wall clock. Each one is either changed to a monotonic clock or listed in Comments with the reason why it stays. The two minutes of a launch link and the wait of the guard are among them.
- [ ] A change in production code comes with a test that steps the clock through a stand-in, not the machine's clock.
- [ ] Host run: the class `Pause` passes five times in a row on the host whose clock jumps. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 22, step 1. Evidence: `.scratch/tmp/handoffs/host-test-22-result.md` (the finding on the clock) and `22-tests-guard.log` in `.scratch/tmp/host-test-logs-2026-12-25/20-22/`: `AssertionError: 1922065610 not less than 1000000000.0`. The test passed 6 times of 6 afterwards.

- The clock steps are measured (`CLOCK_REALTIME` against `CLOCK_MONOTONIC`, and negative durations in the log of VS Code). That one of them caused this failure is likely, not proven.
- Cause of the steps, measured on the host on 2026-12-25: the Windows clock is 5 s behind NTP. Something outside the distribution pulls the WSL kernel clock towards Windows time, `systemd-timesyncd` steps it back to NTP every 32 s. The kernel runs with `tick` 9000 instead of 10000, so `CLOCK_MONOTONIC` is 10% slow too (0.900 of `CLOCK_MONOTONIC_RAW`). The owner corrects Windows; the test must not depend on that. The host run needs a clock that still jumps, otherwise note that it was run without jumps.
- Wall clock in production code today (a first `grep`, not a judgement): `approval.py` (creation, expiry), `cli.py` (garbage collection, ages), `guard.py` (age of a record from its `st_mtime`). Times that several processes share through a file cannot simply become monotonic.
