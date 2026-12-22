# 01 — Let T3 threads collaborate within approved Boxa Projects

Status: needs-triage

## Parent

ADR 0039 (host T3 Lab), ADR 0028 (Container MCP injection), ADR 0014
(MCP broker) and ADR 0037 (Container-owned Jobs).

## What to build

Allow a Claude or Codex thread in one Boxa to ask another Boxa thread to
do work, wait and read the result in T3. The first example is a Claude
thread asking Codex for an independent review in the same Project. A later
example is explicit cooperation between the EasyJukebox UI and API Projects.

Today T3 Lab runs in WSL. Its built-in MCP endpoint on host loopback is
unreachable on Container loopback. Lab omits the reserved `t3-code` and
`t3-code-direct` registrations on the Boxa path. Keep that behavior until
the owner accepts an isolation design. HOST WSL keeps its T3 tools.

Compare a dedicated Boxa-only T3 environment plus an independent HOST WSL
environment with one server enforcing caller and target restrictions.
Two shortcuts alone do not isolate agents. Decide where the policy runs,
whether any child may start without confirmation, which Projects may
communicate, what context may pass, and what cost and depth limits apply.
Consider a narrow broker for approved actions. Include the effects of host
Git, settings, shared profiles, arbitrary workspaces, automation and linked
environments in the ADR. Keep access closed where policy cannot be enforced.

## Acceptance criteria

- [ ] Record the decision and owner approval before enabling anything. Document how existing histories, login, manual HOST access and shortcuts survive a migration.
- [ ] Demonstrate a same-Project review with an explicit target provider, visible child thread, result, cancellation and bounded resource use. Verify the actual Container and checkout for both agents.
- [ ] Constrain every read, send, resume and delegation on the server to the approved caller and destination. Recheck the target at execution time, including children. A missing, stale or stopped route never falls back to HOST.
- [ ] Verify HOST providers, host threads, settings changes, unregistered folders, linked environments and unrelated Projects remain out of reach, including indirect requests. Do not expose the whole host T3 API or pass host-wide credentials into a Container.
- [ ] Show an explicitly authorized UI/API handoff and a denied handoff to an unapproved Project. Decide the scope and lifetime of that grant and verify revocation.
- [ ] Preserve independent Boxa Jobs, project MCP profiles, HOST tools and existing permission policies. Test both Codex and Claude with isolated fixtures and document any live checks still needed.

## Blocked by

Owner decision on the trust boundary and approval model. No rollout implied.

## Comments

2026-12-22 — In T3 0.1.16 the Codex adapter registers both reserved
servers per thread. The Claude SDK registers `t3-code` only. Both target
the same endpoint. An offline test with the installed CLIs reproduced the
failure and confirmed that filtering only those registrations kept a test
MCP server connected. Recheck both transports when upgrading T3.
