# 13 — A first start on a full disk leaves no half-written default file

Status: done

## Parent

None — found while implementing [10](10-setup-claude-failed-move.md), no ADR covers it.

## What to build

At the first start `setup-claude.sh` copies the default settings and hooks from the
image straight to their place in `~/.claude`. When the copy stops half way, for
example on a full disk, the half file stays. Later starts take it for the user's
own file and never repair it. A default file has to appear whole or not at all, and
the failure has to be seen like the others of issue 10.

## Acceptance criteria

- [x] Reproduced first with a copy that fails half way, for every place where the script copies or writes a new file straight to its target.
- [x] After a failure no part of the file is at the target, no staging file stays, the message and exit code are those of issue 10, and the next start copies the file.
- [x] A file of the user, also an empty one or a link, is never replaced or changed.
  Exception: this holds for copying the defaults. The migrations and the Project trust still
  replace a `settings.json` or `.claude.json` that is a link with a plain file, as before (see
  Comments), and an empty or corrupt `.claude.json` still starts again from `{}`, on purpose.
- [x] Mode and owner of a seeded file are the same as before.

## Blocked by

Issue [10](10-setup-claude-failed-move.md): the same script and messages.

## Comments

**2026-12-25:** Created from the finding of issue 10, on the owner's word that everything found is to be fixed.

**2026-12-25, implementation (not reviewed):**

- Places that wrote a new file straight to its target: `settings.json`, `statusline-info.sh` and the hooks in `seed_defaults`, `agent-awake.sh` in the keep-awake migration, and `{}` into a missing, empty or corrupt `.claude.json`. The launch wrappers already use a staging file.
- The fault was worse than described: a failed copy also ended the script with 1, so the launcher stopped the start. The next start then took the half file for the user's own. Only a half `agent-awake.sh` that already had its marker line was repaired.
- Now `seed_file` copies into a staging directory beside the target and renames without replacing (`mv -n`). A failure is reported as in issue 10 (`boxa: ERROR: The default file <path> could not be copied from the image and is missing. The next start tries again.`), the other steps run and the script ends with 75. The same for a `hooks` directory that cannot be created. A staging directory and not `mktemp` for the file, so that mode and group are those of a plain copy.
- `.claude.json` is built in the staging file only. A failed move now also keeps a corrupt file; before, its content was already lost at that point.
- A dangling link or a directory in the place of a default file now counts as the user's. Before, the dangling link ended the script with 1.
- `agent-awake.sh` is seeded only by its migration, so that one failure is not reported twice.
- Tests: `tests/claude-migrations.sh` 257 pass (105 before). With the old script 47 of them fail. 11 mutations: 8 found; the other 3 do not change the behaviour (two loosen the first check, which `mv -n` repeats; one was an unneeded guard, removed again). By hand, a really full tmpfs with 4 to 24 KB free: the old script left a half file each time, the new one none, and the next start completed.
- Found, not in this issue: a `settings.json` or `.claude.json` that is a link, for example into a dotfiles repository, is replaced with a plain file when a migration or the Project trust changes it. The file behind the link stays as it was. Older than issue 10.

**2026-12-25, Codex final review, second part** (`aac30ad..f5404d9`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 3. Round 2 had one finding [P2], a test of issue 09 wrote into the caller's `projects.json` when `XDG_CONFIG_HOME` is set; fixed in `cacab22`.
