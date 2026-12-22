# 16 — Keep the Git protection in the MCP broker's view

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

The MCP broker runs in its own mount namespace and remounts the Project
there with a plain, non-recursive `mount --bind` and an idmap
(`scripts/mcp-broker-namespace.sh`). A non-recursive bind covers every mount
below the Project, so the read-only Protected store and the pinned links
are probably gone in that view, and an MCP server can rewrite `config`,
hooks and helpers. This follows from how bind mounts work and was read from
the code in issue 13. It was not measured. Measure it, then make the
broker's view as protected as the agent's.

## Acceptance criteria

- [ ] Measure first, on a disposable converted checkout in an inner container that builds the broker's namespace the way the entrypoint does: a process in the broker's view, running as the broker's user, tries to write a protected `config`, a hook, a helper and a store file, and to replace a pinned link. Record what succeeds. If nothing does, record why, change no code and close the issue on that evidence.
- [ ] After the idmapped remount the broker's namespace gets the same protection mounts and pins as the Container root phase, from the same code (`gitlayout`), and the same verification. Every write of criterion 1 then fails in the broker's view the way it fails for the agent.
- [ ] A failed mount, pin or verification in the broker's namespace stops the broker with the reason. It never starts with an unprotected view of an opted-in Project. The agent's own start is not weakened by this.
- [ ] The fallback path for a filesystem without idmap support (the inherited view, read-only in effect for the broker's user) is checked as well: state whether it already has the protection mounts and prove it with a test.
- [ ] A Project without the opt-in gets exactly today's broker namespace: no new mount, no new process.
- [ ] The MCP servers still read and write the work tree of an opted-in Project as before. Each new test fails without its fix. `docs/protected-git.md` names the broker's view under what is protected.
- [ ] Host run on WSL2 with a real Container and a real MCP server writing to `.git/config`: refused.

## Blocked by

None — can start immediately. Issue [13](13-launcher-wiring.md) built the launcher side.

## Comments

**2026-12-22:** Created on the owner's word after the batch 13-15. Reported by the agent that implemented issue 13, confirmed by the orchestrator's reading of `scripts/mcp-broker-namespace.sh` (the remount is `mount --bind -o X-mount.idmap=…`, not recursive). It blocks issue 10: with this open the Git protection does not hold against anything that runs through MCP.
