# 10 — Carry the stop warning and the verified identity across the Lab boundary

Status: needs-triage

## Parent

[P0 plan](../P0.md) · [Issue 05](05-bound-normal-stop.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## Problem

Found by the independent review of issue 05 on `1bd1260`. T3 Lab stops a Project
through [`stop_box`](../../../scripts/t3-host-lab/controls.py#L84). Two things
of `boxa stop` do not cross that boundary:

- **The warning.** `boxa stop` writes to stderr when the configured stop grace
  can outlast Lab's 480 s wait, and it names every unknown result there with a
  check command. Lab runs the CLI with stdout and stderr discarded, so its user
  sees neither. After a timeout or a non-zero exit Lab prints one generic line.
- **The identity.** Lab checks the Container ID before the call and after it,
  but it passes only the Project name. The CLI then picks its own target by
  that name. Lab's check and the CLI's check are two separate readings.

Issue 05 proved the CLI side with fakes: the constant of 480 s, the note, and a
main process killed the way Lab's timeout does it. That is not a proof that Lab
delivers anything. The integration is unverified.

## What to decide

- How Lab shows the warning and the unknown results of `boxa stop` to its user,
  and whether it should wait longer than 480 s when the CLI announces it.
- Whether the CLI takes an expected full ID and start generation from a caller,
  and refuses when its own reading differs.
- Who owns the change. Lab code belongs to the T3 collaboration feature.

## Acceptance criteria

To be written at triage.

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md) and its independent check.

## Comments

2026-12-28 — Opened by the orchestrator from the review handoff. Not part of the
current batch: Lab is not changed in the fixes of issue 05.
