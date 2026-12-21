# Local work dashboard

Read this file at the start of every agent session. It is the live index for
local PRDs, issues and handoffs; GitHub Issues is not used for Boxa work.

## Dashboard

### Active

None.

### Planned

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Forge access broker | `forge-access-broker/NOTES.md` | Grill the `glab`, `gh` and Git transport threat model, then decide whether to create a PRD. | 2026-08-28 |
| Memory-pressure livelock | `memory-pressure-livelock/PRD.md` | Grill the PRD and validate nested-cgroup feasibility before splitting it into issues. | 2026-08-28 |

### Waiting for human

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Protected changes | [Profile proof result](protected-changes/02-profile-proof-result.md) | Issues 01 and 02 done, Codex review clean (commits 2c83b87, b4d8633, 7989609, 03b69d5). 01: owner approved L3 as the development direction for shared Git, nothing enabled. 02: conditional go for profile candidate P2 only (158 PASS, 82 UNSUP, 0 FAIL). Owner: discuss the 02 result and accept or reject the P2 trade-off (Container clients lose settings, plugin, agent and Codex config writes). On the host: run `tmp/handoffs/host-test-02.md`, HP1 first (do real host clients follow the link or rename over it; a rename makes P2 a no-go), and write `host-test-02-result.md`. Issues 03-11 not started; 05 waits for HP1. Separate launcher defect to triage: `scripts/setup-claude.sh` exits 0 when a migration `mv` fails. | 2026-12-21 |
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
