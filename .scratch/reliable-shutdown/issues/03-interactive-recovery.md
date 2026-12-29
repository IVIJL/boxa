# 03 — Recover a stalled interactive stop after a visible 120-second countdown

Status: ready-for-agent

## Parent

[Batch and decision table](../PLAN.md) · [Shutdown](../../../docs/adr/0035-compose-aware-inner-shutdown.md) · [Original H4a](../../archive/2026-12/memory-pressure-livelock/host-checks-result.md) · [Original H5](../../archive/2026-12/memory-pressure-livelock/host-checks-8843f5f.md)

## What to build

For an owner-requested interactive Project stop, finish a healthy shutdown
as usual. When ordinary preparation cannot finish and a safe fallback is
possible, warn and allow 120 additional seconds for recovery or cancellation.
Implement one verified recovery path that Lab can also use in 04.

## Acceptance criteria

- [ ] Follow the [decision table](../PLAN.md). Preserve prior grace periods
  and ordinary success, including slow services. A confirmed failing helper
  still follows the existing outer stop and error reporting. Lost or missing
  inner results get a distinct reason. Do not equate loss of the Docker client
  with absence of a request. Preserve the last confirmed step and whether an
  outer request could already have been sent.
- [ ] On an eligible stop show target, reason, next useful step, risk to writes
  and a visible 120-second countdown. Offer immediate recheck, emergency stop
  now and cancellation. Recheck without replaying work. Finish normally at
  once on trustworthy recovery. No input by the deadline authorizes the same
  emergency path as the immediate choice. A control interrupt cancels pending
  actions. Loss of the CLI or terminal is not a new grant. No added healthy
  path prompt or wait.
- [ ] Bind the decision to the exact original run. Reuse the host-only proof
  of the fifth amendment including both WSL mount checks, before the wait and
  immediately before action. At most one outer request, by full ID. For the
  emergency path use Docker's 10 s grace and bounded final verification.
  Retain Container, volumes and evidence. No second stop, kill, removal or
  data cleanup after uncertainty. State residual risks truthfully.
- [ ] Support individual, picker and interactive batch stops. Keep healthy
  targets moving during the wait. Only the controlling process reads input.
  Keep manual `--force` and its typed-name confirmation intact. No implicit
  escalation for background callers, MCP cleanup, data deletion, a restart,
  a script or the existing noninteractive verified-stop form. A pty alone
  cannot establish human identity. Define and document the foreground
  interaction and trust boundary. No new public unattended force flag.
- [ ] Provide the minimum structured states needed by 04. Preserve strict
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

Record proof and remaining risks here.
