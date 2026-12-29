# 05 — Verify the reviewed candidate on disposable WSL Projects

Status: in-progress

## Parent

[Batch](../PLAN.md) · [Earlier host proof](../../archive/2026-12/memory-pressure-livelock/host-checks.md)

## What to build

A host reviewer and the owner verify this release candidate after the offline
batch. The Container agent prepares the short runbook and reports the tested
SHA. This issue stays open for a separate, explicitly authorized host session.

## Acceptance criteria

- [ ] Record the candidate SHA and the isolated environment. Verify that only
  fresh, uniquely named disposable Projects are in scope. Use a separate Lab
  and test engine or an inventory limited to those fixtures. Never run a real
  global stop or Quit against the owner's environment.
- [ ] Measure a healthy ordinary shutdown against the previous reference.
  Verify early recovery after delayed cleanup, cancellation, automatic expiry
  on a disposable workload, and preservation of the test volume sentinel.
  Verify original ID, one outer request and no accidental restart. No real
  memory exhaustion, engine freezing or interruption of personal work.
- [ ] From the panel verify reason, next action, two tabs, reconnect, cancellation
  and visible partial cleanup. Verify safe finalization of an isolated Quit.
  Where practical use a regular account without cached credentials. State
  explicitly which cases still rely on doubles.
- [ ] Record the outcome and cleanup of owned fixtures only. List residual risks,
  platform scope and a separate release decision. Never infer permission to push,
  update, install or restart a live instance from a passing check.

## Blocked by

Clean review and proof of 01–04, a safe test environment and owner approval.

## Comments

No host action is authorized by the AFK prompt for 01–04.

### 2026-12-29, the candidate is ready for this check

The offline batch is done: code candidate `aeddf9c0d7146aacecf585d3f5cda1561943d728`,
[offline result](../RESULT.md) with the review, the regression and the open points, and
the [host plan](../HOST.md). Nothing of this issue was run. The status stays
`ready-for-human` until the owner approves a host session.

### 2026-12-29, A passed in WSL

[Host evidence](../host-check-aeddf9c.md) records both stops and checks after restart.
The owner approved preparation and A only. B through J and final cleanup are pending.
No acceptance criterion is complete yet. The owner's decisions on the four open points
are recorded with the evidence.

### 2026-12-29, B passed with a simulated browser denial

[Host evidence](../host-check-aeddf9c.md) now includes two stops and a named removal on the disposable Project. No password prompt. The normal stop and removal invoked no sudo. The real broker reported the simulated denial and kept the state for retry. A separate cache-independent sudo probe succeeded for the test command. No live Agent-browser session or real denial was exercised. C through J await approval.

### 2026-12-29, C passed in WSL

[Host evidence](../host-check-aeddf9c.md) records an actual 120 s timeout with the test helper deliberately delayed. The CLI displayed the cause and a fresh 120 s countdown. Pressing `r` after the original cleanup finished yielded exit 0 in 1.367 s. One cleanup, one ordinary outer stop, the same volume sentinel after removal. D through J await approval.

### 2026-12-29, host checks D through J

[Evidence and H1 reproduction](../host-check-aeddf9c.md) now cover the remaining safe checks. D through G passed on WSL2. **H1 blocks release** until the picker drops its stale countdown and emergency control after cancellation. No stop went through after cancellation. I covered a real stalled Project and a simulated healthy peer. A simulated open-access warning in J persisted until acknowledgement, while unchecked files alone did not persist across restart. Resolve the criterion against the intended distinction. The owner has not approved release. Keep this issue open.

### 2026-12-29, H1 fixed offline in d1c2a25

The cause was the order that the host evidence names. After a cancel the main loop settled
the waiting row and finished the action before the worker took its window away, and the
record dropped that late write. Now a row that has its result and an action that is done
drop the window on the server, a late worker brings nothing back, and a closed gate shows
no window. The panel draws a clock and the emergency choices only for a row that still
waits, also for an answer of an older server. One more case came out of it: an action that
broke off kept its gate open, so a window that outlived it could still send the emergency
stop after 120 s. The action now closes its gate at its end.

Proof on doubles in the offline container, native Opus 5.6: red on `8260836` (three of
four orders, the picker showed "za 115 s" as on the host, a broken off action sent its
emergency stop), green on the tree of `d1c2a25`: `test_stopping` 39, `test_controls` 28,
`test_exit_lab` 18, `test_lab` 26, `test_picker.cjs`. 10.4 s of 180 s. No Codex review of
this commit, no host run. H1 stays open until the host repeats H on `d1c2a25`.

Remaining: a worker that outlives its action writes by the name of the Project, so in
theory it could reach the row of a new action for the same Project. Not changed here.

J: the behaviour matches the recorded design. ADR 0035 keeps `files` and `files-unknown`
as warnings of the row, which expire with the finished action, and only a possible open
access (`processes`, `display-grant`, `firewall-rule`, `unknown`) is a notice that stays
until it is acknowledged (ADR 0039, `docs/t3.md`). The J row of the host plan was too
wide. Proposed wording, not applied: "A leftover of files only is a warning on the row of
the Project for 600 s and is gone after a restart of the Lab. A possible open access is a
notice of its own that stays, also after a restart of the isolated Lab, until „Beru na
vědomí"." The policy is unchanged.

### 2026-12-29, H1–H8 recheck on d1c2a25

[Appended host evidence](../host-check-aeddf9c.md#h-recheck-on-d1c2a25--2026-12-29). The old countdown after cancellation is cleared in H2 and H3. The immediate reply can still be working, with no recovery controls. The next progress result was cancelled. Two HTTP clients, DOM fixtures, a reconstructed old response and a synthetic Agent-browser notice were used. H8 sent exactly one timed stop after 120.643 s on the real disposable Project and closed the isolated Lab. The sentinel survived. Test objects were cleaned up.

**H7 blocks release.** A cancelled worker's delayed window clear hid the next operation's countdown for the same Project. Reload confirmed the missing controls with 118 s left in the active server window. We cancelled that operation before expiry. Bind writes to their originating operation and cover both old and new operations with a barrier test before a short host recheck. Keep this issue in progress. No deployment or release approval.

### 2026-12-29, H7 fixed offline in 6f9af38

The cause is the one the host evidence names. `Record.row` found the row by the name of
the Project in whatever operation was current, so the worker of a cancelled action A could
clear or replace what a later action B had on the same Container. Now every write to a row
names the Gate of the operation it was made for. `stop_many` creates the Gate and hands it
to each Turn, and the record compares it under the same lock as the write. A write of
another operation is dropped and raises nothing. This covers the open and the close of
the window, the steps, the texts, the sent mark, the row warnings and the result, also for
a look and for a stop without a recovery, which gets its Turn too. The notice of a
possible open access is not bound: a late report still puts it on record by Project.
Nothing waits for the old worker. H1 and the closed gate after a broken off action stay.
No change of the CLI, of the stop policy or of `picker.js`.

Proof on doubles in the offline container, native Opus 5.6 high: red on `d1c2a25`, seven
new tests with 14 failures (after a late close or open B had no window, countdown or risk,
the text, the sent mark, the long limit and a warning of A were in the row of B, a late
result for a Project that B did not have raised `KeyError` in the thread). Green on the
tree of `6f9af38`: `test_stopping` 46, `test_controls` 28, `test_exit_lab` 18, `test_lab`
26, `test_picker.cjs`, and the cases of `tests/test_stop_expected.py` (3) and
`tests/test_noninteractive_cleanup.py` (5) that call the changed functions. In every
order B keeps its window ID, the countdown on the simulated clock, the text, the risk and
the cancel. The numbers of A are refused, the ones of B are taken: one emergency stop
after „Zastavit nouzově teď" or at the expiry, none after a cancel. 26.3 s of 180 s. No
existing assertion changed, only the call form of tests that write to the record
themselves.

Limits: doubles only, no real Docker, browser or Lab. The other cases of the two suites
under `tests/` were not run again. `Record.note`, `Record.finish` and `stopping.step` are
not bound, they run in the thread of the request and `control.maintenance` in `picker.py`
lets only one such request in. There is one notice per Project, so a late notice of an old
operation replaces a newer one for the same Project, and its acknowledgement clears the
warnings on the current row. That is unchanged and would be a decision about the notices.
No Codex check of `6f9af38` yet, no host run.

The host plan now says what the reply to a cancel has and what only the next progress has,
has the check H7, and its row J follows ADR 0035 and 0039 (the wording proposed above,
with the 600 s counted from the end of the action). This issue stays in progress until the
Codex check and the host repeat of H7.
