# 10 — Measure the cost of carrying a Boxa context panel across T3 releases

Status: done

## Parent

[Issue 01](01-restrict-thread-cooperation.md) · [ADR 0039](../../../docs/adr/0039-t3-host-lab.md) · [Port 02](02-port-lab-0-1-18.md)

## What to build

Prototype a local source fork of the T3 **web client** for one feature.
Can we keep one Boxa React/TypeScript module for Claude context and cache in
Thread details, with a small integration patch that survives a real upgrade?
Measure the manual work needed for **v0.1.16 → v0.1.18**. Either answer is useful.

The owner approved this isolated experiment on 2026-12-27. The deployed Lab
on 0.1.18 stays in use. The old handoff for 02 is historical. Keep 03–09 on
hold, including the authorization stop in [proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md).
No delegation, changes to permissions, MCP, providers, server, installer or
live Lab. No GitHub fork, outreach, publication, paid model test turns or
commits to Boxa. Work in the existing Boxa checkout and preserve other drafts.

### Deliverable and boundaries

Keep the small reusable module, integration patch, tests and reproduction
instructions in `.scratch/t3-boxa-collaboration/proof/fork-context/`.
Put findings in its `README.md`. Run downloads, dependency installation,
builds and tests in disposable Inner containers. Use the existing network
policy and an empty HOME. Use synthetic data with no real profiles, login,
chats, live ports, host sockets or production mounts. Keep the system under
test offline after dependency preparation. If blocked, record the exact
dependency or host action needed and continue independent checks.

Use one temporary upstream checkout at a time outside the shared Project.
Remove only your own temporary sources, dependencies and build outputs when
finished. Keep no full source trees, binary bundles or personal data in the
proof. A local patch series is sufficient. Include upstream attribution for
any retained upstream code. No second Boxa checkout or persistent worktree.

### Experiment

1. Start from official [v0.1.16](https://github.com/pingdotgg/t3code/tree/v0.1.16).
   Record the exact commit, toolchain and lockfile. Establish that the stock
   web client builds. Use the repository's pinned tools for each tag.
2. Build an optional, statically imported Boxa module with a narrow typed
   interface. Keep Boxa logic together and upstream edits small. Render
   through the actual T3 Thread details components. Retain the native view
   when disabled. No runtime plugin loader, compiled JS edits, DOM injection
   or dependency on generated names, file hashes or React compiler slots.
3. Prove the 0.1.16 behavior first. Freeze the module and source patch, record
   their digests and the exact replay command **before** adapting to 0.1.18.
4. On clean official [v0.1.18](https://github.com/pingdotgg/t3code/tree/v0.1.18),
   build the stock client and try the unchanged patch and module first.
   Record the first result before repairs, including a clean apply followed
   by a type, build or behavior failure. Keep any necessary fixes as a
   separate delta. Repeat the final recipe from a clean 0.1.18 source tree.
   The same tests must pass after replay. This is a source upgrade exercise.
   No live data migration or server rollout is needed.

### Behavioral reference

Use the relevant parts of [wake.js](../../../scripts/t3-host-lab/wake.js),
[test_wake.cjs](../../../scripts/t3-host-lab/test_wake.cjs) and
[web_hooks.py](../../../scripts/t3-host-lab/web_hooks.py) at `77fd544`.
Use the earlier version at `0689c90` for the 0.1.16 integration baseline.

- Claude in Boxa and HOST WSL. Display at most the configured 400,000
  tokens by default, respecting smaller actual windows. Test 149,999 and
  150,000 (yellow starts), 319,999 and 320,000 (red at 80% of 400,000),
  a smaller window, overflow, disabled cap and missing usage. Keep the
  actual token count, native threshold and underlying model inputs intact.
- Preserve the estimated cache countdown and expiry. Prefer explicit expiry,
  then supported 5 or 60 minute TTLs, then the labelled one-hour estimate.
  Test expiry with a controlled clock, a thread change with stale metrics,
  and cleanup on unmount. No duplicate rows. Keep Codex unchanged.

## Acceptance criteria

- [x] Record stock and extended web builds, type checks and equivalent behavior tests for both tags. Distinguish upstream failures from extension failures.
- [x] Exercise the integrated Thread details UI on each version with synthetic Claude and Codex data, enabled and disabled. Use a rendered integration test or headless browser inside the Inner container. Pure helper tests alone are insufficient.
- [x] Record the frozen first replay, any fixes, and a repeatable clean replay with commands and checksums. Show that omitting the extension restores normal T3 behavior.
- [x] Compare upstream files and lines touched, new module size, manual edits, conflicts and time spent on porting vs builds/downloads. Compare with the **context/cache slice only** of the old compiled patches. Separate observations from estimates.
- [x] Recommend keeping the current approach, trying a second feature, or stopping. Describe the remaining coupling and what a UI result cannot prove about server authorization. Report proof paths, review findings, remaining gaps and cleanup. Update this issue and the dashboard according to the repo workflow.

## Blocked by

None. Independent of 03–09. A measured negative result can complete the
experiment if the failure is reproducible and reviewed. Missing tools or a
blocked download alone leave the affected criteria open.

## Comments

2026-12-27 — The owner requested an isolated prototype before deciding
whether to maintain a fork. Production and collaboration decisions stay open.

2026-12-27 — Done. The module and findings are in
[proof/fork-context](../proof/fork-context/README.md). The product module moved
from 0.1.16 to 0.1.18 unchanged. The frozen patch was refused there and needed
two new lines and one edit, the test fixture about 40 lines. Clean replays of
both versions passed. Codex review (`gpt-6.1-sol`, high) found no code
issues. Its second round corrected one number in the findings. Recommendation: try the send gate as a second feature
before any decision to move the Lab, with patches kept in this repository and
no GitHub fork. Gaps: building and shipping a client, the send path, live data
and server authorization. The Inner containers and upstream sources are
removed. Nothing is committed.
