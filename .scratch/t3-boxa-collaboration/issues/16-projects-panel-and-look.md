# 16 — Projekty, Czech texts and the Lab's look in the new client

Status: done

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

- [x] Button and shortcut open the panel, also after navigation, a reload and with a collapsed sidebar. It closes with Escape and returns the focus. State refreshes after closing.
- [x] Opening a thread from the panel, start, stop, Compose, worktrees and quit reach the picker once with the right Project. Messages from another origin or frame are ignored.
- [x] The quit flow ends the test's own Lab server and shows the final state, including a cancelled quit.
- [x] No English Boxa text is left in the package. A test compares the texts.
- [x] A new browser profile starts with the configured look. A changed setting survives a reload and the switch between clients.

## Blocked by

[Issue 15](15-other-send-paths.md)

## Comments

From issue 13: in a browser that never opened the compiled Lab the Context row stays
hidden until T3's own setting is switched on. The configured look has to cover this.

### Result, 2026-12-28

Package `0.1.18-boxa.5`, client digest `f95a860cfe2b1c1f…`. New modules `projects` and `look` with
patch `04-projects-and-look.patch`. The host parts and the compiled client are unchanged.

- **Projekty.** The button sits above the thread list and in Settings, Alt+Shift+P works on every
  page. The panel is the picker's own page in a frame. Only `close`, `thread`, `quitting`,
  `quit-cancelled` and `quit` from that frame and origin count, as today. Opening a thread
  loads the page anew, also as today, because the thread may be seconds old.
- **Texts.** Every text is in a `texts.ts` and is Czech, with the words of the compiled Lab where
  both say the same. The sleep notice and the wake progress are the quiet green line in one place.
  Names of T3 (Context, Auto, Supervised) stay as T3 has them.
- **Look.** It is written before T3 reads its settings, under the marker of the compiled Lab, so a
  switch does not start it again. The page's tag needs `look` with `showBranch`, `showUsageLimits`,
  `showContextWindow`, `showRemaining` and `keepComposerContext`. The start of the Lab has to write
  it, in the tests `e2e/start.py` does.

**Tests.** Types, format, lint, build and shellcheck pass. Module tests: logic 97, `projects` 4,
context 9, `send` 101. Seven tests of `send` failed once on old English patterns and passed
after a repeated run of their file. Browser step `projects` in a new profile, in three runs of the
same package:

1. All seven parts, 75 seconds: 23 expectations held, the second opening of the panel in `quit`
   failed. The test pressed the shortcut in the moment between closing the panel and forgetting it.
   It waits for that state now.
2. `quit` alone: all 6 held.
3. `panel` again, because a change of the thread within the page was missing: all 4 held on the second
   try. The first showed that after a click T3 itself moves the focus to the composer when its window
   gets it back. Opened by keyboard, the focus returns to the button.

The normal send ran in Full access on screen and at the CLI. Highest use of the whole Boxa 4,156 MiB
in the build, 1,848 MiB in the browser. The memory limit stopped nothing.

What proves which part of the criteria:

- The switch between clients: a module test runs the seeding function of `wake.js` over the settings of
  the new client and back. No browser changed clients here.
- No English text: a module test over all sources and `texts.ts`, and the `pack` step over the built
  files, which fails on an English text about a Boxa.

**Simulated.** Boxes, their start and stop, the `docker` command with Compose, both model APIs. The
picker, its page, worktrees, the server and its end are real.

**Needs the host.**

- Quit in the Chrome app on Windows: the window closes, also through the helper.
- Compose and stop on a real Boxa from the panel. WezTerm in the panel.
- The look in a browser profile that was already used with the compiled Lab: nothing changes.

**Known limits.**

- Step `panel` of the complete run no longer starts the compiled Lab first, because the look covers
  the Context row. Not run here, issue 18 does.
- T3's own error for a refused Claude message still has the thread's id.
