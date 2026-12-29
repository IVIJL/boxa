# 04 — Finish a confirmed shutdown from T3 without a terminal

Status: ready-for-agent

## Parent

[Batch and decision table](../PLAN.md) · [Shutdown](../../../docs/adr/0035-compose-aware-inner-shutdown.md) · [Lab](../../../docs/adr/0039-t3-host-lab.md)

## What to build

Use the existing host panel for Stop, Stop all and Quit T3 and Boxas. The
owner can recover a stuck shutdown from the same window or let the timer
finish it. No change to the stock T3 server, RC1 package or provider settings.

## Acceptance criteria

- [ ] Explain the fallback in the initial confirmation. Bind consent to the
  server's preview, exact starts, action, activity, uncertainty and operation.
  Preserve origin, session, expiry, replay and catalog checks. Never accept
  raw commands, Docker IDs or paths from the browser. No force operation through
  MCP or a provider tool. Unknown Job state requires an explicit warning and
  consent to that uncertainty. Protect newly observed work. A known Job
  blocks Quit as today. Direct stops retain their existing visible Job warning.
- [ ] Cover a failed `exec` during preview, under lock before the CLI, and
  during inner cleanup. Use independent external ownership checks from 03
  for an unresponsive inside. Explain the affected Project and stage, a
  specific next step, risk of lost writes and remaining seconds in Czech.
  Provide “Znovu ověřit”, “Zastavit nouzově teď” and “Zrušit vypnutí”.
  No terminal required. If no safe action exists, show the reason and a
  recovery check rather than a countdown that cannot act.
- [ ] The host owns the deadline. The initial preview expires separately.
  Avoid a blocked request preventing progress or cancellation. Two tabs,
  a lost response, refresh and reconnect cannot reset time, duplicate an
  action or apply an old decision to another operation. The CLI's 480 s
  budget must not erase the decision, cause extra waiting or create a
  second outer stop. Recheck actual shutdown before reporting completion. Preserve the
  confirmed target set, show per-target status and explain which outstanding
  actions cancellation can still prevent.
- [ ] Keep up to three active stops. Waiting on three timers must leave
  capacity for another healthy Project. Isolate a local fault from other
  confirmed targets, including in Quit. Preserve global safety gates and
  the final idle, inventory and server checks. Run shared cleanup at most
  once when safe. After a successful Quit finish Lab, keep-awake and window
  closure in order. Never close as successful with unknown outcomes. Keep
  pending security cleanup visible with a next action. For an explicit
  cancellation, report the actions already issued and leave Lab open.
- [ ] Cover structured browser warnings from 01. No raw stderr or arbitrary
  log content in HTML. Do not extend fallback to Restart, Compose, power
  events, tab close, or new starts. Update user-facing docs, ADR 0035 and
  ADR 0039 with scoped changes, compatibility and known limits.

## Proof

Follow the [offline rules](../PLAN.md). Use simulated clocks, fake engines,
two HTTP clients and the panel DOM fixture. Exercise checks before CLI, changed
activity at commit, simultaneous tabs, timer races, six targets, refusal and
response loss after dispatch, and successful automatic Quit. Validate actual
mutating call counts and the order of finalization. From repo root run the
relevant tests using `python3 -m unittest discover -s scripts/t3-host-lab -p 'test_stopping.py'`
and likewise `test_controls.py`, `test_exit_lab.py` and `test_lab.py`.
Run `node scripts/t3-host-lab/test_picker.cjs`. Reuse this proof for the final
run if the tested source is unchanged.

## Blocked by

[03](03-interactive-recovery.md).

## Comments

Record proof and remaining risks here.
