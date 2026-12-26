# 13 — Mount the Git protection from the launcher

Status: done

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

- [x] The opt-in is a record on the host that the agent cannot write: a `git-store` target for the Project in `~/.config/boxa/review/policy.json`. The manifest in `.git/boxa-protected` alone never turns the protection on, because the agent can write the checkout before the first protected start. A policy target without a complete manifest, or a manifest that does not match the policy path, stops the start with the reason. A Project without the target starts exactly as today.
- [x] For an opted-in Project the launcher adds the mounts of `gitlayout.mount_plan` and the Project's outbox at `/run/boxa-review/outbox`. The launcher has one place that assembles protection mounts, so issue 05 can add the profile mounts there without a second mechanism.
- [x] The Container root phase runs the pin and verifies the view. A failed pin or verification stops the start with the reason. Measure first whether the root phase of a real Container may call `open_tree` and `move_mount` (capabilities, seccomp, rootful host engine with a non-root agent). This was never run in a real Container; if it fails, stop and report to the owner before working around it.
  Host test 13, step 3: user 0, `CAP_NET_ADMIN CAP_NET_RAW CAP_SYS_ADMIN`, `seccomp=unconfined`, rootful Docker Desktop 29.10.1, log `Git protection is in effect for this view.`
- [x] A stopped Container of an opted-in Project that lacks the protection mounts is recreated by the launcher on the next start, the same way `restart_exited_container` already handles the shared-config and mkcert mounts, with one line that says why. A running Container that lacks them is never stopped or recreated by the launcher: it refuses to attach, gives the reason and names `boxa stop <name>`.
- [x] On a native Linux host and on macOS the launcher refuses the opt-in with "not verified on this platform yet" and starts nothing in a half-protected state. Only WSL2 has evidence.
- [x] At Container start the launcher runs the rebase check of issue 12. With a terminal it prints the `DANGER` block. Without one (T3) it sends the `Platform.warn` notification. It does not block the start.
- [x] The image ships `review/` and `boxa-review`. An out-of-date image without them starts and reports that the protection is not in effect.
  Host test 13, steps 2 and 6: the built image has all four files and runs `boxa-review` as uid 1000; an old image starts with `The Git protection is NOT in effect`.
- [x] A Job started with `boxa-job` in a protected Container sees the protected view: its write to `.git/config` fails the same way the agent's does.
- [x] Host run on WSL2 with a rootful engine and a non-root agent: a real Container of an opted-in Project starts protected, `boxa-review git status` reports the view in effect, the rebase cases R1 and R2 of `docs/protected-git.md` run from that Container, and the notification arrives on a real desktop (with `boxa review serve` started by hand if issue 14 is not done).
  Host test 13, steps 3 to 6. The owner saw the notifications.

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

**2026-12-22, implementation (issue 13, not reviewed):** The Container side of the Git protection is wired into the launcher for a Project with a `git-store` target.

- Host decision: `scripts/review/launch.py` (`plan`, `protection_mounts`, `rebase_warning`). No policy file: off, and the launcher runs no Python and no Docker call for it. A policy without a `git-store` target for the Project: off, also for a converted checkout. With the target: refused with the reason on a platform other than WSL2 ("not verified on this platform yet"), on an unreadable policy, without a complete manifest, with a manifest made for another path, and on any `git-layout check` error; otherwise the mounts of `mount_plan` without a second Project mount, the outbox at `/run/boxa-review/outbox` (created 0700) and `BOXA_GIT_PROTECTION=1`. `protection_mounts` is the one place that decides the mounts; the profile mounts of issue 05 go there.
- Launcher: `lib/protection.sh`, sourced by `docker-run.sh`. `protection::append_docker_args` is the one place that adds the mounts. The plan runs right after the Project path resolves, so a refusal stops before anything starts. `restart_exited_container` recreates a stopped Container that lacks a mount or the marker ("Recreating container to add the Git protection mounts (ADR 0040)..."). `attach_to_container` (shell, picker, T3) and `attach_ide` refuse a running one and name `boxa stop <project>`; nothing stops or removes it. After `wait_for_boxa_ready` on create and restart, `protection::after_start` runs the rebase check (terminal: DANGER block; no terminal, as for T3: `Platform.warn`), then `boxa-review git status` as `node`: in effect prints one line; an image without `boxa-review` starts with a WARNING that the protection is NOT in effect; a newer image whose view does not verify is not attached.
- Root phase: `scripts/git-protection.sh`, installed as `/usr/local/bin/boxa-git-protection`; the entrypoint calls it only on the launcher's marker, never because of the checkout.
- Image: the `Dockerfile` copies `scripts/review/` to `/usr/local/share/boxa/review/`, `review-submit.sh` to `boxa-review` and `git-protection.sh` to `boxa-git-protection`.
- `service.rebase_alert` now builds the danger text for both the server and the start warning (no text change).
- Capability verdict for criterion 3, by reading, not measured: the launcher creates the Container with `--user 0 --cap-add=SYS_ADMIN --security-opt seccomp=unconfined --security-opt apparmor=unconfined` and no user namespace option; the root phase runs as uid 0 before `setpriv`. `open_tree` and `move_mount` need `CAP_SYS_ADMIN` in the user namespace that owns the Container's mount namespace, which the root phase holds; seccomp and AppArmor cannot filter them. Host test 04 pinned with a stricter set on the host engine (`--cap-drop ALL --cap-add SYS_ADMIN --cap-add DAC_OVERRIDE`, root phase `exec -u 0`). Nothing points to a failure; no workaround, no new capability. The host run decides.
- Tests: `tests/test_review_launch.py`, 36 tests: plan decisions (12), the start warning (3, one through a real pty), the launcher functions with a recording `docker` and the real plan (13, including the extracted `restart_exited_container` and `attach_to_container`, and the create flow in source order), the entrypoint block and the Dockerfile (3), and a real inner `golang:1.22` container (5): the root-phase script pins and verifies with the plan's mounts; without the layout mounts or with a writable store it exits 1 with the reason; the agent's `git config` and a `boxa-job` Job's fail with the same exit code and `Read-only file system` and the store stays byte-identical; the launcher report against a container without `boxa-review` and against one with the Dockerfile's files at their destinations. Mutation runs, each failing at least one test: no platform check, no manifest path check, no state check, no layout error check, the manifest alone turning it on, no policy guard, no marker check, no attach refusal, no recreate, no start report, no exit in the entrypoint block, terminal switch inverted, no pin, a missing Dockerfile line.
- Review suite: 241 tests, all pass in this Container (205 before), 0 skipped. Shell suites around the changed code pass: `auto-mode-args`, `blocked`, `dns-status`, `doctor-retired-codex-delegate`, `emergency-pid1-shutdown`, `forge`, `help`, `keep-awake`, `mac-claude-bin`, `mkcert-container-trust`, `oom-sweep`, `port-conflict`, `remove`, `resource-convergence` (now sources `lib/protection.sh`, which its extracted `restart_exited_container` calls), `shared-config`, `ssh`, `stop-all`, `test_agent_context`, `test_ensure_agent_identity`, `test_provisioning`. `connect-host` stops at its keep-awake daemon wait in this Container, the same on `HEAD` without this change. In the batch of `test_mcp_broker_entrypoint`, `test_jobs_ownership`, `test_jobs_runtime`, `test_mcp_activation`, `test_ssh_gate_pty`, `test_t3` (141), `test_ssh_gate_pty.test_failed_startup_reapply_stops_agent_and_retries_whole_bundle` fails in the batch on `HEAD` as well and passes alone.
- Deviations and findings for the owner:
  - An unreadable policy file stops every Project start, not only protected ones: the launcher cannot tell which Projects it protects. Accept, or start unprotected Projects with a warning instead.
  - Found by reading `scripts/mcp-broker-namespace.sh`: the MCP broker binds the Project again in its own mount namespace, without recursion, with an idmap for `boxa-mcp`. By bind-mount semantics that view has none of the layout mounts, so an MCP server could write the Protected store. Not measured, not changed; it needs a decision (recursive idmapped bind, or a read-only `.git` for the broker).
  - `boxa code`/`boxa cursor` also refuse a running unprotected Container (an attach as well).
  - The node-side report after start refuses to attach when a current image's view does not verify, in addition to the root-phase stop.
  - Not handled: a stopped Container after `git-layout revert` or after removing the target keeps its mounts and marker. Documented: remove it with `boxa stop <project>`.
  - The launcher honours `BOXA_REVIEW_POLICY`, `BOXA_REVIEW_STATE_DIR` and `BOXA_REVIEW_INBOX_DIR` like the review commands; the host test uses them for a disposable policy.
- Waiting for the host: criteria 3, 7 and 9 (`.scratch/tmp/handoffs/host-test-13.md`): a built image, a real Container from the launcher on WSL2 with the rootful engine and a non-root agent, R1 and R2 from it, the notification on a real desktop.

**2026-12-22, final review of the batch 13-15:** Codex final review of `0f77811..HEAD` (`gpt-6.1-sol`, effort high, thread `01a29e35-e17b-7b81-8064-4a2953ba1033`): round 1 found one P2, round 2 clean. The P2 was in issue 14's code. Nothing changed here. The issue stays `in-progress` until `.scratch/tmp/handoffs/host-test-13.md` passes (criteria 3, 7 and 9); its step 2 rebuilds `ivijl/boxa:latest` and needs the owner's consent. Open owner decisions reported by the implementing agent, not measured: the MCP broker remounts the Project in its own mount namespace without the protection mounts, so an MCP server could probably write the Protected store (needs its own issue); an unreadable policy file stops the start of every Project; a stopped Container keeps its protection mounts after `git-layout revert`.

**2026-12-25, closed on host evidence:** host test 13 passed (`.scratch/tmp/handoffs/host-test-13-result.md`, code of `e8f8b0d`). The dead click of the notification and the double notification are issue [20](20-danger-notification-page.md). A build with `umask 077` gives an unusable image; that is not from this issue and has no issue yet.

**2026-12-26, owner decision:** An unreadable policy file keeps stopping the start of every Project. Starting with a warning would let a typo in the file turn the protection off. The message names the file.
