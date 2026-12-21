# 03 — Review a proposed change in a host-only browser

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Deliver a complete review flow for a harmless fixture. An agent submits
a bounded proposal through a Boxa command. Boxa notifies the user and
allows a separate host browser to approve or reject the displayed version
without T3 running.

## Acceptance criteria

- [ ] Host-owned policy resolves a Project key, target and allowed scope. Treat request content and attribution as untrusted. No caller-supplied host destination, executable command or arbitrary host file reads. Keep decisions, snapshots and credentials outside all Project and profile mounts.
- [ ] Windows and Linux notifications open a local, escaped, colored diff that identifies effect and target. A non-clickable notification has a host-only way to open pending changes. Opening a link never grants approval. Coalesce repeats and keep pending work across restarts.
- [ ] Use a separate host-authorized session with safe browser launch and no credentials in logs, notifications or shared files. Test that the agent browser, unauthenticated loopback, T3 cookies and cross-origin requests cannot read sensitive content or decide. Reject stale, replayed and wrong-scope actions.
- [ ] Approve only the displayed base, new bytes, destination and scope. Recheck before applying from host-owned storage. Concurrent edits or changed targets require a new diff. Rejection, crash or no answer leaves the active version intact. Demonstrate recovery without partial activation.
- [ ] Record decisions and restorable non-secret versions for 30 days. Enforce expiry, withhold secret-bearing changes from stored diffs and notifications, and explain when restore is unavailable. Restore requires a fresh conflict check and explicit confirmation.

## Blocked by

None — can start immediately.

## Comments

Use synthetic targets only until issues 01 and 02 establish what can be enforced. Reuse the notification conventions in ADR 0009 and account for agent-browser loopback access in ADR 0010.

**2026-12-21:** Issue 01 is done. The agent has no general write to repository configuration under L3, so the proposal command is its only path for tracking, remotes and submodule initialization.
