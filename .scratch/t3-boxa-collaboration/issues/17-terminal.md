# 17 — Terminal of a Boxa in the new client

Status: ready-for-agent

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) · [Issue 16](16-projects-panel-and-look.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

The terminal part of `wake.js` and `web_hooks.py` as a source module.

- Opening the drawer in a sleeping Boxa asks, starts it with its Compose choice,
  opens zsh there and checks the agents again. A refusal or failure gives a reason.
- Ctrl+Alt+J asks the picker for a WezTerm tab for the visible thread or draft.
- The run arrow on a shell block starts a Boxa after consent, waits for the
  prompt and runs the command once in the terminal of that thread.
- When the terminal does not open, neither the command nor typed keys end up in
  the message field or go to an agent.

## Acceptance criteria

- [ ] The cases of `test_terminal_keys.cjs` and the terminal cases of `test_wake.cjs` hold for the new module.
- [ ] In the package: running and sleeping Boxa, consent and refusal, failed start, thread changed while waiting, drawer from the button and the shortcut. zsh runs in the right Boxa and directory.
- [ ] After a terminal started the Boxa, both providers become available without a reload.
- [ ] The run arrow runs exactly once after the prompt, also with a slow shell and a double click. Nothing runs after a refusal or a switch of threads.
- [ ] A command typed after a failed opening does not reach the composer or an agent.
- [ ] Ctrl+Alt+J sends the right request once. A missing WezTerm gives the picker's message. The real WezTerm is left for the host.

## Blocked by

[Issue 16](16-projects-panel-and-look.md)

## Comments
