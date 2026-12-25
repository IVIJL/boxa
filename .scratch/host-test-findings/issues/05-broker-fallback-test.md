# 05 — The broker's fallback tests do not depend on the host's mount

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [16](../../protected-changes/issues/16-mcp-broker-view.md)

## What to build

Two tests of `tests/test_review_broker.py` pass in the Container and fail on the
host: `test_the_fallback_view_keeps_the_inherited_protection` and
`test_a_fallback_view_that_does_not_verify_stops_the_broker`. They borrow the
`mount` of the machine they run on. When the filesystem refuses an idmap,
util-linux 2.39.3 leaves a plain bind of the Project behind, 2.41.5 (the image)
mounts nothing. The protection held on the host too: all writes and replacements
failed. What the tests expect is wrong there, not the broker's script.

## Acceptance criteria

- [ ] Both tests prove the protection itself (the writes and replacements fail; a damaged protection stops the broker), whichever of the two versions of `mount` is used.
- [ ] They still fail when the protection step or the verification is taken out of the script (shown by mutation).
- [ ] The behaviour of 2.39.3 is reproduced in the Container, with that version or with a stand-in that leaves the bind behind, so that the difference is tested here and not only on the host.
- [ ] Production code changes only if the reproduction shows a write that gets through. In that case stop and report it to the owner first.
- [ ] Host run: `tests.test_review_broker` passes with the host's util-linux. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 16, step 0. Measured there: 54 inherited rows in the mount table, 75 after the refused idmap (`.scratch/tmp/handoffs/host-test-16-result.md`; `fallback.txt` and `broker-tests-fail.log` in `.scratch/tmp/host-test-logs-2026-12-25/13-16-17-18/`).

- In the second test the damaged protection was covered: the script mounted the protection again over the bind that was left. Decide whether "stops the broker" is still the right expectation for that case, or "runs with an intact protection".
