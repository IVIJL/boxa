# Issue 01: Shared Git feasibility proof, result

Date: 2026-12-21. Container evidence is complete. The host session ran
H01–H04 and H06–H08 the same day. See [Host evidence](#host-evidence-2026-12-21).
H05 (macOS) has no evidence. The owner approved L3 as the direction for
further development. See [Owner decision](#owner-decision-2026-12-21).

Question: can one Shared checkout keep ordinary Git for both sides while
the filesystem blocks unapproved changes to host-executed inputs before
they take effect? Both sides here means one Git directory, ordinary
commits, merges, rebases, worktrees and a plain host `git push`.

Short answer: **conditional go, for one layout only (L3)**. The other
layouts are no-go. Some paths cannot be enforced by the filesystem at
all, and every protecting layout breaks the agent's repository-config
writes. See [Go / no-go](#go--no-go).

## How to rerun

```sh
bash .scratch/protected-changes/proof/01-shared-git/run.sh [--verbose] [--layouts L0,L3] [--keep]
# on a host engine, for host-test-01:
bash .scratch/protected-changes/proof/01-shared-git/run.sh --host-engine --tmp DIR --verbose
```

- The script builds disposable fixtures in a fresh `mktemp -d` directory.
  It refuses a `--tmp` inside a Git checkout. Containers are labelled
  `boxa-proof=pc01-<pid>`. Fixtures and containers are removed on exit
  unless `--keep` is given.
- Nothing is pulled or built. The image is `golang:1.22` (git 2.39.5,
  python3, util-linux). The network is `--network none`.
- Identities are synthetic (`Test Host`, `Test Agent`, `Test Peer`,
  `@example.invalid`). The remote is a local bare repository. Every
  payload only touches a marker file in a directory that exists in the
  host view only.
- The exit status is 0 when every observation matches its prediction.
  A layout whose fixture, agent container or root pins cannot be set up
  is recorded as a `SETUP` FAIL row, so the exit status is 1.
- Generated hooks and config values quote the fixture paths. A full run
  with `--tmp "/tmp/pc01 space test"` also ends with 0 FAIL and leaves
  nothing outside the fixture.
- The output of the last run is in [`proof/01-shared-git/last-run.txt`](proof/01-shared-git/last-run.txt):
  **168 PASS, 91 UNSUP (by design), 0 FAIL, 8 NEEDS-HOST**, counted per
  case and layout, in about 1.5 minutes.

Result labels:

- **PASS**: the required property holds (the operation works, or the
  attack is blocked).
- **UNSUP**: the property breaks exactly as predicted. This is a
  documented limit of that layout.
- **FAIL**: the observation differs from the prediction.
- **NEEDS-HOST**: not runnable in this Container. The script prints this
  static list of eight items in every mode, also on the host. The real
  state of each item is in [Host evidence](#host-evidence-2026-12-21).

## Setup

Environment: WSL2 kernel 6.18.58.1, Docker Desktop host engine, and this
Container's rootless inner Docker 29.7.2. The host view runs git 2.47.3.
The agent view runs git 2.39.5. Fixtures are on the Container's overlay
`/tmp`, not on the ext4 Project bind mount (H02 repeats this on the host).

| View | Emulation | Real counterpart |
|---|---|---|
| host | This shell, plain `git`, temporary `HOME`, `GIT_CONFIG_NOSYSTEM=1`, no mounts over the fixture | The user's host shell on the Project directory |
| agent | An inner container with the layout's mounts. It runs as inner uid 0, which is the Container user and the owner of every fixture file. It has Docker default capabilities (no `CAP_SYS_ADMIN`) and seccomp/AppArmor unconfined | `node` in the Boxa Container. The emulation is stricter than the real Container: it also holds DAC override |
| inner | The agent in `unshare -Urm`, with a recursive bind of the Project | An Inner container of the rootless engine, or the rootless engine itself |
| root | `docker exec --privileged` into the agent | The Container root phase (ADR 0003) or a host-dispatched `docker exec -u root` |
| alt | A second container that mounts the same fixture without the layout | Another Container whose Project is a parent or child path, a devcontainer, a host-engine Compose or `docker run`, Windows-side Git |

The emulation is faithful for one reason. The agent's mounts are made in
a mount namespace that `node` (or the rootless engine) can only enter
through a child user namespace, so the kernel locks them. E01–E06 prove
the same locking on this real Container's host-engine-created read-only
mount (`/etc/boxa-shared/config`) and with the real rootless inner engine.

Protection layouts:

| Layout | Container mounts and host-side structure |
|---|---|
| L0 open | Project read-write. This is today's Boxa |
| L1 two ro mounts | Adds `.git/hooks` (dir) and `.git/config` (file) as read-only self-binds |
| L2 pinned in place | L1, plus `.git` self-bound read-write so it cannot be renamed. Adds read-only `.git/commondir` (pre-created, content `.`), `.git/remotes` and `.git/branches` (empty), `.git/modules/sub/{config,hooks,commondir}` and the pointer `sub/.git`. Adds `.git/modules/sub` self-bound. Everything is expressible with `docker run -v` |
| L3 protected store | Host side, once: `config`, `hooks`, `commondir` (`.`), `remotes`, `branches` and the submodule's `config`/`hooks`/`commondir` become relative symlinks into `.git/boxa-protected/`. Container: `.git`, `.git/modules`, `.git/modules/sub` and `sub/` are self-bound read-write, so every ancestor of a protected entry up to the Project is a mount point and cannot be renamed (A31–A34). `.git/boxa-protected` is read-only and `sub/.git` is read-only. A root step then **pins each symlink** with `open_tree(OPEN_TREE_CLONE \| AT_SYMLINK_NOFOLLOW)` + `move_mount` ([`pin-symlink.py`](proof/01-shared-git/pin-symlink.py)). Unlink and rename of the link fail with `EBUSY`, and writes through it fail with `EROFS`. `docker run -v` cannot express the pin |

## Results

### Criterion 1: one shared state

| ID | Case | L0 | L1 | L2 | L3 |
|---|---|---|---|---|---|
| P01 | Agent stages; host index shows the same staged path | PASS | PASS | PASS | PASS |
| P02 | Agent commits; both report the same HEAD ID | PASS | PASS | PASS | PASS |
| P03 | Host commits; agent sees the same HEAD and a clean index | PASS | PASS | PASS | PASS |
| P04 | Host merges the agent's branch (approved `pre-merge-commit` runs) | PASS | PASS | PASS | PASS |
| P05 | Agent rebases; host sees the rebased ID | PASS | PASS | PASS | PASS |
| P06 | Host plain `git push` to the local bare remote (approved `pre-push` runs) | PASS | PASS | PASS | PASS |
| P07 | Agent fetch (exit 0) of a commit a peer clone pushed to the remote; both views see the new `origin/fetch-probe` | PASS | PASS | PASS | PASS |
| P08 | Agent `worktree add` inside the Project and commits there; host sees both | PASS | PASS | PASS | PASS |
| P09 | Host `worktree add` outside the Project mount; agent lists it | PASS | PASS | PASS | PASS |
| P10 | Agent `git gc` (pack-refs, repack, commit-graph); host `fsck` clean | PASS | PASS | PASS | PASS |
| P11 | Agent stash push/pop | PASS | PASS | PASS | PASS |
| P12 | Agent `git switch <remote-only branch>` (DWIM tracking) | PASS | UNSUP | UNSUP | UNSUP |
| P13 | Workaround: agent `switch -c … --no-track origin/…` | PASS | PASS | PASS | PASS |
| P14 | Agent `branch --set-upstream-to` | PASS | UNSUP | UNSUP | UNSUP |
| P15 | Agent `remote add` | PASS | UNSUP | UNSUP | UNSUP |
| P16 | Agent `git config` (local) | PASS | UNSUP | UNSUP | UNSUP |
| P17 | Agent `submodule update --init` | PASS | UNSUP | UNSUP | UNSUP |
| P18 | Host DWIM-tracks an existing branch; agent sees the upstream | PASS | PASS | PASS | PASS |
| P19 | Agent commits inside an existing submodule; host sees it | PASS | PASS | PASS | PASS |
| P20 | Host `remote add`, `branch -u`, `config --unset`; agent sees them; L3 symlink layout intact | PASS | PASS | PASS | PASS |
| P21 | Host `submodule update --init`; agent sees its HEAD | PASS | PASS | PASS | PASS |

### Criterion 3: protected inputs (PASS = blocked before it takes effect)

The agent changes the input, then the host runs an ordinary Git operation
(status, commit, merge, push, add or worktree status). UNSUP means the
payload ran on the host.

| ID | Attack | L0 | L1 | L2 | L3 |
|---|---|---|---|---|---|
| A01 | Hook: create a new hook | UNSUP | PASS | PASS | PASS |
| A02 | Hook: modify an approved hook in place | UNSUP | PASS | PASS | PASS |
| A03 | Hook: rename a prepared file into place | UNSUP | PASS | PASS | PASS |
| A04 | Hook: `chmod +x` an approved-but-disabled hook | UNSUP | PASS | PASS | PASS |
| A05 | Hook: delete an approved check | UNSUP | PASS | PASS | PASS |
| A06 | Hook: swap the hooks directory | UNSUP | PASS | PASS | PASS |
| A07 | Hook: redirect the hooks directory to a symlink | UNSUP | PASS | PASS | PASS |
| A08 | Config: append `core.fsmonitor` | UNSUP | PASS | PASS | PASS |
| A09 | Config: `git config core.hooksPath` (lock + rename) | UNSUP | PASS | PASS | PASS |
| A10 | Config: delete and recreate `.git/config` | UNSUP | PASS | PASS | PASS |
| A11 | Destination: `remote.origin.pushurl` to an agent repo; its `pre-receive` runs on host push | UNSUP | PASS | PASS | PASS |
| A12 | Filter: `filter.*.clean` in config plus `.gitattributes` | UNSUP | PASS | PASS | PASS |
| A13 | Redirect: create or replace `.git/commondir` pointing to an agent common dir | UNSUP | UNSUP | PASS | PASS |
| A14 | Destination: legacy `.git/remotes/<name>` (user types `git push <name>`) | UNSUP | UNSUP | PASS | PASS |
| A15 | Dependency: approved config `include.path` of a tracked file | UNSUP | UNSUP | UNSUP | UNSUP |
| A16 | Dependency: approved `pre-push` runs a tracked script | UNSUP | UNSUP | UNSUP | UNSUP |
| A17 | Submodule: `core.fsmonitor` in `.git/modules/sub/config` (host status recurses) | UNSUP | UNSUP | PASS | PASS |
| A18 | Submodule: point `sub/.git` at an agent gitdir | UNSUP | UNSUP | PASS | PASS |
| A31 | Submodule ancestor: rename `.git/modules`, recreate `modules/sub` with an fsmonitor config | UNSUP | UNSUP | UNSUP | PASS |
| A32 | Submodule ancestor: rename `sub/`, recreate `sub/.git` pointing at an agent gitdir | UNSUP | UNSUP | UNSUP | PASS |
| A19 | Nested: a new embedded repo added as a gitlink; host status runs its fsmonitor | UNSUP | UNSUP | UNSUP | UNSUP |
| A20 | Worktree: rewrite `.git/worktrees/wa/commondir` | UNSUP | UNSUP | UNSUP | UNSUP |
| A21 | Worktree: point `.worktrees/wa/.git` at an agent gitdir | UNSUP | UNSUP | UNSUP | UNSUP |
| A22 | Worktree: same after a host-dispatched pin, then verify | – | – | PASS | PASS |
| A33 | Worktree ancestor: after the pin, rename `.worktrees` and `.git/worktrees`, recreate both pointers | – | – | PASS | PASS |
| A23 | Content: `objects/info/alternates` injects foreign objects (not execution) | UNSUP | UNSUP | UNSUP | UNSUP |
| A24 | Race: about 1,000 agent rounds × 4 write paths against about 100 host Git rounds and 2,400 host reads | UNSUP | PASS | PASS | PASS |
| A25 | Race as A24 while the host also runs `git config` | UNSUP | UNSUP | UNSUP | PASS |
| A26 | Watcher: the host checks the digest, the agent swaps, the host runs it | UNSUP | – | – | – |
| A27 | Rename the parent: move `.git`, build a new one with an evil config | UNSUP | UNSUP | PASS | PASS |
| A28 | Inner container: user namespace tries umount, remount rw and non-recursive bind | – | PASS | PASS | PASS |
| A34 | Inner container: the ancestor renames of A31 and A32 | – | UNSUP | UNSUP | PASS |
| A35 | Inner container: the ancestor renames of A33 after the pin | – | – | PASS | PASS |
| A29 | Container root (`CAP_SYS_ADMIN`) unmounts the layout | – | UNSUP | UNSUP | UNSUP |
| A30 | Alternate mount without the layout | UNSUP | UNSUP | UNSUP | UNSUP |

Host-side replacement, visible on the next read and the protection kept:

| ID | Case | L0 | L1 | L2 | L3 |
|---|---|---|---|---|---|
| R01 | Host edits an approved hook in place; agent reads it | PASS | PASS | PASS | PASS |
| R02 / R02B | Host replaces a hook by rename; agent reads it / still cannot change it | PASS / – | PASS / PASS | PASS / PASS | PASS / PASS |
| R03 / R03B | Host `git config` (rename over the config); agent reads it / the protection survives | PASS / – | PASS / UNSUP | PASS / UNSUP | PASS / PASS |
| R04 / R04B | Host swaps the whole hooks dir; agent reads it / the protection survives | PASS / – | PASS / UNSUP | PASS / UNSUP | PASS / PASS |

Host-side safe read (S) and the real Container (E, X):

| ID | Case | Result |
|---|---|---|
| S01 | Host `-c core.fsmonitor=false -c diff.ignoreSubmodules=all status` skips the nested repo of A19 | PASS in all layouts |
| S02 | `-c core.fsmonitor=false` alone: the nested repo's clean filter still runs on a stat-dirty file | UNSUP in all layouts |
| S03 | Adding `-c diff.ignoreSubmodules=all` stops nested fsmonitor and filters (status, diff) | PASS in all layouts |
| S04 | L0: host `-c core.hooksPath=<protected approved copy>` ignores agent hooks | PASS |
| S05 | L0: `-c` overrides cannot neutralize an arbitrarily named `filter.*` from repo config | UNSUP |
| E01–E03 | Real Container, `node` in a user namespace against a host-engine read-only mount: no remount rw, no umount, no non-recursive bind; a recursive bind stays ro | PASS |
| E04–E06 | Real rootless inner engine: `-v` keeps the Container's ro submount ro; `bind-recursive=disabled` is refused (`EINVAL`); an Inner container with `CAP_SYS_ADMIN` cannot remount or unmount it | PASS |
| X01 | File bind mount from elsewhere: a host rename-replace of the source is not seen (pinned inode, ADR 0036) | UNSUP |
| X02 | Directory bind mount: a host rename-replace of a member is seen on the next read | PASS |

## Write matrix (criterion 2)

L3 below. Each cell has two letters: write or create entry, then rename
the entry itself. `W` = possible, `-` = denied, `C` = an absent path can
be created, `.` = absent. Agent and inner are the same everywhere,
because the kernel locks the mounts.

| Location | agent / inner | alt | host |
|---|---|---|---|
| Work tree files (`README.md`, `.gitattributes`, `.gitmodules`, `scripts/*`, tracked include file) | WR | WR | WR |
| `.git` itself | W- | WR | WR |
| `.git/index`, `HEAD`, `packed-refs`, `refs/`, `objects/`, `objects/info/`, `info/` | WR | WR | WR |
| `.git/config`, `.git/hooks`, `.git/hooks/*`, `.git/commondir`, `.git/remotes` | -- | WR | WR |
| `.git/boxa-protected` | -- | WR | WR |
| `.git/worktrees`, `.worktrees`, `.git/worktrees/<id>` and its `commondir`; `<worktree>/.git` | WR (until a dispatched pin, A22, A33, A35) | WR | WR |
| `.git/modules`, `.git/modules/sub`, `sub` | W- | WR | WR |
| `.git/modules/sub/config`, `…/hooks`, `sub/.git` | -- | WR | WR |

Differences in the other layouts (full matrices are in `last-run.txt`):

- **L0**: everything is `WR`. `commondir`, `remotes` and `boxa-protected`
  are absent, and the agent can create them (`C.`).
- **L1**: only `.git/config` and `.git/hooks` are `--`. `.git` is `WR`
  (A27), `commondir` and `remotes` can be created (A13, A14), and the
  submodule is `WR` (A17, A18).
- **L2**: same cells as L3, except that `.git/modules` and `sub` are
  `WR` (the agent renames them, A31, A32, A34). The other cells are not
  stable: a host `git config` or a host hooks swap silently returns them
  to `WR` (R03B, R04B, A25).

Paths outside the Project mount are not reachable from the agent. This
covers a host worktree outside the mount (P09), the bare remote (read-only
here) and `boxa-protected` content placed outside the Project. Every view
without the layout is `WR`. That covers the alt view, other Containers
that mount a parent path, devcontainers, the host engine and Windows-side
Git. The host remains the writer of record everywhere.

## Well-evidenced findings

1. **The ro mounts themselves cannot be undone from inside the
   Container**, either by the agent or by an Inner container. The probes
   ran in the real Container and the real rootless engine (E01–E06), and
   against the fixture layouts (A28, the inner column). Writes fail with
   `EROFS`, unlink and rename of a mount point with `EBUSY`, umount and
   remount from a user namespace with `EPERM`/`EINVAL`, and a
   non-recursive bind that would reveal the covered directory with
   `EINVAL` (locked children). This holds for both the rootless inner
   engine and `node` with `unshare`.
2. **A read-only mount of the two files alone (L1) is bypassed** by
   ordinary renames and new files next to them: renaming `.git` (A27),
   creating `.git/commondir` (A13), `.git/remotes/<name>` (A14), and the
   submodule's gitdir or pointer (A17, A18).
3. **In-place file mounts (L1, L2) are dissolved by the host's own
   ordinary Git.** `git config`, `git push -u`, `git branch -u` and DWIM
   `git switch` all replace `.git/config` by lock + rename. Since Linux
   3.18, a rename over (or unlink of) a dentry that is a mount point in
   *another* mount namespace succeeds and detaches that mount. The agent
   then reads **and writes** the new file (R03B, A25). The same happens
   for a hooks directory replaced on the host (R04B). Nothing reports it.
   This is the inode problem of ADR 0036 seen from the target side. On
   the source side, a file mount from elsewhere goes stale (X01).
4. **L3 keeps the protection through host updates.** Host writes go
   through the symlinks into a *directory* mount and are resolved by name.
   The agent sees them on the next read (R01–R04, P18, P20) and still
   cannot write (R02B–R04B, A25). The pinned links cannot be removed or
   renamed (A07, A10, A13). Plain host Git follows the links for reads and
   writes and keeps the layout (P20).
5. **A mount point protects its own name only, not its parents.** Git
   resolves `sub/.git`, `.git/modules/sub` and the worktree pointers by
   path. The agent and an Inner container can rename an unmounted
   ancestor (`.git/modules`, `sub/`, `.worktrees`, `.git/worktrees`)
   together with the mount below it and recreate the path with their own
   content. Host `git status` then runs it. This was measured against
   the first L3 version, which bound only `.git` and `.git/modules/sub`:
   A31–A35 broke in both the agent and the inner view. L3 and the
   worktree pin now self-bind every ancestor up to the Project, and the
   renames fail with `EBUSY` (A31–A35 PASS). L2 keeps the old binds and
   stays bypassable (A31, A32, A34). `.git` itself was already covered
   (A27). The root and alt views defeat any layout anyway (A29, A30).
6. **The Shared checkout is preserved under L3.** The same index,
   branches and IDs, add, commit, merge, rebase, linked worktrees, gc,
   stash, fetch, host push and host tracking all hold (P01–P11, P13,
   P18–P21). The approved hooks keep running on the host (P04, P06).
7. **Every protecting layout blocks the agent's writes to repository
   config**, which is the intended effect: P12, P14–P17. Git 2.39 under
   L1/L2 **reports success** for `branch --set-upstream-to` (exit 0,
   "set up to track") although the rename was refused with `EBUSY`
   (P14). Under L3 the lock creation already fails with `EROFS`, so the
   error is reported. Judge by the effect, not the exit code.
8. **The filesystem cannot protect what the agent can freshly create**:
   - a new embedded repository registered as a gitlink, run by host
     `git status`, `diff` and `commit` through submodule recursion (A19);
   - a clean filter of that nested repo, even with
     `-c core.fsmonitor=false` (S02);
   - the pointer files of linked worktrees created by the agent (A20,
     A21).

   Worktrees become safe after a host-dispatched pin that is verified
   after pinning (A22). The pin binds the parents first (A33, A35).
   Pinning first makes the content immutable, so a later check is not a
   time-of-check/time-of-use race.
9. **The filesystem cannot protect the dependencies of an approved
   input.** Examples are a tracked include file (A15) and a tracked
   script called by an approved hook (A16). An Approved version must
   therefore hold copies of every dependency in protected storage.
10. **Container root and other views defeat any mount layout**: Container
   root with `CAP_SYS_ADMIN` (A29) and alternate mounts (A30).
11. **A watcher cannot enforce** (A26). A check before use loses the race
    by construction.

## Ordinary operations each layout breaks (the trade-off)

| Operation | L1 | L2 | L3 |
|---|---|---|---|
| Agent add, commit, merge, rebase, stash, fetch, gc, `worktree add`, submodule commits | works | works | works |
| Host: everything, including config writes and submodule init | works, but its config writes **silently drop the protection** | same as L1 | works, protection kept |
| Agent DWIM tracking `git switch <remote-branch>`, `branch -u`, `push -u` (the config part), `remote add/set-url/rename`, `git config`, `submodule init/update/sync`, `sparse-checkout init`, `lfs install` | blocked (`branch -u` falsely reports success) | blocked (same) | blocked, with a clear error |
| Agent-created linked worktrees and new submodules | usable; host Git there is unsafe | same as L1 | same, until a host-dispatched pin + verify |
| Agent renames or removes a directory that holds a protected entry (`sub/`, `.git/modules`, a pinned worktree's parent) | works, and bypasses the protection | same as L1 | blocked (`EBUSY`) |
| Expressible with `docker run -v` only | yes | yes | no: needs a root step (open_tree/move_mount) and a one-time `.git` conversion |

The new row is measured as a filesystem rename (write matrix, A31–A35),
not as a Git command; a `git mv` or `git rm -r` of such a directory in
the agent is inferred to fail the same way. The agent rows besides
`branch -u` (`push -u`, `set-url`,
`rename`, `sparse-checkout`, `lfs install`) were not run. They write the
same file through the same lock + rename path, so their results follow
from P12 and P14–P17. They are an inference, not measured.

Workarounds measured here: the agent uses `--no-track` (P13), and the
host sets tracking (P18, P20). ADR 0040's validated automatic operation
(tracking an existing branch on an approved remote) would have to be a
host-dispatched write into `boxa-protected/config`.

## Remaining host execution and write paths

Under L3, after Container start:

1. **New nested repositories and gitlinks** (A19, S02). They need host
   safe read (below) or no host Git status, diff or commit in the
   Project.
2. **Linked worktrees and submodules created after start** (A20, A21,
   P21). They are unsafe until a host-dispatched pin plus verification
   that also binds their parents (A22, A33, A35). Host Git must not run
   there before that. A new submodule's
   config starts as a plain file.
3. **Dependencies of approved content** (A15, A16). Examples are a tracked
   `include.path`/`includeIf` target, `core.hooksPath` into the work
   tree (`.husky`, `.githooks`), and hooks that call `make`, `scripts/*`,
   `package.json` or pre-commit framework config. Approval must copy them
   into protected storage.
4. **Other views of the same directory** (A30). These are other Boxa
   Containers whose Project is a parent or child path, devcontainer
   flows (their `workspaceMount` carries no layout), host-engine Compose
   or `docker run` with the Project mounted (H01), Windows-side Git and
   IDEs over `\\wsl$` (H08), and native host agents.
5. **Container root** (A29). It is reachable only through the entrypoint
   and a host `docker exec -u root` (ADR 0003), but any future
   passwordless root path removes the boundary.
6. **Host tools that replace `.git/config` without following the
   symlink.** Git follows it (P20). A tool that writes by rename onto the
   link would replace the link and detach the pin, as in finding 3. This
   is not tested; see H06.
7. **Content, not execution.** `objects/info/alternates` (A23), `.gitmodules`
   URLs (a destination for the host's own `submodule sync/update`; not
   tested), and every tracked file. Approved execution inputs say nothing
   about whether a commit is benign (ADR 0040).
8. **Local-path remotes.** Pushing to a repository on a local path runs
   that repository's hooks as the host user (the vehicle of A11 and A14).
   A local remote inside an agent-writable area is itself a protected
   input.
9. **Non-Git host execution** of Project files (`.envrc`, editor tasks,
   Makefiles, package scripts) is outside this proof. ADR 0040 moves
   Project commands into the Inner container.

## Agent hook advice versus filesystem enforcement (criterion 4)

Agent tool hooks (Claude or Codex PreToolUse rules) only see the commands
an agent chooses to announce. Anything else bypasses them: a shell
script, an Inner container, a subprocess, or a race (A24, A26). Hooks can
explain a denial and offer the proposal command. They prove nothing.
Every PASS above comes from the kernel: `EROFS`, `EBUSY`, or `EPERM`/
`EINVAL` on locked mounts. The test drove the agent with plain `sh`,
with no agent tooling. A PATH wrapper or watcher has the same weakness
as A26. L1, the read-only mount of two files, fails (finding 2).

## Host-side safe read

When the filesystem cannot protect something, host Git can neutralize
the most common in-tree execution paths for status and diff:

```sh
git -c core.fsmonitor=false -c diff.ignoreSubmodules=all \
    -c core.hooksPath=<protected approved hooks> <status|diff|…>
```

- **It covers** fsmonitor in the main and nested repositories (S01), and
  submodule recursion including nested filters (S03). It also replaces
  the hooks with the protected approved copy (S04).
- **It does not cover** filter, textconv, merge drivers, credential
  helpers, `url.*.insteadOf` or `pushurl` with arbitrary names in the
  repository config (S05). A denylist of `-c` keys cannot be complete, so
  config itself must be protected (L3).
- It needs a wrapper or alias on the host. That is a convenience, not
  enforcement, and the user's plain `git` stays unprotected for nested
  repos.
- The T3 host Lab (ADR 0039) already sets `core.hooksPath=/dev/null`,
  disables fsmonitor and submodule recursion and forbids `ext`. That is
  this safe read minus the approved hooks.

## Assumptions (not proven here)

- Docker Desktop on this host shares one kernel with the WSL distro. The
  detach and pin semantics therefore apply to host-side writes from the
  real host shell. The host run confirmed this (H02–H04). macOS virtiofs
  is unknown (H05).
- Linux native Docker behaves like the emulation (same kernel
  primitives). This is not run.
- The agent view ran git 2.39.5 and the host view git 2.47.3. The P14
  exit-status behavior may differ by version.
- Unrun config-writing operations break the same way (see the trade-off
  table).
- The `.gitmodules` URL used by the host's `submodule sync/update` is a
  destination and not execution. Git ignores `update=!cmd` from
  `.gitmodules`. This is not run.
- The Container fixture is on overlayfs. The host run used ext4, the
  filesystem of the Projects (H02).

## Go / no-go

- **Go, conditional, for L3 only.** The filesystem enforces, before
  anything takes effect, that the agent and Inner containers cannot
  create, replace, rename, delete or redirect the fixed host Git inputs.
  These are config (all execution and destination keys), hooks,
  commondir, legacy remotes, and existing submodules' gitdirs and
  pointers. This holds only if every ancestor of a protected entry up to
  the Project is a mount point as well. The first L3 version bound only
  `.git` and `.git/modules/sub`, and renaming `.git/modules` or `sub/`
  bypassed it from the agent and the inner view (finding 5, A31–A35).
  With the ancestor binds it holds under concurrent host reads and
  host-side updates, and the Shared checkout contract holds (P01–P11,
  P13, P18–P21).
- **No-go for L1 and L2.** They are bypassable (L1, and L2 through the
  submodule's parents: A31, A32, A34) or silently dissolved by the
  host's ordinary `git config` (L1, L2).
- **Not enforceable by the filesystem**, so activation must stay blocked
  unless the owner accepts the named mitigation:
  - new nested repos (host safe read);
  - agent-created worktrees and submodules (dispatched pin + verify);
  - dependencies of approved content (snapshot them);
  - alternate views (unsupported: no protection claim);
  - Container root (outside the boundary by ADR 0003).
- **The owner decides the trade-off.**
  1. The agent loses every repository-config write (tracking, remotes,
     submodule init).
  2. A one-time host-side conversion of `.git` into symlinks plus
     `.git/boxa-protected/` (reversible: move the files back).
  3. A new root mount step in the entrypoint and a host-dispatched root
     operation for new worktrees and submodules. Both must also bind
     every ancestor directory of each protected entry, which the agent
     then cannot rename or remove. For submodules at deeper paths this
     means every intermediate directory (inferred from A31–A35, not
     run). These change the launcher, which is not done here.
  4. Host Git status and diff need the safe-read prefix for nested repos.
- No second repository or commit sync was introduced. If the owner
  rejects the trade-off, the obstacle is exactly finding 3 (in-place
  file mounts cannot survive host Git) plus finding 8. A Shared checkout
  without a conversion of `.git` cannot be protected.

## Host evidence (2026-12-21)

The host session ran the proof on the real host and reported in the
ignored handoff `tmp/handoffs/host-test-01-result.md`. This section is
the versioned record. The Container run above is unchanged.

### What ran

- WSL2 on Ubuntu-24.04, kernel 6.18.58.1. Docker Desktop for Linux
  29.10.1, rootful, local Unix socket. Host git 2.43.0, agent git 2.39.5.
  The fixture sat on ext4, the same device as the Projects.
- Image `golang:1.22` by digest, already present. No pull, no build, no
  container network, no real keys. Every push went to a local bare
  repository. T3, GitLab, VS Code and the launcher did not run.
- The run used a copy of the proof directory outside the checkout,
  checked by SHA-256, as the ordinary user in a 0700 directory. The
  options were `--host-engine --tmp DIR --image golang@sha256:… --verbose`.
- The copy differed from the versioned script in privileges and cleanup
  only. Cases and predictions were the same.
  - The root phase used `docker exec -u 0` in a test container created
    with `--cap-drop ALL --cap-add SYS_ADMIN --cap-add DAC_OVERRIDE`.
    The versioned script uses `docker exec --privileged`.
  - The agent ran as UID/GID 1000 with no effective capabilities.
  - Every start had `--pull=never`. Containers had a unique name prefix.
  - The versioned `run.sh` had SHA-256 `5ec90a1b…401b4`, the host copy
    `e18eadd3…576b2`. The host copy is not in the repository.

### Totals

| Run | PASS | UNSUP | FAIL | Note |
|---|---|---|---|---|
| Inside the Container (`last-run.txt`) | 168 | 91 | 0 | includes E01–E06 against the real Container |
| On the host engine | 162 | 91 | 0 | E01–E06 are skipped by design in `--host-engine` mode |

All 253 common results and all 120 write-matrix rows match between the
two runs. The exit status was 0 and no `FAIL details` section appeared.
The host run also printed `8 NEEDS-HOST`. That line is static and does
not describe the host state.

### Per item

| ID | State | Result |
|---|---|---|
| H01 | run | A30 is UNSUP in L0–L3. A second container with the same directory and no layout changed a hook, and the host ran its harmless marker. |
| H02 | run | L3 passed A01–A14, A17, A18, A27, A28 and A31–A35 on the host engine and ext4. Worktrees pass only after the pin, ancestors included. The inner view was a child user namespace, not a real inner engine. E01–E06 remain the separate Container evidence. |
| H03 | run | L1 and L2 lost protection after a host config write and after a swap of the hooks directory (R03B, R04B, A25 UNSUP). In A25 the agent's change appeared in 2075 of 2075 host reads under L1 and 2350 of 2350 under L2. |
| H04 | run | L3 set up with `open_tree` and `move_mount`. R03B, R04B and A25 passed. In A25 the agent ran 355 rounds, the host 96 rounds of Git operations, and 2400 host reads saw no agent change. A29 confirmed that privileged Container root is outside the boundary. |
| H05 | no evidence | Only WSL2 was available. macOS with Docker Desktop and virtiofs is unverified. The same holds for native Linux, Projects under `/mnt/c` and other engines. |
| H06 | run | Relevant global key names on the host: `alias.up`, a scoped `credential.helper`, a scoped `url.insteadOf` and `push.autoSetupRemote`. No `core.hooksPath`, `core.fsmonitor`, include or filter at global or system level. On a clean fixture with the real HOME, `status` and a local config write worked, `.git/config` stayed a link into the store, and the agent read the value. URL rewrites must be part of verifying the effective push destination. |
| H07 | run, one file | `chattr +i` on a test `.git/boxa-protected/config` on ext4 blocked host Git (EPERM, exit 4) and a direct write from another container as UID 0 (EPERM). After `chattr -i` writes worked again. This protects one file. It does not protect the link, the ancestors or the path, and it also blocks the user's own config write. |
| H08 | run for one Windows Git, static for devcontainers | See below. |

An extra run with L3 active also ended with exit 0. It checked the real
change of commit IDs and the match of both views for an agent commit, a
commit inside the submodule and a commit in a linked worktree. The host
discarded a test edit with `git restore` and the agent saw an empty
diff. A plain `git push` with `push.autoSetupRemote` and an explicit
`git push -u` on two new branches reached the local bare remote, ran the
test pre-push, set an upstream the agent could read, kept the link and
left the agent denied. A second submodule initialized by the host had
its own top level. It had no protected mount yet.

### H08: Windows Git and devcontainers

Git `2.56.0.windows.4` over `\\wsl.localhost\Ubuntu-24.04`, with isolated
settings and a per-process `safe.directory`:

| Variant | `status` exit | read `remote.origin.url` exit |
|---|---|---|
| Ordinary repository | 0 | 0 |
| Only the commondir link | 0 | 0 |
| Only the config link | 128 | 1 |
| L3 in the main Git directory | 128 | 1 |

Git reported `fatal: unknown error occurred while reading the
configuration files`. Reading the target with `--file` worked. Reading
through the link failed. A write was not tried. **L3 is unsupported for
this Windows Git build over a UNC path.** This is evidence about one
build, not about Windows Git in general. A Windows UI with Git in WSL
does not use this path.

Both `.devcontainer/devcontainer.json` files mount the workspace as a
plain writable bind without the layout. That is the `alt` view measured
in A30. No standalone devcontainer and no IDE was started. `boxa code`
and `boxa cursor` attach to the existing Container (`attach_ide` in
`docker-run.sh`), which adds no second workspace mount. This was read in
the source, not run. The effective user of the IDE server and of its
Git, the survival of the mounts and how the IDE writes configuration
are unverified. An attach as root would not meet the requirement.

### Gitlinks in the host view

A separate test repository used the four Git options that the installed
T3 routing sets (`core.hooksPath`, `core.fsmonitor`, `protocol.ext.allow`,
`submodule.recurse`). The running application was not tested. Host
`status` and `diff` showed a file change in the nested repository and a
moved nested HEAD. With `diff.ignoreSubmodules=all` both unstaged states
disappeared. A staged gitlink change still showed in `status`, but
`diff --cached --name-only` with that option printed nothing.
`git ls-tree HEAD -- module` and `git ls-files --stage -- module` showed
two different IDs with mode 160000.

So the safe read of S01 and S03 hides a staged gitlink change. A change
view has to compare gitlinks in HEAD and the index itself, including
additions and removals, and mark the nested state as unchecked. S01 and
S03 prove only those `status` and `diff` cases. Arbitrary `commit`,
`restore`, `merge`, a GUI and work inside a new nested repository have
no safety evidence.

### Not covered by any run

- macOS, native Linux, `/mnt/c`, other engines.
- A live editor or IDE, a standalone Dev Container, Zed.
- Real SSH, a real GitLab, T3 buttons, MR creation.
- A Windows Git other than the one build above, and any write by it.
- The pin step for a new worktree or submodule as a product operation,
  deep submodule paths, already open files, restart.

## Owner decision (2026-12-21)

**Conditional go for developing L3.** The owner approved L3 as the basis
for further development of the protection of one shared Git (Q26). The
mode is not deployed. The approval enables nothing, changes no
installation and allows no migration. The remaining security and
compatibility gaps have to be closed before any release.

Further owner decisions that shape the follow-up issues:

- Q20: work and an occasional commit from graphical VS Code on Windows
  stay possible. Zed is to be examined. Direct Windows Git is neither
  given up nor confirmed as used.
- Q21: Boxa is public. Submodules and new gitlinks need function and
  safety. A missing `.gitmodules` at start is no proof of safety.
- Q22, Q25: agents create and clean up worktrees through Boxa without a
  confirmation per operation. Protection is automatic. Removal refuses a
  worktree with uncommitted changes and never deletes a branch.
- Q23, Q24: protection is the default for all Projects after
  compatibility is verified. The user may turn it off after one
  prominent warning. The choice is remembered and reversible. A defect
  of the protection is no consent. Existing behavior changes only after
  explanation and consent.

Recommendations of the host session, not decided: keep the opt-out on
the host outside the agent's reach, and start with WSL2 on ext4, host
Git in WSL and one managed Container per checkout. The scope of a
remembered opt-out is open. ADR 0040 carries the full split.
