# 01 — Honor a lower permission mode on a pending T3 Lab send

Status: needs-triage

## Parent

[ADR 0039](../../../docs/adr/0039-t3-host-lab.md) ·
[Issue 11 evidence](../../t3-boxa-collaboration/proof/fork-send/README.md)
· [Proposed ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md)

## What to build

Ensure that a user who selects a lower permission mode before dispatch
does not send a pending message with the previous higher mode. Treat this
as a priority follow-up for the **current** Lab on 0.1.18, independent of
the source client.

Issue 11 corrected a mismatch in its prototype. The author reported a
similar possibility in the current Lab from reading the code. It has not
been observed in the installed Lab. Keep those conclusions separate.

Use the current Lab code and its normal composer tests with synthetic
Claude and Codex fixtures. Check the mode shown to the user against the
mode of the recorded outgoing request. Cover a HOST WSL choice of Auto
lowered to Supervised and the corresponding Boxa choice of Full Access
lowered to Supervised. Use controlled completion of normal preparation
steps such as a pending approval or attachment upload.

If a choice changes while a send is pending, cancel that send before it
leaves. Preserve text and attachments, explain the cancellation and
release the composer. Only an explicit retry may send the revised draft
once at the current mode. Preserve the existing behavior for an unchanged
selection. Distinguish cancellation before dispatch from a message already
accepted by T3.

Read `scripts/t3-host-lab/wake.js`, `web_hooks.py`, `test_wake.cjs` and
`test_client.py`. If a mismatch is confirmed, keep any correction focused
on the existing Lab and prove it with a regression test. If the behavior
is already correct, retain the evidence without speculative product edits.

## Acceptance criteria

- [ ] Record the current 0.1.18 behavior for both providers, both locations and an unchanged-mode control. Record dispatch counts, mode and draft outcome.
- [ ] A changed selection cannot leave a stale send pending. An explicit retry works once, with the current mode and original content.
- [ ] Preserve the HOST ceiling, legitimate manual Auto selection, current defaults and Boxa routing. No change to login, server policy or history.
- [ ] Record the focused tests and review. Identify remaining uncertainty and any separate rollout step.

## Blocked by

None for isolated work when selected. Use disposable Inner containers and
synthetic data. No live prompts, account, installed files, production patch
or restart. The next session on issue 12 does not own this task.

## Comments

2026-12-27 — Tracked separately so waiting for a future client cannot hide
a correctness issue in the Lab people use today.

2026-12-27 — Put off by the owner: the old Lab gets no more fixes, the move goes
to the client built from source. The fault is confirmed for Codex on HOST and
**not fixed**. It stays until people stop using the compiled client. The new
client is tested for the same case in
[issue 13](../../t3-boxa-collaboration/issues/13-client-home-modes-send.md).
Triage again if the new client is not adopted.
