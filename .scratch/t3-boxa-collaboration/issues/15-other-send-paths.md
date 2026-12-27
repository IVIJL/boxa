# 15 — Queue, Resume, /compact and side chat respect target and mode

Status: ready-for-agent

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) · [Issue 13](13-client-home-modes-send.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

Nobody has tried the ways to send that go around the composer's Boxa check: a
queued message with its edits and promotion, Resume, standalone `/compact`, side
chat, an answer to an approval or question, sending after a reconnect. List them
from the source of 0.1.18, run them in both clients and record target, mode and
number of deliveries.

Where the new client could send in a higher mode than shown, to another target,
twice or not at all without saying so, fix it with a narrow hook. A sleeping
Boxa must get a clear refusal or a wake, never a silent loss. Where both clients
behave the same and safely, leave it as it is.

## Acceptance criteria

- [ ] A table of every way to send in 0.1.18 with the result for Claude and Codex, Boxa and HOST where it applies, in both clients.
- [ ] Queue: edit, promote, lower the mode while queued. Delivered once in a mode not higher than the one on screen.
- [ ] Resume, `/compact` and side chat run in the right Boxa and mode, also when it sleeps.
- [ ] Paths that could not be run are named as gaps with a check for the host.

## Blocked by

[Issue 14](14-preheat-and-speed.md)

## Comments

From issue 13: after a refused send the server can keep the thread's higher mode until the
next send. Resume, `/compact` and the queue skip the check before the request, so test
them right after a lowered and refused send.
