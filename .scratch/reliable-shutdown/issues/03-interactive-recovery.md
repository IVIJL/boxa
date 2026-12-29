# 03 — Recover a stalled interactive stop after a visible 120-second countdown

Status: done

## Parent

[Batch and decision table](../PLAN.md) · [Shutdown](../../../docs/adr/0035-compose-aware-inner-shutdown.md) · [Original H4a](../../archive/2026-12/memory-pressure-livelock/host-checks-result.md) · [Original H5](../../archive/2026-12/memory-pressure-livelock/host-checks-8843f5f.md)

## What to build

For an owner-requested interactive Project stop, finish a healthy shutdown
as usual. When ordinary preparation cannot finish and a safe fallback is
possible, warn and allow 120 additional seconds for recovery or cancellation.
Implement one verified recovery path that Lab can also use in 04.

## Acceptance criteria

- [x] Follow the [decision table](../PLAN.md). Preserve prior grace periods
  and ordinary success, including slow services. A confirmed failing helper
  still follows the existing outer stop and error reporting. Lost or missing
  inner results get a distinct reason. Do not equate loss of the Docker client
  with absence of a request. Preserve the last confirmed step and whether an
  outer request could already have been sent.
- [x] On an eligible stop show target, reason, next useful step, risk to writes
  and a visible 120-second countdown. Offer immediate recheck, emergency stop
  now and cancellation. Recheck without replaying work. Finish normally at
  once on trustworthy recovery. No input by the deadline authorizes the same
  emergency path as the immediate choice. A control interrupt cancels pending
  actions. Loss of the CLI or terminal is not a new grant. No added healthy
  path prompt or wait.
- [x] Bind the decision to the exact original run. Reuse the host-only proof
  of the fifth amendment including both WSL mount checks, before the wait and
  immediately before action. At most one outer request, by full ID. For the
  emergency path use Docker's 10 s grace and bounded final verification.
  Retain Container, volumes and evidence. No second stop, kill, removal or
  data cleanup after uncertainty. State residual risks truthfully.
- [x] Support individual, picker and interactive batch stops. Keep healthy
  targets moving during the wait. Only the controlling process reads input.
  Keep manual `--force` and its typed-name confirmation intact. No implicit
  escalation for background callers, MCP cleanup, data deletion, a restart,
  a script or the existing noninteractive verified-stop form. A pty alone
  cannot establish human identity. Define and document the foreground
  interaction and trust boundary. No new public unattended force flag.
- [x] Provide the minimum structured states needed by 04. Preserve strict
  parsing and bounded output. Fail safely on protocol mismatch. Document
  exactly what supersedes the earlier ADR 0035 rules for ordinary stops.

## Proof

Use the [offline rules](../PLAN.md). Add deterministic cases for the decision
table, including a real pty with controlled time, and check exact engine traces
and exit status. Cover 119.999 s, 120 s, a simultaneous cancel, bad clocks,
late completion, no helper, unreadable grace, a greater configured grace,
replaced ID, another start of the same ID, changed mount, lost outer result,
unavailable engine and a dead caller. Use targeted cases of
`python3 tests/test_stop_force_pty.py`, `python3 tests/test_stop_name_pty.py`,
`python3 tests/test_stop_expected.py` and the doubles in
`bash tests/stop-bounds.sh`. No real waits of minutes.

## Blocked by

[02](02-safe-bulk-selection.md).

## Comments

Implemented in the tenth amendment of ADR 0035, `lib/stop-recovery.sh`, `docker-run.sh`
and `docs/docker-in-docker.md`. Not committed by the coding agent.

Proof, all in the offline container with a fake `docker` and a simulated clock:

- `03-smoke`, `03-rest` (source `07f58db+de939d614183`): `tests/stop-recovery.sh` 44 of
  44, `tests/test_stop_recovery_pty.py` 22 of 22 on a real pty.
- `03-regress` (source `07f58db+83714af167ed`): `tests/test_stop_expected.py` 11 of 11,
  5 named cases of `tests/test_stop_force_pty.py`, and parts of `tests/stop-bounds.sh`:
  176 and 69 assertions passed. The third part passed 285 without a failure and was then
  cut by the time limit.
- `shellcheck -x` is clean for the new files and `lib/deadline.sh`. Of `docker-run.sh`
  only the changed functions were checked, with SC2154 and SC2034 off.
- No existing assertion was changed.

For the final regression:

- The rest of "A client that got lost" in `tests/stop-bounds.sh` (acknowledged success
  with a client error, lost and ended, paused, gone or replaced, the real wrapper), all
  other old suites, and `shellcheck -x docker-run.sh`.
- After `03-rest` only the help text, two equivalent redirections, one quoted word and a
  lint comment changed. The recovery pty suite was not run again.

Not covered by a test: `helper-failed` with `r`, Ctrl+C during the check before the
window, "Stop all" of the picker, the streamed helper in a window, and a protocol
mismatch end to end (only its parser and handler).

Remaining risks:

- Not verified on a host: a real engine, a WSL or desktop terminal, a suspend. If the
  shell of the terminal does not lead its session, there is no window.
- No window on macOS, in a nested shell and for `ssh -t <host> boxa stop`.
- A program that types into an interactive shell on a terminal looks like the owner. It
  could type the name for `--force` too.
- Docker has no stop that depends on the start time, so a restart between the last check
  and the stop is not noticed.
- In a batch the healthy Projects reach their outer stop only after the preparation of
  every one has ended or stalled, as before.

For 04: the CLI has only `--report-stalls` so far. The jobs `check`, `recheck`, `resume`
and `act` need no terminal, but Lab needs an internal form with its own proof of consent
to start them.

### 2026-12-29, check by the orchestrator before the commit

The coding agent was native Opus 5.6 (`claude-opus-5-6` in its transcript, no background
call). It used 64.7 s of tests. The status is `done` on the focused proof above, with the
gaps that the comments name. The rest of the section "A client that got lost" of
`tests/stop-bounds.sh`, the pty suite on the final source, `tests/help.sh` and the lint of
the whole `docker-run.sh` belong to the final regression of the batch.

### 2026-12-29, fix after the independent review

An emergency stop whose client returned an error, while the Container had ended, was
followed by the cleanup of idle Traefik and DNS. Now they stay once the emergency stop was
sent, however it ended, as the tenth amendment of ADR 0035 says. Test:
`test_an_emergency_stop_keeps_traefik_and_dns_however_it_ended`.
