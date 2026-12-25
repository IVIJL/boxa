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
| Boxa dashboard in the browser | `boxa-dashboard/NOTES.md` | Grill the dashboard (what runs, what is allowed, what waits) and the rebase page with automatic `git rebase --continue` on "Agree" (race with the Container: `docker pause` candidate), then write a PRD. | 2026-12-22 |
| Forge access broker | `forge-access-broker/NOTES.md` | Grill the `glab`, `gh` and Git transport threat model, then decide whether to create a PRD. | 2026-08-28 |
| Memory-pressure livelock | `memory-pressure-livelock/PRD.md` | Grill the PRD and validate nested-cgroup feasibility before splitting it into issues. | 2026-08-28 |

### Waiting for human

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Protected changes | Issues [13](protected-changes/issues/13-launcher-wiring.md), [14](protected-changes/issues/14-review-service-lifecycle.md), [15](protected-changes/issues/15-rebase-state-measurements.md), [16](protected-changes/issues/16-mcp-broker-view.md), [17](protected-changes/issues/17-safe-continue.md) · [Issue 05](protected-changes/issues/05-profile-boundary.md) | Issue [18](protected-changes/issues/18-rebase-approval.md) implemented 2026-12-25 (native Opus 5.6; commits `1e0cd0b`, `43770e7`; Codex review clean in round 2; 407 tests in the Container): a guarded rebase is agreed, rejected or aborted in the browser or with a terminal alone, a plain rebase passes. Owner answers waiting: time limit 10 or 30 minutes, the one-time session of the notification link, a request when Docker is stopped. Host tests 17 and 18 run after these answers. [19](protected-changes/issues/19-terminal-review.md) needs triage. The owner runs host tests 13, 16, 14, 15 (`.scratch/tmp/handoffs/host-tests-kickoff.md`). AFK batch 16 → 17 implemented 2026-12-24/25 (native Opus 5.6; commits `ad15bc0`, `c871f02`, review fixes `e4650dd`, `983d087`; Codex final review clean in round 3; review suite 350 tests in the Container). 13-17 all stay `in-progress` on host evidence only. Rebuild the image once, then on the host: 13, 16, 14, 15, 17 (`.scratch/tmp/handoffs/host-test-NN.md`; 17 needs root for the wrapper and is the first run with a real `docker pause`). Then the main agent closes 13-17. Earlier batch: AFK batch 13-15 implemented 2026-12-22 (native opus; commits `f06e8d4`, `95818ac`, `4ec0b34`, review fix `cae73c4`; Codex final review clean in round 2; review suite 274 tests in the Container). All three stay `in-progress` on host evidence. On the host: run `.scratch/tmp/handoffs/host-test-13.md` (real root-phase pin, image, R1 and R2 from a real Container; step 2 rebuilds `ivijl/boxa:latest`), `host-test-14.md` (server start from CLI and T3, `wslpath`; the automount step runs `wsl --shutdown` and is optional) and `host-test-15.md` (strategy cases on host Git 2.43.0). Then the main agent closes 13-15. Owner decisions waiting: (1) settled 2026-12-22: the MCP broker view without the protection mounts is [issue 16](protected-changes/issues/16-mcp-broker-view.md), implemented, blocks 10; a root-owned `git` wrapper on the host that pauses the Container and guards `--continue`/`--skip` of a rebase or cherry-pick is [issue 17](protected-changes/issues/17-safe-continue.md), implemented (the owner rejected a separate host clone; the Shared checkout stays). (2) `gpg_sign_opt` is not reported although it runs the host signer; (3) T3 does not bring a crashed review server back; (4) an unreadable policy file stops every Project's start. New in 15: a merge strategy in `rebase-merge/strategy` or `sequencer/opts` runs an agent-written program on `--continue`/`--skip` of a rebase or cherry-pick; it is reported as `DANGER`, not blocked, and issue 12's R7 was corrected. 05 is `ready-for-agent` and needs the owner's backend choice. Issues 01-04 and 12 done; 05-11 not started; 10 waits for 06, 09, 11, 13, 14, 15. Opt-out scope decided: Git protection per Project, profile protection per installation. Without host evidence from 02-04: HP3 (real login, concurrent refresh), HP4 (macOS), WSL mirrored mode, native Linux with `notify-send`, Windows Git over UNC against L3. Nothing is enabled on the live installation. Separate defects to triage: `scripts/setup-claude.sh` exits 0 when a migration `mv` fails; `scripts/mcp-cli.sh` runs `python3 -m mcp.cli` on the host with the current directory first on the import path (reported by an implementing agent, not reproduced); `test_review_session` `test_missing_or_foreign_csrf_refused` fails about 1 run in 16 (its foreign token can equal the real one). | 2026-12-25 |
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
