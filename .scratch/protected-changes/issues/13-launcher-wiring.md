# 13 — Mount the Git protection and start the review service from the launcher

Status: needs-triage

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Issues 03, 04 and 12 built the review service, the Git layout and the rebase
warning as parts that only run by hand and in tests. No Container mounts
them. Wire them into the launcher for a voluntary test Project: the
Container gets the layout mounts and its outbox, the root phase pins the
links, and the review service runs whenever such a Container does.

## Acceptance criteria

- [ ] For a Project that opted in on the host, the launcher adds the mounts of `gitlayout.mount_plan` and the Project's outbox, the Container root phase runs the pin and verifies the view, and a failed pin or verification stops the start with the reason. A Project that did not opt in starts exactly as today.
- [ ] The launcher starts `boxa review serve` when the first such Container starts (owner decision 2026-12-22, no systemd service). Cover the CLI, T3 and a Job as launch paths, two launchers racing, a stale server after a crash, and a server that is already running. Windows tool paths come from `wslpath`; prove it with an automount root other than `/mnt/c`.
- [ ] At Container start the launcher runs the rebase check of issue 12 and prints the `DANGER` block on the host terminal when the to-do holds program lines. It does not block the start.
- [ ] Host run on WSL2 with a rootful engine and a non-root agent: the rebase cases R1 and R2 of `docs/protected-git.md` from a real Container, the notification on a real desktop, and the cases still marked unverified in issue 12 (`rebase-merge/strategy`, `sequencer/opts`, `rebase-apply`, bisect state) with a crafted state.
- [ ] The image ships `review/` and `boxa-review`. An out-of-date Container without them starts and reports that the protection is not in effect.

## Blocked by

- [12 — Stop a Container from running code through host rebase state](12-rebase-state.md) (review and commit)

## Comments

**2026-12-22:** Created by the orchestrator while closing issue 12. Before this issue no issue of the feature owned the launcher side of the Git protection: issue 03 lists it as remaining work, issue 05 covers the profile, issue 10 covers installation and the default. Needs the owner's triage: scope, and whether the profile mounts of issue 05 should share the same launcher change.
