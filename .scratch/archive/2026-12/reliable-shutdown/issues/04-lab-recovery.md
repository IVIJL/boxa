# 04 — Finish a confirmed shutdown from T3 without a terminal

Status: done

## Parent

[Batch and decision table](../PLAN.md) · [Shutdown](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md) · [Lab](../../../../../docs/adr/0039-t3-host-lab.md)

## What to build

Use the existing host panel for Stop, Stop all and Quit T3 and Boxas. The
owner can recover a stuck shutdown from the same window or let the timer
finish it. No change to the stock T3 server, RC1 package or provider settings.

## Acceptance criteria

- [x] Explain the fallback in the initial confirmation. Bind consent to the
  server's preview, exact starts, action, activity, uncertainty and operation.
  Preserve origin, session, expiry, replay and catalog checks. Never accept
  raw commands, Docker IDs or paths from the browser. No force operation through
  MCP or a provider tool. Unknown Job state requires an explicit warning and
  consent to that uncertainty. Protect newly observed work. A known Job
  blocks Quit as today. Direct stops retain their existing visible Job warning.
- [x] Cover a failed `exec` during preview, under lock before the CLI, and
  during inner cleanup. Use independent external ownership checks from 03
  for an unresponsive inside. Explain the affected Project and stage, a
  specific next step, risk of lost writes and remaining seconds in Czech.
  Provide “Znovu ověřit”, “Zastavit nouzově teď” and “Zrušit vypnutí”.
  No terminal required. If no safe action exists, show the reason and a
  recovery check rather than a countdown that cannot act.
- [x] The host owns the deadline. The initial preview expires separately.
  Avoid a blocked request preventing progress or cancellation. Two tabs,
  a lost response, refresh and reconnect cannot reset time, duplicate an
  action or apply an old decision to another operation. The CLI's 480 s
  budget must not erase the decision, cause extra waiting or create a
  second outer stop. Recheck actual shutdown before reporting completion. Preserve the
  confirmed target set, show per-target status and explain which outstanding
  actions cancellation can still prevent.
- [x] Keep up to three active stops. Waiting on three timers must leave
  capacity for another healthy Project. Isolate a local fault from other
  confirmed targets, including in Quit. Preserve global safety gates and
  the final idle, inventory and server checks. Run shared cleanup at most
  once when safe. After a successful Quit finish Lab, keep-awake and window
  closure in order. Never close as successful with unknown outcomes. Keep
  pending security cleanup visible with a next action. For an explicit
  cancellation, report the actions already issued and leave Lab open.
- [x] Cover structured browser warnings from 01. No raw stderr or arbitrary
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

Implemented 2026-12-29 on `5a73f4c`, not committed by the agent. All proof is offline: a
fake CLI, a fake `docker`, a simulated clock and the DOM fixture.

| Label | Suites | Result | Source |
| --- | --- | --- | --- |
| `04-syntax` | `py_compile`, `node --check`, `bash -n` | ok, 0.3 s | `5a73f4c` + tree |
| `04-lab` | `test_stopping` 35, `test_controls` 28, `test_lab` 26, `test_picker.cjs`, 3 cases of `tests/test_stop_recovery_pty.py` | all pass, 7.9 s | `5a73f4c+cd1af09932e4` |
| `04-exit` | `test_exit_lab` 17 | all pass, 1.6 s | the same |
| `04-sc`, `04-sc-excerpt` | `shellcheck` of `lib/stop-recovery.sh` and of the changed part of `docker-run.sh` | clean, 1.3 s and below 1 s | the same code |
| `04-regress` | `tests/test_stop_expected.py` 11, 2 more recovery cases, the three Lab suites 3 times next to each other | all pass, 11.3 s | `5a73f4c+80aceb368b94`, only docs differ |

`test_exit_lab.py` has no main, so it runs only through `unittest`, as in the Proof above.

**Criteria.** 1: `test_controls` (preview, expiry, one use, unknown Job, new work),
`test_exit_lab`, `test_an_old_choice_never_reaches_another_operation`, the two new CLI cases
and the dialog in `test_picker.cjs`. 2: `test_a_stall_before_the_cli…`,
`test_without_the_proof_from_outside…`, `test_the_steps_for_t3_lab`, the panel fixture.
3: `test_two_tabs_decide_once…` (real HTTP), `test_a_blocked_look…`, `test_a_cancel_wins…`,
`test_a_lost_answer…`, `test_a_run_over_its_limit…`. 4: `test_three_that_wait…` (six targets),
`test_a_quit_ends_by_itself_in_order…`, `test_a_quit_with_a_busy_lab…`,
`test_an_open_access_keeps_the_window…`. 5: `test_an_open_access_stays…`, the typed lines
and the documents.

**Remaining risks.**

- Not verified: a real engine, a real browser, a running Lab, a suspend. That is 05.
- `shellcheck` of the whole `docker-run.sh` is left to the final regression.
- The CLI cannot prove that a person agreed. The internal step gives a host process of the
  same user nothing beyond `docker stop`. ADR 0035 has what changed.
- A page loaded before an update of the Lab has neither the text nor the buttons of the
  recovery, but could still confirm a stop. The documents ask for a reload.
- A Lab that ends during a countdown forgets it. It sends nothing then.
- During a countdown the picker refuses other actions as busy.
- New work in T3 is seen at the last check, not during the countdown.

### 2026-12-29, check by the orchestrator before the commit

The coding agent was native Opus 5.6 (`claude-opus-5-6` in its transcript, no background
call). It used 22.4 s of tests. The status is `done` on the focused proof above. The whole
suites and the lint of the whole `docker-run.sh` belong to the final regression of the
batch.

One point is put before the owner and the reviewer on purpose: the internal steps
`--recovery-check`, `--recovery-look`, `--recovery-resume` and `--recovery-emergency` of
the verified stop. They are not in the help and run only on the host, but the last one
sends an emergency stop without a terminal and cannot prove that a person agreed. The
consent is held by the Lab server alone. A host process of the same user could already run
`docker stop`, so it gains no power, and the step does less than that command. The owner
has not confirmed this boundary yet.

### 2026-12-29, fix after the independent review

The check of all targets before the first stop of a Quit refused the whole Quit for a fault
of one Boxa. Now the same checks run for each target on its own: a wrong identity, a target
that has ended or a protected Project leaves only that Boxa untouched, the others get their
stop and the Lab stays open. The checks for work, Jobs, inventory and the server did not
change. Test: `test_a_fault_of_one_before_the_first_stop_leaves_the_others_alone`.
