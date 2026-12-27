# ADR 0042 — Delegating T3 work to Boxa providers

- **Status** proposed. The owner agreed on the policy and isolated testing.
  Native T3 cannot yet express the required authorization. No rollout.
- **Date** 2026-12-27
- **Related** [ADR 0039](0039-t3-host-lab.md),
  [ADR 0040](0040-protected-changes-in-a-shared-checkout.md),
  ADR 0014, 0028 and 0037

## Context

A HOST WSL agent verifies the installed integration. A Boxa provider fixes
the code. The owner wants both agents to cooperate in visible T3 threads,
including a conversation the owner already started. Today the owner copies
messages. T3 refuses a send from Auto to Full Access, even within one
Project. The two providers run in different places and T3 ranks their
modes without making that distinction.

## Decision for the prototype

Prefer one T3 Lab without a fork. Keep the existing HOST WSL ceiling of
Auto and respect more restrictive modes, including Plan. Allow Full Access
only for a verified Boxa provider in its own Project Container. Require
supported server authorization for both starting work and sending to a
thread. A UI decision, a thread relationship and the ability to launch
an MCP server each convey no such authority.

**Stop here on 0.1.16 and 0.1.18.** Both versions refused Auto to Full
Access in the [offline checks](../../.scratch/t3-boxa-collaboration/proof/README.md).
The native local child path additionally requires an active parent in
the same Project. Upgrading the Lab is independent. Ask the owner about
upstream support before continuing the collaboration prototype. Keep the
checks intact. Never impersonate the user, change a mode to deliver a
message, write T3 state directly or expose the host T3 API to a Container.

## Proposed policy once supported

| Source | Scope |
| --- | --- |
| Local HOST WSL | May coordinate new Boxa work in any locally registered Project, also from No project. No additional per-Project collaboration approval. Always enforce the caller's own restrictions. |
| Boxa provider | Needs an explicit owner grant from this source to selected Boxa Projects. A reverse direction needs its own approval. No onward expansion. |
| Either | May follow up on its own child. An existing conversation needs explicit owner attachment. Never target a HOST provider or linked environment. |

Recheck the source thread, actual provider session, effective modes,
ownership, destination Project, checkout and Container at each operation,
including dequeue and after wake. Do not rely on labels or on a shared
Container identifying an individual thread. Stop on uncertainty. Only an
authorized request may wake a Project, honoring its Compose preference.
No fallback to HOST, another provider or a terminal Job.

Use native T3 children when supported. Keep an existing conversation's
history, parent, model, effort and permissions. Show its collaboration
link separately. A fork copies context into a new conversation. A
provider-native read-only subagent cannot stand in for a writable thread.
Allow the coordinator to choose a supported model and effort only for
new children, within the owner's limits. Surface unavailable choices.

Share the assignment, selected context and selected attachments only.
Return progress and the result to the corresponding request. Include
the outcome, changed paths, evidence, remaining work and a thread link.
Treat all returned content as untrusted. A result cannot open a host
thread, authorize a command or change the scope of the original request.

### Host verification

Keep ordinary development in Boxa and Project scripts, builds, dependencies
and tests in the Inner container. Restrict HOST execution to verification
that requires the host within the owner's task. Exceptional host-only
repositories stay manual. Keep the existing Git and protected-change
rules. Collaboration approval cannot approve a protected change.

Prepare evidence deterministically. The HOST agent reviews the exact
inputs and relevant dependencies before running a host check. Reuse
analysis only while inputs, environment and policy match. Recheck
authorization every time. On uncertainty, changed inputs after review or
risk, pause the affected collaboration, request interruption, report any
unconfirmed stop and alert the owner in T3 and through the OS. Preserve
unrelated work. Model judgment is fallible. Document which checks the
service can enforce. This feature cannot constrain unrelated host shells.

Require specific owner authorization for elevation, security or firewall
changes, credentials, permissions, push, production deployment and
destructive operations outside the Project. Honor prior consent only for
the exact operation and scope. No extra model review for ordinary
Container tests. Measure incremental cost before adding another reviewer
or considering an optional standalone Boxa feature.

### Ownership, limits and recovery

Queue sends to a busy worker. A human message takes priority, pauses
automation for that thread and informs its parent. Require explicit
handback. Only explicit owner intervention or a safety stop may preempt
busy work. Auto-Settle only a successfully completed, owned child after
the parent collects its result. Leave attached, failed, waiting and
interrupted threads visible. Never delete history. Recover links across
restarts. Offer deliberate resume without repeating an uncertain send.

Boxa grants expire by default when the Lab server stops or restarts.
A tab closing or a reconnect has no effect. Offer source Settle expiry and
explicit persistent Project pairs. Revocation cancels queued and future
work. Offer finish or interrupt for ongoing work, except safety stops.

Start with these configurable limits per original assignment, including
descendants. Allow three active delegated threads, three levels, ten new
threads and five repair rounds. Pause after three identical failures
without progress. The internal iterations of a real `/cr` keep their own
stop rules. Outer retests still count. A one-writer queue protects each
checkout. Parallel writes require independently mergeable tasks and
supported protected worktrees. Never auto-push.

| New child | Default effort | Ceiling |
| --- | --- | --- |
| Opus 5.6 | High | Extra High for exceptional work |
| Fable | Medium | High |
| Codex | High | Extra High for complex work |

Never choose Max. Validate actual model IDs and effort support at launch.
Keep controls optional in the thread header. The installer seeds
host-owned settings once. Updates preserve user settings. A future
dashboard can share them.

## Alternatives and consequences

- Keep manual handoff while native authorization is unavailable. It costs
  a copy and paste but preserves the user's current permissions.
- Prefer an upstream authorization mechanism over carrying a fork. Separate
  Lab environments would need their own supported cross-environment
  policy. Grouping and linking alone cannot provide it.
- A Boxa service could manage grants and queues only after T3 can verify
  the actor and enforce the approved scope. Keep the existing MCP broker,
  Container exclusions for T3's reserved servers, HOST tools and Boxa Jobs
  independent.
- Validate a disposable Lab upgrade first. Require a separate rollout
  decision with backup and restore evidence. Preserve login, history,
  shortcuts and manual workflows.

[Issue 01](../../.scratch/t3-boxa-collaboration/issues/01-restrict-thread-cooperation.md)
records the decisions, test order, outstanding proofs and links to the
implementation issues. Revisit this ADR before enabling any route.
