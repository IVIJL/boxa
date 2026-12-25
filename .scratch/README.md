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
| Small findings of the host tests | [Issues 01-08](host-test-findings/issues/) | AFK batch implemented 2026-12-25 (native Opus 5.6; `2ce46e6`, `48c82d8`, `9ec8677`, `aacfc15`, `e385d97`, `0462914`, `a0ac1ce`, `468a10f`, `fe4ab39`, `9bdeeb8`; Codex final review clean in round 1; 536 review and host Python tests in the Container). 02 is `done`. 01 and 03-08 stay `in-progress` on their host run only: the owner runs `.scratch/tmp/handoffs/host-test-findings.md` with a host agent, then the main agent closes them, decides the open criterion of [protected-changes 20](protected-changes/issues/20-danger-notification-page.md) and archives this feature. Found on the way, no issue yet: under `umask 077` the files that `dns-install.sh` and `install.sh` write with `sudo tee` would be readable for root only, so `*.test` would probably not resolve (read in the code, not tried; issue 01, Comments). | 2026-12-25 |
| Protected changes | Issues [22](protected-changes/issues/22-guard-output-in-editors.md) → [21](protected-changes/issues/21-host-python.md) → [20](protected-changes/issues/20-danger-notification-page.md) | AFK batch 22 → 21 → 20 implemented 2026-12-25 (native Opus 5.6; `95a20a3`; `bfe02ed`, `c1c2825`; `01da6fa`, `b5777ab`; review fixes `a890468`, `b9120c0`, `caf9e69`, `7c47ce3`; Codex final review clean in round 3; 528 tests in the Container). Host tests 20 to 22 run 2026-12-25 on `7c47ce3`: 22 is `done`. 20 waits for one criterion (the way on after the server was killed), to be decided after the host run of [host-test-findings 07](host-test-findings/issues/07-danger-toast-shows-the-way-on.md). 21 waits for a system without `python3` and a clean Omarchy, together with the planned installation there. The defaults for the open questions of 21 (among them: `--yes` may install Boxa's own Python for the user) are not confirmed by the owner. ADR 0041 is proposed. Issues 01-04, 12-18 and 22 done; 13-18 closed 2026-12-25 on host tests, with one open exception in 14 (another WSL automount root). 05 is `ready-for-agent` and needs the owner's backend choice; 06-11 not started, 10 waits for 06, 09 and 11; [19](protected-changes/issues/19-terminal-review.md) needs triage. Owner decisions waiting: (1) `gpg_sign_opt` is not reported although it runs the host signer; (2) T3 does not bring a crashed review server back; (3) an unreadable policy file stops every Project's start. Opt-out scope decided: Git protection per Project, profile protection per installation. Without host evidence from 02-04: HP3 (real login, concurrent refresh), HP4 (macOS), WSL mirrored mode, native Linux with `notify-send`, Windows Git over UNC against L3. Nothing is enabled on the live installation. Separate defects to triage: `scripts/setup-claude.sh` exits 0 when a migration `mv` fails; `scripts/mcp-cli.sh` runs `python3 -m mcp.cli` on the host with the current directory first on the import path (reported by an implementing agent, not reproduced); `test_review_session` `test_missing_or_foreign_csrf_refused` fails about 1 run in 16 (its foreign token can equal the real one). Eight more from the host tests are issues in [host-test-findings](host-test-findings/issues/). | 2026-12-25 |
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
