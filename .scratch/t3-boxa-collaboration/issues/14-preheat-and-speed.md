# 14 — Prepare models in the background and match the speed of today's Lab

Status: done

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) · [Issue 13](13-client-home-modes-send.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

The first `/wake` to a running Boxa took 104 ms in today's Lab and 1,660 ms in
the package of issue 12, because the module never sends the `preheat` flag.
`bridge.js`, `picker.py`, `wake.py` and `ready.cjs` already understand it.

- Send the flag with the state request as `scripts/t3-host-lab/wake.js` does:
  limited in frequency, only for a visible and used page, no input or target in it.
  Rendering never waits for it. It never starts a Boxa.
- Keep the check at the time of sending unchanged, including a replaced container.
- A short A/B of the compiled client, the new one without and with preparation,
  under equal conditions and with the caches brought to a known state between variants.

## Acceptance criteria

- [x] Opening and typing in a sleeping Boxa cause no start and no text or model request. Several tabs and a hidden tab do not multiply the requests. The test counts them.
- [x] A container replaced after the preparation is checked again before the message leaves.
- [x] Measured separately for each variant: first send right after opening, first send after 8 s, repeated send, send that wakes a Boxa. For each: `/wake`, Enter to a visible reaction, Enter to the CLI's receipt. With count, median and worst time.
- [x] After preparation the new client is not slower than the compiled one beyond the spread of the measurement. Otherwise the reason is found and fixed.
- [x] The report says that times are from isolation and which ones need the host.

## Blocked by

[Issue 13](13-client-home-modes-send.md)

## Comments

### 2026-12-28 — Done, the prepared client is as fast as the compiled one

The state request of `modules/send/picker.ts` carries the flag on opening and then
every 40 seconds while the page is used. All tabs share the time of the last one.
A page whose picker did not answer yet asks again after 5 seconds. The host parts
and the compiled client are unchanged. The package is `0.1.18-boxa.3`, `clientDigest`
`cf39cae4…`.

**Times in milliseconds, median / worst.** Six rounds of about 8 minutes, the order of the
clients another one in each. Server and browser started anew for every client, a new
picker and a new thread for every first and every waking send. Claude only.

| Send | Client | Count | `/wake` | Enter to a visible reaction | Enter to the CLI |
| --- | --- | --- | --- | --- | --- |
| first, at once | compiled | 12 | 2007 / 2114 | 2151 / 2266 | 3018 / 3220 |
| | new, not prepared | 12 | 1606 / 1691 | 1764 / 1832 | 2643 / 2830 |
| | new, prepared | 12 | 2011 / 2158 | 2172 / 2336 | 3087 / 3741 |
| first, after 8 s | compiled | 12 | 187 / 213 | 333 / 391 | 1139 / 1335 |
| | new, not prepared | 12 | 1523 / 1672 | 1680 / 1871 | 2667 / 2985 |
| | new, prepared | 12 | 191 / 233 | 334 / 384 | 1222 / 1347 |
| repeated | compiled | 24 | 131 / 144 | 189 / 210 | 387 / 518 |
| | new, not prepared | 24 | 129 / 252 | 195 / 299 | 400 / 561 |
| | new, prepared | 24 | 130 / 163 | 190 / 223 | 370 / 420 |
| wakes a Boxa | compiled | 12 | 2145 / 2264 | 572 / 585 | 3136 / 3290 |
| | new, not prepared | 12 | 2150 / 2364 | 18 / 21 | 3216 / 3524 |
| | new, prepared | 12 | 2138 / 2235 | 17 / 19 | 3256 / 3469 |

`e2e/measured.cjs` fails when the median of the prepared client is above the compiled
one by more than the middle half of the compiled times. It passes for all twelve pairs.
Enter to the CLI is 69 to 120 ms later in the three kinds of send that start a CLI, always
within that spread. T3's server recorded the same events for both clients. A control
run with 22 first sends each gave 1161 and 1190 ms, the mean from the picker's answer to
the CLI differed by 7 ms (95 % between -50 and 64), so nothing was left to fix there.

**Found and fixed on the way.**

- The first run was slower when a send wakes a Boxa, 3204 against 3473 ms. The start
  notice was a T3 toast. Its spinner, blur and transitions cost about 350 ms of CPU in a
  browser that draws in software. The sleep notice now changes its text in place.
- That change let the React compiler process `useBoxaSend`, and Auto by hand on HOST did
  not show. The module tests caught it. The choice is now read through the store.
- For a sleeping Boxa the list of agents called them "Limited" when T3 had checked them
  shortly before. The compiled Lab does not. Same rule now (`modelsRetained`).

**Tests.** Types, format, lint, module tests 140 of 140. Browser run 19 of 19 steps,
461 expectations, 0 failed, 219 more in the measurement. New step `preheat`: 90 seconds
of typing in a sleeping Boxa give 3 flags, no start, no wake, no model request, and the text
in no log. Three visible windows ask as often as one, hidden ones not at all. A replaced
container is checked before the turn reaches the CLI, with and without an earlier send.
Highest use of the whole Boxa 4,244 MiB in a build, 2,071 MiB in the browser run. The guard's
memory limit stopped nothing. Two diagnosis runs of mine ran into its time limit.

**Simulated.** All times are from isolation: Boxes, their start (nearly instant here) and
the `docker` command, both model APIs, 2 CPUs, a browser without a graphics card. "Not
prepared" is the same package, the flag is removed in front of the picker.

**Needs the host.** Enter to the CLI with real logins, the start of a real Container, many
running Boxes, Chrome on Windows over WSL. Only the difference between the clients
is a result here, not the absolute time.

**Known limits.**

- A send in the first two seconds after opening meets the preparation still running and
  waits about 400 ms longer than without one. The compiled Lab does the same. A fix
  belongs into `wake.py`.
- Windows opened in the same moment may each send the flag. The picker looks once. Every
  visible window still asks for the state each 10 seconds, as before and as in the compiled Lab.
