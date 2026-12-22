# 17 — Guard rebase and cherry-pick on the host with a root-owned Git wrapper

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Issues 12 and 15 showed that host Git runs agent-written programs on
`--continue` and `--skip` of a rebase or cherry-pick (`exec` lines in the
to-do, a merge strategy with a `/` in `rebase-merge/strategy` or
`sequencer/opts`), and that Git offers nothing to block it. Today Boxa only
reports it. Every other host command the owner uses in the Shared checkout
(`status`, `diff`, `log`, `commit`, `push`, `fetch`, `gh`, `glab`, the
aborts) was measured to run nothing.

Put a small `git` wrapper in front of the host's Git. It hands every other
command straight to the real Git. For the dangerous commands in a protected
Project it pauses the Container so the agent cannot write, reads the state,
shows what would run, asks, and only then runs Git. The owner keeps typing
plain `git`; nothing is synchronised and no workflow changes.

## Acceptance criteria

- [ ] The wrapper is installed by root, owned by root and not writable by the user, at a path that precedes the real Git in the default `PATH` (for example `/usr/local/bin/git`). It runs the real Git by absolute path. Everything it executes or reads before its decision (helper code, interpreter, the list of protected Projects) is root-owned or proven unreachable from every Container. Measure which host paths a Container mounts and state the result. Installing and removing it asks for root once, goes through the ADR 0017 provisioning registry where applicable, and changes nothing without the owner's consent.
- [ ] Pass-through costs no extra process: for a command that is not guarded the wrapper replaces itself with the real Git without starting anything else. Measure the overhead of 1000 `git status` calls with and without it. A Project without the opt-in, a directory outside any Project and an installation without a policy file get exactly the real Git.
- [ ] Guarded: `rebase` and `cherry-pick` with `--continue` or `--skip`, in a protected Project, however they are spelled: `git -C <dir>`, `git -c k=v`, `--git-dir`, `GIT_DIR`, a subdirectory of the work tree, a linked worktree, a submodule, and a user alias that expands to one of them (Git expands aliases itself and never comes back through `PATH`, so the wrapper has to resolve them). A test lists the spellings and each one is caught.
- [ ] For a guarded command the wrapper pauses every Container that mounts the Project (`docker pause`), reads the state with `gitlayout.rebase_findings`, and decides. No program line and no foreign strategy: it runs the command without a question. Otherwise it prints every line and strategy in full with control characters replaced and asks on the terminal; without a terminal or without consent it runs nothing and exits non-zero. Unreadable state: refuse. The Containers are unpaused on every exit path, including an interrupt, a crash of the wrapper and Git stopping on the next conflict. State what a paused Container means for a running Job.
- [ ] Nothing the agent writes after the pause reaches Git: prove it with a Container process that tries to append a line between the display and the run.
- [ ] Measure whether an agent write during a host rebase that is still running (started with `git rebase`, `git rebase -i`, `git pull --rebase`, with or without autostash) is picked up by Git before it stops. If it is, the wrapper also pauses the Containers for the whole of those commands. Record the result per command with the Git version.
- [ ] `boxa doctor` reports when the wrapper is missing, not root-owned, shadowed by an earlier `git` on `PATH`, or when an earlier `PATH` entry is writable from a Container. The `DANGER` block, the notification and the start-time warning say that plain `git rebase --continue` is guarded when the wrapper is installed, and what to do when it is not.
- [ ] The docs state what stays outside: a caller that runs the real Git by its full path, a host shell with a changed `PATH`, native Linux and macOS (no evidence), and anything an agent running on the host itself does.
- [ ] Host run on WSL2: install with root, cases R1, R2 and R8-R10 of `docs/protected-git.md` continued through plain `git` with a real Container, the pause and unpause visible in `docker ps`, the owner's editor (VS Code) continuing a rebase through the wrapper, and removal.

## Blocked by

None — can start immediately.

## Comments

**2026-12-22:** Created on the owner's word after the batch 13-15. The browser page with automatic `--continue` on "Agree" (`boxa-dashboard/NOTES.md`) would call the same step; `docker pause` is already a candidate there for the race on "Agree".

**2026-12-22, owner triage:** Scope decided with the owner.

- Rejected: the host working from its own clean clone and never running Git in the Shared checkout. The owner's reasons: it needs synchronisation in both directions, an editor that runs `git status` by itself is not covered, and every Git command would need a wrapper anyway. The Shared checkout stays.
- Chosen: the wrapper is part of this issue, not a later option. Owner's condition: it is installed by root and cannot be replaced without root, so an agent cannot swap it.
- The owner's view of what remains: with issue 16 and this issue a hook or rebase state can only reach host Git through an agent that runs on the host. That is a smaller hole, and locked wrappers for the host side can follow later.
- Not chosen, kept as a fallback and not measured: forbid rebase state in the Shared checkout altogether with locked placeholder links on `rebase-merge`, `rebase-apply` and `sequencer`. It would take the rebase away from the owner too and breaks the ADR 0040 requirement that the agent's rebase works in the Shared checkout.
- Orchestrator's additions, not discussed with the owner: aliases (criterion 3) and the question whether a running host rebase re-reads the to-do (criterion 6).
