# 07 — Approve agent settings for the intended scope

Status: ready-for-agent

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

Review a proposed setting, startup instruction, automatic hook, status
line or MCP change before activation. Distinguish the settings used by
each consumer from writable Project inputs.

## Acceptance criteria

- [ ] Offer an individual Project's Container, all Containers, all Containers plus host, or rejection for eligible agent settings. Show exact effects. Reject an unrepresentable scope without granting a wider one. Prove what a second Project and the host actually load.
- [ ] Cover .claude/settings.json, .claude/settings.local.json, .codex/config.toml and .mcp.json, including missing files, replacement and deletion. Keep ordinary Project AGENTS.md and CLAUDE.md editable with a change notice and explicit trust warning.
- [ ] Keep automatic inputs on the last approved version until a new decision. Test helper changes, conflicts and restart. Preserve existing agent restrictions and avoid making Full access a host default.
- [ ] Keep MCP selection, trust and secrets under the existing catalog and activation rules. A settings decision cannot select a server implicitly, render credentials into the workspace or grant a new Hook source mount.
- [ ] Test all scopes, rejection and restore on temporary profiles for both agents, including existing and newly started Containers. No private context or credentials in review output.

## Blocked by

- [05 — Keep shared sessions while protecting automatic startup](05-profile-boundary.md)

## Comments

Shared Git settings apply to the checkout. Do not offer a fictitious per-Container Git setting.
