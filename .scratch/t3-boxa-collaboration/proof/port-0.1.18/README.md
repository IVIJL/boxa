# Isolated port of the Lab to T3 0.1.18, 2026-12-27

**Result.** The Lab works with T3 0.1.18 in a disposable environment, on a
fresh install and on an upgrade from 0.1.16. Nothing ran against the live
Lab, a real login or a paid model. [HOST.md](HOST.md) is the host procedure.

## Setup

Inner Docker containers without a network, on Debian 12. They run the
**real** T3 releases (archives checked against the pins), the real Lab
code, Claude Code 2.1.357, Codex 0.180.0 and Chromium 156. Before is commit
`0689c90`, after is the working tree. Two Projects, all state synthetic.

Stand-ins, in this directory:

- `bin/docker` runs `docker exec` locally with a separate HOME, so a Boxa and
  HOST differ by HOME, `BOX` and the API path, not by a real container.
- `bin/docker-run.sh` only starts and stops those entries.
- `bin/curl` hands over the downloaded release archives.
- `api.py` answers as both model APIs. It asks for one `echo` command, then
  answers, and logs which tools the agent was offered.

## Results

| Check | Result |
| --- | --- |
| Fresh 0.1.18 install from an empty cache, `--prepare`, `--check-install`, start | Passed |
| New code while the 0.1.16 server runs | Lab start refused with instructions, `register.cjs` refused, database stayed at migration 135 |
| Upgrade 0.1.16 to 0.1.18 with both releases cached | Migration 185. Environment, 2 Projects, 6 threads, Settled state, modes, models, 7 messages, 2 attachments, runs, settings and routes equal. Lab itself writes `fallbackModelSelection: null` |
| Automatic backup | Identical to an independent copy of the stopped data (`diff -r`). A second start makes no other copy |
| Restore of the backup with the 0.1.16 binary and code | Same state as before the upgrade, new turns work. Upgrading it again makes a new backup |
| Threads from 0.1.16 continued on 0.1.18 | Codex and Claude, Boxa and HOST. The model saw the earlier conversation |
| First command tool, approved through T3 | Both providers, in the assigned Boxa or on HOST |
| T3 tools offered to the agent | HOST yes, Boxa none, both providers |
| Command MCP servers from T3 settings | Relayed one: HOST only. One started with every session: both, inside the Boxa |
| Attachments | Copied only into the owning Boxa |
| First send from the browser to a sleeping Boxa, Enter pressed twice | One start, one turn, title generated, composer cleared |
| Failed wake | No turn, error shown, draft kept. The retry sent once |
| HOST composer | Offers Supervised and Auto only. Stored mode follows the choice. Reload returns to Supervised. Same on 0.1.16 |
| Effort and mode chosen in the composer | Reached the model, survived a reload and the next turn |
| Terminal drawer | Opened in the Project, accepted input |
| Compose preference on wake, wrong provider route | `compose up -d` in the right Boxa, route refused |
| Shutdown from **Projekty** | Refused while a turn waits for approval. Then stopped both Boxas, the server and helpers |
| No project | Works on HOST after a Lab restart, as on 0.1.16. Before it there is no provider |
| `boxa t3` for one Project | Refuses a Container still on 0.1.16. After its restart the same environment on 0.1.18, browser pairing works |

Unit suites: all of `scripts/t3-host-lab/test_*`, `tests/test_t3*.py` and
`tests/t3_panel.cjs`. `test_client.py` patches the real client, refuses
changed or ambiguous input without touching an existing runtime and executes
the compiled send, chat command and terminal functions. All 25 passed on the
final tree. Codex review (`gpt-6.1-sol`, high): no discrete correctness issues.

## Not proved here

- Windows: keep-awake (the guard noticed the work and asked for PowerShell,
  which is missing here), Chrome app, editors, **Reveal**, WezTerm.
- Real Containers: cold start, launch wrappers, MCP profiles, mounts, stop.
- Real logins, live history and its size, usage limits, long sessions.
- Shared web (`boxa t3 --web`): pairing succeeded, but no Project appeared
  afterwards. 0.1.16 behaved the same in these containers, so this looks like
  the stand-in and not the port. Check it on the host.

## Findings worth knowing

- 0.1.18 relays command MCP servers from T3 settings through the host
  endpoint with the thread's bearer. Boxa providers no longer get them.
- T3 also sends HOST sessions of a Project into its Boxa history on the next
  open. 0.1.16 does the same.
- `/fork` and the Labs option that creates a worktree while typing run
  before the Lab's send check. Neither sends a turn.
- Telemetry defaults to `minimal` and was already on in 0.1.16.

## Run it again

Run `new.sh` inside the Project Container with Inner Docker and a fresh
container name. Run the other shell fixtures only inside that disposable
test container. They replace the test installation and its history.
The published scripts add environment checks to the original rehearsal.
They leave an existing container alone and move the old test installation
aside until the disposable container is removed.

Work in a directory mounted at `/w`: these files in `e2e/`, the release
archives as `dl/t3-<version>.tar.gz`, `base/` with the old checkout and
`new/` with the new one, readable by all. `new.sh <name>` creates a container
from an image `t3port-img` (Debian 12, Chromium, Python, Git). As `tester`
run `upgrade.sh` then `restore.sh` in one and `fresh.sh` in another. For the
browser start Chromium with port 9222, then `b1.cjs` (signs in), `b2.cjs`,
`b3.cjs term panel`, `b5.cjs <titles>`, `b6.cjs`, `b7.cjs`, `b8.cjs` and `d1.py`.
`c1.cjs` continues the upgraded threads and checks MCP servers.
`b3.cjs fail` needs `docker-run.sh` to fail while `fake/fail` exists.
Remove the containers and the image afterwards.
