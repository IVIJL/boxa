# 02 — `boxa stop` with an unknown name stops nothing

Status: in-progress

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

- [ ] `boxa stop NAME` and `boxa stop NAME --clean` without such a Container say so and open the same picker, with the same entries, as without a name. Before a choice nothing is stopped or removed.
- [ ] Nothing is chosen without a person: also with a single box left there is a question, and Esc, `q`, an empty answer, Ctrl-C and the end of input stop nothing and end with 1.
- [ ] With `--clean` the picker says, above the choices and before the choice, that the data of the chosen box is deleted too. The same for `boxa stop --clean` without a name.
- [ ] Without a terminal the command stops nothing, prints which Container does not exist and how to list the existing ones, and ends with 1.
- [ ] `allow-for --stop NAME`, `agent-browser stop NAME` and `agent-browser allow-for --stop NAME` offer their picker again as before `2ce46e6`, by the same rule: nothing ends without a choice. ADR 0010 says so again.
- [ ] Tests run the commands through a real pty, choose, cancel and count every `docker stop`, `docker rm` and `docker volume rm`. `boxa help` and the completions fit.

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

**2026-12-25, owner, after the review:** "02 should rightly stop nothing, but it should offer the choice of all, the same as when I give `boxa stop`, so the person picks from the list the one he meant; it must not happen that some other one is switched off without a person's choice." The error without a picker from `2ce46e6` goes away, the criteria above are the new ones.
