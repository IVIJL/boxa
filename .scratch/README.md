# Local work dashboard

Read this file at the start of every agent session. It is the live index for
local PRDs, issues and handoffs; GitHub Issues is not used for Boxa work.

## Dashboard

### Active

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Memory-pressure livelock | [P0 and issues](memory-pressure-livelock/P0.md#implementation-queue) · [Measurements](memory-pressure-livelock/monitoring.md) · [Host checks](memory-pressure-livelock/host-checks.md) · [H5 on 8843f5f](memory-pressure-livelock/host-checks-8843f5f.md) | **Every issue 02–11 is `done`. The release candidate is 02–06 with 10 and 11. 07 and 09 are finished experiments with negative answers and 08 is an isolated prototype against a fake engine, nothing of 07–09 may be deployed. Local commits `027dea0..` on top of `3c4e46d`, no push, nothing live, the installed clone stays on `3c4e46d`. The final review of the whole feature by Codex over `3c4e46d..8e253d4` found one defect, fixed in `32a68f5` and confirmed in the same review thread: no discrete correctness issue is left in `3c4e46d..32a68f5`, GO for preparing a release. Next: the decision of the owner about the release, the push and the update of the host. The feature stays Active and is not archived until then.** The defect was in [11](memory-pressure-livelock/issues/11-coordinate-start-and-clean.md): `boxa mcp install` took a failed `docker ps` under its lock for a stopped Container and could stop a Container that another caller had started. Only the hook of 03 is in the image, everything else arrives with the host clone, Lab needs a restart. In the candidate: [02](memory-pressure-livelock/issues/02-remove-build-store-scan.md) removes the scan of the build store, [03](memory-pressure-livelock/issues/03-report-pressure-on-return.md) reports pressure when a command returns, [04](memory-pressure-livelock/issues/04-bound-project-list.md) bounds `boxa ls`, [05](memory-pressure-livelock/issues/05-bound-normal-stop.md) bounds `boxa stop` and does nothing to a target without a verified name, full ID and start time, [06](memory-pressure-livelock/issues/06-manual-emergency-stop.md) adds the manual `boxa stop <project> --force` with one typed confirmation, one `docker stop -t 10` by full ID under 36 s, the Container and volumes kept, [10](memory-pressure-livelock/issues/10-lab-stop-warning-and-identity.md) makes Lab stop only the start it showed, three at once with 480 s each, and [11](memory-pressure-livelock/issues/11-coordinate-start-and-clean.md) puts a start, `stop --clean`, `remove` and the start of `boxa mcp install` under one lock per Project. ADR 0035 has seven amendments. Trials: [07](memory-pressure-livelock/issues/07-trial-live-pressure-warning.md) with [results](memory-pressure-livelock/trial-07/RESULTS.md), [08](memory-pressure-livelock/issues/08-admit-one-owned-run.md) with [results](memory-pressure-livelock/trial-08/RESULTS.md), [09](memory-pressure-livelock/issues/09-cancel-only-enrolled-work.md) with [results](memory-pressure-livelock/trial-09/RESULTS.md), all under `.scratch/` only. No automatic protection from memory exhaustion exists or is promised. Evidence: fakes in offline containers for every issue, the last wider regression on `4de4096`, then only targeted runs, `tests/test_stop_force_pty.py` 51 of 51 on `8843f5f`. The last fix ran three MCP cases of `tests/test_project_lock.py` on `32a68f5`, no wider run after it. On a host, WSL2 with Docker Desktop and one disposable Project each time: [H1 to H4c on `4de4096`](memory-pressure-livelock/host-checks-result.md), [H4b again on `cd287fa`](memory-pressure-livelock/host-checks-cd287fa.md), where H5 found that the emergency stop refused every valid Project, and [H5 on `8843f5f`](memory-pressure-livelock/host-checks-8843f5f.md) after the fix: cancel without a stop, one stop after the typed name, the same Container and six volumes, the same data after a plain start. The history of the reviews is in the issues. Not verified before a release: native Linux, Omarchy and macOS, an engine that does not answer and real pressure, a live bulk stop and the quit from Lab, the Agent-browser closeout with `sudo`, a real `boxa update` to the new image, a Project outside the root file system of the WSL distribution for `--force`. Known: the hook of 03 takes effect only after an image rebuild, old names with `_` or `.` block `stop --all`, a Project named like a command clashes with the advice `boxa <project>` in the general help. | 2026-12-29 |
| T3 Lab web client and delegation between Projects | [ADR 0043](../docs/adr/0043-t3-lab-web-client.md) · [ADR 0042](../docs/adr/0042-t3-boxa-collaboration.md) · [RC1 rules](t3-boxa-collaboration/RC1.md) · [Proof](t3-boxa-collaboration/proof/README.md) | RC1 of the client built from source is ready and tested in isolation, Codex review clean, nothing pushed. **Next: the owner's [host trial](t3-boxa-collaboration/HOST-rc1.md)**, package in `.scratch/tmp/t3-client-rc1/`. The compiled Lab stays the default until then. Batch `75b39a1..924e0e3`: [13](t3-boxa-collaboration/issues/13-client-home-modes-send.md), [14](t3-boxa-collaboration/issues/14-preheat-and-speed.md), [15](t3-boxa-collaboration/issues/15-other-send-paths.md) and [17](t3-boxa-collaboration/issues/17-terminal.md) with checks left for the host, [16](t3-boxa-collaboration/issues/16-projects-panel-and-look.md), [18](t3-boxa-collaboration/issues/18-opt-in-install-and-rc1.md). Done: [02](t3-boxa-collaboration/issues/02-port-lab-0-1-18.md) live on `77fd544`, owner to try its [interactive checks](t3-boxa-collaboration/proof/port-0.1.18/HOST.md) when convenient. Experiments [10](t3-boxa-collaboration/issues/10-fork-context-prototype.md), [11](t3-boxa-collaboration/issues/11-fork-send-prototype.md), [12](t3-boxa-collaboration/issues/12-build-and-deliver-web-client.md). On hold: [01](t3-boxa-collaboration/issues/01-restrict-thread-cooperation.md) and [03](t3-boxa-collaboration/issues/03-upstream-authorization.md)–09. No publication or live delegation. | 2026-12-28 |

### Planned

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| T3 Lab permissions during a pending send | [Issue 01](t3-lab-permissions/issues/01-honor-lower-mode-on-send.md) · [Evidence](t3-boxa-collaboration/proof/client-delivery/e2e-notes.md#defects) | Put off by the owner on 2026-12-27 in favor of the new client. Confirmed for Codex on HOST and not fixed in the compiled Lab. Triage again if the new client is not adopted. | 2026-12-27 |
| Boxa dashboard in the browser | [Issue 01](boxa-dashboard/issues/01-live-dashboard-design.md) · [Notes](boxa-dashboard/NOTES.md) | Grill live Project controls, network logs, CLI updates and the rebase approval flow with Claude. Draft a PRD and proposed ADR for independent review before implementation. | 2026-12-22 |
| Forge access broker | `forge-access-broker/NOTES.md` | Grill the `glab`, `gh` and Git transport threat model, then decide whether to create a PRD. | 2026-08-28 |

### Waiting for human

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Protected changes | Issues [22](protected-changes/issues/22-guard-output-in-editors.md) → [21](protected-changes/issues/21-host-python.md) → [20](protected-changes/issues/20-danger-notification-page.md) | AFK batch 22 → 21 → 20 implemented 2026-12-25 (native Opus 5.6; `95a20a3`; `bfe02ed`, `c1c2825`; `01da6fa`, `b5777ab`; review fixes `a890468`, `b9120c0`, `caf9e69`, `7c47ce3`; Codex final review clean in round 3; 528 tests in the Container). Host tests 20 to 22 run 2026-12-25 on `7c47ce3`: 22 is `done`. 20 is `done` since the host run of [host-test-findings 15](archive/2026-12/host-test-findings/issues/15-danger-way-on.md) on 2026-12-26. 21 waits for a system without `python3` and a clean Omarchy, together with the planned installation there. The owner confirmed on 2026-12-25 that `install.sh --yes` may install Boxa's own Python in the home; the other defaults of 21 were not asked about. ADR 0041 is proposed. Issues 01-04, 12-20, 22 and 23 done; 13-18 closed 2026-12-25 on host tests, with one open exception in 14 (another WSL automount root). 05 is `ready-for-agent`: native Opus 5.6, after Omarchy; 06-11 not started, 10 waits for 06, 09 and 11; [19](protected-changes/issues/19-terminal-review.md) is `done` (`38cc90e`; review fixes `4989846`, `1276b26`, `35a938c`, `7187a26`, `21c600b`; Codex final review clean in round 6; 585 review tests in the Container; host run passed 2026-12-27); [23](protected-changes/issues/23-proposal-notification-link.md), the one-time link in a proposal's notification, is `done` (`e01fa0c`, native Opus 5.6; Codex final review clean in round 1; 601 review tests in the Container; host run passed 2026-12-27); the owner decided on 2026-12-27 that the notification that replaces a used link pops up (`dd8f796`; Codex review clean in round 1), not seen on a real desktop yet; an installed Git guard needs `boxa review git-guard install` once after the update. No owner decision waits; those of 2026-12-26 are in the comments of 05, 13, 14, 15 and 19. Opt-out scope decided: Git protection per Project, profile protection per installation. Without host evidence from 02-04: HP3 (real login, concurrent refresh), HP4 (macOS), WSL mirrored mode, native Linux with `notify-send`, Windows Git over UNC against L3. Nothing is enabled on the live installation. Defects found on the way and in the host tests are issues 01-17 in [host-test-findings](archive/2026-12/host-test-findings/issues/), all done and archived. | 2026-12-27 |
| Keep-awake during long-running agent work | `keep-awake-long-running-agent/issues/01-long-running-agent-awake-lease.md` | Fix committed (`f12cc71`). The Windows firewall rule was missing and is back since the `boxa update` of 2026-12-26. Run the recorded live WSL soak on the host (one operation over 20 minutes, Windows must not sleep); on pass promote the issue to `done` and archive the feature. | 2026-12-26 |

### Cancelled

| Feature | Record | Reason |
| ------- | ------ | ------ |
| Pre-sleep Container stop, including macOS | `cancelled/presleep-stop/CANCELLED.md` | The power-event approach was unreliable and the implementation was removed. |

### Archive

Completed feature bundles live under `archive/<YYYY-MM>/`. They are historical
evidence, not open work, and agents exclude them from issue discovery.

## Workflow

The main agent owns this dashboard and issue status even when a subagent does
the implementation.

1. New work gets a stable `.scratch/<feature-slug>/` directory and a dashboard
   row with one concrete next action.
2. Starting an issue means setting `Status: in-progress` and moving its feature
   row to **Active**.
3. Completion means finishing the workflow's proof and review, checking only
   acceptance criteria actually proven, setting `Status: done`, and updating
   this dashboard in the same turn.
4. When every issue is terminal and no follow-up remains, move the whole feature
   to `archive/<YYYY-MM>/` immediately and remove its active/planned row.
5. An explicitly abandoned feature moves to `cancelled/` with a short decision
   record. Cancelled work is preserved to prevent the same dead end from being
   rediscovered.
6. A transient handoff needed by another Boxa session goes in
   `.scratch/tmp/handoffs/`, which is visible through the shared Project mount.
   Promote future work into a versioned feature note, spec or PRD.

## Workflow integrations

- `afk-feature-workflow` keeps the feature Active, closes each verified issue
  in its slice commit, runs one final whole-feature review, then archives the
  feature in a final closeout commit. Explicit invocation authorizes those
  commits, never push.
- `ccode` uses the runtime's delegation backend (Claude → a `boxa-job` Codex
  job inside the Container, ADR 0037; Codex → native Codex subagent). Issue-backed work becomes `in-progress` and stays
  Active because `ccode` does not review or commit.
- `/cr` / `review-fix-commit` finishes issue-backed `ccode` work: after clean
  review and proof it updates the issue/dashboard, archives a completed feature,
  and includes that closeout in its authorized commit.

## Temporary workspace

`.scratch/tmp/` is the only ignored subtree. Put disposable logs, dumps,
generated datasets, screenshots, one-off scripts and transient handoffs there.
Store no secrets, even in ignored files. Everything outside `tmp/` is part of
the versioned local tracker; accepted architectural decisions still belong in
`docs/adr/`.
