# 01 — Boxa and Compose controls in T3 Lab

Status: done

## Parent

Host lab project picker.

## What to build

Control project containers and their inner Compose stacks in the existing authenticated picker, without a T3 fork.

## Acceptance criteria

- [x] Project start, stop and restart work without changing the open thread.
- [x] The web panel lists live state and confirms bulk shutdown, including CLI projects.
- [x] Per-project automatic Compose startup is opt-in and manual up and stop run inside the project container.
- [x] Verify request boundaries, UI and lifecycle without disturbing active user projects.

## Blocked by

None.

## Comments

Verified on 2026-12-21. The Lab picker keeps the existing session and T3 server.
13 Python checks and the picker and history Node fixtures pass. Live HTTP
checks rejected missing sessions, foreign origins, extra paths and unsupported
actions. An isolated no-network fixture on demo B passed manual up, stack stop
and automatic startup after a web restart. All seven threads and 24 messages
remained. Removed the test stack, image, preference and temporary Compose file.
Bulk shutdown was exercised with the manager catalog limited to both demos.
Futureplayer kept its original container ID. Reviewed the signed preview,
identity checks, normal CLI shutdown and opt-in defaults. Verified served
assets over HTTP. Interactive browser testing was excluded by request.
