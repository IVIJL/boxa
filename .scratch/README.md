# Local work dashboard

Read this file at the start of every agent session. It is the live index for
local PRDs, issues and handoffs; GitHub Issues is not used for Boxa work.

## Dashboard

### Active

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Protected changes | [Issue 13](protected-changes/issues/13-launcher-wiring.md), [Issue 14](protected-changes/issues/14-review-service-lifecycle.md), [Issue 15](protected-changes/issues/15-rebase-state-measurements.md), [Issue 05](protected-changes/issues/05-profile-boundary.md) | Issues 01-04 and 12 done. Owner decisions 2026-12-22: P2 approved with limits U01-U04, so 05 is unblocked; `boxa review serve` is started by the launcher with the first protected Container, Windows paths through `wslpath` (direction, not measured, recorded in 05); the rebase limit gets its own issue 12, which blocks 10. Issue 12 done: rebase state is reported, not blocked (owner accepted): a `DANGER` block in `git-layout check` with exit 3 and a notification from `boxa review serve`, Codex review clean in round 2, 203 tests in the Container. Issue 13 triaged by the owner 2026-12-22 and split in three, all `ready-for-agent`: 13 mounts the Git protection from the launcher (opt-in is a host policy record, a stopped Container without the mounts is recreated, a running one is refused, native Linux and macOS refuse the opt-in), 14 starts `boxa review serve` with the first protected Container and ends it with the last, 15 measures the rebase states issue 12 left unverified. All three block 10. AFK batch started 2026-12-22 (native opus, no fallback): 13, then 14, then 15, one final review over the three; 13 is `in-progress`. 05 still needs the owner's backend choice. Host test 12 passed 2026-12-22 on `1fb1326`; follow-up from it: the DANGER notification has a red warning icon, no click action and says what to do (Codex review clean). The browser rebase page moved to `boxa-dashboard`. The owner confirmed the `DANGER` block is red in the host terminal. 05 is `ready-for-agent`. Opt-out scope decided: Git protection per Project, profile protection per installation (issue 10). Without host evidence from 02-04: HP3 (real login, concurrent refresh), HP4 (macOS), WSL mirrored mode, native Linux with `notify-send`, a real Container with a mounted outbox, `boxa review serve` as a service, Windows Git over UNC against L3. Nothing is enabled, no Container mounts an outbox or the Git layout. Issues 05-11 and 13-15 not started. Separate defects to triage: `scripts/setup-claude.sh` exits 0 when a migration `mv` fails; `scripts/mcp-cli.sh` runs `python3 -m mcp.cli` on the host, which puts the current directory first on the import path, so a `mcp/` package planted in a Project root could run on the host (reported by the implementing agent, not reproduced by the orchestrator). | 2026-12-22 |

### Planned

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| T3 collaboration between Boxa Projects | [Issue 01](t3-boxa-collaboration/issues/01-restrict-thread-cooperation.md) | Decide how to restrict delegated work to approved Boxa providers and Projects before restoring T3 MCP in Containers. | 2026-12-22 |
| Boxa dashboard in the browser | `boxa-dashboard/NOTES.md` | Grill the dashboard (what runs, what is allowed, what waits) and the rebase page with automatic `git rebase --continue` on "Agree" (race with the Container: `docker pause` candidate), then write a PRD. | 2026-12-22 |
| Forge access broker | `forge-access-broker/NOTES.md` | Grill the `glab`, `gh` and Git transport threat model, then decide whether to create a PRD. | 2026-08-28 |
| Memory-pressure livelock | `memory-pressure-livelock/PRD.md` | Grill the PRD and validate nested-cgroup feasibility before splitting it into issues. | 2026-08-28 |

### Waiting for human

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Dual-engine bind-mount ownership | `dual-engine-bind-mount-ownership/NOTES.md` | Host proofs done 2026-09-15 on universe_media_api after fixing the per-entry fork walks (see issue 01/02 Comments): uid_map, inner chown, `0:0 → U:U` and old-map startup repair, 17 ms scan, doctor remap. Remaining before archive: the postgres cross-engine round trip (issue 01, last criterion) — run `docker compose up` for the db services inside the Container and confirm no restart loop. | 2026-09-15 |
| glab config seeding | `glab-config-seeding/issues/03-live-proof-docs-adr-note.md` | Issues 01+02 done, 03 docs landed; final Codex review clean apart from declined YAML hardening (recorded in issue 02). On the host: rebuild the image, then `boxa stop --clean playground && boxa` and the plain-restart test per issue 03; record redacted `glab auth status` / `glab api user` output, set 03 to `done`, archive the feature. | 2026-09-03 |
| Keep-awake during long-running agent work | `keep-awake-long-running-agent/issues/01-long-running-agent-awake-lease.md` | Host refreshed; live container verification passed after fixing owner detection for versioned Claude binaries + test-suite state leakage (uncommitted). Review/commit the fix (`/cr`), sync the container hook, then run the recorded live WSL soak; on pass promote the issue to `done` and archive the feature. | 2026-08-29 |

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
