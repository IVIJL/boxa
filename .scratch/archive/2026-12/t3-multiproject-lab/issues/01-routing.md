# 01 — Multi-project routing in the WSL T3 lab

Status: done

## Parent

Parallel host experiment. Two synthetic repositories, two containers, one T3 host.

## What to build

Offer explicit native WSL and project-specific Docker providers for Codex and
Claude in the stock T3 picker. Keep existing test history and production intact.

## Acceptance criteria

- [x] Verify both projects concurrently with both providers and host or container execution.
- [x] Validate disabled cross-project choices, actual directories, isolation of mounted test files,
      integrated terminal routing, restarts and no fallback when Docker is unavailable.
- [x] Preserve the previous lab threads, document access boundaries and record limitations.

## Blocked by

None.

## Comments

2026-12-18. One WSL T3 v0.1.16 server at 39830 with the same environment
ID and two registered lab roots. Fixed provider instances per container,
two explicit native host instances, project overrides and Supervised for
new threads. The launcher and smoke tests live in scripts/t3-host-lab.
Only the Boxa development checkout changed. Neither the installed CLI nor
the normal deployment was replaced.

Reviewed routing and mount identity checks, file publication, default and
fallback choices. Eight concurrent synthetic shell requests across A/B,
Codex/Claude and Docker/host passed the random checkout and /tmp challenges,
cwd, user and hostname checks. Approved exactly those test commands once.
All four forced cross-container selection attempts were rejected as disabled.
Both new threads without provider selection used their own Boxa Codex.
Both PTYs and all four concurrent PNG turns passed. The other project
had no corresponding attachment or working directory in the mount.
Stopping B caused both B providers to fail, not fall back, while A and
host remained available. Both failed threads answered upon reconnect.
Restarted only the lab server, checked six healthy instances and both
project overrides, original thread data and PNG/report round trips.
27 previous plus two new Python tests, help, auto-mode, syntax and diff
checks passed. No browser automation. Only the two seeded roots are
supported. Shared profiles and native WSL remain trusted-user surfaces.
