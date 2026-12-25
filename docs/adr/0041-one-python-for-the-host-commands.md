# ADR 0041 — One Python for the host commands

- **Status:** proposed. The owner ordered the change on 2026-12-25; the
  defaults marked below come from the host agent and he can change them.
- **Date:** 2026-12-25
- **Related:** ADR 0010, 0017, 0040

## Context

The review, the Git guard, MCP, T3 and Agent-browser run Python on the host.
Each script took the first `python3` in `PATH`. That one can be missing, old, a
macOS stub or somebody's `uv` build, and it showed up in the middle of
something else. The Git guard was even tested with another interpreter than
the one it ran with. The system's Python must stay as it is, and `uv` may be
missing.

## Proposed decision

`lib/host-python.sh` chooses once: the system Python when it fits, otherwise
Boxa's own pinned python-build-standalone build below `~/.local/lib/boxa`,
otherwise none, and the features say why they are off. Boxa's own is an
elective provisioning step (`host-python`, ADR 0017) with one question per
build. The versions and checksums are in `lib/host-python.conf` only.

- **Minimum 3.11.** The MCP code reads TOML with `tomllib`. On 3.9 and 3.10 its
  tests fail at the import; on 3.11 all host tests pass.
- **The guard needs 3.9** and has its own rule: the system Python, or a
  root-owned copy next to its code. The archive goes to root on standard input,
  and the checksum counts only after the bytes lie in a directory of root. Root
  never starts an interpreter that the user can write.
- **Agent-browser** gets a second root-owned copy, because its OS user cannot
  read a private home. A shared copy would tie the guard's removal to it.
- **Defaults of the host agent:** a security update is an ordinary Boxa release
  that `boxa update` offers; `--yes` installs Boxa's own for the user and
  nothing for the guard; the guard still refuses native Linux and macOS.

## Rejected

- **The system's package manager:** changes the owner's system, and old
  distributions have no fitting version.
- **`uv`:** another download and cache, and its Python belongs to the user.
- **One root-owned copy for everything:** needs root on every machine and every
  update, also for people who use none of the root parts.
- **Rewriting the code for 3.9:** a TOML parser of our own for systems that end
  their support.

## Consequences

Boxa has to follow the security releases of the pinned version. Tests refuse a
literal `python3` in a host script and syntax newer than the minimum.
