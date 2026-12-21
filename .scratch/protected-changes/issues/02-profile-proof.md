# 02 — Prove login refresh and history survive protected profiles

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Exercise two disposable Projects and a host with synthetic Claude and
Codex profile trees. Compare the current shared mounts with candidate
protection of executable inputs. Preserve the behavior that motivated
ADR 0002 and ADR 0004.

## Acceptance criteria

- [ ] Use a temporary HOME and fake credentials. Test concurrent refresh, atomic replacement, restart and reconnect in both directions. The newest login remains shared, without stale credentials, forced login, identity change or rollback to an older token.
- [ ] Resume and discover synthetic historical sessions for both clients through the expected absolute paths. Include T3 import, attachments and project separation. Never read or copy the owner's conversations.
- [ ] Map writable and automatically consumed paths, including startup instructions, settings, plugins, hooks, executable directories, MCP, status lines, agent wrappers, symlinks, shared volumes and launch-time setup writes. Distinguish shared data from code.
- [ ] Show how an existing unprotected Container, another checkout or a stale mount would affect the candidate. A mixed installation with an unprotected write path must fail preflight.
- [ ] Record compatibility evidence, residual trust and failures in the feature directory. Reserve real account continuity checks for an authorized host verification. No change to a user's profile or credentials.

## Blocked by

None — can start immediately.

## Comments

Test synthetic data inside Boxa first. A working first login alone does not demonstrate token refresh. A negative result blocks the dependent rollout.
