# 02 — Prove login refresh and history survive protected profiles

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Exercise two disposable Projects and a host with synthetic Claude and
Codex profile trees. Compare the current shared mounts with candidate
protection of executable inputs. Preserve the behavior that motivated
ADR 0002 and ADR 0004.

## Acceptance criteria

- [x] Use a temporary HOME and fake credentials. Test concurrent refresh, atomic replacement, restart and reconnect in both directions. The newest login remains shared, without stale credentials, forced login, identity change or rollback to an older token.
  Proven with simulated clients and a fake rotating OAuth server (C01–C09). Holds today and under candidate P2. Breaks under P3. Limit in every layout: refreshers that do not share a lock get a forced login (C08).
- [x] Resume and discover synthetic historical sessions for both clients through the expected absolute paths. Include T3 import, attachments and project separation. Never read or copy the owner's conversations.
  Proven (H01–H08) with the real `history_stamp` and `deliver.py` and a simulated import scanner. H04 breaks in every layout, today included: Codex stores the Container's `/home/node` path. The T3 fallback works (H05).
- [x] Map writable and automatically consumed paths, including startup instructions, settings, plugins, hooks, executable directories, MCP, status lines, agent wrappers, symlinks, shared volumes and launch-time setup writes. Distinguish shared data from code.
  Path map and write matrices are in the result. The shared volumes are mapped and not tested. The consumed names come from the repo and documentation, not from the client binaries.
- [x] Show how an existing unprotected Container, another checkout or a stale mount would affect the candidate. A mixed installation with an unprotected write path must fail preflight.
  Proven (K19, K22, M00–M09). An unprotected view also removes the pins of protected Containers, and preflight sees that only at the next start.
- [x] Record compatibility evidence, residual trust and failures in the feature directory. Reserve real account continuity checks for an authorized host verification. No change to a user's profile or credentials.
  Recorded in the result. Real account continuity is reserved as HP3 in the host handoff.

## Blocked by

None — can start immediately.

## Comments

Test synthetic data inside Boxa first. A working first login alone does not demonstrate token refresh. A negative result blocks the dependent rollout.

**2026-12-21:** The Container proof is done.

- Script: [`proof/02-profile/run.sh`](../proof/02-profile/run.sh) with its helpers. It is shellcheck-clean. The last output is in `last-run.txt`: 158 PASS, 82 UNSUP (by design), 0 FAIL. The orchestrator's own reruns gave the same totals.
- Result: [`02-profile-proof-result.md`](../02-profile-proof-result.md). Conditional go for candidate P2 only (a sibling Protected store, pinned links, Container-shared skills, per-side shell snapshots). P1 and P3 are no-go.
- The go depends on one unverified fact: real host Claude and Codex must follow the link when they write `settings.json`, `config.toml` and the plugin registry. One rename at the name dissolves the protection (K19). If they rename, P2 is no-go.
- Cost: Container clients cannot change settings, plugins, agents or Codex config (U01–U04). Boxa's launch-time writes to code names must move to a host step.
- Outside the boundary: auto memory read as instructions (K13), Project settings (K21), Container root, alternate views.
- Side finding, separate from this feature: `scripts/setup-claude.sh` exits 0 when a migration `mv` fails, because `set -e` does not apply inside `( … ) || status=$?`.
- Host handoff: `.scratch/tmp/handoffs/host-test-02.md` (HP1 client write style, HP2 host engine and ext4, HP3 real account continuity with the owner's consent, HP4 macOS). The answer is expected in `host-test-02-result.md`.

**2026-12-21, review:** Codex review round 1 found two defects, both fixed. Cleanup removed containers by layout label without the run ID, so it could remove another run's containers. Preflight accepted a store entry that links out of the store, for example a dotfile-managed `settings.json` in a Project. New case M08 covers it. Round 2 found two more, both fixed: an `~/.agents` that is a link into a Project passed preflight (new case M09), and `--keep` did not keep the containers.

**2026-12-21, host:** The host session ran HP1 and HP2, recorded in the result under "Host evidence". HP1: Codex 0.177.4 and 0.128.0 and Claude Code 2.1.346 kept all 18 links on the tested commands and wrote inside the store. HP2 on the host engine and ext4: 158 PASS, 82 UNSUP, 0 FAIL, all 240 verdicts equal to the Container run. P2 is the technically verified candidate. Its workflow impact (U01–U04, skill promotion and sync) is not approved by the owner yet. HP3 (real login, shared lock under concurrency) and HP4 (macOS) have no evidence.
