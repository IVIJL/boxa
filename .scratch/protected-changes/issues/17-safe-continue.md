# 17 — Guard rebase and cherry-pick on the host with a root-owned Git wrapper

Status: done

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

- [x] The wrapper is installed by root, owned by root and not writable by the user, at a path that precedes the real Git in the default `PATH` (for example `/usr/local/bin/git`). It runs the real Git by absolute path. Everything it executes or reads before its decision (helper code, interpreter, the list of protected Projects) is root-owned or proven unreachable from every Container. Measure which host paths a Container mounts and state the result. Installing and removing it asks for root once, goes through the ADR 0017 provisioning registry where applicable, and changes nothing without the owner's consent.
  Exception: `sudo` is a stand-in in the tests; the real one is in the host run.
- [x] Pass-through costs no extra process: for a command that is not guarded the wrapper replaces itself with the real Git without starting anything else. Measure the overhead of 1000 `git status` calls with and without it. A Project without the opt-in, a directory outside any Project and an installation without a policy file get exactly the real Git.
- [x] Guarded: `rebase` and `cherry-pick` with `--continue` or `--skip`, in a protected Project, however they are spelled: `git -C <dir>`, `git -c k=v`, `--git-dir`, `GIT_DIR`, a subdirectory of the work tree, a linked worktree, a submodule, and a user alias that expands to one of them (Git expands aliases itself and never comes back through `PATH`, so the wrapper has to resolve them). A test lists the spellings and each one is caught.
- [x] For a guarded command the wrapper pauses every Container that mounts the Project (`docker pause`), reads the state with `gitlayout.rebase_findings`, and decides. No program line and no foreign strategy: it runs the command without a question. Otherwise it prints every line and strategy in full with control characters replaced and asks on the terminal; without a terminal or without consent it runs nothing and exits non-zero. Unreadable state: refuse. The Containers are unpaused on every exit path, including an interrupt, a crash of the wrapper and Git stopping on the next conflict. State what a paused Container means for a running Job.
  Host test 17: 68 tests with the real `docker pause`, and steps 3 to 5 with a real Container (`(Paused)` in `docker ps`, Ctrl-C, killed guard, killed guard and keeper, a Job).
- [x] Nothing the agent writes after the pause reaches Git: prove it with a Container process that tries to append a line between the display and the run.
  Host test 17, step 3 with the real pause: the to-do did not change while paused (12 lines before and after), and `yes` ran exactly the lines that were shown.
- [x] Measure whether an agent write during a host rebase that is still running (started with `git rebase`, `git rebase -i`, `git pull --rebase`, with or without autostash) is picked up by Git before it stops. If it is, the wrapper also pauses the Containers for the whole of those commands. Record the result per command with the Git version.
  Exception: Git 2.47.3 and 2.39.5; host Git 2.43.0 gave the same rows in host test 17, step 1.
- [x] `boxa doctor` reports when the wrapper is missing, not root-owned, shadowed by an earlier `git` on `PATH`, or when an earlier `PATH` entry is writable from a Container. The `DANGER` block, the notification and the start-time warning say that plain `git rebase --continue` is guarded when the wrapper is installed, and what to do when it is not.
- [x] The docs state what stays outside: a caller that runs the real Git by its full path, a host shell with a changed `PATH`, native Linux and macOS (no evidence), and anything an agent running on the host itself does.
- [x] Host run on WSL2: install with root, cases R1, R2 and R8-R10 of `docs/protected-git.md` continued through plain `git` with a real Container, the pause and unpause visible in `docker ps`, the owner's editor (VS Code) continuing a rebase through the wrapper, and removal.
  Host test 17, steps 2 to 7. Exceptions: `sudo` asks no password on this host; the terminal inside VS Code was not tried on its own.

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

**2026-12-24, implementation (issue 17, not reviewed):** `boxa review git-guard install` puts a root-owned `/usr/local/bin/git` in front of `/usr/bin/git`. Description, limits and the full tables are in `docs/protected-git.md`, "The Git guard".

- Trust (criterion 1): the wrapper, its Python modules and its configuration are root's; interpreters are `/bin/bash -p` and `/usr/bin/python3 -I -S`. The review policy and `~/.docker` are the user's. They are unreachable from a Container: the launcher's writable host mounts are the Project, `~/.claude`, `~/.codex`, `~/.clipboard-images`, the review outbox, the SSH agent socket directory and `/var/log/boxa/allow-for`. A test compares that list with `docker-run.sh`. A Project that contains the policy is refused by the guard and the installer and reported by doctor. The installer reads the sources before the question and hands root those bytes on standard input.
- Overhead (criterion 2), 1000 `git status`, three runs, two rounds, alone: 2.2-2.9 s real Git, 3.4-4.6 s through the wrapper, 1.2-1.8 ms per call. "No other process" is proven with `RLIMIT_NPROC`, where any fork fails. Exception: an alias or external command inside a protected Project costs one `git config` (about 4 ms), because only Git knows its aliases.
- Running rebase (criterion 6), `tests/running-rebase.sh`, 22 rows, same for Git 2.47.3 and 2.39.5. Picked up: `rebase -i` while the list is open, `reword`, `squash`, `merge -c`, `rebase --exec` (also with autostash), `pull --rebase=interactive`. Ignored: plain `rebase`, `--autostash`, `--rebase-merges`, `pull --rebase` with and without autostash, `cherry-pick` of a range. So every `git rebase` that starts one and an interactive pull hold the Containers; a plain `pull --rebase` does not.
- Pause: a separate keeper process pauses and unpauses, so `SIGKILL` of the wrapper still unpauses, after its Git has ended. If both die, the Container stays paused; the next guarded command or `docker unpause` releases it and doctor names it. A Job in a paused Container stands still and goes on; the clock does not stop, so timeouts can expire.
- Found and fixed on the way: `gitlayout` split the to-do with `splitlines()`, which also splits at form feed and U+0085, where Git does not. Text after such a character was missing from the `DANGER` list. It now splits at line feeds only.
- Design decisions: any starting `git rebase` pauses; a shell alias that mentions `rebase` or `cherry-pick` counts as `--continue`; when Docker does not answer, the guard asks and refuses without a terminal; registry category B, `declined` while the policy protects nothing; the installer refuses outside WSL2.
- Tests: review suite 338 pass, 0 skipped (282 before; 44 in `test_review_guard.py`, 12 in `test_review_guardhost.py`), prompts and consents through a real pty. `tests/test_provisioning.sh` 68 pass. 37 mutation runs each failed at least one test.
- Left to the host run: a real `docker pause` and `sudo`, Docker Desktop's form of the mounts, Git 2.43.0, VS Code.

**2026-12-24, Codex final review of the feature, round 1 (b5952b2..HEAD):** four findings, all reproduced with a failing test and fixed.

- [P1] A shell alias could continue a rebase in another protected Project unseen. Text of a shell command is not parsed for its target: inside a protected Project it now pauses the Containers of every protected Project and reads all their state (`submodule foreach` too). Limit kept for criterion 2 and stated in the docs: the same alias started outside every protected Project gets the real Git, because finding it would cost a `git config` in every directory.
- [P1] The installer accepted a Docker configuration a Container can write. `DOCKER_CONFIG` or `~/.docker`, its files and contexts, links on the way and the engine's socket (`DOCKER_HOST`, `DOCKER_CONTEXT`, current context) are now checked by the installer, by doctor and before every guarded command, since a Project can be added later. A relative `DOCKER_CONFIG` is stored absolute. The caller's Docker variables were already ignored at run time; a test now proves it, and doctor names a difference.
- [P2] A Container that someone else paused between the listing and `docker pause` was unpaused at the end. When the engine refuses the pause, the record is dropped and the Container stays paused, and the guard says so. After a timeout or a lost connection the pause may be the guard's, so it keeps the record and unpauses. The record is still written before the pause. Doctor drops a record older than a minute whose Container is not paused.
- [P2] `git pull` ignored `--no-rebase` over `pull.rebase=interactive`. The last option wins now, then the last setting, with values of other options skipped; 37 command lines measured with Git 2.47.3.

**2026-12-25, Codex final review of the feature, round 2:** one finding, reproduced with a failing test and fixed.

- [P1] After an installation with `XDG_CONFIG_HOME` set, the guard looked for the Project registry in `~/.config/boxa/projects.json`, so it missed a Project outside the policy that contains the recorded Docker configuration. The review inbox had the same fault with `XDG_STATE_HOME` and `BOXA_REVIEW_INBOX_DIR`. The installer now records both paths in the root-owned configuration, the guard uses only these, and doctor names a difference from the shell. Two new tests.

**2026-12-25, Codex final review of the feature, round 3 (b5952b2..983d087): clean. Open: host test 17.

**2026-12-25:** Issue [18](18-rebase-approval.md) replaces three behaviours: a plain `git rebase` of a measured form passes without a pause, a guarded command without a terminal waits for a decision in the browser or with `boxa review` instead of refusing, and a command with no terminal on its standard streams does not ask on the controlling terminal. Host test 17 is updated to that.

**2026-12-25, closed on host evidence:** host test 17 passed (`.scratch/tmp/handoffs/host-test-17-result.md`, code of `f55bd12`), after an update of the host's `uv` Python. The installer checks the wrong Python: issue [21](21-host-python.md). VS Code shows a locale warning instead of the reason: issue [22](22-guard-output-in-editors.md).
