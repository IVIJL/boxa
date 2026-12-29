# 05 — Verify the reviewed candidate on disposable WSL Projects

Status: ready-for-human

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
