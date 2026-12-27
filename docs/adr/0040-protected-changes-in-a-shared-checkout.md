# ADR 0040 — Review protected changes while sharing a Git checkout

- **Status:** proposed. The owner approved layout L3 as the direction
  for developing shared Git protection on 2026-12-21. Nothing is enabled.
- **Date:** 2026-12-21
- **Related:** ADR 0002, 0003, 0004, 0009, 0010, 0017, 0025, 0028, 0031, 0035, 0036, 0037, 0039

## Context

The user and the agent work in one checkout. They need a common index,
branch and history, local merges, the user's ordinary `git push` in the same
directory and GitLab publishing from T3 Lab. Login refresh and session
continuity depend on shared state. A Container that can change what starts
automatically on the host can use the host user's authority without ever
receiving their SSH key.

[Git warns against an untrusted Git directory](https://git-scm.com/docs/git#_security).
Disabling hooks leaves other paths, including filters, helpers and local
configuration. A notification after a write arrives too late. A second
repository would change staging, worktrees, branch selection and publication.

## Proposed decision

Protect every Project by default once compatibility is proven. The
protection works without T3. Keep the **Shared checkout**. A Container
may propose protected changes. Only a separate host decision may activate
them. The host owns the policy, snapshots, decision history and authority
to apply changes. A user who approves a design, updates Boxa or clicks a
notification grants no such authority. Prove these boundaries before any
release. [Decisions and open points](#decisions-and-open-points) separates
what the owner decided from recommendations and from unverified parts.

### Git and execution

Preserve edits, staging, local commits, merges, rebases, worktrees and the
agent's existing Developer identity and push guard. Keep the user's
privileged identity on the host. A **Protected change** includes creating,
replacing, redirecting or removing host execution inputs and Git destinations.
Block direct writes before they take effect. Give agents a Boxa command
to submit a proposal. Allow only specific validated operations automatically,
such as tracking an existing branch on an already approved remote without
changing the publication destination. Unknown protected changes need review.

An **Approved version** covers the exact executable content and its
dependencies. A later change to a helper requires fresh approval even when
the hook itself is unchanged. Execute only the intact approved version
from protected storage. If required checks cannot run safely, stop with
a reason. Never approve a path indefinitely or skip a mandatory check.

Run Project builds, tests, package installs and scripts in the selected
**Inner container**. The host and the outer **Container** may dispatch
fixed operations. Neither may evaluate Project commands. Resolve Compose
inside the verified Container against its rootless daemon. For an explicitly
approved pre-push check, wake that Project and the required service if
needed, wait for the applicable check and publish only on success. A normal
push with no such check starts nothing. Leave the user's manual terminal
alone. Keep trusted Boxa, agent and Lab tooling separate from Project code.

### Shared Git layout

Build on layout L3 from the
[shared Git proof](../../.scratch/protected-changes/01-shared-git-proof-result.md).
The fixed host Git inputs move into a **Protected store** inside the Git
directory. Pinned links replace them at their usual paths. The store,
every pinned link and every ancestor directory of a protected path are
mount points the agent cannot write, rename or replace. Read-only file
mounts in place are rejected. The host's own `git config` detaches them.

The agent gets no general write to repository configuration. Tracking,
remotes and submodule initialization go through the proposal command or
a named validated operation. A new worktree or submodule is unprotected
until a host-controlled step pins it and all its ancestors. Agents create
and remove worktrees through one Boxa operation without sudo, without the
host Docker socket and without a prompt per operation. Removal refuses
uncommitted work and never deletes a branch. A worktree made with plain
Git must not open an unprotected path.

A Project may contain submodules and may gain a new gitlink at any time.
An absent `.gitmodules` at start proves nothing. The host never runs Git
inside an unreviewed nested repository. Ignoring submodules also hides a
staged gitlink change from `diff --cached`. Show gitlink changes by
comparing HEAD with the index, and mark the nested state as unchecked.

L3 alone does not meet this ADR. It does not cover dependencies of
approved content, a second writable view of the same directory, a new
nested repository or root in the Container.

### Default, opt-out and migration

In the released product protection is on for every Project. The user does
not choose per Project. A user may accept the risk after one prominent
warning and turn the protection off. Boxa remembers that choice and does
not repeat the warning within its scope. The choice is reversible. The
Git protection can be turned off per Project. The profile protection can
be turned off only for the whole installation, because every Container
shares the profile and one unprotected Container removes the pins of the
others. A Project with the Git protection off therefore still cannot
change client settings, plugins, agent definitions or Codex config from
its Container. A
failed or missing protection is never such a choice. Boxa then stops with
the reason and the fix. It never switches to unprotected operation on
its own.

An existing installation keeps its behavior until the owner has seen the
impact and the rollback and agreed. A voluntary test installation may
enable an unfinished protection on disposable data. That is separate
from the released default.

### Profiles and review

Share login, atomic refresh, history and absolute Project paths. Keep a
**Shared skill** immediately available across the user's Containers. A
Container edit reaches the host only after approval. A host edit flows back
unless versions diverged. Offer host promotion, keeping the Container
version, or restoring the previous version across Containers.

Gate automatic hooks, startup instructions, settings, status lines and MCP
changes before use. Protect Project settings as well. Choose one Project's
Container, all Containers, or all Containers plus host, or reject. Never
silently widen the scope of a physically shared file. Project `AGENTS.md`
and `CLAUDE.md` edits remain possible with notice. Preserve existing
per-path hook source consent and explicit MCP selection.

Notify on Windows and Linux. A click opens a local diff in an independently
authorized host browser. A decision is authorized by a review session in
that browser, or by a typed `yes` on a terminal of the same host user
(amended 2026-12-27, see the owner decisions of 2026-12-25 and 2026-12-26). The agent
browser, a T3 session and loopback access confer no approval rights. A
Container has no access to the review state and cannot decide. Bind each
decision to its target, scope, base and proposed content. Invalidate stale decisions. Allow recovery from
30 days of secret-free decision history.

## Consequences and limits

- **Conflicts with the unrestricted writable profile mounts in ADR 0002.**
  Only an accepted, proven protection could narrow those writes. Keep
  ADR 0002's refresh guarantees, ADR 0004's path parity, ADR 0025's mount
  consent and ADR 0028's launch-time MCP injection. No ADR is superseded now.
- ADR 0039 still limits host Git to trusted Projects. Lab suppresses Git
  hooks. Prove equivalent mandatory checks for terminal and T3 publication
  without enabling untrusted hooks. Preserve Push, MR creation and a direct
  GitLab link. Do not silently drop a check if Lab has no safe integration.
- A shared checkout is mutable. Approved execution inputs do not establish
  that a commit is benign. Shared skills, accounts, history and editable
  instructions retain trust across Projects. A native host agent with the
  user's privileges is outside the Container boundary. Agent tool hooks
  provide guidance and checks, never complete process isolation.
- If any required boundary cannot be enforced, report the unsupported case
  and claim no protection there. Do not split Git, log out users, weaken
  checks or silently switch behavior. Show impact and rollback before an
  existing installation changes.
- Supported access differs by path. Git in WSL and Git inside the attached
  Container are the target. A standalone Dev Container mounts the Project
  without the layout. Windows Git 2.56.0 over a `\\wsl.localhost` path
  cannot read configuration through the pinned link. Commits from a
  graphical editor must stay possible in a supported path.
- The agent cannot rename or remove a directory that holds a protected
  entry. Host `status` and `diff` must stay safe for nested repositories
  without relying on a prefix the user types by hand.

## Decisions and open points

Owner decisions, 2026-12-21:

- L3 is the basis for developing shared Git protection. This approves a
  direction. It enables nothing, changes no installation and approves no
  migration. It does not approve every detail of this ADR.
- Protection is the default for all Projects after compatibility is
  verified. The user may turn it off after one prominent warning. The
  choice is remembered and reversible. A defect is no consent.
- Existing installations change only after explanation and consent.
- Boxa is for the public. Submodules and newly added gitlinks must work
  and stay safe even though the owner rarely uses them.
- Agents manage worktrees through Boxa without a confirmation per
  operation. Protection is automatic. Removal refuses uncommitted work
  and keeps branches.
- Work and occasional commits from graphical VS Code on Windows stay
  possible. The owner did not give up direct Windows Git.

Owner decisions, 2026-12-22:

- Profile layout P2 (protected store) is approved with its limits:
  Claude settings, plugin installs, agent definitions and Codex config
  cannot change from a Container and need a proposal approved on the
  host. This approves the layout for the voluntary test installation. It
  enables nothing on a live installation and approves no migration.
- The launcher starts `boxa review serve` when the first protected
  Container starts. There is no systemd service. Windows tool paths come
  from `wslpath`, so an automount root other than `/mnt/c` works. This is
  a direction and has not been measured.
- The opt-out has two scopes: per Project for the Git protection, the
  whole installation for the profile protection.
- Rebase state gets its own issue before protection becomes the default.
  The agent can write `.git/rebase-merge/git-rebase-todo`, and a host
  `git rebase --continue` runs its `exec` lines. L3 does not cover it.
- The host does not work from its own clone and the Shared checkout stays.
  A root-owned wrapper in front of the host's Git (the **Git guard**, issue
  17, elective, one consent) pauses the Containers and asks before
  `--continue` or `--skip` of a rebase or cherry-pick runs a program. It is
  not a boundary against an agent that runs on the host. Without a terminal
  the command waits, and the user decides in the browser or with `boxa review`
  in a terminal; both are complete ways (issue 18).

Owner decisions, 2026-12-25 and 2026-12-26, amended here with issue 19:

- Everything the browser does also works in a terminal alone, for people
  without a browser, for example on a VPS: read, approve, reject, history and
  restore. Both ways use the same checks.
- In a terminal the authorization is a `yes` typed on the controlling terminal
  after the whole diff. Input from a pipe does not count, and no option or
  environment variable answers.
- **The limit.** An agent that runs on the host as that user can open a
  terminal and type the answer, as it can change the protected files directly.
  That is outside the Container boundary. A password or a PIN would not
  reliably stop it, so there is none.

Recommended, not decided:

- Store the opt-out on the host, outside the agent's reach, with a status
  view and a way to restore protection.
- First supported scope: WSL2 on ext4, host Git in WSL, one managed
  Container per checkout.
- One read-only compatibility check and one consent for a whole existing
  installation.
- A narrow validated operation for setting an upstream on an approved
  remote.

Open or unverified:

- macOS with Docker Desktop, native Linux, Projects under `/mnt/c` and
  other engines have no evidence.
- A live editor, the effective user of an attached editor server, Zed, a
  real GitLab and T3 publication were not exercised.
- Ordinary manual Git commands inside a nested repository, in a GUI or
  during `commit`, `restore` and `merge` have no safety evidence.
- The pin step for new worktrees and submodules, including deep paths,
  already open files, concurrency and restart.
- The profile side uses a sibling **Protected store** with pinned links,
  approved on 2026-12-22 (see above). Tested host clients kept the
  links (Codex 0.177.4 and 0.128.0, Claude Code 2.1.346), and the host
  engine reproduced the Container result. Real
  login continuity, concurrent refresh and macOS have no evidence. See
  the [profile proof](../../.scratch/protected-changes/issues/02-profile-proof.md).

## Follow-up

The [shared Git feasibility proof](../../.scratch/protected-changes/issues/01-shared-git-proof.md)
has Container and host evidence in its
[result](../../.scratch/protected-changes/01-shared-git-proof-result.md).
The [profile compatibility proof](../../.scratch/protected-changes/issues/02-profile-proof.md)
has Container and host evidence in its
[result](../../.scratch/protected-changes/02-profile-proof-result.md).
Both use disposable fixtures. The [local dashboard](../../.scratch/README.md)
tracks delivery. No production guarantee is made by this proposal.
