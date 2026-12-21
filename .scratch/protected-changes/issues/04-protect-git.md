# 04 — Protect shared Git settings and executable hook inputs

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Apply issue 01's proven controls to a disposable Shared checkout. Keep
the host's ordinary Git and the agent's local operations. Let the agent
request a Protected change and receive the decision through Boxa.

## Acceptance criteria

- [ ] Block direct writes before protected inputs become effective, independently of CLI hooks. Give both agents a usable proposal command and explain a denial. No protection claim for unsupported mounts or repository layouts.
- [ ] Cover hook paths and helpers, local and worktree configuration, config sources, remotes, transport, filters, signing, merge and other host execution or write inputs identified by the proof. Only named, validated safe operations are automatic. Prove branch tracking cannot change the approved publication destination.
- [ ] An edit to a previously approved helper alone needs fresh review. Exercise old and new content, rename, redirected targets, concurrent replacement and rejection. Host execution uses only complete protected Approved versions. Never evaluate mutable Project scripts as host hooks.
- [ ] The host and agent still share status, index, worktrees, commits and merges. Preserve agent identity and push policy without access to the user's key. Plain host Git works from the same path. Existing user hooks remain untouched until separately approved.
- [ ] Document the difference between protecting execution inputs and reviewing what commits contain. Verify against issue 01's matrix and do not silently permit a failed check.

## Blocked by

- [01 — Prove which shared Git writes can be protected](01-shared-git-proof.md)
- [03 — Review a proposed change in a host-only browser](03-host-review.md)

## Comments

An approval to use executable content grants no right to mount additional host files under ADR 0025.
