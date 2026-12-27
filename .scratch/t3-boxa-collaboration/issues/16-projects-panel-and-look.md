# 16 — Projekty, Czech texts and the Lab's look in the new client

Status: ready-for-agent

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) · [Issue 13](13-client-home-modes-send.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

What `scripts/t3-host-lab/boxa-lab.js` and the display parts of `wake.js` and
`web_hooks.py` do today, as source modules.

- **Projekty** in the sidebar and Alt+Shift+P open the picker's panel over T3 with
  its controls, opening of a thread, start, stop, Compose, worktrees and quitting
  the Lab. The picker's credentials stay on its own origin. The same messages and
  origin checks as today.
- Czech texts for the modules, including the context and cache rows, the sleep
  notice as today's quiet green line, refusals and wake progress.
- Limits, branch, context and the kept context strip start as the Lab
  preferences say, once per configuration. A later choice of the user stays.

## Acceptance criteria

- [ ] Button and shortcut open the panel, also after navigation, a reload and with a collapsed sidebar. It closes with Escape and returns the focus. State refreshes after closing.
- [ ] Opening a thread from the panel, start, stop, Compose, worktrees and quit reach the picker once with the right Project. Messages from another origin or frame are ignored.
- [ ] The quit flow ends the test's own Lab server and shows the final state, including a cancelled quit.
- [ ] No English Boxa text is left in the package. A test compares the texts.
- [ ] A new browser profile starts with the configured look. A changed setting survives a reload and the switch between clients.

## Blocked by

[Issue 15](15-other-send-paths.md)

## Comments

From issue 13: in a browser that never opened the compiled Lab the Context row stays
hidden until T3's own setting is switched on. The configured look has to cover this.
