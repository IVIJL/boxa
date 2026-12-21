# 01 — Register Boxa projects through a picker on the lab web

Status: done

## Parent

Host server prototype.

## What to build

Pick known or local project folders, attach running Boxas or start on demand,
register their isolated provider instances in the running lab and open the
corresponding project thread. Include futureplayer and signage.

## Acceptance criteria

- [x] Selection uses the existing catalog and authenticated loopback control.
- [x] Existing Boxes, server state and the original deployment remain intact.
- [x] Add both real workspaces, keep Supervised defaults and separate routing.
- [x] Verify idempotent opens, file scope and reload behaviour without browser automation.

## Blocked by

None.


## Comments

Implemented and reviewed the separate lab client, authenticated loopback
picker, catalog allowlist, container checks, per-project settings and
attachment delivery. New projects are opt-in. The lab remains local to WSL.

Both running containers retained their Docker IDs and T3 on port 39730
remained available. Live picker calls from Windows and WSL passed. Repeated
opens and one lab server restart kept the same two idle thread IDs. T3
reported Codex 0.178.0 with GPT-6.3 Astra and Claude 2.1.346 authenticated
for both projects, each with its own Boxa pair plus the two host options.
Each real container received only its test file and the matching SHA-256.
The test files were removed. The original A/B routing check passed.

Five offline tests, including simulated starts, and the JavaScript DOM
fixture passed. The two real boxes were already running. Browser clicks
and live model turns on the real projects were left to the user. No
history import or project source edits were performed.
