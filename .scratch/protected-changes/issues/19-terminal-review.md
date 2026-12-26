# 19 — Review proposals with a terminal alone

Status: needs-triage

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Proposals to protected files can only be read, approved, rejected and
restored in a browser session; `boxa review list` only lists them. The owner
decided on 2026-12-25 that everything the browser does must also work in a
terminal alone, for people without a browser, for example on a VPS. Give
`boxa review` commands that show a diff in full and approve, reject and
restore, with the same checks as the page.

## Acceptance criteria

- [ ] To be written at triage. Open: ADR 0040 names an authorized host browser as the place of approval, so it needs an amendment on what authorizes a terminal decision and what an agent running on the host could do with it.

## Blocked by

Issue [18](18-rebase-approval.md), whose terminal commands set the pattern.

## Comments

**2026-12-26, owner decision:** A terminal decision needs a real terminal and a typed confirmation, as in issue 18. No password or PIN: an agent that runs on the host has the user's rights anyway, and a PIN would not stop it reliably. ADR 0040 gets this as an amendment together with the limit. Acceptance criteria are still to be written.
