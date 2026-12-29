# 01 — Authorize T3 delegation from HOST WSL and between selected Boxa Projects

Status: needs-triage

## Parent

[Proposed ADR 0042](../../../docs/adr/0042-t3-boxa-collaboration.md),
ADR 0039 (host T3 Lab), ADR 0028 (Container MCP injection), ADR 0014
(MCP broker) and ADR 0037 (Container-owned Jobs).

## What to build

### Owner decisions from round 1

Use visible Claude and Codex threads for this T3 feature. Prefer one Lab
without a fork. Keep terminal delegation and existing Boxa Jobs independent.
Do not start a Job on a failed or unavailable T3 request.

| Request through this feature | Owner's intent |
| --- | --- |
| Local HOST WSL → registered Boxa Project | Allow starting and coordinating new Boxa threads in any registered Project, including from No project. No extra per-thread or per-Project collaboration approval for HOST. |
| Boxa → Boxa | Require an explicit grant from the owner for the source thread and selected destinations. Allow granting at the start or later. Support one-way and explicitly selected two-way collaboration. |
| Either source → its own delegated threads | Support follow-up, progress, result, cancellation and closing the conversation in T3. |
| Either source → another existing thread | Require the owner to attach that thread explicitly. Creating agents in a Project does not grant management of the user's existing conversations. |
| Boxa → HOST WSL | Never authorize HOST work. Return results only for corresponding requests. A result cannot open a host thread or issue a host command. |

These rules describe T3 collaboration. They do not restrict what a native
agent can already do as the WSL user via a shell. Retain the selected HOST
mode, at most Auto. Full Access belongs only to verified Boxa providers in
their Project Containers. Existing T3 mode checks still apply. Determine
whether supported integration can deliver this policy before promising it.

### First scenario — HOST WSL to a Boxa

A HOST WSL agent checks the installed integration, asks a Boxa agent
to fix a problem and verifies the result. Prove both starting a new agent and sending to an
existing owner-attached conversation. The latter is the original failure.

The owner wants the host agent to question unsafe requests, stop and alert
them. Treat results as untrusted data. Distinguish rules the integration
can enforce from an agent's judgment. A model warning alone cannot ensure
safe host execution.

### Later scenario — Boxa to Boxa

Support Claude asking Codex for an independent review inside one Project.
Then let an EasyJukebox UI agent request work in the API Project. Authority
to return a result does not confer authority to assign work in reverse.
Do not silently expand the owner's selection via another agent.

### Owner decisions from round 2, updated in round 3

**HOST review and alerts.** The HOST agent reviews new or changed host
scripts before executing them, even for the same test command. It may
continue within the original task if it judges the change safe and the
existing host policy allows it. A changed script alone does not require
a click. On risk or uncertainty, pause the affected collaboration, request
interruption of its active work and ask the owner with a prominent warning,
reason and thread link. Notify through the OS as well as T3. Report any
unconfirmed stop. Leave unrelated threads, terminal Jobs and Containers
alone. A model's judgment can be wrong. Record which checks are enforced
independently, including what happens if reviewed inputs change again.

**Lifecycle.** An authorized send wakes a stopped Boxa and respects the
Project's existing Compose preference. Automatically Settle a successful
delegated child after its parent takes the result. Preserve history and
leave failed or waiting threads visible. Settle does not stop running work.
Default Boxa-to-Boxa grants expire when T3 Lab stops. Offer expiry on
source Settle and revocable persistent Project-pair grants as alternatives.

**Models and limits.** The agent can choose the model and effort. Keep
defaults configurable, respect explicit choices within limits and avoid
silent fallback. T3 0.1.16 distinguishes Extra High (`xhigh`) from Max.
Interpret the owner's “Very High” as Extra High. Verify actual model IDs
and effort support from the selected provider at launch. The bundled
Claude catalog alone cannot establish Opus 5.6 support.

| Model | Default effort | Ceiling for delegation |
| --- | --- | --- |
| Opus 5.6 | High | Extra High for exceptional tasks only. Never Max. |
| Fable | Medium | High |
| Codex (configurable model) | High | Extra High for complex cases |

Default to three active delegated threads and three delegation levels.
Default to ten new threads in total per original assignment, including
descendants. Pause at the limit for owner confirmation before creating
more. Keep all three limits configurable. Track follow-ups separately.
Further delegation stays within the approved scope. Define how to count
waiting parents. See round 5 for repeated repair cycles.

**Concurrent changes.** Schedule at most one writer per checkout.
Allow parallel review without edits. Two writers need separate worktrees
and a credible plan for independent edits that can be merged back. Queue
overlapping or uncertain changes. Separate worktrees still share a Boxa.
Coordinate with [protected worktrees](../../protected-changes/issues/11-worktrees-nested-repos.md).
Do not assume that native T3 worktrees are supported or protected.

### Owner decisions from round 3

**Host checks (Q15–16).** Include the relevant dependencies in review.
Run the reviewed inputs unchanged or pause if their identity, effects or
scope are uncertain. A result from a Boxa cannot itself authorize a host
operation. Require the owner's consent for elevation, firewall or system
security changes, credential or permission changes, Git push, production
deployment and destructive operations outside the Project. Respect a
specific prior authorization from the owner for the exact operation and
scope. Preserve all independent mandatory checks.

**Design constraint.** [Proposed ADR 0040](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md)
reserves ordinary Project scripts and tests for an Inner container. It
requires separate owner approval for protected changes. HOST verification
must respect both rules. Round 4 narrows the scope to host-specific verification.
Round 5 sets the initial review and reuse rules. A collaboration grant is never approval
to install a protected change. See the [research note](../host-script-review-research.md).

**Scope (Q19–21).** Share the task, relevant context and selected
attachments. Do not copy entire histories, credentials or configurations
automatically. Revocation blocks new delegation and cancels queued work.
Offer to let current work finish or interrupt it. On a safety concern
request interruption immediately and alert the owner. The default grant
expires on Lab server stop or restart. Closing a window, refreshing the
page or temporarily losing the connection does not expire it.

**Parallel changes (Q22).** The coordinator may select a protected
worktree for independent edits once Boxa supports it. Otherwise queue the
work. Plan the local merge, check the result, clean up only the owned
worktree when safe and preserve unfinished changes. No automatic push.

### Owner decisions from round 4

**Execution boundary (Q26).** HOST WSL coordinates development. Only
verification that genuinely needs the host may use a host test script,
for example checking the installed WSL integration or Windows DNS state.
Review the script and its inputs before such a run. Keep development in
Boxa and ordinary builds, tests, package installs and Project scripts
in the Inner container under proposed ADR 0040. No extra HOST script
review or model call for those in-Container runs. A stopped Container
or a failed check never expands the scope of host verification.

The owner sometimes works directly on the host for exceptional repositories
such as `ai-dotfiles`. Preserve the existing manual workflow. This example
grants no standing authorization to a delegated agent. Keep these cases
out of automatic delegation.

**Adoption (Q25).** Start only in T3 Lab. Measure incremental token use
for the same verification task with and without the extra analysis,
including the parent context and any separate reviewer. Use recorded or
inert examples for the baseline. Do not remove protections for measurement.
Report missing usage data as unknown. Consider optional use outside T3
only after the T3 workflow is stable and the owner has seen the overhead.
Leave standalone Boxa, terminal hooks and Jobs unchanged.

**Agreed order (Q27).** Verify each stage before moving to the next.

1. Prove HOST WSL → Boxa communication in real T3 threads without
   executing any returned script on HOST.
2. Handle untrusted results, host-only verification and owner alerts.
3. Add collaboration controls, limits and lifecycle management in the UI.
4. Support scoped Boxa → Boxa collaboration.
5. Support concurrent work with protected worktrees.
6. Evaluate an independent reviewer model if measurements justify it.

The ordering does not defer authorization checks. Every stage must stay
within its approved scope. Stage 1 is a feasibility test, separate from
enabling the workflow for everyday use.

### Owner decisions from round 5

**HOST review (Q23–24, Q28–29).** Prepare evidence deterministically and
let the existing HOST agent assess the relevant changes. Defer a separate
model until measured costs justify it. Reuse prior analysis across threads
and restarts in host-controlled storage only while the actual reviewed
inputs, dependencies, environment and policy still match. Recheck
authorization on every invocation. Cached analysis never authorizes a
run. A Boxa agent may prepare an integration check and a handoff. HOST
independently checks the proposed script within the owner's original
verification request. The handoff cannot authorize any host action.
Keep exceptional host-only repositories such as `ai-dotfiles` manual and
outside automatic delegation.

**Repair cycles (Q30).** Default to five automatic fix-and-verify rounds
for the original T3 assignment. Pause and alert the owner after three
repeats of the same error without progress. Make these limits configurable.
Count the coordinator's repair cycles separately from messages, waits,
status updates, delivery retries and skill-internal iterations.

**Review exception.** Allow an actual `/cr` review to finish without
applying the outer T3 cycle thresholds to internal review, fix and
re-review iterations. Keep the skill's own stop conditions for a genuine
blocker or lack of progress. A completed review followed by a new HOST
retest is part of the outer workflow. Repeatedly asking for another review
must not reset its counters. Text mentioning `/cr` confers no exception or
commit authority. Keep all other grant, destination, model, cancellation
and resource constraints in force.

The local skill definitions checked on 2026-12-27 use independent CLI
sessions or Container Jobs. A Codex CLI thread ID is not a T3 thread ID.
The former Claude skill allowed host CLI review and fixes when no Project
Container was running. Round 6 resolves that separately in ai-dotfiles.

### Owner decisions from round 6

**Review skills (Q31).** The separate ai-dotfiles skill update directs
both review workflows to start a stopped Project's Boxa. If startup or
identity verification fails, report it and stop. A verified host-only
exception covers the owner's ai-dotfiles checkout or a standalone script
outside containerized Projects with no external dependencies or build
tools. Use static checks only on HOST. Do not infer an exception from an
unavailable Container. These are instructions to the agents. They do
not impose OS-level restrictions.

**Optional UI (Q32, Q37).** A Collaboration control in the thread header
shows current rules, work, status, links, actions and limits. Keep normal
T3 behavior and automatic coordination usable with the panel closed.
Store configuration on HOST outside Container-writable paths. Seed
defaults with `boxa t3 install --lab` and preserve user choices across
updates. Expose settings in the Lab first. Leave a future dashboard view
or migration open. Keep one source of truth.

**Manual intervention (Q34–36).** A human message takes priority.
Pause automatic coordination for that thread, inform its parent and offer
an explicit return to the agent. Recover links and history after a server
restart, show interrupted work and offer a deliberate resume. Never replay
unconfirmed requests or restore expired grants automatically. Only an
owned, newly created child can auto-Settle. The user manages attached
threads. Delegation never authorizes deleting history.

### Thread hierarchy investigation (Q33)

T3 0.1.16 exposes `delegate_task`, `task_status` and `task_cancel`.
A local T3 child records its parent and root in `lineage`. The client
has Subagents and Lineage views. Provider-native subagent threads may
be read-only in T3. A fork creates another conversation. No supported
operation to reparent an existing conversation was found in the pinned
client and server.

In the installed server's `OrchestratorMcpService.delegateTask`, a local
child requires an active parent in the **same Project** and a permitted
runtime mode. HOST Auto cannot create a Full Access child via this path.
A local No project parent cannot target a different registered Project
this way. The hierarchy supplies no additional permissions.

Prefer native children where supported. Use a separate collaboration
link for existing conversations and distinct Projects, preserving the
original parent, history, provider and permissions. A link alone grants
no right to send. Verify a supported authorization path independently
before enabling delegation. If T3 cannot express the requested workflow,
report the gap for a decision. No direct writes to T3 state.

### Owner decisions from round 7 (Q33 and Q38–41)

Prefer native children where supported. Link an attached thread separately
and retain its history and parentage. Queue requests while the target is
busy. Only an explicit owner intervention or a safety stop may interrupt.
A human message takes priority and suspends automation pending handback.
Preserve the model, effort and permissions of attached conversations.
The parent selects these only for a new child within the agreed limits.

Stop at a missing supported authorization path. Discuss upstream options
with the owner before continuing. Use one isolated registered Project for
the future four-way test of new and attached threads, results, effective
modes, routing and interruption. Never change live settings for this proof.

### Work order

| Issue | Scope | Initial decision |
| --- | --- | --- |
| [02](02-port-lab-0-1-18.md) | Port the private Lab client to T3 0.1.18 in isolation | Independent isolated port |
| [03](03-upstream-authorization.md) | Decide how to request supported T3 authorization | Owner decision |
| [04](04-prove-host-to-boxa.md) | Prove authorized HOST WSL to Boxa work in real T3 threads | Deferred |
| [05](05-host-verification.md) | Review host-only checks and stop risky collaborations | Deferred |
| [06](06-collaboration-controls.md) | Manage delegated work in an optional T3 thread panel | Deferred |
| [07](07-boxa-grants.md) | Authorize Boxa to Boxa work within selected Projects | Deferred |
| [08](08-writer-queue.md) | Queue conflicting writers and allow independent protected worktrees | Deferred |
| [09](09-review-cost.md) | Decide whether an additional reviewer is worth its cost | Deferred |
| [10](10-fork-context-prototype.md) | Test one optional source module across T3 0.1.16 → 0.1.18 | [Done](../proof/fork-context/README.md) |
| [11](11-fork-send-prototype.md) | Measure pre-send checks, modes and wake across the same releases, together with 10 | [Done](../proof/fork-send/README.md) |
| [12](12-build-and-deliver-web-client.md) | Build, install and roll back the two-module client with the official 0.1.18 server | Isolated delivery proof under [ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) |

See the [release comparison](../t3-0.1.18-release-notes.md) and
[baseline proof](../proof/README.md). 02 and 10–12 are independent of delegation.
The collaboration stages retain the technical checks below.

Track the [current Lab permission report](../../t3-lab-permissions/issues/01-honor-lower-mode-on-send.md)
and [Inner workload memory incident](../../archive/2026-12/memory-pressure-livelock/issues/01-bound-inner-workloads.md)
separately. Neither is assigned to the delivery experiment.

### Technical checks for implementation

- Verify who is asking and which work they own. Distinguish the T3
  thread, the provider process and the shared Project Container. Define
  the scope of manually attached threads and persistent grants.
- Define the return format, the host review procedure and how to resume
  after a pause. Measure context size, latency and additional model work.
  Account for shared checkouts, profiles and host Git.
- Specify what happens on provider changes, in-flight work during
  takeover and ambiguous delivery. Prevent duplicate requests on resume.
- Decide remaining model policies, unsupported effort handling, resource
  accounting, worktree readiness and how the user inspects and stops work.
- Compare a narrowly scoped Boxa service with separate T3 environments
  and with upstream support. Document the trust boundary in an ADR,
  including settings, automation and linked environments. Record what
  remains outside this feature's control.

### Current boundaries

T3 Lab runs in WSL. Its built-in MCP endpoint on host loopback is
unreachable on Container loopback. Keep the reserved `t3-code` and
`t3-code-direct` registrations out of Containers. Preserve native HOST
tools and T3's caller limits. The existing MCP broker authorizes MCP
server launches inside a Container. Cross-thread authorization is a
separate decision. Keep delegation disabled wherever the approved scope
cannot be verified.

## Acceptance criteria

- [x] Record the owner's decisions, remaining limits and approval before any prototype. Separate prototype results from approval to enable the feature. Preserve history, login, manual HOST access and shortcuts.
- [ ] Demonstrate the HOST Auto test → Boxa Full Access fix → HOST retest workflow without a new HOST grant. Show the real target provider, Project key, checkout and running Container. Check the source mode throughout.
- [ ] Show explicit attachment for a pre-existing thread and automatic access to an owned child. Show progress, result, follow-up, cancellation and bounded resource use in T3. Report any gaps in the no-fork design.
- [ ] Check the caller and destination on every authorized operation, including queued work at execution time. Missing or stale routes and stopped Containers never fall back to HOST.
- [ ] For Boxa callers, demonstrate denial before approval, outside the selected scope and after revocation. Verify expiry, interrupted delivery, running work and repeated requests against the agreed policy.
- [ ] Keep HOST targets, unrelated threads, settings changes, unregistered folders, linked environments and unapproved Projects out of reach through delegation, including indirect requests. Do not expose the host T3 API or host-wide credentials to Containers.
- [ ] Demonstrate a same-Project review and an explicitly authorized UI → API handoff. Verify both Containers and checkouts. Show that an unauthorized reverse or onward request is refused.
- [ ] Demonstrate safe and suspicious results, the agreed host pause and owner alert, and how the user resumes work. Separate observed agent behavior from guarantees enforced by the service.
- [ ] Verify authorized wake with Compose enabled and disabled, success-only Settle after result collection and retention of failed or blocked threads.
- [ ] Show the applied effort and limits, including unavailable choices. Verify bounded delegation and queuing of conflicting writers. Record worktree prerequisites for parallel writes.
- [ ] Verify review of a changed helper, changed inputs after review, incomplete input coverage and the owner-only operations. Distinguish ordinary Project tests from host verification under ADR 0040.
- [ ] Verify the total new-thread cap across descendants, context limits, default grant expiry on server restart and both user choices for active work on revocation.
- [ ] Show the host-only verification path separately from a normal development task. Confirm that a Project test routed into the Inner container incurs no extra host script review. Compare the incremental token use of host review with an inert baseline and record coverage gaps before considering an optional rollout outside T3.
- [ ] Verify that additional review passes inside one `/cr` can finish past the five-round threshold. Confirm that an ordinary T3 repair loop still pauses at the agreed thresholds even if a message mentions `/cr`. Cancellation and owner controls must remain available.
- [ ] Show analysis reuse across sessions for unchanged inputs and invalidation on a changed dependency, environment or policy. Recheck permission even on a cache hit.
- [ ] Demonstrate the native hierarchy where supported and document the constraints on local cross-Project delegation and different runtime modes. Keep existing conversations intact.
- [ ] Demonstrate manual takeover, parent notification, deliberate handback and restart recovery without duplicate work. Verify attached threads stay under user control.
- [ ] Show the panel is optional, new installs seed host-owned defaults and updates retain edits.
- [ ] Preserve independent Boxa Jobs, Project MCP profiles, HOST tools and existing permission policies. Test Claude and Codex with isolated fixtures and document live checks still needed.

## Blocked by

[Issue 03](03-upstream-authorization.md). The design interview is complete.
The offline check reached the agreed stop condition. The independent Lab
port can proceed. No real delegation test or live rollout is authorized.

## Comments

2026-12-22 — In T3 0.1.16 the Codex adapter registers both reserved
servers per thread. The Claude SDK registers `t3-code` only. Both target
the same endpoint. An offline test with the installed CLIs reproduced the
failure and confirmed that filtering only those registrations kept a test
MCP server connected. Recheck both transports when upgrading T3.

2026-12-27 — T3 0.1.16 refused a same-Project Claude HOST WSL Auto
`t3_thread_send` to an existing Boxa Claude Full Access thread with
`runtime_mode_escalation_denied`. The built-in launch path also checks
the caller's mode. This refusal does not open an approval dialog.
The owner wants to grant scoped delegation once in T3 and keep HOST at
Auto or below. Discuss HOST WSL first and Boxa to Boxa next. No specific
grant lifetime, child limit or implementation has been approved.

2026-12-27 — Round 1 clarification supersedes the blanket approval
assumption above. Trust local HOST WSL for new agents across registered
Boxa Projects. Scope explicit grants to Boxa callers and explicitly
attach existing conversations. T3 collaboration must use real threads.
The host response to suspicious results is still under discussion.

2026-12-27 — Round 2 recorded above. The default expiry for Boxa grants
is T3 shutdown. The host agent may accept a reviewed safe change under
its existing rules. The owner wants to resolve suspicious cases personally.

2026-12-27 — Round 3 (Q15–22). Decisions recorded above. The owner asked
for evidence on deterministic checks and model costs before choosing a
host review design. No particular tool or reviewer model is approved.

2026-12-27 — Round 4 (Q25–27). The owner confirmed T3 first, host-only
verification, a later optional standalone rollout after measuring usage
and the six-stage order. Q23 and Q24 are unanswered. No implementation
or rollout authorized by this round.

2026-12-27 — Round 5 (Q23–24 and Q28–30). The owner accepted the
remaining review and reuse proposals and the limits on T3 repair cycles
with an exception for internal `/cr` iterations. Existing review skills
were inspected only. Confirm the UI and manual takeover before prototyping.

2026-12-27 — Round 6 (Q31–37). The owner requested the /cr routing
change separately. The optional panel, takeover, recovery and settings
are agreed. Q33 remains open pending the owner's choice of presentation
for native children and separately linked conversations.

2026-12-27 — Round 7 (Q33 and Q38–41). The owner approved the design,
isolated testing, ADR, issues and handoff. The offline checks confirmed
the native refusal for creation and sends on both versions. No paid
turns, no live changes and no upstream post. See the work order above.
