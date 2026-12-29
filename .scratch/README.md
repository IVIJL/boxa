# Local work dashboard

Read this file at the start of every agent session. It is the live index for
local PRDs, issues and handoffs; GitHub Issues is not used for Boxa work.

## Dashboard

### Active

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| T3 Lab web client and delegation between Projects | [ADR 0043](../docs/adr/0043-t3-lab-web-client.md) · [ADR 0042](../docs/adr/0042-t3-boxa-collaboration.md) · [RC1 rules](t3-boxa-collaboration/RC1.md) · [Proof](t3-boxa-collaboration/proof/README.md) | RC1 of the client built from source is ready and tested in isolation, Codex review clean, nothing pushed. **Next: the owner's [host trial](t3-boxa-collaboration/HOST-rc1.md)**, package in `.scratch/tmp/t3-client-rc1/`. The compiled Lab stays the default until then. Batch `75b39a1..924e0e3`: [13](t3-boxa-collaboration/issues/13-client-home-modes-send.md), [14](t3-boxa-collaboration/issues/14-preheat-and-speed.md), [15](t3-boxa-collaboration/issues/15-other-send-paths.md) and [17](t3-boxa-collaboration/issues/17-terminal.md) with checks left for the host, [16](t3-boxa-collaboration/issues/16-projects-panel-and-look.md), [18](t3-boxa-collaboration/issues/18-opt-in-install-and-rc1.md). Done: [02](t3-boxa-collaboration/issues/02-port-lab-0-1-18.md) live on `77fd544`, owner to try its [interactive checks](t3-boxa-collaboration/proof/port-0.1.18/HOST.md) when convenient. Experiments [10](t3-boxa-collaboration/issues/10-fork-context-prototype.md), [11](t3-boxa-collaboration/issues/11-fork-send-prototype.md), [12](t3-boxa-collaboration/issues/12-build-and-deliver-web-client.md). On hold: [01](t3-boxa-collaboration/issues/01-restrict-thread-cooperation.md) and [03](t3-boxa-collaboration/issues/03-upstream-authorization.md)–09. No publication or live delegation. | 2026-12-28 |
| Reliable shutdown before release | [Plan](reliable-shutdown/PLAN.md) · [01](reliable-shutdown/issues/01-noninteractive-cleanup.md) → [02](reliable-shutdown/issues/02-safe-bulk-selection.md) → [03](reliable-shutdown/issues/03-interactive-recovery.md) → [04](reliable-shutdown/issues/04-lab-recovery.md) · [05 WSL](reliable-shutdown/issues/05-host-release-check.md) · [06](reliable-shutdown/issues/06-outdated-panel-confirmation.md) · [07](reliable-shutdown/issues/07-ambiguous-named-stop.md) · [08](reliable-shutdown/issues/08-safe-remove-target.md) | Offline batch 01 → 04 is done from `954c71a`: code candidate `aeddf9c`, [result](reliable-shutdown/RESULT.md) with one Codex review (two P2 fixed, clean on `5a0084f`), the final regression of 21 suites and a clean lint, 713.8 s of 720 s. [Host A–J](reliable-shutdown/host-check-aeddf9c.md) on WSL2. A–G passed within scope. [H repeat](reliable-shutdown/host-check-aeddf9c.md#h-recheck-on-d1c2a25--2026-12-29) on `d1c2a25` cleared the original stale timer and confirmed isolated Quit. [H7](reliable-shutdown/host-check-aeddf9c.md#h7-recheck-on-6f9af38) passed on `6f9af38` after Codex review and both WSL2 orderings. 05 is done within the scope of its evidence: I ran with a simulated second Project and without a real window close or native keep-awake, J with leftover files and a synthetic line of an open access. The two points left before release are fixed offline: [06](reliable-shutdown/issues/06-outdated-panel-confirmation.md) in `dcda63e` refuses a confirmation from a page with another dialog, [07](reliable-shutdown/issues/07-ambiguous-named-stop.md) in `6869d7e` refuses a named stop that fits two Containers. One Codex review of both is clean, 130.7 s of 240 s of tests, code candidate `6869d7e`. [K1 and K2](reliable-shutdown/host-check-aeddf9c.md#k1-and-k2-on-6869d7e) passed on WSL2 for 06 and 07 (HTTP and real Docker). The owner decides on release. [08](reliable-shutdown/issues/08-safe-remove-target.md) is done offline: `boxa remove a_b` deletes nothing when `a_b` and `a-b` both have something, and a failed Docker question is no proof of absence. One Codex review is clean, 228.5 s of 240 s of tests. [K3](reliable-shutdown/host-check-aeddf9c.md#k3-on-ca3b886) passed on WSL2 with Docker Desktop on `ca3b886` (typed collision, exact picker deletion, explicit removal and five simulated read failures). Nothing pushed, deployed or archived. | 2026-12-29 |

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
