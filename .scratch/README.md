# Local work dashboard

Read this file at the start of every agent session. It is the live index for
local PRDs, issues and handoffs; GitHub Issues is not used for Boxa work.

## Dashboard

### Active

None.

### Planned

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| T3 collaboration between Boxa Projects | [Issue 01](t3-boxa-collaboration/issues/01-restrict-thread-cooperation.md) | Decide how to restrict delegated work to approved Boxa providers and Projects before restoring T3 MCP in Containers. | 2026-12-22 |
| Boxa dashboard in the browser | [Issue 01](boxa-dashboard/issues/01-live-dashboard-design.md) · [Notes](boxa-dashboard/NOTES.md) | Grill live Project controls, network logs, CLI updates and the rebase approval flow with Claude. Draft a PRD and proposed ADR for independent review before implementation. | 2026-12-22 |
| Forge access broker | `forge-access-broker/NOTES.md` | Grill the `glab`, `gh` and Git transport threat model, then decide whether to create a PRD. | 2026-08-28 |
| Memory-pressure livelock | `memory-pressure-livelock/PRD.md` | Grill the PRD and validate nested-cgroup feasibility before splitting it into issues. | 2026-08-28 |

### Waiting for human

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| WSL host-state drift detection | Issues [01](wsl-host-state-drift-detection/issues/01-detect-missing-windows-nrpt-and-ca.md) (done) → [02](wsl-host-state-drift-detection/issues/02-repair-windows-host-state.md) | AFK batch done 2026-12-26 (native Opus 5.6; `cf0ccc5`; `fd37b2c`, `fa8d132`, `31e3351`; Codex final review clean in round 3). Next: push (owner), `boxa update`, then the host test by `.scratch/tmp/handoffs/wsl-drift-host-test.md`; on pass set 02 to `done` and archive the feature. | 2026-12-26 |
| Protected changes | Issues [22](protected-changes/issues/22-guard-output-in-editors.md) → [21](protected-changes/issues/21-host-python.md) → [20](protected-changes/issues/20-danger-notification-page.md) | AFK batch 22 → 21 → 20 implemented 2026-12-25 (native Opus 5.6; `95a20a3`; `bfe02ed`, `c1c2825`; `01da6fa`, `b5777ab`; review fixes `a890468`, `b9120c0`, `caf9e69`, `7c47ce3`; Codex final review clean in round 3; 528 tests in the Container). Host tests 20 to 22 run 2026-12-25 on `7c47ce3`: 22 is `done`. 20 is `done` since the host run of [host-test-findings 15](archive/2026-12/host-test-findings/issues/15-danger-way-on.md) on 2026-12-26. 21 waits for a system without `python3` and a clean Omarchy, together with the planned installation there. The owner confirmed on 2026-12-25 that `install.sh --yes` may install Boxa's own Python in the home; the other defaults of 21 were not asked about. ADR 0041 is proposed. Issues 01-04, 12-18, 20 and 22 done; 13-18 closed 2026-12-25 on host tests, with one open exception in 14 (another WSL automount root). 05 is `ready-for-agent` and needs the owner's backend choice; 06-11 not started, 10 waits for 06, 09 and 11; [19](protected-changes/issues/19-terminal-review.md) needs triage. Owner decisions waiting: (1) `gpg_sign_opt` is not reported although it runs the host signer; (2) T3 does not bring a crashed review server back; (3) an unreadable policy file stops every Project's start. Opt-out scope decided: Git protection per Project, profile protection per installation. Without host evidence from 02-04: HP3 (real login, concurrent refresh), HP4 (macOS), WSL mirrored mode, native Linux with `notify-send`, Windows Git over UNC against L3. Nothing is enabled on the live installation. Defects found on the way and in the host tests are issues 01-17 in [host-test-findings](archive/2026-12/host-test-findings/issues/), all done and archived. | 2026-12-26 |
| glab config seeding | `glab-config-seeding/issues/03-live-proof-docs-adr-note.md` | Live proof failed 2026-12-26: glab's stub has an empty `token:`, which counted as a login. Fixed with tests, Codex review clean in round 1. Next: push (owner), rebuild the image on the host, then a plain `boxa stop <project> && boxa` on a Container with the stub and `boxa stop --clean playground && boxa` per issue 03; record redacted `glab auth status` / `glab api user` output, set 03 to `done`, archive the feature. | 2026-12-26 |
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
