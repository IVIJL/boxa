# 10 — A failed migration step of setup-claude does not look like success

Status: done

## Parent

None — reported during `protected-changes`, no ADR covers it.

## What to build

`scripts/setup-claude.sh` runs at every start of a Container. When an `mv` of a
migration fails, for example on a full disk or without permission, the script
still ends with 0 and nobody learns that the move did not happen. A failure has to
be visible, and the user's data must be in the old or in the new place, never in
neither.

## Acceptance criteria

- [x] The fault is reproduced by a test for each migration `mv` before it is changed.
- [x] After a failed move the script says what failed and where the data is, and does not end with 0. The original data is unchanged, and the next start tries again.
- [x] It is decided and written down what the caller does with that exit code: a failed migration must not keep the Container from starting, and it must be seen (`docker logs` at least).
- [x] The other steps of the script still run, or it is said why they must not.
- [x] A normal start, a first start and a second start behave as before.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word ("I certainly want everything fixed"). Until now it was only a line in the dashboard, row "Protected changes".

**2026-12-25, implementation (not reviewed):**

- The fault: the three settings migrations ran in a subshell with `|| status=$?`, which switches `set -e` off. A failed `mv` was followed by "OK" and 0, and a staging copy of the settings stayed in `~/.claude`. The migration of `enableAllProjectMcpServers` also wrote its "done" marker, so it was never tried again. The refresh of the keep-awake hook failed without a word. A failed `mv` of `.claude.json` (Project trust) ended the script, so the launch wrappers were not made. No case lost the original.
- Now: each failure is said at once on stderr (`boxa: ERROR: <what>. <file> is unchanged. The next start tries again.`), the staging files are removed, no marker is written, all other steps run, and the script ends with 75. A failed copy, lock, directory or delete in a migration is handled the same way.
- Data: staging files are beside the target, so the move is a rename and the old file stays whole. `mv` copies when it cannot rename, and that can stop half way. So after a failure the file is compared with the copy taken before; if it differs, the copy is kept and the message names it. `-T` keeps a move from going into a directory of that name, `-f` keeps it from asking.
- Decision on the exit code: `docker-run.sh` (new Container and restart) goes on with the start for 75 only. Every other failure of the setup acts as before. `boxa-entrypoint.sh` does not call the script. A `docker exec` cannot write to `docker logs`, so the script leaves the lines in `/dev/shm/boxa-setup-claude.notice` and PID 1 copies them to its log, up to 60 seconds later (at most 8 KB, plain ASCII only, with a prefix). The `postStartCommand` of the devcontainer files is unchanged: the Container is already running then, and the editor gets the exit code.
- Not changed: a failed `mv` of the two launch wrappers still ends the script with its own code. It is no migration and moves no user data. Invalid JSON in the settings and a concurrent write by Claude stay warnings with 0.
- Tests: `tests/claude-migrations.sh` 105 pass (7 moves, each failing and then completed by the next start; first and second start; half-done move; launcher; PID 1). The same tests with the old script: 31 fail. 8 mutations, each found. By hand: a really full tmpfs and `settings.json` as a mount point (`mv` says "Device or resource busy") left the data unchanged and the next start completed; in a disposable container the line came up in `docker logs`.
- Found, not in this issue: `seed_defaults` copies straight to the target, so a full disk at the first start can leave a half-written `settings.json` or hook that later starts take for the user's own.

**2026-12-25, Codex final review, second part** (`aac30ad..f5404d9`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 3. Round 2 had one finding [P2], a test of issue 09 wrote into the caller's `projects.json` when `XDG_CONFIG_HOME` is set; fixed in `cacab22`.
