# 22 — Show the guard's reason in an editor, not a locale warning

Status: in-progress

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

An editor calls Git without a terminal and shows only the first line of
stderr when Git fails. Two things hide the guard's answer there.

**The wrapper adds a line to almost every Git call.** VS Code sets
`LC_ALL=en_US.UTF-8`. When that locale is not installed, bash prints
`/bin/bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8)`
before the wrapper's first line runs, so the wrapper cannot suppress it. The
real Git prints nothing. The warning then stands in front of every Git error,
also of errors that have nothing to do with the guard.

**The outcome comes last.** The guard's first line says that the command runs
only after the owner agrees. It is written before the decision. "rejected,
nothing was run" and "aborted as you decided" are at the end, where an editor
does not show them.

Ordinary Git has to look the same with the guard as without it. That was the
owner's condition for a guard on the host.

## Acceptance criteria

- [ ] With `LC_ALL` or `LANG` set to a locale that is not installed, a Git command that is not guarded gives the same stdout, stderr and exit code as `/usr/bin/git`. The test runs with a locale that does not exist.
- [ ] Git still gets the caller's environment unchanged, `LC_ALL` included.
- [ ] The wrapper stays as safe as now against `BASH_ENV`, `ENV`, `SHELLOPTS` and exported functions, and still starts no extra process for a command that is not guarded. The time of 1000 `git status` calls is measured again.
- [ ] It also works where `/bin/sh` is bash, as on Arch and Omarchy. Changing only the first line to `/bin/sh` does not fix those.
- [ ] After Reject, Abort, a changed state and an interrupted wait, the first line of stderr on a run without a terminal says what happened. While the command waits, its output still says how to decide.
- [ ] An agreed command that ends with 0 shows no error in the editor.
- [ ] `docs/protected-git.md` no longer lists the warning as a limit.
- [ ] Host run on WSL2 without `en_US.UTF-8`: VS Code, Reject and Abort, with the text of both dialogs recorded.

## Blocked by

None. Changes the wrapper of issue [17](17-safe-continue.md) and the messages of issue [18](18-rebase-approval.md) (both implemented, host tests open).

## Comments

**2026-12-25:** Found by the owner in the host tests with VS Code 1.151.0. After Reject and after Abort the dialog said only `Git: /bin/bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8)`. The decisions themselves worked.

- `locale -a` on this WSL: `C`, `C.utf8`, `POSIX`. VS Code's Git log had the warning 69 times after about five minutes.
- With the same `LC_ALL`, `/bin/dash` and `/usr/bin/python3` print nothing; `bash -p` and `bash --posix` print the warning.
- Generating the locale on the host hides the first problem on that machine only. It is a workaround, not the fix.

**2026-12-25, owner:** Ordered issues 20, 21 and 22 as one AFK batch with native Opus 5.6.

A lead from the host agent, tried only in a sketch outside the repo: the first line `#!/usr/bin/env -S -u LC_ALL _BOXA_GG_LC_ALL=${LC_ALL} /bin/bash -p`, then the wrapper sets `LC_ALL` back with stderr closed and unsets the helper variable. bash printed no warning, and Git saw the same `LC_*` and `LANG` as without the wrapper, for a missing locale, for `C.UTF-8` and with `LC_ALL` unset. It keeps bash and costs one more `exec`, no process. Not checked: an empty but set `LC_ALL`, a caller that sets the helper variable itself, `env` without `-S`, and the path into `guard.py`.
