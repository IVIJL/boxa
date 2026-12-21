# 01 — Update shared agents and refresh model discovery in T3

Status: done

## Parent

Local T3 web for Boxa.

## ADR

Shared agent installs and Boxa MCP launch wrappers, ADR 0028.

## What to build

Provide update actions in the shared web for Codex and host-managed Claude,
and refresh the live provider catalogs without recreating Containers.

## Acceptance criteria

- [x] Show installed versions and provide explicit, scoped upgrade controls.
- [x] Protect shared wrappers and preserve host read-only mounts.
- [x] Verify Codex version and Astra through live T3 and allow manual rediscovery.
- [x] Exercise update handling, HTTP restrictions and panel logic without a browser.

## Blocked by

None.

## Comments

2026-12-17. Reviewed launcher permissions, the read-only Claude mount, npm
package exchange, launch wrappers, session scope, pinned client and release
switch. Deployed to the checkout and the WSL installation. The existing
panel session survived the web restart and both T3 process IDs stayed up.

All 20 host tests passed in both copies. Verified JavaScript syntax and
panel interaction with the DOM fixture. Windows HTTP tests verified auth,
ticket replay rejection, origin checks, input validation, version status,
and both provider refreshes in ai-dotfiles and boxa-t3-demo. Each server
reported nine Codex models including gpt-6.3-astra and fourteen Claude
models. The demo initially reported CLI 0.162.1 and returned 0.178.0
after refresh.

Exercised a real npm install of 0.178.0 and wrapper verification with a
disposable prefix, and rollback with synthetic failures. No live agent
was upgraded by this change. Tested the host Claude upgrade invocation
with a mock and its actual provider refresh separately. The current T3
release is 0.1.16. Verified the compatibility check on its actual bundle
and simulated a newer release and refusal with active Containers.
No newer runtime or live host upgrade was installed. No GUI automation.
