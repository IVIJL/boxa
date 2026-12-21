# ADR 0040 — Review protected changes while sharing a Git checkout

- **Status:** proposed
- **Date:** 2026-12-21
- **Related:** ADR 0002, 0003, 0004, 0009, 0010, 0017, 0025, 0028, 0031, 0035, 0036, 0037, 0039

## Context

The user and the agent work in one checkout. They need a common index,
branch and history, local merges, the user's ordinary `git push` in the same
directory and GitLab publishing from T3 Lab. Login refresh and session
continuity depend on shared state. A Container that can change what starts
automatically on the host can use the host user's authority without ever
receiving their SSH key.

[Git warns against an untrusted Git directory](https://git-scm.com/docs/git#_security).
Disabling hooks leaves other paths, including filters, helpers and local
configuration. A notification after a write arrives too late. A second
repository would change staging, worktrees, branch selection and publication.

## Proposed decision

Offer an explicitly enabled Boxa mode that works without T3. Keep the
**Shared checkout**. A Container may propose protected changes. Only a
separate host decision may activate them. The host owns the policy,
snapshots, decision history and authority to apply changes. A user who
approves a design, updates Boxa or clicks a notification grants no such
authority. Prove these boundaries before offering activation.

### Git and execution

Preserve edits, staging, local commits, merges, rebases, worktrees and the
agent's existing Developer identity and push guard. Keep the user's
privileged identity on the host. A **Protected change** includes creating,
replacing, redirecting or removing host execution inputs and Git destinations.
Block direct writes before they take effect. Give agents a Boxa command
to submit a proposal. Allow only specific validated operations automatically,
such as tracking an existing branch on an already approved remote without
changing the publication destination. Unknown protected changes need review.

An **Approved version** covers the exact executable content and its
dependencies. A later change to a helper requires fresh approval even when
the hook itself is unchanged. Execute only the intact approved version
from protected storage. If required checks cannot run safely, stop with
a reason. Never approve a path indefinitely or skip a mandatory check.

Run Project builds, tests, package installs and scripts in the selected
**Inner container**. The host and the outer **Container** may dispatch
fixed operations. Neither may evaluate Project commands. Resolve Compose
inside the verified Container against its rootless daemon. For an explicitly
approved pre-push check, wake that Project and the required service if
needed, wait for the applicable check and publish only on success. A normal
push with no such check starts nothing. Leave the user's manual terminal
alone. Keep trusted Boxa, agent and Lab tooling separate from Project code.

### Profiles and review

Share login, atomic refresh, history and absolute Project paths. Keep a
**Shared skill** immediately available across the user's Containers. A
Container edit reaches the host only after approval. A host edit flows back
unless versions diverged. Offer host promotion, keeping the Container
version, or restoring the previous version across Containers.

Gate automatic hooks, startup instructions, settings, status lines and MCP
changes before use. Protect Project settings as well. Choose one Project's
Container, all Containers, or all Containers plus host, or reject. Never
silently widen the scope of a physically shared file. Project `AGENTS.md`
and `CLAUDE.md` edits remain possible with notice. Preserve existing
per-path hook source consent and explicit MCP selection.

Notify on Windows and Linux. A click opens a local diff in an independently
authorized host browser. The agent browser, a T3 session and loopback
access confer no approval rights. Bind each decision to its target, scope,
base and proposed content. Invalidate stale decisions. Allow recovery from
30 days of secret-free decision history.

## Consequences and limits

- **Conflicts with the unrestricted writable profile mounts in ADR 0002.**
  Only an accepted, proven opt-in mode could narrow those writes. Keep
  ADR 0002's refresh guarantees, ADR 0004's path parity, ADR 0025's mount
  consent and ADR 0028's launch-time MCP injection. No ADR is superseded now.
- ADR 0039 still limits host Git to trusted Projects. Lab suppresses Git
  hooks. Prove equivalent mandatory checks for terminal and T3 publication
  without enabling untrusted hooks. Preserve Push, MR creation and a direct
  GitLab link. Do not silently drop a check if Lab has no safe integration.
- A shared checkout is mutable. Approved execution inputs do not establish
  that a commit is benign. Shared skills, accounts, history and editable
  instructions retain trust across Projects. A native host agent with the
  user's privileges is outside the Container boundary. Agent tool hooks
  provide guidance and checks, never complete process isolation.
- If any required boundary cannot be enforced, report the unsupported case
  and keep the mode unavailable there. Do not split Git, log out users,
  weaken checks or silently switch behavior. Show impact and rollback
  before separate, explicit activation. Preserve the existing default.

## Follow-up

Start with the [shared Git feasibility proof](../../.scratch/protected-changes/issues/01-shared-git-proof.md)
and the [profile compatibility proof](../../.scratch/protected-changes/issues/02-profile-proof.md).
Both use disposable fixtures. The [local dashboard](../../.scratch/README.md)
tracks delivery. No production guarantee is made by this proposal.
