# 11 — Coordinate the start of a Container with `stop --clean`

Status: needs-triage

## Parent

[P0 plan](../P0.md) · [Issue 05](05-bound-normal-stop.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## Problem

Left open by the two reviews of issue 05 as a decision before a release.
`boxa` holds no lock while it creates a Container. `boxa stop --clean` checks
that the name is free before every deletion, but a start of the same Project can
come between that check and the deletion after it. The new Container then loses
a volume, its routes or its HTTPS files. Docker refuses to delete a volume in
use, the local files have no such guard. The same short window is between every
check of the identity and the action after it.

Issue 05 documents this limit in `docs/docker-in-docker.md` and does not close
it: a global lock or a change of the start was out of its scope.

## What to build

A start of a Project and a deletion of its data cannot run at the same time. A
start during `stop --clean` of the same Project waits or refuses with a clear
message, and `stop --clean` deletes nothing of a Project whose start is under
way. Other Projects are not held up. A lock that its owner left behind does not
block the Project for good.

Open at triage: one lock per Project or a marker of the deletion, how long a
start waits, and whether `boxa remove` takes part.

## Acceptance criteria

- [ ] A start of a Project during the data deletion of `stop --clean` for the same Project does not end with a Container that misses a volume, a route or an HTTPS file. Proven with fakes that hold the deletion.
- [ ] `stop --clean` deletes no data of a Project whose start has begun, and says so with a non-zero exit.
- [ ] A start or a stop of another Project is not delayed.
- [ ] A `boxa` process that was killed while it held the lock does not block the next start or stop.
- [ ] The ordinary start and the ordinary stop keep their output and exit status.

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md) and its independent check.

## Comments

2026-12-28 — Opened by the orchestrator from the second review handoff of 05.
Not part of the current batch.
