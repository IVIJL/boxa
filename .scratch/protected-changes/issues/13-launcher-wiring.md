# 13 — Mount the Git protection from the launcher

Status: in-progress

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Issues 03, 04 and 12 built the review service, the Git layout and the rebase
warning as parts that only run by hand and in tests. No Container mounts
them. Wire the Container side into the launcher for a voluntary test
Project: the Container gets the layout mounts and its outbox, the root phase
pins the links, and the launcher warns about rebase state at start.

Starting and stopping `boxa review serve` is [issue 14](14-review-service-lifecycle.md).
The rebase states that issue 12 left unmeasured are [issue 15](15-rebase-state-measurements.md).
The profile mounts are [issue 05](05-profile-boundary.md).

## Acceptance criteria

- [ ] The opt-in is a record on the host that the agent cannot write: a `git-store` target for the Project in `~/.config/boxa/review/policy.json`. The manifest in `.git/boxa-protected` alone never turns the protection on, because the agent can write the checkout before the first protected start. A policy target without a complete manifest, or a manifest that does not match the policy path, stops the start with the reason. A Project without the target starts exactly as today.
- [ ] For an opted-in Project the launcher adds the mounts of `gitlayout.mount_plan` and the Project's outbox at `/run/boxa-review/outbox`. The launcher has one place that assembles protection mounts, so issue 05 can add the profile mounts there without a second mechanism.
- [ ] The Container root phase runs the pin and verifies the view. A failed pin or verification stops the start with the reason. Measure first whether the root phase of a real Container may call `open_tree` and `move_mount` (capabilities, seccomp, rootful host engine with a non-root agent). This was never run in a real Container; if it fails, stop and report to the owner before working around it.
- [ ] A stopped Container of an opted-in Project that lacks the protection mounts is recreated by the launcher on the next start, the same way `restart_exited_container` already handles the shared-config and mkcert mounts, with one line that says why. A running Container that lacks them is never stopped or recreated by the launcher: it refuses to attach, gives the reason and names `boxa stop <name>`.
- [ ] On a native Linux host and on macOS the launcher refuses the opt-in with "not verified on this platform yet" and starts nothing in a half-protected state. Only WSL2 has evidence.
- [ ] At Container start the launcher runs the rebase check of issue 12. With a terminal it prints the `DANGER` block. Without one (T3) it sends the `Platform.warn` notification. It does not block the start.
- [ ] The image ships `review/` and `boxa-review`. An out-of-date image without them starts and reports that the protection is not in effect.
- [ ] A Job started with `boxa-job` in a protected Container sees the protected view: its write to `.git/config` fails the same way the agent's does.
- [ ] Host run on WSL2 with a rootful engine and a non-root agent: a real Container of an opted-in Project starts protected, `boxa-review git status` reports the view in effect, the rebase cases R1 and R2 of `docs/protected-git.md` run from that Container, and the notification arrives on a real desktop (with `boxa review serve` started by hand if issue 14 is not done).

## Blocked by

None — can start immediately. Issues [04](04-protect-git.md) and [12](12-rebase-state.md) are done.

## Comments

**2026-12-22:** Created by the orchestrator while closing issue 12. Before this issue no issue of the feature owned the launcher side of the Git protection: issue 03 lists it as remaining work, issue 05 covers the profile, issue 10 covers installation and the default. Needs the owner's triage: scope, and whether the profile mounts of issue 05 should share the same launcher change.

**2026-12-22, owner triage:** Discussed with the owner and split in three. This issue keeps the Container side. Issue 14 takes the life cycle of `boxa review serve`. Issue 15 takes the unmeasured rebase states. Owner decisions:

- The opt-in is a host record, not the manifest in the checkout. The reason (the agent could plant a manifest) is the orchestrator's reasoning, not measured.
- A stopped Container without the mounts is recreated automatically, a running one is refused with the reason. The launcher never stops a running Container for this.
- Native Linux and macOS: the launcher refuses the opt-in. Unsupported means unmeasured, not impossible. Native Linux is expected to work (same kernel mechanics) and needs one host run plus `notify-send`. macOS is uncertain: Docker runs in a VM and shares the checkout through virtiofs, and nobody measured pins or host Git through the links there.
- The profile mounts of issue 05 stay a separate change.
- For issue 10: turning the protection on for a whole installation means every running Container has to be stopped once. That interruption and its consent belong to issue 10.
- Host evidence already in hand from host test 12 (`.scratch/tmp/handoffs/host-test-12-result.md`): the `DANGER` block is first and red on a host terminal, exit code 3, and the notification with the red icon arrives in full.
