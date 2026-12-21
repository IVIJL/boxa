# 01 — Prove which shared Git writes can be protected

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Build a disposable two-sided fixture for a Shared checkout. Reproduce the
ordinary user and agent workflow with inert data and local test identities.
Record the supported cases, unsupported cases and a go or no-go decision
for enforcement. Make no changes to the launcher or real checkouts.

## Acceptance criteria

- [x] Both views observe the same staged edits, branch and commit IDs. Exercise add, commit, local merge, rebase, tracking an existing branch, linked worktrees and a plain host push to a disposable local remote. No remote network or real keys.
  Proven in all four layouts (P01–P11, P13, P18–P21). Agent-side tracking breaks under every protecting layout by design (P12, P14); host-side tracking works.
- [x] Record who can write each relevant location through the main mount, alternate mounts, devcontainer, worktrees, submodules and Inner containers. Include common Git data, pointers, includes, helpers, hooks, attributes and Git operations that access them during status, diff, discard or publication.
  Recorded for the main mount, Inner containers, worktrees, submodules and an alternate mount, on the inner engine and on the host engine (120 matrix rows match, H01). Operations: status and diff (S01–S05, A19), discard (host `git restore`), publication (P06 and the host push runs). The devcontainer is recorded from its configuration as a plain writable bind, which is the measured `alt` view. No devcontainer or IDE ran. Windows Git over UNC is recorded for one build (H08). Limit: the effective user of an attached IDE server is unverified.
- [x] With inert fixtures, prove selected protected inputs cannot become effective before consent, including create, replace, rename, delete, redirect and concurrent changes. Show a host-side replacement is visible on the next read. Exercise both supported Docker engine layouts or label missing host evidence.
  Proven against the rootless inner engine (E01–E06, L3 A/R cases) and the rootful host engine on ext4 (H02–H04, 162 PASS, 0 FAIL). Missing evidence is labelled: macOS (H05), native Linux, `/mnt/c`.
- [x] Distinguish agent hook advice from filesystem enforcement. A watcher, PATH wrapper or a read-only mount of two files alone cannot satisfy this proof. Record any remaining host execution or write path, with no sensitive payloads or live repository tests.
- [x] Publish a reproducible result in the feature directory. If one checkout cannot meet the contract, block dependent activation and return the precise trade-off to the owner. Never introduce a second repository for synchronization.
  The result, the rerunnable script and the host evidence are published, with no second repository. The contract holds only for layout L3, with a trade-off. The owner received it and approved L3 as the development direction on 2026-12-21 (Q26). Activation stays blocked until the gaps named in the result and in ADR 0040 are closed.

## Blocked by

None — can start immediately.

## Comments

Start here in the original source Project's Container, separate from the installed launcher. Record anything that requires a real outer host as pending evidence for the host session. Keep the active installation outside the writable Project.

**2026-12-21:** The Container proof is done.

- Script: [`proof/01-shared-git/run.sh`](../proof/01-shared-git/run.sh),
  with `agent-lib.sh`, `write-probe.sh` and `pin-symlink.py`. It is
  shellcheck-clean and was rerun several times. The last output is in
  `last-run.txt`: 168 PASS, 91 UNSUP (by design), 0 FAIL, 8 NEEDS-HOST.
- Result: [`01-shared-git-proof-result.md`](../01-shared-git-proof-result.md).
  It is a conditional go for layout L3 (a protected store, symlinks
  pinned by a root step, every ancestor of a protected entry
  self-bound, A31–A35) and a no-go for read-only file mounts in place,
  because the host's own `git config` silently detaches them.
  - Not enforceable by the filesystem: new nested repos, agent-created
    worktrees and submodules until pinned, dependencies of approved
    content, alternate views and Container root.
  - Cost: the agent loses all repository-config writes.
- Host handoff: [`host-test-01.md`](../../tmp/handoffs/host-test-01.md).
  The answer is expected in `host-test-01-result.md`.

**2026-12-21, later:** Host evidence and the owner's decision arrived.

- The host session ran H01–H04 and H06–H08. H05 (macOS) has no evidence.
  The versioned record is the section "Host evidence" in the result.
  The host run used a privilege-reduced copy of the script that is not
  in the repository.
- The owner approved L3 as the direction for development (Q26). Nothing
  is enabled. Open points moved to ADR 0040 and to issues 04 and 08–11.
- All five criteria are met as worded. Unverified platforms and paths
  stay labelled in the result. They are outside this issue's scope.
