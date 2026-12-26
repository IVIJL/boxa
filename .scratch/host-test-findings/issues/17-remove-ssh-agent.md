# 17 — `boxa remove` ends the Project's `ssh-agent`

Status: done

## Parent

None — seen since host test 14 of `protected-changes`, no ADR covers it.

## What to build

`boxa remove` leaves the Project's `ssh-agent` running on the host and its
directory in `~/.config/boxa/ssh-agents/`. The Project is gone, but its agent
still holds the loaded keys until the host restarts.

## Acceptance criteria

- [x] `boxa remove`, by name, by path and with "* Remove all", ends the agent of each removed Project and deletes its directory.
- [x] Only an agent that Boxa proves to be this Project's is ended (owner file, socket). The agent of another Project and the user's own stay.
- [x] An agent that has already ended, or a directory without one, is cleaned up without an error. A failure is reported and does not leave the rest of the removal undone.
- [x] Host run with a loaded key.
  Passed 2026-12-26 on `5dcdcb9`: only the agent and the directory of the removed Project went away.

## Blocked by

None — can start immediately.

## Comments

**2026-12-26:** Created from the host run, step 7; the agent was ended by hand there. By reading: `_boxa::ssh_stop_project_agent` in `lib/ssh.sh` exists, but only the start of a Container calls it (`docker-run.sh`). It does not delete the directory.

**2026-12-26, owner:** "3x yes, do it all at once and then /cr", on the proposals for 14 (also `boxa remove`), 15, 16 and 17.

**2026-12-26, implementation:**

- `_boxa::ssh_remove_project_agent` in `lib/ssh.sh`, called for each path after its configuration is gone. The owner file must name the Project, and the agent is ended through its own `agent.env`.
- The directory is deleted only when nobody answers on the socket any more. An agent that lives but has a damaged `agent.env`, or a directory of another Project: an error with the socket, exit 1, the rest of the Project is removed. Running the removal again with the path finishes it.
- With "* Remove all" an error of one Project is printed and the others go on; the exit code stays 0, as for every other error there.
- Agents left behind by earlier removals are not looked for. `boxa remove /path/of/the/project` ends such a one.
- Tests: in `tests/remove.sh` with the real `ssh-agent`: by name, by path, all, an agent that was killed, none, damaged `agent.env`, foreign owner.

**2026-12-26, Codex final review of 14 to 17** (uncommitted diff on `e7ad9fd`, `gpt-6.1-sol`, effort high, thread `01a2b192-1ab9-75e1-96b4-255c0a98f46a`): clean in round 2. Round 1 had one finding [P1], in 14, fixed.
