# A source fork of the T3 web client, measured on one feature, 2026-12-27

**Result.** One Boxa module for Claude context and prompt cache works in the
real Thread details of 0.1.16 and 0.1.18. The product code moved without a
change. The integration patch needed two lines, the test fixture about 40.
The frozen patch did **not** apply as is.

**Recommendation.** Try a second feature before deciding, and make it the send
gate. Do not move the Lab yet and do not open a GitHub fork. Reasons below.

## What is here

- `0.1.16/` is the frozen bundle: `module/` goes to `apps/web/src/boxa`,
  `integration.patch` changes three T3 files. It was frozen at 12:45:56 UTC,
  before its author opened the 0.1.18 web source.
- `0.1.18/` is the port: its own `integration.patch`, and `module.patch` for
  the frozen module.
- `run.sh` and `steps.sh` replay one release from the official source in a
  disposable Inner container. Everything after the dependency install runs
  without a network and with an empty HOME.

`integration.patch` contains a few lines of context from
[T3 Code](https://github.com/pingdotgg/t3code), MIT License, Copyright (c)
2026 T3 Tools Inc.

| Release | Commit | Node | pnpm | `pnpm-lock.yaml` SHA-256 |
| --- | --- | --- | --- | --- |
| 0.1.16 | `64fe9a63cd58b36bf61ef950796c1a2f7fcfcbff` | 26.14.0 | 12.26.0 | `0452ab42…5ec2` |
| 0.1.18 | `54edf6af83e72fefa86c2977afdd762b9075101c` | 26.15.1 | 12.26.0 | `dc75af18…efe4` |

`steps.sh` holds the full pins, `*/SHA256SUMS` the digests of both bundles.
The browser is Debian's Chromium 156, because Playwright's download host is
not on the Allowlist. It is the same major version Playwright asks for.

## How it plugs in

T3 hands its context snapshot and the provider's live report to
`BoxaThreadContext`. That component renders T3's own row, with a different
scale and color, and adds a cache row built from T3's `UsageRow`. The three
upstream files gain one prop, one component swap and one small slot (`tone`,
`note`, `children`).

The extension is on only when the page has
`<meta name="boxa-lab" content='{"claudeContextDisplayLimit":400000}'>`.
Without the tag, or with an invalid value, the user gets T3's row.
Copy is English, as Boxa's UI rule asks. The Lab's current rows are Czech.

## Results

Two clean replays with `run.sh`, one per release.

| Step | 0.1.16 | 0.1.18 |
| --- | --- | --- |
| Stock `check`, T3's tests of the touched area, web build | passed, 10 tests | passed, 12 tests |
| Frozen 0.1.16 patch on the clean tree | applies | refused |
| Extended `check`, 28 Boxa tests plus the same T3 tests, build | passed, 38 tests | passed, 40 tests |
| Native row without the meta tag, stock against extended | identical HTML | identical HTML |
| Extension removed again | stock source restored | stock source restored |

`check` is T3's own format, lint and type check of `apps/web` and
`packages/client-runtime`. No upstream check failed on either stock tree.

The browser tests start the whole T3 app through its in-process test
environment, open Thread details and read the rendered row:

- 149,999, 150,000, 319,999, 320,000 and 408,000 tokens of a 1M window, and
  100,000 of a 200k window. Colors are compared as painted, not by class name.
- The native compaction tick, the real token count and the model window in the
  tooltip.
- Claude in a Boxa and on HOST change. Codex, another Claude instance and a
  thread without usage do not.
- Cache countdown on a controlled clock: 5 minutes to expiry and beyond,
  explicit expiry, unknown lifetime, a report older than a compaction, a
  switch between threads, one row only, timer gone after unmount.
- A zero limit keeps T3's scale. No meta tag gives HTML identical byte for
  byte to the stock build's, for Claude and for Codex.

## The upgrade

1. **Frozen patch first.** `git apply` refused it. ChatView failed because the
   line above ours was removed. ThreadDetailsUsage failed because the import
   block we had extended was rewritten. ThreadDetailsPanel applied.
2. **Same change as a merge.** With the 0.1.16 files as the base, a three-way
   merge has one conflict in one file: that import block. This is what a real
   fork would see.
3. **After `patch` with fuzz.** The type check found the missing import and
   three broken lines in our tests. It found nothing in the product module.
4. **Repairs.** One import line in the patch. In the fixture: T3 dropped the
   `@t3tools/contracts` entry point, removed a module we mocked, and its fake
   client now looks handlers up per call.
5. **What only a test showed.** 0.1.18 reads the row's details to screen
   readers from a separate list. Our "Boxa scale" note was missing there.
   Types and build were green. That is the second added line.

| | Frozen for 0.1.16 | Change for 0.1.18 |
| --- | --- | --- |
| T3 files touched | 3 | same 3 |
| Lines in T3 files | +32 −9 | +33 −9, two lines new, one edited |
| Product module | 217 lines, 3 files | 0 |
| Tests | 358 lines | +1 −8, assertions kept |
| Test fixture | 266 lines | +39 −25 |

| Time, wall clock of the agent | |
| --- | --- |
| Reading T3, writing module, patch and tests for 0.1.16 | 14 min, waiting for tests included |
| Repairs from the first failed apply to green tests on 0.1.18 | 5 min, two test runs included |
| One replay of `run.sh`, mostly checks and builds | about 6 min |

These are single measurements by an agent that had just written the patch.
A person coming back after a month will need longer.

## Against the compiled patches

Only the context and cache slice of `scripts/t3-host-lab/web_hooks.py`,
`0689c90` against `77fd544`. Its logic in `wake.js` is 46 lines.

| | Compiled patch | Source patch |
| --- | --- | --- |
| Edits on 0.1.16 | 6 string replacements in one minified file | 3 files |
| Survived to 0.1.18 | 1 of 6, 3 new ones needed | 9 of 10 hunks, two of them with fuzz |
| Names to rediscover by hand | all minified locals, React cache slots 39 to 41 and 808 | none |
| What catches a mistake | digest, unique match, tests on extracted code | types, lint, build and the rendered app |
| Known miss | the panel's memo ignored a changed cache lifetime | the screen reader note |

The time spent on this slice during port 02 was not recorded, so there is no
time comparison.

## What this does not settle

- **The hard part of the Lab.** Most of its web patches guard sending, pick
  permission modes and wake a Boxa. Those sit in ChatView, where 1,136 diff
  lines changed between the two releases. This slice needs one line there.
- **Building and shipping.** The Lab now patches a verified release. A fork
  has to build the client with a pinned Node and dependencies from npm.
  These runs had a 9 GB memory limit.
  A 0.1.18 client built with T3's documented `.env.example` values matched the
  release in size (162 and 161 MB) and nearly in file count (1,120 and 1,118),
  but only 175 files were byte-identical. I did not look for the cause. So our
  build cannot be checked against the release digest, and it needs its own
  provenance. A build without those values has T3 Connect switched off.
- **Server authorization.** A web client shows and hides. It cannot let HOST
  Auto send to a Boxa in Full Access, and it cannot stop another signed-in
  client. The refusal in [issue 03](../../issues/03-upstream-authorization.md)
  is in the server, and nothing here changes that.
- Real provider data, the live Lab, Windows Chrome and other languages were not
  tested. The final layout was checked by eye on 0.1.18,
  in the light theme with a fallback font. On 0.1.16 the cache row was shortened
  after the last screenshot.

## Recommendation

The source patch is clearly better than editing compiled code. Types found
most breaks in seconds, the feature code did not change, and nobody had to
read minified names. That is enough to continue, not enough to move.

A single easy feature flatters the approach. **Next, port the send gate**
(mode, provider check and wake before send) the same way. Continue if it needs
fewer than about 50 upstream lines, keeps the user's draft on every failure,
and moves from 0.1.16 to 0.1.18 with repairs under an hour. Stop if T3's send
hook has to be restructured. The limits are my estimates, not measurements.

I would change the design in five ways.

1. **Patches in the Boxa repository, no fork on GitHub.** Keep `module/` and a
   small patch series per release, as here. Port with a three-way merge
   instead of `git apply`, which turned one conflict into two rejected files.
2. **One door in each direction.** T3 files import only from
   `boxa/slots.ts`. Boxa modules import T3 only through `boxa/t3.ts`. A
   renamed T3 module is then fixed once.
3. **Never extend an upstream import block or type list.** Our own type on its
   own line would have avoided the only merge conflict.
4. **A smaller test fixture.** It was the most expensive part of the port. Two
   or three tests through the full app are enough, the rest can render the
   module with plain props.
5. **Build once, verify everywhere.** Build in a clean container, publish the
   result with a digest and let the Lab install it as it installs a release
   today. Users should not compile T3.

No runtime plugin loader. With one owner and a pinned release it adds a
versioned API and removes no patch.

If collaboration later needs a change in the server, treat that as a separate
decision. It means building and trusting the server binary too.

## Run it again

Inside the Boxa, with Inner Docker and the default Allowlist:

```sh
./run.sh 0.1.16 /tmp/t3-fork-0.1.16
./run.sh 0.1.18 /tmp/t3-fork-0.1.18
```

Each run needs a results directory that does not exist yet, removes its
container at the end and exits non-zero on any failure. `summary.txt` has the
outcome, `frozen-apply.txt` the refusal of the frozen patch on 0.1.18.
