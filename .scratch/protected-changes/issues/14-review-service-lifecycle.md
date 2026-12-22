# 14 — Start and stop the review service with protected Containers

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

`boxa review serve` starts only by hand. Without it no proposal reaches the
owner and no rebase warning is sent. Make the launcher start it with the
first protected Container and make it end with the last one. No systemd
service (owner decision 2026-12-22).

## Acceptance criteria

- [ ] The launcher starts `boxa review serve` detached when the first Container of an opted-in Project starts, from a terminal (`boxa`) and without one (T3). The server outlives the launcher process and the terminal.
- [ ] Exactly one server runs. Cover two launchers racing, a server that is already running, and a stale lock or pid left by a crashed server. A second launcher neither starts a second server nor fails the Container start.
- [ ] The server ends when no protected Container runs any more. It notices this itself, because a Container can end without `boxa stop` (crash, `docker stop`, WSL shutdown). Pending proposals survive and are announced again by the next server, as today.
- [ ] After a WSL restart or a server crash while a protected Container still runs, the next launcher run for any Project starts the server again. State in the docs that until then no notification is sent, and show the missing server in `boxa review` status output.
- [ ] Windows tool paths come from `wslpath`. Prove it with an automount root other than `/mnt/c`.
- [ ] A failed server start does not block the Container start. The launcher says that reviews and rebase warnings are not delivered and names the command to start the server by hand.
- [ ] Host run on WSL2: start from the CLI and from T3, the race, the crash case and the end with the last Container. Update `docs/review.md`, which still says the server does not start automatically.

## Blocked by

None — can start immediately. The tests can use a stand-in for "a protected Container runs"; the real Container comes from [issue 13](13-launcher-wiring.md).

## Comments

**2026-12-22:** Split from issue 13 at the owner's triage. The start rule and `wslpath` are the owner's decisions recorded in issue 05, as a direction that was not measured.

- Owner decision 2026-12-22: the server ends with the last protected Container. That the server watches for this itself is the orchestrator's recommendation.
- The decision text in issue 05 also names "a Job" as a launch path. A Job runs inside a Container that already exists and starts none, and neither the owner nor the orchestrator knows what the agent that wrote it meant. Left out on the owner's word until a real case appears.
