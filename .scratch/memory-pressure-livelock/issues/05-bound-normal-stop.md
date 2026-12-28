# 05 — Bound ordinary shutdown and report uncertain outcomes

Status: ready-for-agent

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Bound the ordinary `boxa stop` path through the
[shutdown helpers](../../../docker-run.sh#L2877) and
[callers](../../../docker-run.sh#L6427). Keep configured Compose grace and
the existing contract for verified targets. Separate a failed Inner cleanup
from an unknown outer stop result. Work from CLI entry, including convergence,
browser, network and Allow-for closeout, OOM sweep and final verification.

## Acceptance criteria

- [ ] Use finite, documented budgets for probes, teardown and final checks. Respect legitimate service grace periods. Bound concurrent and sequential work, including child processes. If configured grace conflicts with an outer caller deadline, expose the mismatch without shortening it silently.
- [ ] Match the exact Project, immutable outer ID and start generation. Recheck before consequential actions. A confirmed ended target, failed Inner cleanup, missing target, paused Container, replacement and unresponsive engine have distinct tested outcomes.
- [ ] Preserve ADR 0035 for ordinary cleanup failures on a verified target. No force fallback, indiscriminate removal, volume cleanup or successful completion on an unknown result. A timeout does not imply server cancellation. Report unfinished work with a safe verification step.
- [ ] Cover single, interactive, --all and --clean paths, existing callers and [Lab's 480 s boundary](../../../scripts/t3-host-lab/controls.py#L84) using fakes. A stalled item cannot prevent reporting other targets. No real Project stop.
- [ ] Document any necessary ADR change before altering established behavior. Add a separate disposable host check to the [host plan](../host-checks.md) if a branch cannot be proven with command doubles.

## Blocked by

[04 — bounded listing](04-bound-project-list.md) for shared deadline and pre-command handling.

## Comments

2026-12-28 — Owner approved bounded recovery. A force operation is a separate explicit request. Preserve the normal Compose-aware path.
