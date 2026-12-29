# Completing a requested shutdown

Pre-release follow-up to the [archived host checks](../archive/2026-12/memory-pressure-livelock/release-check-2a43d4a.md).
Base for the full review is `954c71aef7ce46a4f387e604e29b86474cccd9d2`.
The installed comparison is `3c4e46d`. Leave the archive as historical evidence.

## Order

1. [Remove unnecessary sudo prompts](issues/01-noninteractive-cleanup.md)
2. [Keep verified bulk targets](issues/02-safe-bulk-selection.md)
3. [Recover interactive CLI stops](issues/03-interactive-recovery.md)
4. [Recover stops and Quit in Lab](issues/04-lab-recovery.md)
5. [Separately approved WSL proof](issues/05-host-release-check.md)

## Owner decisions

The primary outcome is a stopped, verified Boxa. Graceful shutdown comes first.
When it stalls, explain the reason and the regular recovery path. After a
visible **additional 120 seconds** without a response, complete the requested
stop by the emergency path if still eligible. Give a choice to act now or
cancel. Keep healthy Projects fast. The new timeout behavior applies to an owner
request in the interactive CLI and to the named stop actions in the Lab. An old name must not block other stops.
A password prompt for optional browser work must not hold shutdown open.

The old version continued after many errors but could hang on an unanswered
call. The candidate protects data but can leave a verified running target
behind. In [H4a](../archive/2026-12/memory-pressure-livelock/host-checks-result.md)
an artificial 135 s delay outlasted the inner cleanup budget. The helper
eventually returned. [H5](../archive/2026-12/memory-pressure-livelock/host-checks-8843f5f.md)
verified the manual emergency path on one disposable WSL Project only.

## Decision table for 03 and 04

| Observation | Action |
| --- | --- |
| Healthy or still within configured grace | Continue promptly. No extra prompt, sleep or timer. A normal one-minute shutdown stays normal. |
| Confirmed failure returned by the inner cleanup | Keep ordinary outer stop and report the failure as today. |
| Inner preparation unavailable, helper missing, grace unreadable or no answer by its deadline | If authorized, externally verified and no outer stop may have been sent, start one visible recovery window. Name the missing evidence. Never use a short probe to cut a known longer service grace. |
| Recovery window | Count 120 additional seconds on the host's monotonic clock. Recheck with bounded read-only queries. Trusted completion resumes the ordinary path immediately. Mere responsiveness does not prove a lost cleanup finished. |
| Cancel | Cancel pending work in the requested operation. Acknowledge exactly what has already been sent. Never restart anything to simulate undo. |
| Immediate emergency choice or expiry | Serialize with cancellation and normal completion. Recheck the authorization, the original run and the full host evidence. Exactly one winner can issue the outer stop. No data removal in recovery. |
| Outer stop may already have reached Docker | Observe the same ID and start. A lost answer is not permission to send another stop. Show pending, stopped, or unknown. A fresh owner decision requires a fresh check. |
| Changed target, uncertain ownership, unavailable Docker or new unapproved activity | No emergency request. Explain the specific blocker and offer a fresh check or preview. Never close Lab on an unverified result. |
| Browser cleanup incomplete | Finish stopping the verified Boxa. Show what remains and how to retry just that cleanup. Distinguish stale logs from a remaining process, access grant or firewall rule. |

Treat per-target trouble separately from global authorization failures. Continue
eligible siblings during recovery. Stop admitting work on cancellation, loss of
authorization or a newly busy Lab during Quit. Never turn an old confirmation
into permission to stop a different run. Docker does not provide an atomic
stop conditioned on StartedAt. Document the remaining race. Separate the
ordinary preparation budget, the new 120 s recovery window, the existing
120 s validity of a Quit preview and the 480 s CLI watchdog. They do not form
a fixed sequence of waits.

## Proof and release boundary

Use only throwaway offline Inner containers with doubles, prepared source over
stdin and no live Docker client, socket, host mounts, network or credentials
inside the test environment. Check the fixtures first, including jq with its
loader, Python with pty, Node and the SSH toolchain where needed. Apply test
clock overrides only in fixtures. No production switch that disables proof.
For targeted runs select named cases or use a focused companion test when a
large shell suite has no selector. Preserve existing tests except where the new
contract deliberately supersedes a specific assertion. Explain each such change.

Budget **720 seconds total for test phases** across all issues, including setup,
failed runs, lint and cleanup. Use one test worker. Reserve about 420 s for
one wider regression. Record suite, cases, first failure, skips, time and tested
revision. No indefinite waits or full reruns per issue. Check actual process
exit. If a repeat is needed, rerun the affected cases after the fix.

Final regression on the integrated candidate, from the repository root in the
offline environment. Run each command separately and retain its status.

```sh
bash tests/stop-bounds.sh
bash tests/stop-all.sh
bash tests/compose-aware-shutdown.sh
bash tests/remove.sh
bash tests/project-lock.sh
bash tests/naming.sh
python3 tests/test_project_lock.py
python3 tests/test_stop_expected.py
python3 tests/test_stop_name_pty.py
python3 tests/test_stop_force_pty.py
python3 tests/test_remove_pty.py
python3 -m unittest discover -s scripts/t3-host-lab -p 'test_stopping.py'
python3 -m unittest discover -s scripts/t3-host-lab -p 'test_controls.py'
python3 -m unittest discover -s scripts/t3-host-lab -p 'test_exit_lab.py'
python3 -m unittest discover -s scripts/t3-host-lab -p 'test_lab.py'
node scripts/t3-host-lab/test_picker.cjs
```

Include any new focused suites. Count an unchanged result once and identify
the exact revision. Check the cumulative diff and one independent Codex review.
No service installation, new sudoers entries, external publication, host tests
or deployment in this batch. The systemd proposal is a separate feature.
