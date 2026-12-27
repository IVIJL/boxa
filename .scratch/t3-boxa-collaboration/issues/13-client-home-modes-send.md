# 13 — Maintained client whose permission choices and sends can be trusted

Status: done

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

- [x] `scripts/t3-client/` builds the package from pinned sources with one documented command. The patches apply strictly. Types and module tests pass.
- [x] Supervised in a Boxa holds for Claude and Codex in a second tab, after a reload, a browser restart, a server restart and the switch in both directions. The test compares the screen with what the CLI got.
- [x] HOST offers at most Auto, starts with the configured default and never rises by itself, also in a second tab and after a switch.
- [x] Lowering the mode during a pending approval on HOST: Codex gets nothing and the draft stays. Claude gets the text at most once, never in a higher mode, and the delivered text is not left in the draft. Newer text stays.
- [x] Unavailable picker, wake, failed start, refusal and repeated Enter with a picture: each ends in exactly one of the two states above.
- [x] Nothing else changed: context panel, provider filter and sleep notice work in the package.

## Blocked by

None.

## Comments

### 2026-12-28 — Done on the packaged client, ready for issue 14

`scripts/t3-client/build.sh all RESULTS` builds, checks and tests `0.1.18-boxa.2`
in about 7 minutes, `e2e.sh all RELEASE RESULTS` runs the browser part in about 35.
Two clean builds gave the same `clientDigest` `11c6977b…`.

**Rules now.** The choice is T3's own draft mode. A choice from another tab counts
at once and can only lower. On HOST a lower choice is in the draft too, Auto by hand
only in page memory. The draft gets `auto` on HOST only in place of a lower choice,
and never raises HOST above the configured default. The module also writes the compiled Lab's own
tab key for HOST, so that a tab stays Supervised after a switch back. The mode is
checked again after the upload and right before the request. A text handed over as
the reason of a refusal leaves the draft on the server's answer, or, if that answer
was lost, when the thread shows the message `approval-feedback:<request>`.
The browser run found that second case, it was not in the plan.

**Results.** Types, format and lint pass, module tests 135 of 135. Browser run:
18 of 18 steps, 435 expectations, 0 failed. Highest use of the whole Boxa
4,362 MiB in the build, 1,998 MiB in the browser run, no step stopped by the guard.
The browser steps ran one command at a time because of the 10 minute limit of a
call, `e2e.sh all` itself was tried with two steps.

**Simulated.** Boxes, their start and the `docker` command, both model APIs. The late
answer is a server frozen for a moment, the lost one is dropped in the page, the slow
upload is held in the browser. Server, picker, launcher, both CLIs and Chromium are real.

**Known limits.**

- The compiled Lab keeps Supervised on HOST per tab. A new tab of it has the
  configured default, also for a choice made in the package. Its present rule.
- Auto chosen by hand on HOST over a lower choice shows as Auto if the same thread
  is then moved to a Boxa.
- A page reloaded before the server's answer to a refusal keeps the text in the draft.
- After a refusal between T3's settings command and the message, the server can hold the
  higher mode until the next send sets it. Resume, `/compact` and queued messages do not
  pass the check, see issue 15.
- A browser that never opened the compiled Lab shows no Context row until T3's own
  setting is switched on. The compiled Lab does that by itself (`seedAppearance`).
  No issue owns this yet.
- The picker's texts are Czech in the English client, see issue 16. `ChatView.tsx` is not
  linted, T3's rules take up to 8 GiB for it.
- Not run: real Containers and logins, WSL with Windows Chrome, other browsers.
