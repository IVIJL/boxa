# 01 — Agree the scope and architecture of the live Boxa dashboard

Status: needs-triage

## Parent

[Dashboard notes and owner requests](../NOTES.md). Related ADRs 0009,
0010, 0012, 0017, 0035, 0037, 0039 and 0040. The last two are proposals.

## What to build

Interview the owner using the existing dashboard notes. Produce one PRD
and a proposed ADR for a standalone dashboard that works even when no
Container, T3 server or review service is running. The CLI stays usable.
Present trade-offs and your own recommendation. Preserve the existing
[rebase requirements](../../protected-changes/issues/12-rebase-state.md).

Work through one day in the UI. Open a Project, start the stack, diagnose a
blocked request in live logs, check an update and stop running Boxas without
losing work. Identify the smallest release that helps today. Record later
slices with concrete dependencies. The owner will take the design for
independent review before authorizing implementation.

## Acceptance criteria

- [ ] One PRD distinguishes confirmed needs, open questions and deferred work.
  Include screen sketches for the Project list, pending decisions, network
  log and update confirmation. Show narrow screens and keyboard navigation.
- [ ] Compare extending the review server and a separate service reusing its
  logic. Specify a host-only entry point, session boundaries, origin checks,
  read access, explicit actions and confirmation rules. Keep Docker access and
  secrets on the host. Require an authenticated owner for approvals. No generic
  command runner. Treat log and event text as untrusted.
- [ ] Map the current CLI, T3 controls, review server and data sources to each
  action. Separate HOST and shared CLI updates, firewall and browser windows,
  isolated Agent-browser and T3 preview. Identify gaps and unsupported cases.
- [ ] Specify what happens on stale state, active work, absent T3, unavailable
  Docker, no running Projects, changed targets and partial failures. Recheck
  the exact targets on confirmation. Never replay a command after reconnect.
- [ ] Compare snapshot plus SSE and HTTP actions with alternatives. Define a
  disposable proof plan for two tabs, CLI changes, lost events and slow
  readers. Propose measurable targets for the owner to approve. Start with
  30 Projects, two seconds to useful warm state, 95% of observed Docker
  changes visible within one second and a burst of 10,000 log lines with
  bounded memory and responsive controls. These are targets, not results.
- [ ] Plan WSL with Windows Chrome and native Linux (Omarchy or Ubuntu)
  verification. Address macOS differences and record untested platforms.
  Preserve CLI behavior, user preferences, logins, histories and isolation.
- [ ] Keep rebase decisions separate until the owner and reviewer agree
  how to handle changed inputs and concurrent writers. Name the first
  implementation issue and its blockers without starting implementation.

## Blocked by

No blocker for design discussion. Implementation awaits owner approval
after the Claude design discussion and independent review.

## Comments

2026-12-22 — This ticket consolidates the existing dashboard plan. The
owner will run the interview with Claude. No production changes, automatic
rebase actions or browser setting changes are part of this issue.
