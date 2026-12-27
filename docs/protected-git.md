# Protected Git inputs in a Shared checkout

> **Status: proposed, opt-in for a voluntary test Project.** This implements
> layout L3 of [ADR 0040](adr/0040-protected-changes-in-a-shared-checkout.md)
> (issues 04, 12, 13, 16 and 17). Nothing is on by default. The launcher protects a
> Project only when the host review policy names it with a `git-store`
> target, see [Turning it on for a Project](#turning-it-on-for-a-project).
> No real Project is converted. Real boxa Containers started this way ran on
> one WSL2 host only, with test Projects, see
> [Not covered](#not-covered-and-no-host-evidence). Converting a real checkout needs the owner's consent
> (ADR 0040, "Default, opt-out and migration").

The user and the agent share one checkout: the index, branches, commits,
merges and worktrees. Git on the host also runs things from that checkout:
hooks, filters, fsmonitor, credential helpers, signing programs and the
destinations of a push. Under L3 those inputs live in a **Protected store**
the Container can read but cannot change. The agent proposes a change with
`boxa-review git`, and you approve it on the host, in the browser or in a
terminal alone, as [docs/review.md](review.md) describes.

## What is protected, and how

`boxa review git-layout convert PROJECT` moves these entries into
`.git/boxa-protected/` and leaves relative links in their place:

- `config`, `config.worktree`, `hooks`, `commondir` (`.`), `remotes`, `branches`;
- the same six for every existing submodule gitdir under `.git/modules/`;
- a new `helpers/` directory for scripts that approved hooks or configuration
  call.

The Container then needs these mounts (`git-layout mounts` prints them as
`docker run` arguments):

| Mount | Why |
| --- | --- |
| `.git/boxa-protected` read-only | writes fail with `EROFS` |
| `.git`, `.git/modules` and every directory down to each submodule gitdir, and every directory from the Project down to each submodule work tree, each bound onto itself | a mount point cannot be renamed (`EBUSY`), so no protected path can be rebuilt under a renamed parent (issue 01: A27, A31-A35) |
| each submodule's `.git` pointer file read-only | it names the submodule's gitdir |

Outside the store the layout protects the links at the usual paths (pinned,
created fresh by `convert`), each submodule's `.git` pointer file (a
read-only mount; `convert` gives it a fresh inode with the same content), and
the self-bound directories, which cannot have a second name. Every protected
non-directory, in the store or not, has a link count of one, and `check`
and the pin verification report any that has more: a hard link made before
the conversion would otherwise keep a writable name for it. After the
conversion a new hard link to any of them fails with `EXDEV`, because each
is its own mount in the Container.

The Container root phase then pins every link with `open_tree` and
`move_mount` (`boxa-git-protection`, which runs `review.gitlayout pin
PROJECT`; the entrypoint calls it when the launcher set
`BOXA_GIT_PROTECTION=1`, and the tests call it from a privileged
`docker exec`). A pinned link cannot be removed, renamed or
replaced. `docker run -v` cannot express this pin. After pinning, the same
command checks the whole view against the mount table and fails with the
missing pieces, and with the content errors of the host check (an include or
a refused key in a stored configuration, a protected file or link with a
second name).
`gitlayout verify PROJECT` repeats that check as any user. A mount that a
later mount on a parent directory covers does not count, although the mount
table still lists it.

**The MCP broker's view** gets the same protection. The broker and the
service-isolated MCP servers run as `boxa-mcp` in their own mount namespace,
where the Project is mounted a second time with an idmap
([ADR 0014](adr/0014-container-mcp-broker-and-secret-isolation.md)). That
mount covers the read-only store. Without further mounts a server could write
the configuration, hooks, helpers and submodule pointers (measured, issue 16).
So `mcp-broker-namespace` runs `boxa-git-protection protect` after the idmapped
mount and before the broker starts: it makes the mounts of the table again
from the same plan, pins the links and verifies the view. A server's write
then fails with the same error as the agent's, and the work tree stays
writable. When a mount, a pin or the verification fails, the broker does not
start, no MCP server is available, and `docker logs` of the Container shows
the reason. The agent's Container keeps running with its own protection.
Where the filesystem has no idmap support, the broker keeps the view its
namespace was copied with. That view has the launcher's mounts and pins, and
it is verified the same way. A refused idmap can leave a plain bind over them;
then the mounts of the table are made again first. A Project without the opt-in gets none of this.

Plain host Git follows the links for reads and writes. `git config`,
`git remote add`, `git push -u` and DWIM tracking on the host write into the
store and keep the layout intact. The Container sees each change on the next
read.

The protection comes from the kernel, not from a hook, a wrapper or a
watcher. An agent that bypasses its tooling with `sh`, a subprocess or an
Inner container meets the same `EROFS` and `EBUSY` (issue 01: A24-A28).

## What the agent sees, and what to use instead

| Command in the Container | Result under L3 (measured, git 2.39.5) | Instead |
| --- | --- | --- |
| `git config`, `git remote add/set-url` | exit 128 or 255, `could not lock config file .git/config: Read-only file system` | `boxa-review git config ARGS` |
| editing `.git/hooks/*` | `Read-only file system` | `boxa-review git hook NAME --new FILE` |
| `git branch -u`, `git switch <remote-only branch>` | exit 1, `unable to write upstream branch configuration` | `boxa-review git set-upstream origin/BRANCH`, or `git switch -c B --no-track origin/B` |
| `git push -u`, a push with `push.autoSetupRemote` | **exit 0**: the push happens, the upstream is not written, Git prints the same error | `boxa-review git set-upstream origin/BRANCH` afterwards |
| `git submodule init` of a new submodule | refused like `git config` | ask the user to run it on the host |

Judge by the effect: `push -u` reports success although the tracking entry
was not written. `boxa-review git status` explains the protection in the
current view, lists these commands, and exits 1 when the view is not
protected. `.git/boxa-protected/README.txt` says the same for anyone who
looks at the links.

```
boxa-review git status
boxa-review git config [--worktree | --submodule NAME] [--note T] -- ARGS...
boxa-review git hook NAME --new FILE [--submodule NAME] [--note T]
boxa-review git helper NAME --new FILE [--note T]
boxa-review git set-upstream REMOTE/BRANCH [--branch B] [--wait SECONDS]
```

`config` applies `git config ARGS` to a private copy of the current protected
file and proposes the result. Use `--` before arguments that start with a
dash, for example `-- --unset remote.origin.fetch`. A refused proposal comes
back as `invalid` with a reason code and a `detail` text that explains it.

## Policy

One target per converted Project, as printed by `git-layout convert`:

```json
{
  "id": "git",
  "kind": "git-store",
  "path": "/home/me/Projekty/app/.git/boxa-protected",
  "effect": "Change the protected Git configuration, hooks or helpers",
  "scopes": ["project"],
  "operations": ["set-upstream"]
}
```

`path` must be exactly `<project key>/.git/boxa-protected`. A request names a
**member**: `config`, `config.worktree`, `hooks/<Git hook name>`,
`helpers/<name>`, or `modules/<submodule>/{config,config.worktree,hooks/<hook>}`
for a submodule recorded at conversion. Nothing else can be addressed. The
review page shows the member, the destination and what the host found: which
commands run on the host and which store helpers the version calls.

## Approved versions

An approval covers the exact bytes in host storage. The host checks every
version when it arrives and again just before it becomes active:

- **Configuration.** Refused: `include.*` and `includeIf.*` (the included
  file would not be part of the approval), `core.hooksPath` (Git would run
  hooks from outside the store), `core.worktree` (except a submodule's own
  value), `protocol.ext.allow` or `protocol.allow` set to `always`.
  Command-valued keys (fsmonitor, filters, diff and merge drivers, credential
  helpers, `gpg.*program`, `core.sshCommand`, editors, pagers, `!` aliases and
  others) may call programs found on `PATH`, absolute paths outside the
  Project and store helpers by absolute path. A relative path, a path into the
  Project, the work tree root or a tool that runs Project-defined commands
  (`make`, `npm`, `pre-commit` and similar) is refused.
- **Destinations, on the whole state.** Where host Git fetches from and
  publishes to may not be a repository in the Project or use `ext::` or
  `fd::`. The host checks this on the configuration Git will read after the
  change, not on the proposed file alone: the repository's `config` and
  `config.worktree` (the latter only when `extensions.worktreeConfig` makes
  Git read it) with the proposal in place, its legacy `remotes/` and
  `branches/` files, and the host user's system and global configuration
  with their includes, evaluated by Git for this repository (an
  `includeIf "gitdir:..."` counts). Git itself resolves that combination in
  a scratch repository: every remote's push URLs and fetch URLs after
  `insteadOf` and `pushInsteadOf`, submodule URLs, and every
  `branch.*.remote`, `branch.*.pushRemote` and `remote.pushDefault`. One of
  those that names no remote is a repository path to Git, relative to the
  work tree, so `evil.git` is checked as `./evil.git` (`.` is the repository
  itself). A proposal to one file is therefore checked against what the
  others hold, in both directions. A host include whose condition depends on
  the branch or on the configuration (`onbranch:`, `hasconfig:`) and that
  sets remotes, URLs, branches or submodules is refused as
  `conditional-config`: its effect cannot be checked. URLs are compared as
  Git opens them: a `file://` URL is percent-decoded, its host part dropped
  (`file://localhost/`, `file://x/`), repeated slashes collapsed and symlinks
  resolved. A local path with a `..` segment is refused: Git resolves a
  symlink before it steps up, and the Container could create that link
  after the approval. `git-layout check` reports a combination
  the host wrote itself as not protected.
- **Hooks and helpers.** The same path rules, applied to the text of the
  script, including its interpreter line. This scan is a heuristic. It
  refuses what it recognizes. The diff stays the review.
- **Complete versions.** A hook or configuration that calls a store helper is
  applied only when that helper is already approved and present. Approve the
  helper first. An edit to an approved helper is its own proposal and needs
  its own approval, even when no hook changes. Until then the old helper
  keeps running.
- New hooks and helpers are created with mode 0755, replacements keep their
  mode. Approval refuses to act when the layout on disk is not intact.

Existing hooks are moved unchanged at conversion: same bytes, same mode, and
they keep running as before. Boxa does not record them as approved. If one
calls a Project file, `git-layout check` names it as not protected until you
approve a version without that call.

## The one automatic operation: `set-upstream`

The agent has no general write to repository configuration. One operation is
applied without review because the host validates it completely:
`set-upstream REMOTE/BRANCH` writes `branch.<B>.remote` and `branch.<B>.merge`
when

- `REMOTE` is a remote of the approved configuration,
- the local branch and `refs/remotes/REMOTE/BRANCH` exist,
- the upstream branch has the same name as the local branch, and
- the publication destination of the branch does not change.

The destination is the remote a plain `git push` of that branch uses
(`branch.<B>.pushRemote`, `remote.pushDefault`, the tracked remote, `origin`)
and its push URLs as Git resolves them with `git remote get-url --push
--all`. That includes `url.<base>.insteadOf` and `pushInsteadOf` from every
configuration scope, the user's global one included. A tracking change that
would publish elsewhere is refused as `destination-changes` and needs a
reviewed proposal. Git evaluates an `includeIf "onbranch:..."` for the branch
that is checked out, not for the branch a later push runs from, so while any
such include is in effect the operation is refused as
`branch-conditional-config` and the tracking entry needs a reviewed
`boxa-review git config` proposal instead. The operation is recorded in
history and can be restored like an approved change.

## Turning it on for a Project

The opt-in is the `git-store` target of the Project in the host policy
(`~/.config/boxa/review/policy.json`). No Container can write that file. The
manifest in `.git/boxa-protected` is a file of the checkout, so it never turns
the protection on: a converted checkout without the target starts as before.
Without a policy file the launcher runs nothing for the protection at all.

At each start of a Project with the target, the launcher (`boxa`, T3
included) does this:

1. It stops the start with the reason, before anything starts, when the
   host is not WSL2 ("not verified on this platform yet": native Linux and
   macOS have no evidence), when the policy cannot be read, when the
   checkout has no complete Protected store, when the manifest was made for
   another path than the policy names, or when `git-layout check` reports an
   error. Removing the target from the policy starts the Project without the
   protection.
2. A new Container gets the mounts of `git-layout mounts` (without a second
   Project mount), the Project's outbox at `/run/boxa-review/outbox`,
   `BOXA_GIT_PROTECTION=1` and the label `boxa.git-protection=1`, by which
   the review server finds the protected Containers that run.
   `lib/protection.sh` is the one place that adds them
   (`review.launch.protection_mounts` decides them).
3. The entrypoint root phase runs `boxa-git-protection`, before the MCP
   broker starts and before the drop to `node`. A failed pin or verification
   stops the Container; the launcher shows the reason from its log. The MCP
   broker's namespace then repeats the step for its own view; a failure there
   stops only the broker.
4. After the start the launcher starts `boxa review serve` when none runs; see
   [When the server runs](review.md#when-the-server-runs). Then it runs the
   rebase check: on a terminal it prints the `!!! DANGER` block, without one
   (T3) it sends the danger notification, whose click opens the page of that
   server. It never blocks the start. Then it runs
   `boxa-review git status` as `node` and prints its first line. An image
   built before the protection has no `boxa-review`: the Container starts
   and the launcher reports that the protection is NOT in effect. A newer
   image whose view does not verify is not attached.
5. A stopped Container without these mounts is removed and created again
   ("Recreating container to add the Git protection mounts"). A running one
   is never stopped or recreated: the launcher refuses to attach to it (the
   shell, T3 and `boxa code`/`boxa cursor`) and names `boxa stop <project>`.

Processes the agent starts inside the Container share its view. A Job of
`boxa-job` is a child process there, so its `git config` fails with the same
`Read-only file system` (tested). After `git-layout revert`, or after removing
the target, remove the old Container with `boxa stop <project>`. A stopped
Container keeps its mounts and its marker, and for a `-v` mount Docker can
create a missing source as an empty directory owned by root (not measured
here).

## Protecting execution inputs is not reviewing commits

This layout decides what Git on the host **executes and where it
publishes**. It says nothing about what a commit contains. The agent still
writes every tracked file, `.gitattributes`, `.gitmodules`, scripts, build
files and test code, and it creates commits and branches. A plain host
`git push` publishes those commits as they are. An approved hook that checks
something before a push only helps if the check itself is approved and
complete. Review what you publish as you would review any contributor's
branch.

## Environments

`git-layout check` prints this table. The Container side detects its case
with `boxa-review git status`.

| Environment | Supported | Reason |
| --- | --- | --- |
| Git in WSL | yes | The host side of the layout. Host Git follows the links and keeps the layout (issue 01: P20, H02-H04, H06). |
| Git inside the attached Container | yes, when verified | Only a view with the mounts and pins is protected, which `boxa-review git status` checks. An editor attached to the Container shares its mount namespace. |
| A standalone Dev Container | no | It mounts the Project as a plain writable bind without the mounts and pins, so it can change every protected input (issue 01: A30, H08). Its `boxa-review git status` reports "NOT in effect". |
| Windows Git over a UNC path | no | Git for Windows 2.56.0 over `\\wsl.localhost` cannot read the configuration through the link (issue 01: H08), and Windows processes write the Project without the Container mounts. Use Git in WSL from the Windows editor instead. |
| Native Linux host, macOS | no | No evidence yet. No protection is claimed. |

Unsupported repository layouts are refused before anything changes: `.git` as
a file (a linked worktree or submodule checkout), a bare repository,
`core.worktree`, `core.hooksPath`, includes, existing linked worktrees, nested
submodules, symlinks in `hooks`, `remotes` or `branches` (a submodule's
included), and Projects on a Windows drive under `/mnt`.

## Conversion, revert and failure

Every file enters the store as a fresh copy with the same bytes and mode and
a link count of one. A hard link that the Container made to a file of `.git`
before the conversion therefore keeps the old file, which Git no longer
reads. A file is copied, then an atomic swap puts the link in its place, so
Git sees the file at every instant. A directory is copied file by file, the
original is renamed aside, the link takes its place, then the original is
renamed once more to a discard name and only then deleted, so a crash while
deleting it never leaves a partial original that `revert` would take for
the complete one. Each submodule's `.git` pointer is replaced by a fresh copy
with one atomic rename. Preflight checks every configuration file that enters the store,
submodule `config.worktree` included. After the swap `convert` runs the full
host `check` and rolls everything back when it reports an error; only then
is the layout recorded as complete. A manifest in the store records each
entry. A failure at any step rolls back what was done. A crash leaves the
manifest, and `revert` finishes from the state on disk; the tests kill the
conversion at each step of these phases and revert to the same tree. `revert` moves everything back and keeps what the
host added since. It refuses while approved helpers exist, because approved
hooks may call them. Stop the Container before converting or reverting.

`check` reports a broken layout as an error and claims no protection then:
a link replaced by a regular file, a `core.hooksPath` or include added on the
host, a missing store entry, a protected file or link with more than one
name (a hard link elsewhere would stay writable), an unfinished conversion.
It lists what the layout does not cover as "Not protected": linked
worktrees, submodules added after the conversion, hooks or helpers that call
Project files, and destinations that resolve into the Project.

## Verified against issue 01's matrix

`tests/test_review_gitcontainer.py` builds the layout with `convert` and
`mount_plan`, pins it from a privileged `docker exec`, and runs the attacks as
plain `sh` in the agent view, followed by an ordinary host Git command. All
are blocked before they take effect, and the protected entries stay
byte-identical: A01-A03, A05-A14, A17, A18, A27, A31 (also `.git/modules`
itself), A32, the inner-container user namespace (A28, A34), and new rows for
helpers (modify, rename, redirect by symlink), a new store entry,
`config.worktree`, a legacy `remotes/<name>` of an existing submodule (A14S)
and hard links from a writable name to a store file (L01) or to a
submodule pointer (L02), both refused with `EXDEV` because each is its own
mount. The same attacks in a view without the layout take effect, so the
test detects a failure. In mutation runs, removing the pins or the
ancestor binds made the matrix fail. Shared state holds in that view: staging, commits both ways
with the agent's own committer identity, merge, rebase, stash, worktree add,
a second `docker exec` session as an attached editor would use, the agent's
own push to the bare fixture, a host config write and an ordinary host push
that runs the approved hook and helper.

## Rebase state: reported, not blocked

The agent can write `.git/rebase-merge/git-rebase-todo`. Host Git runs every
`exec` (or `x`) line of that file on `git rebase --continue` and on
`git rebase --skip`. The agent can also name a merge strategy in
`.git/rebase-merge/strategy` or `.git/sequencer/opts`; the next pick that
needs a real merge then runs the program `git-merge-NAME`. A name with a `/`
is a path below the top of the work tree, so the program can be one the
agent wrote. The layout does not stop either. Host Git was 2.47.3.
"L3" means the agent wrote from the pinned view (Git 2.39.5) and the test
suite repeats the case. "Plain" means a run on an unconverted repository,
where the write is an ordinary file write that L3 does not restrict.

| Case | Agent writes | Host runs a program | Measured |
| ---- | ------------ | ------------------- | -------- |
| R1 | A complete `rebase-merge` directory while no rebase runs | yes, the line on `--continue` | L3 |
| R2 | One line appended to a rebase the host started and that stopped on `edit` | yes, the line on `--continue` | L3 |
| R3 | The same, then the host runs `git rebase --skip` | yes, the line | plain |
| R4 | One line appended to a host rebase that stopped on a conflict | yes, the line, after the host resolves and continues | plain |
| R5 | A line in the to-do, then the host runs `status`, `commit`, `log`, `diff` | no | plain |
| R6 | A line in the to-do, then the host runs `git rebase --abort` | no | plain, and the suite |
| R7 | An `exec` line in `.git/sequencer/todo` during a host cherry-pick | no, Git refuses the to-do | plain |
| R8 | `rebase-merge/strategy` naming `NAME` during a host rebase (stopped on a conflict or on `break`), a program `git-merge-NAME` on the host `PATH` | yes, `git-merge-NAME` on `--continue` and `--skip`, also for a `merge` line of the to-do | plain, and the suite |
| R9 | `rebase-merge/strategy` naming `x/run` and the program `git-merge-x/run` in the work tree | yes, the agent's program, also when the host runs `--continue` from a subdirectory | L3 |
| R10 | `options.strategy` in `sequencer/opts` during a host cherry-pick stopped on a conflict | yes, `git-merge-NAME` on `--continue` and `--skip`, with a `/` the agent's program | plain, and the suite |
| R11 | R8 or R10, then `status`, `commit`, `log`, `diff`, `git rebase --abort` or `git cherry-pick --abort` | no | plain, and the suite |
| R12 | `options.strategy` in `sequencer/opts` during a host revert | no, a revert always merges with Git's own code | plain |
| R13 | A strategy Git carries out itself (`ort`, `recursive`, `resolve`, `octopus`, `ours`, `subtree`) | only Git's own code or programs from its exec path, which comes before `PATH`: a `git-merge-resolve` on `PATH` did not run | plain (`resolve`), and the suite |
| R14 | `gpg_sign_opt` in `rebase-merge` or `rebase-apply`, `options.gpg-sign` in `sequencer/opts` | the host's own signing program (`gpg.program`, by default `gpg`), with the key the agent named as one argument; never a program the agent chose | plain |
| R15 | `rebase-apply` of a host `git rebase --apply` or `git am` stopped on a conflict: `strategy`, `gpg_sign_opt` with any text, `author-script` with `$(...)` (also in `rebase-merge`) | no program but the signer of R14. `rebase --continue` passes `gpg_sign_opt` to `git am` as one argument; no option of `git am` runs a program. A shell expression in `author-script` is refused, not run | plain |
| R16 | Bisect state: `BISECT_RUN`, `BISECT_LOG` with a `git bisect run` line, `BISECT_NAMES` with options, `BISECT_START` with an option; then `git bisect good`, `bad`, `next`, `run`, `log`, `visualize`, `replay` of the log, `reset` | no. `git bisect run` takes its command from its own arguments and only writes `BISECT_RUN`; `replay` refuses a `run` line; `visualize` puts `--` before the names; `reset` passes `BISECT_START` to `git checkout` as one argument | plain |
| R17 | `MERGE_HEAD`, `MERGE_MSG` with an `exec` line, `MERGE_MODE`, `MERGE_AUTOSTASH`, then `git merge --continue` or `--abort` | no program but the host's editor and `git maintenance`, as for any commit; `--abort` applies the stash the agent named, which is content, not a program | plain |

R1–R7 come from issue 12, R8–R17 from issue 15. Host test 12 repeated the
suite cases of R1–R7 with host Git 2.43.0 on WSL2, host test 15 did the same
for R8–R10 and R14. The results are the same.

Why the layout cannot block it:

- The agent rebases and cherry-picks in the same checkout, so the state
  directories must stay writable for it.
- A private `rebase-merge` per Container needs a mount point that also
  exists on the host. An empty `.git/rebase-merge` on the host already
  makes `git status` report a rebase and makes `git rebase` refuse to
  start (measured).
- Git has no hook before `rebase --continue` and no setting that turns
  `exec` or a merge strategy off.

What Boxa does instead. Because nothing blocks the line or the strategy,
the report is made hard to miss:

- `boxa review git-layout check PROJECT` prints a `!!! DANGER` block before
  everything else, in bold red on a terminal. It says that a program would
  run, that Boxa could not block it and that nothing has run yet. It lists
  every program line of the to-do and every merge strategy that Git does
  not carry out itself (R8–R10; the program name and whether it comes from
  `PATH` or from the work tree) for `.git`, each submodule gitdir and each
  linked worktree, then the ways out:
  `boxa review show`, `remove`, `abort` and `keep`
  ([below](#resolving-the-state-before-anybody-continues-it)) and Git's own
  `git rebase --edit-todo`, `git rebase --abort` and
  `git cherry-pick --abort`. The last line of the output repeats the
  warning and the command exits with 3. Every program line and name is
  printed in full, one per row, with control characters replaced. Past 500
  lines or 4000 characters in a line the report says that the list is
  incomplete. A to-do, strategy file or `sequencer/opts` that is a symlink
  or sits behind one is reported as unreadable, an `opts` that is not
  valid configuration as unknown. In the result of `gitlayout.check` these
  findings have their own key, `danger`, apart from `unprotected`.
- `boxa review serve` looks at every Project in the policy once per second
  and sends one notification titled "DANGER: do NOT continue the rebase
  yet" (or "DANGER: do NOT continue cherry-pick") when such lines or
  strategies appear or change. Its first line is the terminal command
  `boxa review show`, then it names the Project and the count and
  says whether the Git guard is installed. It never shows the lines or names,
  because the agent writes them. It has a red warning icon (Windows toast;
  `notify-send -u critical` on Linux). A click opens
  [the page of that state](#resolving-the-state-before-anybody-continues-it).
  A Git command that waits has
  [its own notification](#deciding-without-the-terminal-of-the-command).
  The server also logs the event, also with `--no-notify`.
- At each start of a protected Container the launcher runs the same check:
  the `!!! DANGER` block on a terminal, the same notification without one
  (T3), unless the server has sent it already. It is silent about a state you
  keep. The Container starts anyway.

A signing request (R14) is not reported. It runs only the host's own
signer, and `commit.gpgSign` writes it into every rebase, so a warning
would fire on every rebase of a user who signs.

- With [the Git guard](#the-git-guard) installed, plain `git rebase` and
  `git cherry-pick --continue` or `--skip` pause the Containers, show what
  would run and ask first: on the terminal, or from an editor in the browser
  and with `boxa review show`. The block, the notification and the start
  warning say whether it is installed.

What stays with you without the guard: before `git rebase --continue` or
`--skip`, or `git cherry-pick --continue` or `--skip`, on the host, run the
check or read the to-do (`git rebase --edit-todo`) and the strategy yourself.
`git status` shows only the next two commands and no strategy.

The notification can come too late or not at all. The server polls. A line
written less than a second before you continue runs first. If the rebase
then finishes, the to-do is gone and no notification follows. A line that
waits in the to-do for more than a second is reported. Without a running
`boxa review serve` there is no notification; the launcher starts it with
the first protected Container and the next launcher run, or opening a
Project in T3, starts it again after a crash or a WSL restart.

### Resolving the state before anybody continues it

The DANGER notification opens a page for the state (issue 20). It needs no
waiting Git command and no guard. One state is one operation (rebase or
cherry-pick) in one gitdir: the Project's, a submodule's or a linked
worktree's. The page shows the operation, the Project, every program line and
strategy with its file, what Abort would lose, and the commits already made.
`boxa review` does the same with a terminal alone:

```
boxa review list             has a line for every such state
boxa review show 1a2b3c4d    everything the page shows; without the ID the one
                             thing that waits, or the list
boxa review remove 1a2b3c4d  shows it, asks for `yes`, then acts
boxa review abort 1a2b3c4d
boxa review keep 1a2b3c4d
```

| You choose | Result |
| --- | --- |
| Remove | The `exec` lines go out of the to-do and a strategy that is not Git's own out of `rebase-merge/strategy` or `sequencer/opts`. Every other byte of the to-do stays, also comments, and the file keeps its mode and owner. The operation stays in progress and Git can go on with it. |
| Abort | `git rebase --abort` or `git cherry-pick --abort`. It runs none of the programs (R6, R11). |
| Keep | Nothing changes. This state is not announced again until anything in it changes. |

Continuing is not one of them: that is a Git command, and the guard asks then.

- **What a decision binds.** The [comparison](#deciding-without-the-terminal-of-the-command)
  of a waiting command, and what Abort would lose. When either differs from
  what was shown, nothing changes and the page shows the new state.
- **The pause.** Remove and Abort pause every running Container that can write
  the Project, as the guard does, then compare, act, look again and release.
  A process of its own does this, and another one unpauses. So killing the
  server, the terminal or either of them leaves nothing paused. When all are
  killed at once, the review server unpauses within 30 seconds by the guard's
  record, or the next guarded command does.
- **Docker does not answer.** The first answer changes nothing and says that no
  Container can be paused. You can then do it without the pause. That is a
  second question of its own. A Container that is not running is not looked
  at: it cannot write.
- **A Git command that works there.** Boxa changes nothing while a Git process
  of yours runs in the Project, except commands that cannot change the state
  (`status`, `log`, `fetch` and the like), or while
  `index.lock` or `HEAD.lock` exists. A guarded command and such a decision
  exclude each other. A guarded command that only waits for you does not
  count: after Remove or Abort its request ends as changed.
- **What Abort loses** comes from the state, so a planted state can name any
  starting point. Read it before you abort. It lists the commits that would be
  in no branch and no tag (at most 50), and says that uncommitted changes in
  tracked files are lost. The decision binds all of them, also those that are
  not listed, and where the branch stands.
- **Where Abort is not offered.** Git reads its configuration and hooks where
  it runs. In a linked worktree, a submodule that is not converted, or a
  Project whose protection is not intact, a Container can write those or the
  pointers to them, so Boxa runs no Git there. Remove still works.
- **After Remove** a strategy's options stay in `strategy_opts` or
  `strategy-option`. Git gives them to its own strategy and passes over those
  it does not know (measured with 2.47.3 and 2.43.0). When no command is left
  and none ran yet, the to-do gets a `noop`, because Git refuses an empty one.
- **A state that cannot be read** (a link, a pipe, a to-do over 4 MiB, an
  `opts` that is not configuration) is shown as such and nothing is offered. A list
  of more than 500 lines can be removed but not kept.
- **Keep** is stored in the review state directory, outside every Container.
  It holds after a restart. A staged file or a new commit is a change too, so
  each step of an agent's own `rebase --exec` that is still running announces
  again. When the state ends and the same one appears later, it is announced
  again: it is a new operation.

**One state, one notification.** The server and the launcher use one record,
whoever finds the state first. A notification that could not be sent is tried
again after a minute. Three or more states at once give one summary. When the
server restarts, the notification is replaced without a new alert, so its click
works again. When the link was used and no browser session is left, the new
notification pops up. What happens to old notifications is in
[review.md](review.md#old-notifications).

Still unverified: `git bisect visualize` with `gitk` (not installed where
this was measured; Git passes the names after `--`, as to `git log`).
R12, R13 and R15–R17 ran nothing with 2.47.3 and were not repeated with host
Git 2.43.0.

## The Git guard

`boxa review git-guard install` puts a small wrapper in front of the host's
Git (issues 17 and 18). You keep typing plain `git`. It is a host measure against
R1-R4 and R8-R10; the kernel protection above does not depend on it.

```
boxa review git-guard install    show what is installed, ask, one sudo
boxa review git-guard status     installed, current, first in PATH?
boxa review git-guard remove     ask, one sudo
```

It is the elective provisioning step `git-guard`
([ADR 0017](adr/0017-shared-host-provisioning-registry-and-doctor.md)):
`boxa doctor` reports it as missing while the policy protects a Project,
`boxa doctor --fix git-guard` runs the same installation, and nothing changes
without your "y". `boxa update` says when the installed copy is older than
Boxa. A review server from before an update does not know waiting commands;
it ends with the last protected Container. After installing or removing it, run `hash -r` in open shells and
restart editors: both remember where Git was.

**What it does.** Every command but a few becomes `/usr/bin/git` in the same
process. In a Project with a `git-store` target:

| Command | What happens |
| --- | --- |
| `rebase` or `cherry-pick` with `--continue` or `--skip` | The Containers are paused, then the state is read. When it runs nothing, Git runs without a question. Otherwise every line and strategy is shown in full. On a terminal you type `yes`; any other answer runs nothing. Without a terminal, as in an editor, the command [waits for your decision](#deciding-without-the-terminal-of-the-command). A state that cannot be shown in full: nothing runs, exit code 1. |
| `git rebase -i`, `--exec` and every other form that is not [plain](#a-plain-rebase), `git pull` with an interactive rebase | The Containers are paused while Git runs, see [the table below](#a-rebase-that-is-still-running). No question. |
| A [plain](#a-plain-rebase) `git rebase`, `git rebase --abort`, `--quit`, `--edit-todo`, and everything else | The real Git. |

It resolves the spellings Git accepts: `-C`, `-c`, `--git-dir`, `GIT_DIR`,
subdirectories, linked worktrees (also outside the Project), submodules,
shortened options (`--cont`), aliases, also of aliases, `submodule foreach`
and `help.autocorrect`. A shell alias (`!...`) that mentions `rebase`,
`cherry-pick` or an alias that reaches one is treated as `--continue`,
because its text cannot be decided. It can also go to another directory, so
in a protected Project such an alias, and `submodule foreach`, pauses the
Containers of **every** protected Project and reads the state of all of them.

For `git pull` the last `--rebase` or `--no-rebase` on the command line
decides, then the configuration. An interactive `branch.<name>.rebase` counts
for every branch, because the Container can change `HEAD`.

**The pause.** `docker pause` freezes every running Container that has a
writable bind mount of the Project, of a part of it or of a directory above
it: the agent, its Jobs, MCP servers and Inner containers. It happens before
the state is read and lasts until Git ends, so nothing they write in between
reaches Git. While you think about the question, or edit a commit message,
they stand still:

- A Job neither fails nor moves on. The clock does go on, so a timeout inside
  the Container can expire on resume and a network peer can drop a connection.
- `docker exec`, a shell and an editor attached to that Container hang or are
  refused. If your commit message editor is a VS Code window attached to the
  same Container, it cannot answer. Use one on the host.
- A Container you paused yourself stays paused, also when you do it in the
  same moment: when the engine refuses the guard's own pause, the pause is not
  the guard's. The guard says which Containers stay paused.
- Ctrl-Z stops Git and leaves the Containers paused until `fg`.

**Unpausing.** A separate process (the keeper) pauses and unpauses. It covers
success, a conflict, "no", Ctrl-C, SIGTERM, SIGHUP and a crash or `SIGKILL`
of the wrapper. When the wrapper is killed while its Git still runs, the
keeper waits for that Git first. If both are killed at once (`wsl --shutdown`,
the out-of-memory killer), nothing is left to unpause: the Container stays
paused. The record in `~/.local/state/boxa/git-guard/` then lets the next
guarded command take over and unpause it, `boxa doctor` names it, and
`docker unpause <container>` works at any time. The record is written just
before the pause, so a kill in between cannot leave a paused Container without
one. The price: a pause of your own, made after both were killed and before
`boxa doctor` or a guarded command dropped the record (doctor does so after a
minute), is taken for the guard's and released.

**When Docker does not answer** nothing can be paused and it is unknown
whether a Container runs. The guard says so and asks. Without a terminal the
request says it and can be agreed to, also when the state runs no program. A
command that starts an interactive rebase is refused without a terminal then.
The page works without Docker: the review server runs on the host. A pause that
fails for a Container that does run always refuses.

### Deciding without the terminal of the command

You press Continue in VS Code. The state would run a program, and the Git that
VS Code started has no terminal. The guard then writes down what it found,
releases the Containers and waits until you decide, also the next day
(issue 18). You decide
in one of two complete ways:

- **In the browser.** `boxa review serve` sends a notification. Its click opens
  a page with the command, every program line and strategy in full, and the
  commits the rebase has made so far with their changes. The buttons are
  Agree, Reject and Abort. When no review server runs, the guard starts one as
  the launcher does; it ends when nothing needs it. When it cannot, the
  message says why.
- **In a terminal**, for example over SSH, without a browser, a notification
  program or a review server:

  ```
  boxa review list             proposals and waiting Git commands
  boxa review show 1a2b3c4d    everything the page shows; without the ID the one
                               thing that waits, or the list
  boxa review agree 1a2b3c4d   shows it, asks for `yes`, then Git goes on
  boxa review reject 1a2b3c4d
  boxa review abort 1a2b3c4d
  ```

  The three decisions ask on the terminal. Without one they decide nothing.
  `agree` lets this command run programs. A proposal that changes a protected
  file has a word of its own, `boxa review approve`, see
  [review.md](review.md#in-a-terminal-alone).

The command that waits prints the exact `boxa review show` line at once, and
the program lines below it. It prints them on **standard output**. Standard
error stays empty until there is an outcome and begins with it (issue 22),
because an editor reads the output only at the end and shows one line of
standard error in its dialog: "boxa: rejected, nothing was run. The rebase is
still in progress." VS Code takes the first line, or the last one when there
was standard output as well (read in the code of 1.117), so after Reject,
Abort and an interrupt that line is the only one. What Git says during a
successful Abort goes to standard output, and after a failed one below the
outcome. After Agree standard error is Git's own.

The price: `git rebase --continue >/dev/null` without a terminal hides how to
decide. The notification and `boxa review list` still say it. When an agreed
command fails, VS Code shows the last line of Git's error, not the first.

Without a terminal the guard says nothing about the pause of a command that
needs no decision, so its output is Git's own.

| You choose, or what happens | Result |
| --- | --- |
| Agree | The Containers are paused, the state is read again and compared. Equal: Git runs in the waiting command, with its environment, editor and output, and its exit code is Git's. |
| The state is not the one shown | Nothing runs. The request ends and a new one shows the new state. After five changes in a row, each within a minute, the command gives up. |
| Reject | Nothing runs, the rebase stays in progress, exit code 1. |
| Abort | `git rebase --abort` or `git cherry-pick --abort` in the waiting command, under the same pause and after the same comparison. It runs none of the programs (R6, R11). Exit code 1, because the command you started did not run. A shell alias offers no Abort: Boxa cannot tell what to abort. |
| The command is killed or interrupted, the program that started it ends or closes its pipes, the machine restarts, the rebase is gone | The request ends and nothing runs. The rebase stays as it is; press Continue again to ask again. |

A request has one outcome. The second of two windows, or of a browser and a
terminal, is told that the request has ended and that its decision did nothing;
so is a decision on any other ended request.

**The comparison** covers, for the gitdir of the command (for a shell alias
every gitdir of the protected Projects):

- every file and directory below `rebase-merge`, `rebase-apply` and
  `sequencer`: the to-do, `done`, strategy and options, amend and message
  files, `stopped-sha`, the author script, the autostash, update-refs and
  whatever else lies there, known or not. A link or a device in there refuses;
- `HEAD`, `MERGE_HEAD`, `MERGE_MSG`, `MERGE_MODE`, `MERGE_RR`,
  `MERGE_AUTOSTASH`, `SQUASH_MSG`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`,
  `REBASE_HEAD` and `AUTO_MERGE`;
- the commit of `HEAD`, the refs below `refs/rewritten`, and the staged content
  with its flags, from the index the command uses (`GIT_INDEX_FILE` counts).
  The bytes of the index do not count, because `git status`
  rewrites its time stamps.

It does **not** cover the programs themselves. A line `./build.sh` or a merge
program in the work tree is a file the Container can still change until the
pause. You agree to run it, not to a version of it. The same holds for a commit
that a to-do line names by a branch.

**Where the request lives.** The waiting guard and the review server or
`boxa review` meet in `~/.local/state/boxa/git-guard/requests/` (0700, files
yours), next to the guard's records. There is no socket and no port, and no
Container mount reaches it: the installation, `boxa doctor` and every request
check that. The request also checks the bind mounts of the Containers that run
at that moment, before it is filed and again after Agree.
The request is written once. A decision is one word in a file that can be
created only once. The guard reads that word and nothing else: the command it
runs is its own command line, and it makes the comparison itself. It holds a
lock for as long as it lives, so the kernel ends the request of a killed
command. Requests are deleted after a day.

The page has the session rules of every
[review page](review.md#the-browser-session), so a program that reaches host
loopback gets no content and no decision. The link in the notification
starts a session by itself, once, and only as long as the command waits.
Otherwise the click could end in "run `boxa review open` in a terminal".

**What it trusts.** The wrapper, its Python modules and its configuration
(path of the real Git, Docker command and endpoint, your home, the paths of
the policy, the Project registry, the review inbox and state, and the Boxa
scripts that start the review server) are root-owned files in `/usr/local/bin/git` and
`/usr/local/lib/boxa-git-guard/`. It starts `/bin/bash -p` (through
`/usr/bin/env -S`, see below) and Python with `-I -S`, which ignore `BASH_ENV`, `PYTHONPATH` and packages
of the user. That Python is `/usr/bin/python3` when it is 3.9 or newer. The installation asks it, not
the first `python3` in `PATH`, and names its path, its version and what it lacks
when it does not fit. It then offers a copy of [Boxa's own Python](host-python.md)
in `/usr/local/lib/boxa-git-guard/python/`, in the same `sudo`: root checks the
SHA-256 of the archive after you cannot change it any more. Every file of that
copy belongs to root, and `boxa doctor` checks it. A Python in your home, also
one from `uv`, never runs the guard. `PATH`, `HOME`, `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG` and
`BOXA_REVIEW_*` and `XDG_*` of the caller do not influence it; they reach the
real Git only. One exception decides nothing: a review server that the guard
starts gets `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY`, `XDG_RUNTIME_DIR`,
`DBUS_SESSION_BUS_ADDRESS` and `WSL_INTEROP`, so that its notification finds
your desktop. The three Docker variables and the paths above are recorded
when you install, and `boxa doctor` says when your shell has others. Two inputs are yours and
not root's: the review policy, and Docker's own configuration in `~/.docker`
or the recorded `DOCKER_CONFIG`.
No Container can write them: the launcher's writable host mounts are the
Project, `~/.claude`, `~/.codex`, `~/.clipboard-images`, the Project's review
outbox, its SSH agent socket directory and `/var/log/boxa/allow-for` (a test
compares this list with `docker-run.sh`). The exception is a Project that
contains one of them, or a link on the way to one, or the socket of the
Docker engine. The installation and every guarded command refuse then, and
`boxa doctor` reports it. The same holds for the sources: the installation refuses to run
from a Boxa checkout that a Container can write, and root writes exactly the
bytes that were read before the question.

Which aliases exist is only known to Git, and it reads them from its
configuration, which is protected in the Shared checkout.

**A locale that is not installed.** VS Code sets `LC_ALL=en_US.UTF-8`. When
that locale is missing, bash prints a warning before it runs the first line of
a script, also when it is started as `sh`. So the first line of the wrapper
starts bash through `/usr/bin/env -S` with `LC_ALL=C`, and the wrapper puts the
caller's value back at once. Git gets every `LC_*` and `LANG` as they were, also
an empty `LC_ALL`. This needs coreutils 8.30 or newer; the installation tries
the line and refuses when it does not work. The name `_BOXA_GG_LC_ALL` is the
wrapper's: a value of the caller is not used and does not reach Git.

**Cost** (Git 2.47.3, this Container, `git status` in a small repository):
1000 calls took 2.2 s with the real Git and 4.0-4.1 s through the wrapper
(3.5-3.6 s before `env` was added), so 1.8 ms per call and no additional
process. One spelling cannot be
decided without a process: an alias or an external command (`git lfs`) inside
a protected Project costs one `git config`, about 4 ms. `rebase`,
`cherry-pick` and `pull` there start Python, about 70 ms; a plain rebase, whose
settings are read as well, 80-95 ms. Outside a
protected Project none of this happens.

**What stays outside:**

- A caller that runs the real Git by its full path (`/usr/bin/git`), and a
  script or tool with its own Git. Programs that Git itself starts see Git's
  own directory first in `PATH`.
- A shell or editor whose `PATH` does not have `/usr/local/bin` before the
  real Git, or an editor configured with another Git. `boxa doctor` checks
  the `PATH` it was started with, nothing else.
- A shell alias or `submodule foreach` that you start **outside** every
  protected Project and that goes into one (`!cd ~/app && git rebase
  --continue`). To see it, the guard would have to ask Git for its aliases in
  every directory on this host. Git runs the `git` in such a text through its
  own directory, so the guard does not see that either.
- Inside a protected Project, a shell alias that reaches a rebase through a
  script or through an alias that only the other repository defines, and one
  that goes into a repository nested in a Project: the Containers are paused,
  but that repository's state is not read.
- A process or a loader setting (`LD_PRELOAD`) of an agent that runs on the
  host itself. It has your rights, and only root is out of its reach. It can
  also decide a request.
- Another user, and a policy opened to others: only your policy counts.
- A Container that is started or unpaused by hand while Git runs, and one
  that reaches the Project through a named volume instead of a bind mount.
- Native Linux and macOS: no evidence, and the installation refuses there.

### A rebase that is still running

Git writes the to-do when a rebase starts and mostly works from memory. It
reads the file again after the to-do editor, after a commit whose message
was edited and after an `exec` line. `tests/running-rebase.sh` lets another
process append an `exec` line while Git waits at such a point, or during a
pick, or without a break for 60 picks. The rows are the same for Git 2.47.3,
2.39.5 and host Git 2.43.0.

| Command | Write | When it is written |
| --- | --- | --- |
| `rebase` | ignored | during a pick |
| `rebase --autostash` | ignored | during a pick |
| `rebase --no-autostash` | ignored | during a pick |
| `rebase, the branch's own upstream` | ignored | during a pick |
| `rebase UPSTREAM BRANCH` | ignored | during a pick |
| `rebase --onto NEW UPSTREAM BRANCH` | ignored | during a pick |
| `rebase with rebase.autoStash=true` | ignored | during a pick |
| `rebase with the rebase settings off` | ignored | during a pick |
| `rebase, planted before it starts` | ignored | a whole state before Git starts, which then refuses |
| `rebase, planted after its first check` | ignored | a whole state in the `pre-rebase` hook |
| `rebase --autostash, planted after its first check` | ignored | a whole state in the `pre-rebase` hook |
| `rebase --apply` | no-state | there is no to-do |
| `rebase --rebase-merges` | ignored | during a pick |
| `rebase -i, while the list is open` | picked-up | in the to-do editor, which then saves nothing |
| `rebase -i, the editor saves its own list` | ignored | in the to-do editor, which then overwrites it |
| `rebase -i, picks only, during a pick` | ignored | during a pick |
| `rebase -i, reword` | picked-up | in the message editor |
| `rebase -i, squash` | picked-up | in the message editor |
| `rebase -i --autosquash, fixup` | ignored | during a pick |
| `rebase -i --rebase-merges, merge -c` | picked-up | in the message editor |
| `rebase --exec` | picked-up | while the command runs |
| `rebase --exec --autostash` | picked-up | while the command runs |
| `pull --rebase` | ignored | during a pick |
| `pull --rebase --autostash` | ignored | during a pick |
| `pull with pull.rebase=true` | ignored | during a pick |
| `pull --rebase=interactive` | picked-up | in the to-do editor |
| `cherry-pick A B` | ignored | during a pick |
| `cherry-pick -e A B` | ignored | in the message editor |
| `rebase, spinning` | ignored | without a break |
| `rebase --autostash, spinning` | ignored | without a break |
| `pull --rebase --autostash, spinning` | ignored | without a break |

A strategy written into the state of a running command was never used.

<a id="a-plain-rebase"></a>**A plain rebase passes** (issue 18). A `git rebase`
that starts one is the real Git, without a pause, a question or Docker, when

- its arguments are at most `--autostash` or `--no-autostash`, `--onto X` or
  `--onto=X`, an upstream and a branch, and
- the configuration has no `rebase.*` setting except `rebase.autoStash`,
  `rebase.backend=merge`, and `rebase.autoSquash`, `rebase.updateRefs`,
  `rebase.rebaseMerges` and `rebase.stat` set to off, and
- no `includeIf "onbranch:..."` exists: the Container can change `HEAD`, and
  with it the settings.

Each form has a row above that says `ignored`. It is a list of allowed forms:
`-i`, `--exec`, any other option, a shortened or combined one (`--autost`,
`-qi`), `-` and `--root` pause the Containers while Git runs, without a
question. So does `--autosquash` or `rebase.autoSquash=true`: with Git 2.47.3
a `squash!` commit then opens the message editor in a rebase that is not
interactive, and Git ran a line written meanwhile. `rebase --apply` writes no
to-do and was not measured further, so it pauses too.

State the Container plants before such a rebase does not get in. Git refuses to
start when `rebase-merge` or `rebase-apply` exists. When the directory appears
right after that check, Git writes its own to-do over the planted one and uses
the strategy from its memory. When a plain rebase stops on a conflict,
`git rebase --continue` is guarded, and what was planted is shown then.

`git pull` with an interactive rebase pauses, a plain `git pull --rebase` does
not.

## Not covered, and no host evidence

- **One host run, WSL2 only.** On 2026-12-22 the suite passed on the host
  engine (Docker Desktop 29.10.1, ext4, non-root agent, 76 tests), and plain
  host Git 2.43.0 worked through the links with a real global configuration,
  including an ordinary push. Windows Git over a UNC path was not run, Git
  for Windows was not installed. The other results come from this
  Container's rootless inner engine on overlayfs.
- **Linked worktrees and new submodules** stay unprotected until a host step
  pins them (issue 11). New nested repositories and gitlinks are not
  protected by the filesystem (issue 01: A19, S02).
- **Rebase state.** Reported, not blocked by the layout. See
  [Rebase state](#rebase-state-reported-not-blocked). The page of a state had
  one host run on WSL2, 2026-12-25: Remove, Abort and Keep from the real
  notification, with a real `docker pause`. On the host, the
  optional [Git guard](#the-git-guard) asks before a program runs.
- **The Git guard on a host.** One host run on WSL2, 2026-12-25 (Docker
  Desktop 29.10.1, Git 2.43.0): installed with the real `sudo`, a real
  `docker pause`, VS Code without the locale it asks for, and decisions from the notification and from a
  terminal. Not run: Docker Desktop switched off while a request waits.
- **Content, not execution.** `objects/info/alternates`, `.gitmodules` URLs
  and every tracked file (issue 01: A23).
- **Dependencies the scan cannot see.** A hook may call a host program that
  reads Project files on its own. The review shows the hook; the scan is a
  heuristic.
- **Container root and other views** defeat any layout (issue 01: A29, A30).
- **MCP servers and the launcher in a real Container.** One host run on WSL2,
  2026-12-25: the built image, the launcher with and without a terminal, the
  entrypoint with the rootful engine and a non-root agent, a Job, and a real
  MCP server whose writes to the Git store were refused. A changed WSL
  automount root and a real `wsl --shutdown` were not run.
- An IDE attached to a real Container and its effective user, Zed, Windows
  Git writes, a real GitLab, T3 publication and macOS were not exercised.
