# 01 — Stop and remove without an unnecessary password prompt

Status: in-progress

## Parent

[Batch](../PLAN.md) · [Agent-browser](../../../docs/adr/0010-agent-browser-host-broker-and-proxy.md) · [Shutdown](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Keep the current ability to clean up with available credentials. Stop must
never wait on a password. Removing a Project must never ask for general sudo
validation merely to inspect the shared archive. This is a targeted fix in
the existing host commands. Keep explicit Agent-browser start and stop working
as today.

## Acceptance criteria

- [ ] Cover `prime_browser_closeout_sudo`, `prime_archive_sudo`, their callers
  and downstream commands. No interactive credential checks on the stop or
  remove path, including a real controlling terminal and all helpers. No
  session means no browser closeout work. No requirement to run a generic
  privileged probe to discover whether a specific action is permitted.
- [ ] For an active session use the existing bounded closeout and only
  currently available authority. Never suppress a successful cleanup.
  Preserve exact session and archive ownership checks. For an empty readable
  archive or no matches, skip privileged enumeration and deletion. An
  unreadable archive is unknown. Use non-interactive access where available.
- [ ] Closing a session or inspecting its logs cannot stall an otherwise
  verified stop. Distinguish a stopped Container from remaining processes,
  display grants, rules and log files. Preserve recovery records and print
  an accurate next action, without false "no archives" or cleanup success.
  Keep incomplete security cleanup visible until acknowledged. Expose bounded
  typed warnings in the Lab report and test the parser. Rendering is in 04.
- [ ] No changes to sudo policy, installation, standalone interactive browser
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

Record proof and remaining risks here.
