# 04 — Protect shared Git settings and executable hook inputs

Status: in-progress

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Apply layout L3 from issue 01 to a disposable Shared checkout. It has
a Protected store, pinned links and every ancestor of a protected path
as a mount point. Keep the host's ordinary Git and the agent's local
operations. Let the agent request a Protected change and receive the
decision through Boxa.

## Acceptance criteria

- [ ] Block direct writes before protected inputs become effective, independently of CLI hooks. Give both agents a usable proposal command and explain a denial. No protection claim for unsupported mounts or repository layouts. Distinguish Git in WSL, Git inside the attached Container, a standalone Dev Container and Windows Git over a UNC path, and report each unsupported one with a reason.
- [x] Cover hook paths and helpers, local and worktree configuration, config sources, remotes, transport, filters, signing, merge and other host execution or write inputs identified by the proof. The agent has no general write to repository configuration. Only named, validated safe operations are automatic. Prove branch tracking cannot change the approved publication destination, URL rewrites included.
- [x] An edit to a previously approved helper alone needs fresh review. Exercise old and new content, rename, redirected targets, concurrent replacement and rejection. Host execution uses only complete protected Approved versions. Never evaluate mutable Project scripts as host hooks.
- [ ] The host and agent still share status, index, worktrees, commits and merges. Preserve agent identity and push policy without access to the user's key. Plain host Git works from the same path, including an ordinary push and a host config write that keeps the layout intact. A commit from an editor attached to the Container works. Existing user hooks remain untouched until separately approved.
- [x] Document the difference between protecting execution inputs and reviewing what commits contain. Verify against issue 01's matrix and do not silently permit a failed check. The conversion of `.git` is reversible and a failed setup leaves the checkout usable.

## Blocked by

- [01 — Prove which shared Git writes can be protected](01-shared-git-proof.md)
- [03 — Review a proposed change in a host-only browser](03-host-review.md)

## Comments

An approval to use executable content grants no right to mount additional host files under ADR 0025.

**2026-12-21:** The owner approved L3 as the direction (Q26). Evidence and limits are in the [issue 01 result](../01-shared-git-proof-result.md). Worktree lifecycle, submodules and gitlink visibility are issue 11. This issue works on disposable checkouts and enables nothing in a live installation. Unverified here: the effective user of an editor server attached to the Container.

**2026-12-22, implementation:** Layout L3 built for disposable checkouts and connected to the review flow. Nothing is enabled: no Container mounts the layout, the entrypoint pins nothing, no real checkout was converted.

- Layout: `scripts/review/gitlayout.py`. `boxa review git-layout convert|check|revert|mounts PROJECT` on the host. `convert` refuses unsupported layouts before any change (`.git` file, bare, `core.worktree`, `core.hooksPath`, includes, linked worktrees, nested submodules, hook symlinks, `/mnt/<drive>`), moves `config`, `config.worktree`, `hooks`, `commondir`, `remotes`, `branches` and each submodule gitdir's entries into `.git/boxa-protected/` (files as fresh copies plus an atomic link swap; hard links until the first review round, see below), adds `helpers/` and a README, and rolls back on any failure. `revert` works from the state on disk, so it also finishes a crashed conversion. `mount_plan` lists the store read-only, `.git` and every ancestor of a protected entry self-bound, submodule pointers read-only, and the links. `pin` (root phase) pins the links with `open_tree`/`move_mount`, then `verify_view` checks the mount table and a store write probe.
- Review: target kind `git-store` (`scripts/review/policy.py`) and a request `member` (`config`, `config.worktree`, `hooks/<hook>`, `helpers/<name>`, submodule entries). `scripts/review/gitcheck.py` refuses includes, `core.hooksPath`, `core.worktree`, command transports, remotes into the Project, and commands that name Project files, relative paths, the work tree root or Project runners. Hooks and helpers get the same scan as text, which is a heuristic. Approval rechecks the content and the layout and refuses a version whose store helpers are not approved yet. Agent commands: `boxa-review git status|config|hook|helper|set-upstream` (`scripts/review/submit.py`). The one automatic operation is `set-upstream` (`scripts/review/gitops.py`). It is refused when the push remote's URLs, as `git remote get-url --push --all` resolves them, would change, or when the upstream has another name.
- Docs: `docs/protected-git.md` (new), `docs/review.md` updated.
- Tests: 174 pass with `PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_review_*.py'` (114 before, 60 new in `test_review_gitlayout.py`, `test_review_git.py` and `test_review_gitcontainer.py`, helper `tests/git_support.py`). `bash tests/help.sh` passes. The Docker tests use the local `golang:1.22` with `--network none`, labelled and removed.
- Matrix: in the pinned agent view, A01-A03, A05-A14, A17, A18, A27, A31, A31B (`.git/modules` itself), A32, A28 (user namespace, with the A34 renames), helper modify, rename and symlink, a new store entry and `config.worktree` are all blocked, and the protected entries stay byte-identical. The same twelve control attacks take effect in a view without the layout. Mutation runs, each made the named tests fail: no pins (matrix), no ancestor binds (A31, A31B, A32), destination from fetch URLs (rewrite test), no destination check, `core.hooksPath` allowed, no helper completeness check, no Project-path scan, no rollback.
- Simulated: the Container is an inner container of this Container's rootless engine (agent = engine uid 0 without `CAP_SYS_ADMIN`, root phase = privileged `docker exec`). The host view is this shell with git 2.47.3 and a fixture HOME. The attached editor is a second `docker exec` session. The standalone Dev Container is a container with a plain bind. Windows Git is detected only by platform and environment, and its "unsupported" rests on issue 01's H08. Forge push policy is a local bare remote, and the agent identity is `GIT_COMMITTER_*`.
- Measured for the agent (git 2.39.5): a push with `-u` or with `push.autoSetupRemote` exits 0 although the upstream write fails with `Read-only file system`. `branch -u` exits 1, `git config` 255, `remote add` 128.
- Found outside issue 01's matrix: `.git/rebase-merge/git-rebase-todo` stays writable for the agent, and `git rebase --continue` on the host runs its `exec` lines (measured on a plain repository). Documented as not covered, not fixed.
- Criteria 2, 3 and 5 are ticked on Container evidence. In criterion 3 the scan of hook and helper text is a heuristic; that Git never runs a hook from outside the store is enforced. Criteria 1 and 4 wait for `.scratch/tmp/handoffs/host-test-04.md`: the tests on the rootful host engine with a non-root agent on ext4, plain host Git with the real `~/.gitconfig` through the links including an ordinary push, and Windows Git 2.56 over `\\wsl.localhost` against this layout. The effective user of a real attached editor stays unverified; no IDE is started.

**2026-12-22, first review round:** Five findings of the Codex review of `709f044` reproduced and fixed, each with a regression test that fails without its fix (mutation runs).

- Hard-link aliases: a name the Container linked to a `.git` file before the conversion kept writing the protected inode (host `git status` ran a `core.fsmonitor` payload). Every file now enters the store as a fresh copy, also inside `hooks`, `remotes` and `branches`; directories are copied, the original moved aside, linked, then removed, with revert handling each step. `check`, and so `convert` and the pin verification, report a store file with more than one name. Tests: `test_hard_links_made_before_the_conversion_stay_outside_the_store`, `test_a_store_file_with_another_name_is_an_error`, matrix row L01 (a link into the pinned store fails with `EXDEV`).
- Submodule `config.worktree` skipped preflight: now checked like every configuration that enters the store. `convert` runs the full host `check` before it records the layout as complete and rolls back on any error, and `verify_view` (pin and `git status` in the Container) adds the content errors of that check. Tests: `test_submodule_config_worktree_include`, `test_an_error_of_the_final_check_rolls_back`, `test_view_verification_applies_the_host_check`.
- Submodule `remotes` and `branches` were not protected although the doc said so: now in the store and pinned for each existing submodule (12 pins in the fixture), symlinks in them refused. Tests: `test_mount_plan_covers_every_ancestor`, `test_submodule_legacy_remote_symlink`, matrix row A14S (blocked pinned, takes effect in the control view).
- Encoded file URLs passed the Project-remote check: `file://` URLs are percent-decoded, the host part dropped, slashes collapsed, `..` and symlinks resolved; remote URLs are also resolved by Git itself in a scratch repository with only the proposed URL entries plus the host global config, which covers `insteadOf`/`pushInsteadOf` rewrites. Push remote names that Git takes as URLs (`branch.*.pushRemote`, `branch.*.remote`, `remote.pushDefault` with a slash) get the same check. Test: `test_remote_urls_are_checked_as_git_resolves_them` (the real `git ls-remote` reaches the Project repository for each form first).
- `set-upstream` and branch-conditional config: refused as `branch-conditional-config` while any `includeIf "onbranch:..."` is in effect (the simpler choice, provable from `git config --list`). Test: `test_branch_conditional_config_refuses_the_automatic_path`.
- Tests: 182 pass (8 new, plus two matrix rows and two control rows). Criteria ticks unchanged.
