# 22 — Show the guard's reason in an editor, not a locale warning

Status: done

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

- [x] With `LC_ALL` or `LANG` set to a locale that is not installed, a Git command that is not guarded gives the same stdout, stderr and exit code as `/usr/bin/git`. The test runs with a locale that does not exist.
- [x] Git still gets the caller's environment unchanged, `LC_ALL` included.
  Exceptions: `_BOXA_GG_LC_ALL`, a name of the wrapper, does not reach Git. The variables bash sets itself (`PWD`, `SHLVL`, `SHELLOPTS` and the like) are as bash leaves them, unchanged from issue 17.
- [x] The wrapper stays as safe as now against `BASH_ENV`, `ENV`, `SHELLOPTS` and exported functions, and still starts no extra process for a command that is not guarded. The time of 1000 `git status` calls is measured again.
- [x] It also works where `/bin/sh` is bash, as on Arch and Omarchy. Changing only the first line to `/bin/sh` does not fix those.
  Exception: proven in a Debian container with `/bin/sh` pointed at bash, not on Arch itself.
- [x] After Reject, Abort, a changed state and an interrupted wait, the first line of stderr on a run without a terminal says what happened. While the command waits, its output still says how to decide.
- [x] An agreed command that ends with 0 shows no error in the editor.
- [x] `docs/protected-git.md` no longer lists the warning as a limit.
- [x] Host run on WSL2 without `en_US.UTF-8`: VS Code, Reject and Abort, with the text of both dialogs recorded.
  Passed 2026-12-25. The owner retold the dialogs from memory, not word for word; the exact line is in the Git log of VS Code, see the comment.

## Blocked by

None. Changes the wrapper of issue [17](17-safe-continue.md) and the messages of issue [18](18-rebase-approval.md) (both implemented, host tests open).

## Comments

**2026-12-25:** Found by the owner in the host tests with VS Code 1.151.0. After Reject and after Abort the dialog said only `Git: /bin/bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8)`. The decisions themselves worked.

- `locale -a` on this WSL: `C`, `C.utf8`, `POSIX`. VS Code's Git log had the warning 69 times after about five minutes.
- With the same `LC_ALL`, `/bin/dash` and `/usr/bin/python3` print nothing; `bash -p` and `bash --posix` print the warning.
- Generating the locale on the host hides the first problem on that machine only. It is a workaround, not the fix.

**2026-12-25, owner:** Ordered issues 20, 21 and 22 as one AFK batch with native Opus 5.6.

A lead from the host agent, tried only in a sketch outside the repo: the first line `#!/usr/bin/env -S -u LC_ALL _BOXA_GG_LC_ALL=${LC_ALL} /bin/bash -p`, then the wrapper sets `LC_ALL` back with stderr closed and unsets the helper variable. bash printed no warning, and Git saw the same `LC_*` and `LANG` as without the wrapper, for a missing locale, for `C.UTF-8` and with `LC_ALL` unset. It keeps bash and costs one more `exec`, no process. Not checked: an empty but set `LC_ALL`, a caller that sets the helper variable itself, `env` without `-S`, and the path into `guard.py`.

**2026-12-25, implementation (not reviewed):** Description and limits are in `docs/protected-git.md`, "Deciding without the terminal of the command" and "A locale that is not installed".

- What bash does, measured with 5.2.37: at its start only `LC_ALL` warns, with a non-empty value; `LANG` and the other `LC_*` never do. A later assignment warns for `LC_ALL` and for each `LC_*`, not for `LANG`. Unsetting `LC_ALL`, and a subshell, do not warn. `bash --posix` is the same, dash prints nothing.
- First line: `#!/usr/bin/env -S -u _BOXA_GG_LC_ALL _BOXA_GG_LC_ALL=${LC_ALL} LC_ALL=C /bin/bash -p`. The wrapper puts `LC_ALL` back with stderr closed, before anything else. Setting `LC_ALL=C` instead of only removing it is what tells an empty value from none: `env` changes a variable in its place and adds a new one at the end, so `LC_ALL` is the last entry of `/proc/self/environ` only when the caller had none. An `env` that orders differently would turn an empty `LC_ALL` into none, which means the same to every program.
- The lead's unchecked cases: an empty `LC_ALL` stays empty. A caller's own `_BOXA_GG_LC_ALL` is never used and does not reach Git. Without `env -S` (coreutils before 8.30) no Git command would start, so the installer runs exactly this line on an empty file and refuses when it fails; `/usr/bin/env` is also checked for its owner like bash and Python. The path into `guard.py` had a fault of its own: Python replaces an `LC_CTYPE` that is `C`, empty or missing, and Git got `C.UTF-8`. The wrapper now hands over the value, not only whether it was set.
- Rejected: `/bin/sh` (bash on Arch), Python as the interpreter (7 ms only to start), a second script or program (one more root-owned file for the same result).
- Time of 1000 `git status`, five rounds, this Container: real Git 2.16-2.18 s, wrapper before 3.46-3.48 s, now 4.01-4.02 s. With a missing `LC_ALL` 2.22-2.23, 3.64-3.66 and 4.07-4.08 s. So 0.4-0.5 ms more per call, 1.8 ms in all, and no process (`RLIMIT_NPROC` test). Single rounds of old and new were 3.3 s longer and are left out.
- Output: without a terminal everything before the outcome goes to standard output, the outcome to standard error. Standard error that is already written cannot be taken back, so this is the only place that keeps both criteria.
- Which line an editor shows: the code of VS Code 1.117 takes the first line of stderr when stdout is empty, else the last one. The recorded dialogs of 1.151.0 fit that. So after Reject, Abort, a time limit and an interrupt the outcome is the only line. What Git says during a successful Abort goes to stdout, after a failed one below the outcome.
- Cost: with stdout thrown away and no terminal, the command does not say how to decide; the notification and `boxa review list` do. When an agreed command fails, VS Code shows the last line of Git's error, because stdout has the waiting text.
- Changed besides: without a terminal, a guarded command that needs no decision no longer prints "paused while Git runs", because an editor would show that as the reason when Git fails. The terminal question of issue 17 is unchanged.
- Tests: 426 in `tests/test_review_*.py`, 0 skipped (413 before; 4 new in `test_review_guard.py`, 7 in `test_review_approval.py`, 2 in `test_review_guardhost.py`); `tests/test_provisioning.sh` 68 pass; shellcheck clean. 17 mutations each failed at least one test.

**2026-12-25, Codex final review of the batch 20-22** (`f55bd12..7c47ce3`, `gpt-6.1-sol`, effort high, thread `01a2acc9-9d67-7200-b37d-f8e485d22515`): clean in round 3; no finding in this issue. Open: host test 22 (`.scratch/tmp/handoffs/host-test-22.md`).

**2026-12-25, host test 22 on `7c47ce3`: passed** (`.scratch/tmp/handoffs/host-test-22-result.md`; WSL2, Git 2.43.0, bash 5.2.21, no `en_US.utf8`).

- VS Code, the only line on stderr: after Reject `boxa: rejected, nothing was run. The rebase is still in progress.`, after Abort `boxa: aborted as you decided: git rebase --abort ran, none of the programs did.` The owner's retelling of both dialogs fits. `setlocale` is in the log 0 times, in host test 17 it was 69.
- Agree without an error showed nothing. Agree with a failing program showed only `git rebase --continue`, the last line of Git's own error; plain Git prints the same.
- 1000 `git status`: 2.0 s without the wrapper, 4.2 s with it.
- Of 155 tests one failed once, the pause test. It measures with the wall clock, which jumps on that host: [host-test-findings 08](../../archive/2026-12/host-test-findings/issues/08-pause-test-clock.md).
