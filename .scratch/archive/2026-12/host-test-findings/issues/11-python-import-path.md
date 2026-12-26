# 11 — Boxa's Python never imports from the current directory

Status: done

## Parent

None — reported during `protected-changes`. Related: [ADR 0041](../../../../../docs/adr/0041-one-python-for-the-host-commands.md) (proposed).

## What to build

`python3 -m mcp.cli` puts the current directory first on the import path, before
Boxa's own `scripts/`. Boxa commands run in the user's Project, where a Container
can write. A file `json.py` or a directory `mcp/` there would then be loaded by a
command on the host, with the user's rights. In the Container the same calls run
as root or as `boxa-mcp`, for example for the secrets. `boxa review` already runs
isolated.

## Acceptance criteria

- [x] It is reproduced first, with a harmless file, for each call that is reachable from a directory the Container can write. When a call is not affected, the reason is written down.
- [x] No `python -m` call of Boxa, on the host or in the Container, imports from the current directory: `mcp-cli.sh`, `ensure-mcp-onboarding.sh`, `lib/provisioning.sh`, `docker-run.sh`, `setup-claude.sh`, `mcp-broker.sh`, `mcp-run.sh`, `stage-mcp-secrets.sh`, `job.sh`, and what else the search finds. An empty entry in `PYTHONPATH` is covered too.
- [x] The setting does not reach the programs Boxa starts: an MCP server or a Job in Python that imports from its own directory works as before.
- [x] It works with every Python Boxa accepts (3.11 and newer for host commands), and a user's own `PYTHONPATH` is treated as decided and written down.
- [x] A test finds a new `python -m` call without the protection.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word ("I certainly want everything fixed"). Until now it was only a line in the dashboard, reported by an implementing agent and not reproduced.

**2026-12-25, implementation (not reviewed):** Reproduced with harmless files in a Project, with `PYTHONPATH` unset and with an empty entry.

Affected, the planted file was loaded: `mcp-cli.sh`, `ensure-mcp-onboarding.sh`, the MCP probe of `lib/provisioning.sh`, `stage-mcp-secrets.sh`, `mcp-broker.sh`, `mcp-run.sh`, `job.sh`, `ensure-glab-config.sh`, every `host_python -` and `host_python -c` (the address check in `docker-run.sh`, Agent-browser). The two MCP calls in `docker-run.sh`, the Claude and Codex launch wrappers and the timer that ends an Agent-browser window are affected as well: the new tests, run on the old code, load the file in each of them. The entrypoint runs `stage-mcp-secrets` as root in the image's `/workspace`, which `node` can write, so there a file of `node` could run as root.

Affected only by an empty entry in `PYTHONPATH`: the proxy and the summary of Agent-browser, which are started by their path.

Not affected: the review, the Git guard, T3 and the Codex hook run with `-I` already. The Job worker (`-m jobs.worker`) starts in `/`, where only root can write, with a `PYTHONPATH` that Boxa builds. It keeps its form, because the T3 lab finds running Jobs by it.

Built: `host_python` and `host_python::exec` always add `-I`; `host_python::mcp` is the one call of the MCP core on the host. The Container scripts use `-I -c` with the directory of Boxa as an argument, like `boxa-review`. No further process; 20 runs of the MCP status took 2.0 s before and after.

Decided: a user's `PYTHONPATH`, other `PYTHON*` variables and user packages do not count for Boxa's own code. They stay unchanged in the environment, and Boxa's directory is no longer added there. `boxa-job start --env PYTHONPATH` needed that addition by accident; now the worker puts its directory before the named value, so such a Job sees what it saw before. Written down in `docs/host-python.md` and `docs/jobs.md`.

Tests: new `tests/test_python_path.py` (13): the planted files against each call with five forms of `PYTHONPATH`; an MCP server through the real broker and Jobs that import their own `json.py`; a search for calls without `-I`. The summary of Agent-browser and a leaked `PYTHONSAFEPATH` are held by the search only. Each of 13 mutations fails at least one of them. The behaviour tests also pass with Python 3.11.16 and 3.14.7. Review and host Python 536, other Python tests 1099: two of `test_forge_dashboard_pty` failed in the parallel run and pass alone. Ten shell tests and shellcheck are clean. Not run: macOS, and a rebuilt image; the Container scripts change with the next one.

**2026-12-25, Codex final review, second part** (`aac30ad..f5404d9`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 3. Round 2 had one finding [P2], a test of issue 09 wrote into the caller's `projects.json` when `XDG_CONFIG_HOME` is set; fixed in `cacab22`.
