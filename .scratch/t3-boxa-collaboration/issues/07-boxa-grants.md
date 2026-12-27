# 07 — Authorize Boxa to Boxa work within selected Projects

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Give the owner a way to grant one Boxa source collaboration at startup
or later. Select destinations and direction explicitly. Prove a same-Project
review, then a UI Project requesting help from an API Project.

## Acceptance criteria

- [ ] Verify the real initiating thread and provider session inside a shared Project Container. Require supported authorization. Leave the feature off when identities cannot be established.
- [ ] Refuse before approval, outside the selected Projects, on unauthorized reverse or onward delegation, stale identity or expiry. Keep HOST and linked environments unavailable. A corresponding result permits no assignment in reverse.
- [ ] Check the default lifetime until Lab server stop or restart, expiry on source Settle and revocable persistent Project pairs. Confirm a refresh, tab close and temporary disconnect do not expire the server grant. Do not restore expired grants.
- [ ] Cancel queued work on revocation and stop new requests immediately. Offer finish or interrupt for active work. Verify immediate interruption requests for safety concerns and visible uncertainty if unconfirmed.
- [ ] Show both Projects, checkouts, Containers, handoff and bounded result in T3. Keep the existing Boxa MCP broker, Jobs and HOST tools intact. No host API access from the Container.

## Blocked by

[06](06-collaboration-controls.md) and supported identification and authorization of a Boxa source.

## Comments

2026-12-27 — An explicit two-way grant is two selected directions, not transitive authority.
