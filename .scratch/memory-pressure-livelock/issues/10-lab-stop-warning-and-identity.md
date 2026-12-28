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

## What to build

A stop of a Project from T3 Lab tells its user what `boxa stop` said, and stops
only the Container that Lab looked at. Lab keeps the output of the CLI and shows
the warning about a long stop grace and every result that is not a plain
success, with the check command of the CLI. Lab passes the full ID and the start
time that it read, and the CLI refuses when its own reading differs. Without
these arguments `boxa stop` behaves as today.

Open at triage: whether Lab waits longer than 480 s when the CLI announces it,
and who owns the change. Lab code belongs to the T3 collaboration feature, the
arguments of the CLI belong here.

## Acceptance criteria

- [ ] After a stop from Lab that is not a plain success, Lab's user sees the outcome of the CLI and its check command. A fake CLI that prints a known note and exits 1 proves it.
- [ ] The warning about a stop grace beyond Lab's wait reaches Lab's user before the wait ends.
- [ ] `boxa stop` takes an expected full ID and start time. With another ID or start time under the same name it does nothing and exits non-zero, proven with a fake `docker`.
- [ ] Lab passes the ID and the start time of its own reading. A Container replaced between Lab's reading and the call is not stopped.
- [ ] Lab's timeout still ends the CLI and its Docker clients, and Lab reports that the result is not known.
- [ ] `boxa stop` without the new arguments keeps its output and exit status. No live Lab, no real Project stop in the proof.

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md) and its independent check.

## Comments

2026-12-28 — Opened by the orchestrator from the review handoff. Not part of the
current batch: Lab is not changed in the fixes of issue 05.

2026-12-28 — What to build and criteria written after the second review of 05,
which asked for them. No T3 code was changed. Still `needs-triage`.
