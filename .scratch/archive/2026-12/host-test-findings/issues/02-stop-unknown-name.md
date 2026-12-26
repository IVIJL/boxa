# 02 — `boxa stop` with an unknown name stops nothing

Status: done

## Parent

None — found in host test 13 of `protected-changes`, no ADR covers it.

## What to build

`boxa stop NAME` for a Container that does not exist stops nothing by itself. It
says that there is no such Container and opens the same picker as `boxa stop`
without a name, so the owner chooses the box he meant. Only what a person chooses
there is stopped, never another box on its own. Without a terminal there is
nobody to choose: it is an error and nothing is stopped.

(Changed 2026-12-25 on the owner's word. The first version ended with an error
and no picker, see Comments.)

## Acceptance criteria

- [x] `boxa stop NAME` and `boxa stop NAME --clean` without such a Container say so and open the same picker, with the same entries, as without a name. Before a choice nothing is stopped or removed.
- [x] Nothing is chosen without a person: also with a single box left there is a question, and Esc, `q`, an empty answer, Ctrl-C and the end of input stop nothing and end with 1.
- [x] With `--clean` the picker says, above the choices and before the choice, that the data of the chosen box is deleted too. The same for `boxa stop --clean` without a name.
- [x] Without a terminal the command stops nothing, prints which Container does not exist and how to list the existing ones, and ends with 1.
- [x] `allow-for --stop NAME`, `agent-browser stop NAME` and `agent-browser allow-for --stop NAME` offer their picker again as before `2ce46e6`, by the same rule: nothing ends without a choice. ADR 0010 says so again.
- [x] Tests run the commands through a real pty, choose, cancel and count every `docker stop`, `docker rm` and `docker volume rm`. `boxa help` and the completions fit.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 13, step 7. During the cleanup only the missing `/dev/tty` kept the owner's boxes from being offered (`.scratch/tmp/handoffs/host-test-13-result.md`). The place is the end of the stop mode in `docker-run.sh`, "No argument or container not found".

**2026-12-25, implementation (`2ce46e6`):** an error without a picker, for `boxa stop NAME`, `allow-for --stop NAME` and both `agent-browser` forms. Replaced, see the last comment.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-25, owner, after the review:** "02 should rightly stop nothing, but it should offer the choice of all, the same as when I give `boxa stop`, so the person picks from the list the one he meant; it must not happen that some other one is switched off without a person's choice." The error without a picker from `2ce46e6` goes away, the criteria above are the new ones.

**2026-12-25, implementation (not reviewed):** `boxa stop NAME` without such a Container opens the picker of `boxa stop`, and the text above the choices says why. With `--clean` two more lines there say that the data is deleted too, also for `boxa stop --clean`.

- Without a terminal means: input or messages are not a terminal, or `/dev/tty` cannot be opened. Then the error of `2ce46e6` stays, with the `boxa remove NAME` line for `--clean`.
- Ctrl-C in the numbered picker of `boxa stop` now ends with 1 (before, the signal ended it).
- The shared picker passes `--no-select-1` to fzf. `--select-1` in a user's `FZF_DEFAULT_OPTS` chose a lone item without a question; tried with real fzf 0.55.0 on a pty. ADR 0006 names it.
- `allow-for --stop`, the broker and ADR 0010 are back as before `2ce46e6`, exit codes too: a cancelled `agent-browser stop` ends nothing and stays a no-op with 0, Ctrl-C there ends by the signal. `--from-cwd` stays only for `blocked`.
- In fzf the first line, "* Stop all", is highlighted when the picker opens, so Enter alone chooses it. That is the picker of `boxa stop` as it was; not changed here.
- `boxa help stop` describes the rule; the completions needed no change.
- Tests: `tests/test_stop_name_pty.py`, 16 tests on a real pty, those of issue 03 included. The stand-in `docker` records every call, and nothing may be stopped before the answer. The new tests fail with the code before this change, and each part of `boxa stop` removed alone fails at least one; `tests/picker.sh` fails without `--no-select-1`. Passed: `stop-all.sh` 80, `help.sh` 48, `picker.sh` 63, `remove.sh` 70, `agent-browser-broker.sh` 532.
- `shellcheck docker-run.sh` still reports SC2034 for `HOST_PYTHON`, as before.

**2026-12-25, Codex final review, second part** (`aac30ad..f5404d9`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 3. Round 2 had one finding [P2], a test of issue 09 wrote into the caller's `projects.json` when `XDG_CONFIG_HOME` is set; fixed in `cacab22`.
