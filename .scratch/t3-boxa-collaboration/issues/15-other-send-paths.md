# 15 — Queue, Resume, /compact and side chat respect target and mode

Status: done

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
- [x] Paths that could not be run are named as gaps with a check for the host.

## Blocked by

[Issue 14](14-preheat-and-speed.md)

## Comments

From issue 13: after a refused send the server can keep the thread's higher mode until the
next send. Resume, `/compact` and the queue skip the check before the request, so test
them right after a lowered and refused send.

### Result

**The owner shortened the proof on 2026-12-28.** No full browser run, no further comparison
with the compiled Lab. The three open criteria are partly proved: the table has cells
"not run", and editing a queued message, `/compact` and a side chat in a sleeping Boxa
were not run in the new client's browser. Issue 18 runs the complete set.

**What changed.** T3's thread commands have one check in front of them
(`modules/send/commands.ts`, `patches/03-other-sends.patch` in `state/threads.ts`). It
covers Resume, the queue, side chats, several models, answers that start a turn, messages of
guests and apps, and a second try to prepare a worktree.

- A Boxa that sleeps is started first. If it cannot start, the command fails with the
  reason and the message stays where it was.
- The server starts a queued message in the thread's mode, not in the one on screen. So the
  thread's mode is brought down before the start, or the start is refused.
- Lowering the mode while a message waits lowers it on the server first, and the screen
  follows. Claude cannot change its mode during a turn. Then the screen keeps the higher
  mode and a notice says to stop the turn or remove the message.
- A message does not go into a running turn with a higher mode than the one on screen.
- HOST never gets more than Auto, also when a message for it waits and the thread moves to
  a Boxa.
- A side chat or a fork keeps the mode it was given until the user picks one there.

The composer does not pass this check twice. Its own send only got a look at the mode of a
running turn, without waiting for anything. The time was not measured again.

**Ways to send in 0.1.18.** B is a Boxa, H is HOST. "Higher" means a higher mode than on
screen. "Module" is a module test only. New client: package `0.1.18-boxa.4`.

| Way | Compiled Lab | New client |
| --- | --- | --- |
| Composer, no turn running | issue 13 | issue 13, and one send again: right |
| Enter during a turn (goes into it) | all four: once, right mode | not run at an unchanged mode |
| Mode lowered during a turn, Enter | Codex B, H: **higher**. Claude: refused, in the draft | all four: refused, in the draft |
| Mode lowered during a turn, Ctrl+Enter | Codex: once, Supervised. Claude: refused, in the draft | the same |
| Queue, edited, started by the server | all four: once, right mode | not run |
| Queue, "Send now" during the turn | all four: once, right mode | Claude H: once, right mode. Others not run |
| Mode lowered while queued | all four: **higher** | all four: right, see above |
| Mode lowered in the editor of the queued message | all four: **higher** | not run |
| Mode lowered, "Send now" during the turn | all four: **higher** | Codex B, H: stays queued, then once in Supervised |
| Stop, mode lowered, "Send now" | all four: **higher** | all four: once, Supervised |
| Stop, mode lowered, Resume | all four: once, Supervised | Claude B: both turns once, Supervised |
| Resume, Boxa asleep | Claude, Codex: the run fails, the queue stays | Codex: started, both turns once, Full access |
| "Send now", Boxa asleep | Claude, Codex: **the message ends in a failed run** | module |
| `/compact`, mode lowered | all four: once, Supervised | Claude B: once, Supervised |
| `/compact`, Boxa asleep | Claude, Codex: started, once | not run, it goes through the composer |
| `/side`, first message | all four: once, mode of the parent | Claude B: once, Supervised |
| Next message in a side chat from Supervised | Codex B, Claude H, Codex H: **higher, and shown so**. Claude B shows it so too | Claude B: once, Supervised |
| `/side`, Boxa asleep | Claude, Codex: **the run fails, the text is in no draft** | module |
| Approval | all four: in the turn that asked | not run, unchanged |
| Answer to Claude's question | B, H: in the turn that asked | not run, unchanged |
| Answer to Codex's question, mode lowered | B, H: **higher**, it starts a new turn | module |
| Several models | not run | module |
| Message of a guest or an app, worktree again | not run | module |
| HOST message waits, thread moves to a Boxa | not run | module |
| Send after a reconnect, answer lost | not run | issue 13 for an approval's reason, else not run |
| Goal commands, new thread, fork, "Edit from here", dictation, preview annotation | not run | same path as `/compact` or the composer |
| Scheduled task, resume after a usage limit or a restart, workflow | not run, the server starts them by itself | the same, no client is involved |

One more fault of the compiled Lab: a mode lowered while the picker's answer was still on
its way did not count, and the message left in Full access (Claude and Codex, B). The new
client refuses that. All faults of the compiled Lab are only recorded here.

**Tests.** Types, format, lint and build pass. Module tests of `send` 101 of 101, logic
passes. Browser step `paths` on the final package, 116 seconds, new client only: 13 expectations, 0
failed. The rows "stays queued", "in the draft" and "Send now" of the new client come from an
exploration run on the same package. Highest use of the whole Boxa 4,127 MiB in the
build, 2,946 MiB in the browser. The memory limit stopped nothing. One exploration run ran into
the time limit and was not repeated.

**Simulated.** Boxes and their start, the `docker` command, both model APIs. The CLIs are
real, and target, mode and count are read from what they got.

**Needs the host.** In a disposable thread, each time compare the mode on screen with the CLI:

- Codex asks a question, lower the mode, answer it. Again with the Boxa asleep.
- `/side` and "Send now" with the Boxa asleep. The Boxa starts, the message arrives once.
- Edit a queued message and lower the mode in the editor.
- Queue a message for HOST, stop, move the thread to the Boxa, send there. It is refused with a
  notice, and the HOST message then runs in Auto.
- Pull the connection right after "Send now". One delivery.
- Several models with a sleeping Boxa. Guest and app messages, if they are ever used.

**Known limits.**

- The server starts scheduled tasks and its own continuations. A scheduled task has a mode
  and an agent of its own, which no client checks. On a sleeping Boxa it fails.
- Resume in the first moment after Stop did nothing in the compiled Lab on HOST and gave no
  message. A second click helps. The test waits two seconds.
- For Claude a refused Enter during a turn shows T3's own text with the thread's id.
