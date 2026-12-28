# 06 — Offer an explicit emergency stop for one verified Project

Status: ready-for-agent

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Add the host-only command `boxa stop <exact-project> --force` for
a non-responsive Project. Document the exception to ordinary teardown and
the consequences in help. This is a manual last resort. Keep the stopped
outer Container and volumes for inspection. No automatic fallback or T3
button in this issue.

## Acceptance criteria

- [ ] Resolve one exact managed Project and display what will be interrupted, including agents, terminals, services and unsaved writes. Require a deliberate interactive confirmation naming that Project. Reject implicit names, unknown or ambiguous targets, --all, --clean, batch reasons, no TTY, EOF and cancellation with zero stop calls.
- [ ] Bypass unrelated sweeps, Inner discovery and exec before they can block. Require a fresh verified outer ID and start generation, recheck after confirmation, and target by ID. Fail closed on replacement, restart, unknown state or identity mismatch. Document the remaining race if the engine cannot atomically check the generation.
- [ ] Use one bounded [Docker stop](https://docs.docker.com/reference/cli/docker/container/stop/) with short explicit grace and an independent total client deadline including verification. Exclude the user's time at the prompt. No blind kill or retry on timeout. A blocked daemon returns an actionable, unverified outcome.
- [ ] Preserve the stopped outer object and volumes. No rm, prune or implicit restart. Report skipped closeout, including Compose, network windows, Agent-browser and OOM capture. Explain how to inspect, reconcile and resume safely before ordinary cleanup.
- [ ] Prove refusal, exact targeting, generation changes during confirmation, Docker timeout with late success, retained volumes and no cross-Project effects using fakes. A live trial requires the [separate host checks](../host-checks.md).

## Blocked by

[05 — ordinary shutdown](05-bound-normal-stop.md).

## Comments

2026-12-28 — The owner approved building the explicit host escape hatch. This is not authorization to stop any live Project.
