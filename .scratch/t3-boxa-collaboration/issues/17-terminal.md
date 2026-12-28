# 17 — Terminal of a Boxa in the new client

Status: done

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

- [x] The cases of `test_terminal_keys.cjs` and the terminal cases of `test_wake.cjs` hold for the new module.
- [ ] In the package: running and sleeping Boxa, consent and refusal, failed start, thread changed while waiting, drawer from the button and the shortcut. zsh runs in the right Boxa and directory.
- [x] After a terminal started the Boxa, both providers become available without a reload.
- [x] The run arrow runs exactly once after the prompt, also with a slow shell and a double click. Nothing runs after a refusal or a switch of threads.
- [x] A command typed after a failed opening does not reach the composer or an agent.
- [x] Ctrl+Alt+J sends the right request once. A missing WezTerm gives the picker's message. The real WezTerm is left for the host.

## Blocked by

[Issue 16](16-projects-panel-and-look.md)

## Comments

### Result (2026-12-28)

Module `modules/terminal` with patch `05-terminal.patch`, release `0.1.18-boxa.6`.

- One attempt per visible thread: the picker checks the Boxa, the user agrees to a start, and only then
  T3's own way to open the drawer or to run the command goes on. `send/picker.ts` got the `terminal` steps
  and keeps the composer's notice until both agents were checked again.
- **Why keys leaked:** T3 types into its composer when nothing else has the focus, and it moves the focus
  there when the drawer closes. A small notice holds the focus from the request until the terminal has it.
  After a refusal or a failure it keeps it until Escape, a click, Tab or a shortcut.
- The prompt is recognized as in the compiled Lab. A shell that ends before it counts as not opened.
- A second click within 0.7 s does nothing, also when the first command already ran.

**Tests.** Types and lint. Module tests: 74 in the terminal and text files, plus 101 of `send`,
because `picker.ts` and `index.ts` there changed. In the package, step `terminal`:

1. First run: refusal and Ctrl+Alt+J held. The parts `failed` and `drawer` stopped on two faults of the
   test, `arrow` needs the message of `drawer`. The notice also covered the composer's one, so it moved lower.
2. Those three parts again on the final build, in a new container: all held. zsh ran as `boxa-second` in its
   directory, both agents were ready without a reload, the arrow ran its command once with a two second
   profile and a double click. The normal send ran in Full access on screen and at the CLI.

Highest use of the whole Boxa 4,099 MiB in the build, 1,497 MiB in the browser. The memory limit stopped nothing.

Only module tests cover: a thread changed while waiting, the drawer in a running Boxa, a shell that ends at
once, a minimized window, drafts, an open dialog, and the `open` request for WezTerm. The second criterion
asks for the first two in the package, so it is not ticked. The owner's shorter tests left them out. Refusal and Ctrl+Alt+J were not repeated after the notice moved.

**Simulated.** Boxes and their start, `docker`, both model APIs. zsh is Bash under that name, which turns the
same terminal mode on at its prompt. The picker, the launcher, T3's server and its terminals are real.

**Needs the host.**

- The real zsh with the user's own profile: drawer and run arrow in a sleeping Boxa, also with Compose.
- Ctrl+Alt+J opens one tab in WezTerm, for a running and a sleeping Boxa.

**Known limits.**

- Letters typed while the drawer still loads are dropped, so a command typed too early can reach the shell
  without its beginning. T3 itself behaves so.
- A new terminal in the right panel is not checked, as in the compiled Lab. In a sleeping Boxa it ends at once.
