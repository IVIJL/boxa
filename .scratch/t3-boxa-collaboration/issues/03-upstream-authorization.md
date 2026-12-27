# 03 — Decide how to request supported T3 authorization

Status: needs-info

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md)
and [Issue 01](01-restrict-thread-cooperation.md).

## What to build

Ask the owner whether to open the following upstream discussion. Keep
this draft local until explicitly authorized. Check the latest stable API
and any maintainer answer before concluding that there is a supported
route. Record the decision even if the answer is to wait.

### Draft for T3 maintainers

**Can T3 support scoped delegation to a provider in an isolated runtime?**

We run a local T3 server with native and container-backed providers. We
want a coordinator in Auto to assign work to a registered container
provider in Full Access while keeping the coordinator in Auto. On
0.1.16 and 0.1.18 the creation and send mode checks reject this, and
local delegated children require the same Project. We understand those
defaults and want them preserved.

Is there a supported server-side policy or extension point for a scoped,
revocable action on a verified target? We need both a new child and an
explicitly attached existing conversation. The caller must stay identifiable,
the target must stay in the registered container, and returning a result
must never authorize work back on the host. How should a No project
coordinator select a registered Project? Would you consider this use case
if the current API cannot represent it?

## Acceptance criteria

- [ ] Record separate answers for same-Project creation, existing thread sends, No project and cross-Project work. Include provider identity, mode and Plan checks, revocation and available cancellation semantics.
- [ ] Require documented support, a concrete authorization contract and owner agreement on the exact next test. Treat partial support as partial. Preserve all unsupported denials.
- [ ] If blocked, keep manual handoff and 04–09 paused. Do not change server checks, use user credentials for an agent, introduce a fork or substitute another transport.

## Blocked by

The owner deferred contact. Keep this on hold until the owner reopens the decision.

## Comments

2026-12-27 — [Evidence](../proof/README.md) confirms the Q38 stop condition. No external issue or message sent.

2026-12-27 — The owner asked to keep the draft local. A maintained fork is an option for a future discussion. No fork, external contact or change to the delegation controls has been authorized.
