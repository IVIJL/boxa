# 11 — Boxa's Python never imports from the current directory

Status: ready-for-agent

## Parent

None — reported during `protected-changes`. Related: [ADR 0041](../../../docs/adr/0041-one-python-for-the-host-commands.md) (proposed).

## What to build

`python3 -m mcp.cli` puts the current directory first on the import path, before
Boxa's own `scripts/`. Boxa commands run in the user's Project, where a Container
can write. A file `json.py` or a directory `mcp/` there would then be loaded by a
command on the host, with the user's rights. In the Container the same calls run
as root or as `boxa-mcp`, for example for the secrets. `boxa review` already runs
isolated.

## Acceptance criteria

- [ ] It is reproduced first, with a harmless file, for each call that is reachable from a directory the Container can write. When a call is not affected, the reason is written down.
- [ ] No `python -m` call of Boxa, on the host or in the Container, imports from the current directory: `mcp-cli.sh`, `ensure-mcp-onboarding.sh`, `lib/provisioning.sh`, `docker-run.sh`, `setup-claude.sh`, `mcp-broker.sh`, `mcp-run.sh`, `stage-mcp-secrets.sh`, `job.sh`, and what else the search finds. An empty entry in `PYTHONPATH` is covered too.
- [ ] The setting does not reach the programs Boxa starts: an MCP server or a Job in Python that imports from its own directory works as before.
- [ ] It works with every Python Boxa accepts (3.11 and newer for host commands), and a user's own `PYTHONPATH` is treated as decided and written down.
- [ ] A test finds a new `python -m` call without the protection.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word ("I certainly want everything fixed"). Until now it was only a line in the dashboard, reported by an implementing agent and not reproduced.
