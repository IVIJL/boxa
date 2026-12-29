# 01 — Stop and remove without an unnecessary password prompt

Status: done

## Parent

[Batch](../PLAN.md) · [Agent-browser](../../../../../docs/adr/0010-agent-browser-host-broker-and-proxy.md) · [Shutdown](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Keep the current ability to clean up with available credentials. Stop must
never wait on a password. Removing a Project must never ask for general sudo
validation merely to inspect the shared archive. This is a targeted fix in
the existing host commands. Keep explicit Agent-browser start and stop working
as today.

## Acceptance criteria

- [x] Cover `prime_browser_closeout_sudo`, `prime_archive_sudo`, their callers
  and downstream commands. No interactive credential checks on the stop or
  remove path, including a real controlling terminal and all helpers. No
  session means no browser closeout work. No requirement to run a generic
  privileged probe to discover whether a specific action is permitted.
- [x] For an active session use the existing bounded closeout and only
  currently available authority. Never suppress a successful cleanup.
  Preserve exact session and archive ownership checks. For an empty readable
  archive or no matches, skip privileged enumeration and deletion. An
  unreadable archive is unknown. Use non-interactive access where available.
- [x] Closing a session or inspecting its logs cannot stall an otherwise
  verified stop. Distinguish a stopped Container from remaining processes,
  display grants, rules and log files. Preserve recovery records and print
  an accurate next action, without false "no archives" or cleanup success.
  Keep incomplete security cleanup visible until acknowledged. Expose bounded
  typed warnings in the Lab report and test the parser. Rendering is in 04.
- [x] No changes to sudo policy, installation, standalone interactive browser
  commands, macOS ownership, Project locks, confirmation for data deletion,
  volume selection or the normal successful CLI output. No automatic retry of
  a deletion. Update the relevant docs.

## Proof

Use the [offline rules](../PLAN.md). Add focused doubles that record argv,
simulated permissions and residual files for no session, stale and live session,
no ticket, available permissions, absent sudo, rejected action, unreadable,
empty and unrelated archives. Assert no interactive attempt even with a pty.
Check cleanup failure still permits the outer stop. Use the affected cases of
`bash tests/remove.sh`, `python3 tests/test_remove_pty.py` and the stop and
Lab report tests. Reserve full suites for the final run.

## Blocked by

None.

## Comments

### 2026-12-29, implementation (not committed)

Proof with the offline runner, ceiling 65 s, 64.9 s used:

- `01-focus` (`19150b0+5f25bf4723cd`, 34.3 s): red, only errors of the new test itself
  (its cleanup, a pattern that matched the new NOTE, a slow `sudo` stand-in). Green in
  it: no `sudo`, live session with permission, stale session, start in progress, macOS.
- `01-fix` (`19150b0+f5e30e09bf00`, 11.3 s): 8 cases of
  `tests/test_noninteractive_cleanup.py` and all 18 of `test_stopping.py` green.
- `01-again` (same source, 7.0 s): the last 3 cases green. So all 16 cases passed once,
  none skipped.
- `01-shellcheck` (9.0 s): clean for both helper scripts, `tests/remove.sh` and
  `tests/stop-bounds.sh`. One SC2015 in `agent-browser-broker.sh`, fixed after it.
  `docker-run.sh` did not finish in the time.

Not proven yet:

- `shellcheck -x` of `docker-run.sh`, and of the broker after the fix of SC2015. That
  fix (one loop condition) is newer than every test run.
- Not run after the change: `tests/remove.sh`, `tests/test_remove_pty.py`,
  `tests/stop-bounds.sh`, `tests/stop-all.sh`, `tests/test_stop_expected.py`,
  `tests/test_project_lock.py`, `tests/agent-browser-broker.sh`. The last one is not in
  the final list of the plan but covers the changed broker. The fourth criterion stays
  open for them.
- A real `sudo`, `ufw`, X display, browser and host.

The third criterion stays open for one point: "visible until acknowledged". The Lab
record keeps an open access past its normal end, but the next stop replaces it and
there is no acknowledgement. That needs 04.

Risks: an explicit `boxa agent-browser stop` with a wrong password still drops the state
file, as before. The next `boxa agent-browser start` is refused while a process of the
old session runs. `boxa remove` still ends with 0 when logs are left.

### 2026-12-29, check by the orchestrator before the commit

- The coding agent was native Opus 5.6 (`claude-opus-5-6` in its transcript, no
  background call).
- `01-sc-broker` (8.3 s): `shellcheck -x` is clean for `scripts/agent-browser-broker.sh`
  after the fix of SC2015, for `scripts/closeout-agent-browser-on-stop.sh` and for
  `scripts/deliver-allow-for-notification.sh`.
- `01-sc-cli` (50.4 s): `shellcheck -x docker-run.sh` did not end within 50 s and was
  cut off, so the file has no lint result yet. One more attempt with the default
  analysis does not fit the budget of the batch.
- The status stays `in-progress`. The old suites named above and the third and fourth
  criterion are decided by the final regression and by 04.

### 2026-12-29, closed after the final regression

- Third criterion: "visible until acknowledged" is met by issue 04. The panel keeps the
  notice of an open access until „Beru na vědomí", also over the next stop and a restart
  of the Lab (`test_an_open_access_stays_until_it_is_acknowledged` in
  `scripts/t3-host-lab/test_stopping.py`, the display in `test_picker.cjs`).
- Fourth criterion: the old suites passed once on `5a0084f` in the final regression:
  `tests/remove.sh` 143, `tests/test_remove_pty.py` 20, `tests/stop-all.sh` 95,
  `tests/test_stop_expected.py` 11, `tests/test_project_lock.py` 37,
  `tests/agent-browser-broker.sh` 532, `tests/test_noninteractive_cleanup.py` 16, and
  `tests/stop-bounds.sh` 1639 of 1640, where the one failure belonged to issue 02 and is
  fixed in `aeddf9c`. That no sudo policy, install or macOS ownership changed rests on the
  diff and on the review.
- `shellcheck -x docker-run.sh` is clean on `5a0084f` (67.8 s) and so is the broker.
- The Codex review of the batch is clean on `5a0084f`. See [the result](../RESULT.md).
- Still only on doubles: a real `sudo`, `ufw`, X display, browser and host. Check B of
  [the host plan](../HOST.md) covers what can be shown on a host.
