# 11 — Measure the cost of checking a web send and waking a Boxa in T3 source

Status: done

## Parent

[Issue 01](01-restrict-thread-cooperation.md) · [ADR 0039](../../../docs/adr/0039-t3-host-lab.md) · [Context prototype 10](10-fork-context-prototype.md) · [First measurements](../proof/fork-context/README.md)

## What to build

Can a small, optional TypeScript module prepare a **user's own composer send**
without taking over T3's send flow? Measure the same source upgrade as 10,
v0.1.16 → v0.1.18. Show the send and context modules working together.
This is a local web experiment. The decision to ship a client stays open.

Keep the new module, small source patches, tests, replay commands and findings
under `.scratch/t3-boxa-collaboration/proof/fork-send/`. Leave 10 and its
checksums intact. Reuse its pins and scripts where practical. Read
[wake.js](../../../scripts/t3-host-lab/wake.js),
[web_hooks.py](../../../scripts/t3-host-lab/web_hooks.py),
[bridge.js](../../../scripts/t3-host-lab/bridge.js) and
[test_wake.cjs](../../../scripts/t3-host-lab/test_wake.cjs) at `77fd544`.
Use `0689c90` for the older integration. Compare only mode, provider sleep
presentation and pre-send checks. Keep context, terminal and picker controls
out of the send patch.

### Integration

- Trace the effective provider selection, controls, send lock, draft mutation
  and dispatch on each tag. Explain which sends share the hook, including
  queued or detached sends. Keep T3 responsible for dispatch and approvals.
- Use small, typed source integration points. Prefer one public entry for T3
  and one adapter for T3 dependencies. Keep imports independent of upstream
  import lists. No copied send pipeline, runtime loader, DOM injection,
  compiled bundle edits or dependency on generated names.
- Prove stock behavior with the extension off in the isolated client.
  Distinguish that deliberate choice from an enabled Lab with a missing
  picker. A failed required check must stop the send.
- Use a deterministic picker double at the existing bridge boundary.
  Only the four routing fields `environment`, `project`, `instance`, `model`
  belong in the wake body. Never forward text, files, credentials or paths.
  Record picker requests and T3 dispatches separately with synthetic data.
  Use controlled delays and events instead of timing guesses.

### Behavior to prove

Exercise both Claude and Codex. Compare the displayed selection with the
actual outbound T3 request, including the target, model and runtime mode.

| Case | Expected observation |
| --- | --- |
| Open, type, switch threads, provider discovery | No wake or send. Only a confirmed sleeping Project gets a sleep notice. Keep the model list and real errors for running providers. |
| First send with text and an image to a sleeping Boxa | One wake request, no dispatch until ready, then one native send with the original content. A repeated click or Enter while pending cannot duplicate it. |
| Running Boxa, next turn | Still check the route. No startup flash, redundant start or change of model. Full Access only for the matching registered Boxa when configured. Respect a lower selection. |
| HOST WSL | Never offer or send Full Access or Auto-accept edits. Respect provider support, explicit Supervised, manual Auto across turns and remounts in its scope, and the optional registered-Project Auto default with a fresh route check. No wake. |
| Other scopes | No project stays HOST-only with no automatic Auto. Multi-model stays Supervised with no automatic wake. No grant inherited from history, another thread, provider, Project or environment. |
| Picker unavailable, denied, timeout, model unavailable or route mismatch | No dispatch, host fallback or automatic retry. Keep the draft and attachments, show a useful error, release the lock. A later explicit send works once. |
| While waiting, change thread, Project, provider, model, access, text or uploads | An obsolete response cannot dispatch or erase edits. Check the original and current drafts. Include a late reply after cancellation or timeout. |

Use a few full browser scenarios per tag through T3's actual composer,
including cold success, a failed or stale send with a draft and a HOST mode
change. Cover the rest with focused tests. Differentiate a rejected
preflight from a failure **after** native dispatch. Do not promise network
delivery guarantees. Report any gaps in today's Lab separately.

### Replay and decision

1. On clean pinned v0.1.16 establish stock checks, then build, type-check
   and test the extension. Freeze source patch, module, tests and digests
   before porting. Preserve the base needed for an actual three-way merge.
2. On stock v0.1.18 record the unmodified replay first. Record strict apply
   and three-way merge separately from the same clean base, including any
   semantic failures after a clean merge. Save repairs separately. No silent
   fuzz, dropped checks or regeneration of the original evidence.
3. Replay the final recipe from clean source on both tags. Also compose it
   with 10 in a documented order. Exercise a send with the Claude context
   panel present, verify both features and report any overlap or extra edits.
4. Compare upstream files, additions and deletions, module, adapter and test
   fixture churn, conflicts and elapsed repair time separately from downloads,
   builds and tests. Compare the equivalent compiled edits. Where possible
   count extra calls on a warm send. Separate measurements from estimates.
5. Give a recommendation with reasons. Around 50 changed upstream lines
   (additions plus deletions for send only) and under an hour of repairs are
   **estimates from 10**, not an acceptance rule. Report any need to rewrite
   T3's send flow. A lost draft, wrong mode, wrong target or duplicate send
   rules out adoption until fixed. Build provenance and server authorization
   remain separate decisions.

### Isolation

Use the existing Project. Run dependency setup, builds and tests in disposable
Inner containers with an empty HOME, synthetic data and no network after
preparation. Keep the existing Allowlist. No live ports, host sockets, real
profiles, paid provider test turns, launcher or production edits. Remove
only your own temporary sources and outputs. Preserve attribution in retained
patches. No Boxa commits, push, publication, upstream contact or live changes.

Leave 03–09 on hold under [proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md).
No cross-thread delegation, server, MCP, provider or policy changes. A working
composer cannot authorize a HOST agent to assign work to a Full Access thread.

## Acceptance criteria

- [x] Both versions have stock and extended results and a reproducible browser proof with requests counted at both boundaries. Document doubles and limits.
- [x] The behavior table is covered, including a delayed reply, explicit retry, mode persistence, draft and attachment checks. Record any reproducible failure.
- [x] Frozen first transfer, three-way result, repair delta, clean replays and coexistence with 10 are documented in `proof/fork-send/README.md`.
- [x] Compare costs for the same feature and recommend proceeding, revising or stopping. Record review, remaining gaps and cleanup. Update issue and dashboard.

## Blocked by

None. 10 is done. A repeatable reviewed negative result is useful. If a
design limit prevents later steps, document the failing case and which
steps it precludes. A missing dependency alone leaves the work incomplete.

## Comments

2026-12-27 — Prepared for a separate Claude session in the Project Container.
No decision to replace the installed Lab or to start delegation.

2026-12-27 — Done. The module and findings are in
[proof/fork-send](../proof/fork-send/README.md). The patch adds 37 lines to
two T3 files and replaces 3. On 0.1.18 the frozen patch was refused, the
three-way merge had one conflict about an import, and the adapter needed its
import paths changed. Clean replays of both versions passed, alone and together
with the context module of 10. One of T3's own tests fails on 0.1.18, the same
on the untouched source. Codex review (`gpt-6.1-sol`, high) found two bugs in
the module and two in the replay script and findings. All are fixed, the last
round was clean. Recommendation: move to an own client, with patches and
modules in this repository and no public fork. Solve building and delivery
first. Gaps: Resume, `/compact`, side chats and queued messages do not pass the
gate, and no live Lab, real Boxa, provider or Windows Chrome was tested. The
Inner containers and upstream sources are removed. Nothing is committed.
