# 01 — Wake a project Boxa on explicit T3 web send

Status: done

## Parent

Host Lab. ADRs 0003, 0004, 0005, 0021, 0028 and 0035.

## What to build

Prepare a sleeping Boxa at message submission, represent sleep distinctly from
real agent failures, expose Lab as an opt-in Boxa command, and document review boundaries.

## Acceptance criteria

- [x] A web send wakes only the matching registered Boxa. Native agents and probes never wake it.
- [x] Sleeping Boxas have an idle state and genuine failures are visible.
- [x] The separate Lab can be prepared from the Boxa checkout without demo workspaces.
- [x] Verify request validation, draft safety, release integrity and compatibility with the first phase.

## Blocked by

None.

## Comments

Implemented in the development checkout and deployed to the isolated Lab.
The ordinary launcher and installed CLI were left in place. Reviewed the
pinned send hook, same-origin session and route checks, native host bypass,
startup without demos, Compose callback and attachment resync. Proposed ADR
0039 records trust boundaries. No new host provisioning step or firewall rule.

Verified 2026-12-21. 19 Lab and 28 original Python tests, Node fixtures
for history, picker, wake and the original panel, bash naming and stop-all
tests, clean temporary installation with zero seeded projects and the
served module syntax passed. The loopback handler rejected bad origin,
missing session, foreign environment, path and mismatched provider IDs.
Cold Signage preflight took 18.5 s, the second provider was ready in 1.8 s.
Restored the original stopped state. Other containers, checkout status,
40 threads and 868 messages were unchanged. No agent prompt was dispatched.
The user will exercise the browser. Native logs and provider settings may
still report background probes for sleeping providers. Only ordinary
single-model web sends wake a Boxa. Review packet prepared for the user's
later Fable 5.2 review before commit. No commit, export to others or push.
