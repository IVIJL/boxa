# 08 — Run Project commands in the correct Inner container

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Under protection apply the Project execution rule to agents and
automation for every managed Project. Route an explicitly approved
pre-push check from terminal Git through Boxa into its Compose service.

## Acceptance criteria

- [ ] Cover Claude, Codex, Jobs and managed automation. Verify actual enforcement separately from startup instructions and PreToolUse hook registration. Fail or report unsupported paths honestly. No system-wide change to the user's manual terminal.
- [ ] Cover project builds, tests, package installation and scripts across languages, including npm lifecycle scripts. Neither the host nor the outer Container evaluates Project commands. Keep the approved Lab Node runtime, Boxa provisioning, managed MCP and agent tooling functional without a general Project execution exception.
- [ ] Test root Compose, nested docker/compose.yml, multiple services, multiple Projects, worktrees, missing markers and ambiguous targets. Bind the Project and service to the intended rootless daemon. Ask the user to select when ambiguous. Never evaluate Project Compose on the host engine.
- [ ] Only an approved required push check may wake its stopped Project and necessary services. Reuse running services, coordinate concurrent requests and respect manual stops. No unrelated stack, volume deletion or implicit cleanup. A push without this requirement does not wake anything.
- [ ] Run a deterministic pass and failure against a disposable local remote. Report failures, timeout, unavailable service, changed commit or wrong identity and stop publication. Recheck the exact candidate being published, including when a worktree is dirty. No automatic check may use the host as fallback.

## Blocked by

- [04 — Protect shared Git settings and executable hook inputs](04-protect-git.md)
- [07 — Approve agent settings for the intended scope](07-settings-scope.md)

## Comments

Test ordinary user-initiated pushes, independently of any agent hook. Include projects whose only Compose files are below the working directory. Preserve ADR 0035 shutdown semantics.

**2026-12-21:** Protection is the default target for all Projects (owner decision Q23), so this rule is not limited to Projects that opted in. A required check that cannot run stops publication with a reason. It is never skipped because protection is missing or turned off by a defect.
