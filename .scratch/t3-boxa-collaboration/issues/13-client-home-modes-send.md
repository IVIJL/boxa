# 13 — Maintained client whose permission choices and sends can be trusted

Status: in-progress

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) ·
[Issue 12](12-build-and-deliver-web-client.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

Bring the context and send modules for 0.1.18, the build and the browser run
into `scripts/t3-client/` and fix defects 1 and 2 of the
[issue 12 run](../proof/client-delivery/e2e-notes.md#defects).

- **Mode.** The choice lives in T3's own draft state, where the compiled Lab
  keeps it for a Boxa. Supervised chosen in a Boxa stays over a turn, reload,
  new tab, browser restart, and the switch between both clients in both
  directions. HOST keeps its present rules. A choice of Auto by hand must not
  become permanent through T3's shared draft, and a lower choice must not rise.
- **Delivered text.** When T3 has already handed the text over as the reason of a
  refusal, it does not stay ready to be sent again. Text the user wrote
  meanwhile stays.
- **Change before dispatch.** A send with the old mode does not leave. Text and
  picture stay. The next Enter sends once in the mode on screen.
- **Browser run.** It works on the real package with the same server. It tells
  apart "nothing delivered, draft kept" from "delivered once, that draft
  cleared", and fails otherwise.

## Acceptance criteria

- [ ] `scripts/t3-client/` builds the package from pinned sources with one documented command. The patches apply strictly. Types and module tests pass.
- [ ] Supervised in a Boxa holds for Claude and Codex in a second tab, after a reload, a browser restart, a server restart and the switch in both directions. The test compares the screen with what the CLI got.
- [ ] HOST offers at most Auto, starts with the configured default and never rises by itself, also in a second tab and after a switch.
- [ ] Lowering the mode during a pending approval on HOST: Codex gets nothing and the draft stays. Claude gets the text at most once, never in a higher mode, and the delivered text is not left in the draft. Newer text stays.
- [ ] Unavailable picker, wake, failed start, refusal and repeated Enter with a picture: each ends in exactly one of the two states above.
- [ ] Nothing else changed: context panel, provider filter and sleep notice work in the package.

## Blocked by

None.

## Comments
