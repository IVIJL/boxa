# 02 — `boxa stop` with an unknown name stops nothing

Status: done

## Parent

None — found in host test 13 of `protected-changes`, no ADR covers it.

## What to build

`boxa stop NAME` for a Container that does not exist prints "is not running" and
then opens the picker with all other boxes and "* Stop all". The flags stay in
force, so with `--clean` one wrong key deletes the volumes of another Project.
Whoever names a box means that box. The command says that there is no such
Container and ends with an error. Without a name the picker stays as it is.

## Acceptance criteria

- [x] `boxa stop NAME` and `boxa stop NAME --clean` without such a Container stop and remove nothing, open no picker and end with 1. The message names the Container and shows how to see the existing ones.
- [x] With `--clean` the message says that the data of a Project without a Container is removed with `boxa remove`.
- [x] `boxa stop` and `boxa stop --clean` without a name open the picker as today.
- [x] Other commands that take a name and fall back to a picker are listed in Comments. Those that stop or delete something get the same rule; the harmless ones stay.
- [x] Tests run the command through a real pty and prove that no `docker stop`, `docker rm` or `docker volume rm` was called. `boxa help` and the completions fit.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 13, step 7. During the cleanup only the missing `/dev/tty` kept the owner's boxes from being offered (`.scratch/tmp/handoffs/host-test-13-result.md`). The place is the end of the stop mode in `docker-run.sh`, "No argument or container not found".

**2026-12-25, implementation (not reviewed):** `boxa stop NAME` without such a Container ends with 1 before the picker. With `--clean` it also points to `boxa remove NAME`. Because `boxa ls` shows only running Containers, the message also gives a `docker ps -a` command.

Commands that take a name and fall back to a picker:

| Command | Decision |
| ------- | -------- |
| `boxa stop NAME` | error, no picker |
| `boxa allow-for --stop NAME` | error, no picker; also for a Container that exists but does not run |
| `boxa agent-browser stop NAME` and `boxa agent-browser allow-for --stop NAME` | no picker; error without such a Container, and a Container without a session stays a no-op with 0 |
| `boxa cursor`, `boxa code`, `boxa allow-for [N] NAME`, `boxa agent-browser start`, `status`, `open`, `paste` and `allow-for N` | stay, they stop and delete nothing |
| `boxa NAME` (attach) | stays, attaches only after the choice |

`boxa remove NAME` has no such fallback: its only picker with a name chooses between the paths of that same Project. `boxa agent-browser blocked -p NAME` has none either. The other pickers (`forge`, `mcp`, `deny`, `connect`) open only without a name.

- Without a name `agent-browser stop` and `allow-for --stop` still offer other sessions. The dispatcher tells the broker with `--from-cwd`, as `blocked` already does. ADR 0010 had the picker for a mistyped name on purpose; it now names the exception.
- `boxa stop NAME` also ends the browser session of that box through the broker, which can no longer ask about another one there.
- Completions offer only names of running Containers and needed no change. `boxa help stop` describes the rule.
- Tests: `tests/test_stop_name_pty.py`, 8 tests on a real pty with a stand-in `docker` that records its calls. They answer "* Stop all" should a picker open. With the old code 4 of the 8 fail, and each of the four parts of the fix fails at least one test when removed alone. `tests/help.sh` expects the new message. Passed: `stop-all.sh` 80, `help.sh` 48, `agent-browser-broker.sh` 532, `picker.sh` 63, `remove.sh` 70.
- `shellcheck docker-run.sh` still reports SC2034 for `HOST_PYTHON`, as before this change.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.
