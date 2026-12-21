# 01 — Trial T3 on WSL with the two official CLIs in a test Boxa

Status: done

## Parent

Parallel host experiment. Keep the existing deployment and history intact.

## ADR

0004, host-path checkout parity. Existing MCP launch wrappers.

## What to build

Run the stock T3 server on WSL on a different port with separate state.
Launch real Codex and Claude from a dedicated Boxa over stdio. Keep the
official agent protocol and authentication unchanged.

## Acceptance criteria

- [x] Dedicated Container, isolated T3 state, loopback and no production restart.
- [x] Verify provider version, tool execution, follow-up, images and file uploads on each.
- [x] Document failure cases, access boundaries, compatibility and how to start and stop.

## Blocked by

None.

## Comments

2026-12-18. Host launcher, probes and limits in scripts/t3-host-lab.
Only the development checkout has the new internal launch flag. Stock T3
v0.1.16 bound to WSL loopback 39830 with an independent base directory.
Reviewed mounts, credential handling, official SDK invocation, project
identity and the absence of fallback. T3 state outside attachments was
not present in the Container. Normal Boxa agent profiles remain shared.

Stock Codex CLI 0.178.0 and Claude Code 2.1.346 both ran in Docker under
node. Both returned the colors of different PNGs and random control values
from CSV and PDF uploads. Real RPC/HTTP signed uploads, shell tools, file
creation, event stream, interruption, cancellation markers, follow-up
context and native terminal passed. Restarted the host server, then both
lab server and Container. Same environment and completed threads. No host
fallback while stopped. Both copied PNGs matched byte for byte, and both
reports matched control values. Verified Windows HTTP uploads with a
3,145,743-byte binary and SHA-256 inside Docker, plus four downloads back to
Windows. Usual web and CLI still serving. Existing 27 Python tests, help,
auto-mode and diff checks passed.

No interactive browser testing. No claims of provider approval or absolute
sandboxing. Multi-project routing, worktrees, host project actions, VS Code
and Git forge pushes were outside this single-checkout prototype.
