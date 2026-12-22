# 06 — Share user skills across Containers and review host promotion

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Edit a user skill or slash command in one Project. Make it available
immediately to another Container, while keeping the host's version stable
until the owner decides.

## Acceptance criteria

- [ ] Test a command such as /cr in two disposable Projects for each agent. Cover create, edit, rename and delete. Distinguish availability on disk from any supported client reload requirement. Preserve automatically loaded Boxa instructions.
- [ ] The web diff offers promotion to host, keeping the change only in Containers, or restoring the previous version across Containers. A later edit invalidates an older decision. Warn that restoring a file cannot undo prior use.
- [ ] Host edits propagate to Containers when uncontested. Concurrent edits preserve both versions for review. Respect dotfile-managed links without following an unapproved target.
- [ ] Exercise a command containing accompanying files and executable helpers. An automatic hook or startup path cannot gain immediate host or cross-Container activation by appearing under a skills directory.
- [ ] Verify decisions, notifications, conflict resolution and restore. Explain the accepted cross-Project trust inherent in sharing user skills.
- [ ] Host to Container sync runs in the host review service as a three-way comparison of the host version, the Container-shared version and the last synced version. Only the host changed: copy to the Containers silently. Only the Containers changed: copy nothing, the change waits for promotion. Both changed: keep both versions and send one notification with the diff. No Container restart and no message to agents. Measure whether a running Claude and Codex session picks up the new skill or needs a reload.

## Blocked by

- [05 — Keep shared sessions while protecting automatic startup](05-profile-boundary.md)

## Comments

Provide separate tests for Claude commands and Codex skills. Preserve the user's actual global files.

**2026-12-22, owner discussion:** The owner wants host skill edits to reach every Container live, without spam. Design agreed for criterion 6: the review service syncs, the user sees one notification and only on a conflict, agents get none. Open: what triggers the comparison (polling in the service, a Container start, or both). An overlay mount with the host skills as the lower layer was rejected, because changes to a lower layer under a live overlay are unsupported.
