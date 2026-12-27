# Checking a send in T3's source, measured from 0.1.16 to 0.1.18, 2026-12-27

**Result.** One Boxa module prepares the user's own send in T3 0.1.16 and
0.1.18: permission modes, the notice about a sleeping Boxa, and the check and
wake before the message leaves. T3 still sends. The patch adds
37 lines to two T3 files and replaces 3. On 0.1.18 it had one merge conflict,
about where an import stands. The module needed new import paths in its adapter
and nothing else. It works next to the context module of
[issue 10](../fork-context/README.md).

**Recommendation.** Proceed towards a maintained client, in the shape
described [below](#recommendation), with the Lab kept until the client can be
built and delivered. Do not open a public fork for it.

## What is here

- `0.1.16/`: `module/send/` goes to `apps/web/src/boxa/send`,
  `integration.patch` changes two T3 files. The bundle was first frozen at
  15:25:35 UTC, before its author opened the 0.1.18 web source. The review at
  the end then found two bugs. `review.patch` is that later change. Taken back
  with `patch -R -p1`, it gives the digests in `SHA256SUMS.frozen` again.
- `0.1.18/` is the port: `integration.patch`, `module.patch` for the frozen
  module and `together.patch` for the test below.
- `together.browser.test.tsx` runs both modules in one app.
- `run.sh` and `steps.sh` replay one release from the official source in a
  disposable Inner container. They reuse the pins, Node and the locked install
  of `../fork-context/steps.sh`. After that there is no network.

The patches contain a few lines of context from
[T3 Code](https://github.com/pingdotgg/t3code), MIT License, Copyright (c)
2026 T3 Tools Inc. `testing/bridge.js.txt` is a copy of the Lab's
`scripts/t3-host-lab/bridge.js` at `77fd544`.

## How it plugs in

`ChatView.tsx` passes its provider list through `useBoxaProviders` and its
permission mode through `useBoxaSend`. `useComposerSend.ts` gets one gate:

```ts
const boxaCheck = input.boxa.beforeSend({ selection, detached });
if (boxaCheck !== null && !(await boxaCheck)) return;
```

The gate stands after T3's own refusals and before the first thing T3 changes:
no upload, no declined approval, no cleared draft, no command. While it waits,
the module holds T3's own send lock, so a second click or Enter gets T3's
"Still sending your previous message". Afterwards the same call continues. It
does not start T3's send again, because an approval that arrived meanwhile
could then be declined without the user having seen it.

T3 waits once more after the gate, when it uploads files or declines an
approval first. It then asks whether the draft changed. Two more lines add the
permission mode to that question, because the module keeps the user's choice
outside T3's draft.

T3 imports only `boxa/send/index.ts`. The module imports T3 only in `t3.ts`.

The tag that turns it on also carries issue 10's setting:

```html
<meta name="boxa-lab" content='{"claudeContextDisplayLimit":400000,
  "send":{"picker":"http://127.0.0.1:39831","boxaRuntimeMode":"full-access",
  "hostComposerMode":"auto"}}'>
```

| Page | What the user gets |
| --- | --- |
| No tag, or a tag without `send` | T3 as it is. No frame, no request, T3's own modes. |
| `send` present, picker missing or unreadable | The module stays on. A Boxa send stops with an error. HOST sends only in Supervised or a hand-picked Auto. |
| Complete | The table below. |

## Behavior

Each row ran for Claude and Codex through T3's real composer, unless it says
focused. The doubles are T3's own in-process server and a picker that runs the
Lab's real `bridge.js` in an empty frame. Picker requests and T3 commands are
counted separately, and waits are released by the test, not by a timer.

| Case | Observed |
| --- | --- |
| Open, type, attach, switch threads | 0 wakes, 0 sends. Notice only for a Boxa agent whose Project sleeps. |
| First message with text and image into a sleeping Boxa | 1 wake with four fields, 0 commands until ready, then 1 launch with the original text and image. A click and Enter meanwhile add nothing. |
| Running Boxa | 1 wake request per send, no start notice, Full Access. A lower choice stays with its thread, over turns and a reload (focused). |
| HOST | Offers Supervised and Auto only. A registered Project's default Auto asks the picker again before each send. Hand-picked Auto holds over turns and remounts. No wake ever. |
| No Project, foreign Project, several models, another provider, T3's own agents (focused) | Supervised or T3's behavior, no wake, no carried-over Auto. |
| Refused, model missing, route changed, offline. Timeout and late reply (focused) | 0 commands, no retry, text and image kept, error shown, lock free. The next explicit send goes out once. |
| Edit, new image, model, agent, permissions, leaving, leaving and returning during the wait | 0 commands. The new draft stays, so does the other thread's. |
| Lower permissions after the check, while T3 still declines an approval | 0 messages, draft kept. Without the change, 1 message. |
| T3's server refuses after the check passed | T3's own error and restored draft. 1 command, 1 wake, no retry. |
| No tag | Same modes and same outgoing turns as the stock build for all four agents. |

Four safeguards were removed on purpose to see their tests fail. They did.

Three things differ from today's Lab. A lower choice in a Boxa stays until the
user changes it, the Lab forgets it after one turn. The sleep notice uses T3's
own banner, with its Refresh button. The module leaves out the Lab's `preheat`
hint, so a wake may start later than in the Lab.

If the picker goes away, HOST shows Supervised instead of its default Auto
until it is back. A user who presses Enter again then sends in Supervised.

## Results

One clean replay with `run.sh` per release, on the final bundle. The review
later made `run.sh` stricter about crashed test runs. 0.1.18 ran again with that
version. The 0.1.16 logs passed the new comparison without a new run.

| Step | 0.1.16 | 0.1.18 |
| --- | --- | --- |
| Stock format, types and lint of the two files, web build | passed | passed |
| T3's own tests around the composer, stock | 91 passed | 111 passed, 1 failed |
| The 0.1.16 patch on the clean tree | applies | strict: refused, three-way: 1 conflict |
| Extended types, lint, build | passed | passed |
| Module tests | 90 passed | 90 passed |
| T3's own tests, extended | the same 91 | the same 111 and the same 1 |
| Outgoing turns without the tag, stock against extended | identical | identical |
| Extension removed again | stock source restored | stock source restored |
| Both modules: types, lint, build | passed | passed |
| Both modules: send tests, context tests | 91 and 38 passed | 91 and 40 passed |

Types cover all of `apps/web` and `packages/client-runtime`. Lint covers the
files this patch touches.

The failing T3 test is "a waiting send follows Auto balance to another
machine". It fails on the untouched 0.1.18 source every time here, alone, on
four CPUs and with nine seconds instead of one. I did not find the reason.
`run.sh` accepts it only while the stock tree ends the same way, with the same
exit code, totals and failed tests.

## The upgrade

1. **Strict.** `git apply` refused the frozen patch. Its first hunk placed an
   import right above `export default function ChatView`, and 0.1.18 added a
   helper there. The hunks in `useComposerSend.ts` applied at an offset.
2. **Three-way merge** from the same stock files: one conflict in one file,
   that import. Everything else merged, the gate included. The final bundle,
   two lines longer, gives the same strict refusal and the same one conflict.
3. **After the clean merge.** The type check named every further break: 0.1.18
   has no `@t3tools/contracts` entry point, and a module mocked in our tests is
   gone. I also read T3's changes around the gate. They did not move it.
4. **Repairs.** Conflict: both sides kept. Adapter: one import line became
   three. Tests: imports and one removed mock. No assertion changed.

| | Frozen for 0.1.16 | Change for 0.1.18 |
| --- | --- | --- |
| T3 files | 2 | same 2 |
| Lines in T3 files | +35 −3, after review +37 −3 | the same lines, other context |
| Product module | 734 lines, 7 files | +3 −1, adapter only |
| Tests | 1,045 lines | +4 −9, no assertion |
| Test fixture and picker double | 561 lines | +4 −4, imports |

| Time, wall clock of the agent | |
| --- | --- |
| Conflict, imports and a green type check on 0.1.18 | 1 min |
| Until all module tests were green | 6 min, over 4 of them waiting for tests |
| Reading, module, patch and tests on 0.1.16 | about 50 min, tests and replay scripts included, the outage below left out |

As in issue 10, the author had just written the patch. Expect more after a
month away.

## With the context module

Order: the context patch, then the send patch. Both apply strictly on both
releases. They share only `ChatView.tsx`, in places over a thousand lines
apart. Neither module changed for the other. The shared test shows Claude's row at 150k of
400k while a Boxa wakes, a report of 320k turns it red during the wait, and
one message leaves after ready. Together they touch four T3 files, +69 −12 on
0.1.16 and +70 −12 on 0.1.18.

## Against the compiled patches

The mode, sleep and pre-send part of `scripts/t3-host-lab/web_hooks.py`,
`0689c90` against `77fd544`.

| | Compiled | Source |
| --- | --- | --- |
| Hook lines | 54 | 40 |
| Rewritten for 0.1.18 | 45 of 61 | 0, plus 1 conflict |
| New kind of work in this port | the send moved to a function with positional arguments and a React cache of 155 slots, one had to be added | none |
| Tests | needed a new map of minified names | imports |
| A mistake shows as | a missing match, or a wrong variable that still runs | a type error with a line number |

The time spent on this part of the Lab's port was not recorded.

A warm Boxa send costs one extra request before it (`/wake`) and one status
request after it. HOST in default Auto costs one status request before and one
after. HOST in Supervised or hand-picked Auto waits for nothing. The number of
T3 commands does not change. The Lab makes the same checks.

## Gaps

**The gate covers messages sent from the composer.** These paths do not pass
it, in the module or in today's Lab, and send in the mode shown on screen:
Resume, `/compact` alone, side chats, a queued message that is edited or
promoted. Messages to several models always go Supervised without a wake.
A dictated message that finishes after the user left its thread is refused.
Its text is already in that thread's draft.

**Today's Lab has one of the bugs found here.** Read from its code, not
reproduced: on HOST it keeps the user's choice outside T3's draft too, and its
gate runs only once. Lowering Auto to Supervised while T3 declines an approval
would still send in Auto.

**A check can grow old.** In 0.1.18 T3 may hold a message until its server
connection is back. The Boxa can fall asleep in that time.

**A web client is no permission boundary.** Another signed-in client can still
send anything. That is [issue 03](../../issues/03-upstream-authorization.md).

**Lint of `ChatView.tsx` is at the memory limit.** T3's React Compiler rules
need 7.1 GiB for this one file on 0.1.16 and up to 8.1 GiB on 0.1.18, stock or
patched. If a replay reports `stopped over 8192 MiB` there, that is the reason.
A maintained client needs a build machine with more room.

**Not tested:** the live Lab, a real Boxa, a real provider, two real origins
in a browser, Windows Chrome.

## Recommendation

Issue 10 set limits before this experiment: about 50 lines in T3 and under an
hour of repairs. They were estimates. The result is 40 lines and minutes, on
the part of the client that I expected to break the idea. The review found one
way to send in a higher mode than shown. It took two more lines in T3, not a
restructured send. After that no known case loses a draft, sends twice or
sends in a wrong mode.

So yes, I would move to our own client. Not today, and not as a public fork:

1. **Keep it as patches and modules in this repository.** One patch per module
   and release, ported by a three-way merge. A GitHub fork adds a second place
   to keep current and changes nothing about the merge.
2. **Solve building and delivery first.** This is now the larger unknown. It
   needs a clean build, a digest and an install path like the one the Lab has
   for the official release. The build needs about 5 GiB of memory, T3's complete
   lint 8 GiB, up from 7 on 0.1.16.
3. **Move the remaining Lab hooks one by one**, terminal and command routing
   last. They are not measured. Keep the Lab as the fallback until the client
   has survived one real T3 upgrade.
4. **Put the module's imports below T3's import block, on their own line, not
   above a function.** That was the only conflict.
5. **Split the adapter's T3 types by the package's subpaths** from now on.

Stop if an upgrade needs T3's send function restructured, or if a port takes
more than a day twice in a row. Those two limits are estimates again.

## Review

Codex, `gpt-6.1-sol` at high effort. The first round found two bugs, both fixed
with a test that fails without the fix:

- Permissions lowered after the check, while T3 still declined an approval,
  did not stop the send. It went out in Full Access with Supervised on screen.
- A status request that ran out of time removed the frame a wake was still
  using. The composer would have stayed locked for up to three minutes.

The second round found nothing. A third read only `run.sh` and this file. It
found that two crashed T3 test runs could compare as equal, and that this file
claimed a 0.1.18 replay that had not finished. Both are fixed. Seven kinds of
logs, six of them damaged, went through the new comparison: only the real one
passes. The last round confirmed both fixes and found nothing else.

My own tests found one more bug before the freeze: HOST agents showed the
notice about a sleeping Boxa.

## Memory

The first attempt froze the whole Boxa for an hour: a linter and a browser
test ran side by side. The Boxa has 10 GiB, no swap, and Inner Docker does not
enforce `--memory` ([ADR 0020](../../../../docs/adr/0020-per-project-memory-limits.md)).
`run.sh` therefore runs one step at a time on two CPUs, kills a step that takes
the Boxa over 8 GiB, uses a timeout inside the container and checks that
nothing survived. It counts memory the kernel cannot drop on demand. File cache
is left out, it grows to several GiB here and is free again when needed.

## Run it again

```sh
./run.sh 0.1.16 /tmp/t3-fork-send-0.1.16
./run.sh 0.1.18 /tmp/t3-fork-send-0.1.18
```

Each run needs a results directory that does not exist yet and removes its
container at the end. `summary.txt` has the outcome and the memory peak of
every step.
