# Notes on the packaged client in a browser (part C), 2026-12-27

Raw facts for the final README. The package `5673fe09…c153` ran with the official 0.1.18 server, the
Lab's real launcher and picker, and Chromium, in one container without a network.

**Outcome.** Install, transition and return work, and every message that counted went out once and in the
mode on screen. One thing speaks against using it as it is: **a lower permission choice in a Boxa does not
survive the switch or a new tab, the thread shows Full Access again** (defect 1).

## Replay

```sh
./e2e.sh all /tmp/issue12-release RESULTS        # about 25 min, removes its container
./e2e.sh up /tmp/issue12-release                 # or step by step
./e2e.sh step RESULTS cold seed fill switch1 switch2 switch3 stale
./e2e.sh step RESULTS panel wake host downgrade
./e2e.sh step RESULTS pending page
./e2e.sh step RESULTS terminal
./e2e.sh step RESULTS outage end
./e2e.sh down
```

`RESULTS` gets a log per step, `summary.txt`, snapshots and screenshots. The logs of this run are in
`results/e2e/`. Steps build on each other, in
this order. The results below held in two runs, each in a fresh container: one step by step, and the last one
as the single command `all`, 16 steps, exit 0. Its logs are the ones kept.

Four steps stopped on the way there, each time because of the test:

- `page` and `outage` looked at a page that was just reloading (`client()` in `lib.cjs`).
- `page` once clicked a menu that did not stay open right after another tab was closed. The test clicks
  again and says so. It happened in both clients, in 1 of 12 tries in today's Lab.
- `switch1` once found another Git branch in T3's own empty "New thread" draft. Both clients empty that
  field for a moment after a page load and fill it in again, up to 4 s after the first load. The test now waits for it.

`steps.sh` holds the steps, `lib.cjs` the browser and the counting, `send.cjs` the modules, `stale.cjs`
the open tabs, `pending.cjs` and `differ.cjs` the comparison of both clients.

## Real and simulated

| Real | Stand-in |
| --- | --- |
| T3 0.1.18 server from the official archive, its database and protocol | Docker: `bin/docker` runs commands locally with another HOME. A Boxa is an entry in a file. Putting it to sleep kills its processes |
| The package, `install.py`, unmodified `scripts/t3-host-lab` with `launch.py`, `web_hooks.py`, `picker.py`, `bridge.js`, `wake.py` | `docker-run.sh`, which starts a Boxa, can be held or made to fail |
| Claude Code 2.1.357 and Codex 0.180.0, copied from this Boxa without login or settings | Both model APIs: `api.py`, with invented token counts. No account |
| Chromium 156, headless, one profile for all steps, page on port 39830 and picker on 39831 | Windows: no PowerShell, no WezTerm, no Chrome app |

- `start.py` starts the candidate. It is `launch.py` with one function replaced, so that the server comes
  from `install.py binary`. The unmodified launcher always starts the compiled client.
- Node is no part of the installation. The installer and the candidate's server have no Node in
  their PATH (`steps.sh` prints it at every start). The tests use it, and so does the Lab's picker, as today,
  from `~/.nvm`. Today's launcher also passes that directory to the server.
- `audit.py` is loaded into the picker's Python and only writes down its requests.
- The ports are the Lab's own numbers inside the container's own network, which has only loopback.

**How sends are counted.** Wake requests at the picker's socket, starts at the launcher, turns and messages
in T3's database, and what the real CLI got on its standard input. The mode is read there too:
`--permission-mode` or a later change for Claude, approval and sandbox policy of `turn/start` for Codex.

## Results

| Case | Result |
| --- | --- |
| Install into an empty HOME, start twice | Passed. No Node, npm, curl, gcc or make in the PATH |
| All 1,118 files requested from the server | 1,116 identical. `index.html` is the packaged page plus the settings tag, digest as in `pair.json`. `assets/LICENSE_LIBERATION-DvFkOp_c` is answered with the page, see defect 4 |
| Compiled hooks in the page | None |
| Compiled Lab → candidate → compiled → candidate, new server and browser process each time | Projects, 9 threads, Settled thread, 11 messages, picture, unsent draft with picture, dark theme, all `localStorage`, sign-in and server settings the same. One difference: defect 1 |
| Database | 185 migrations, same schema and same version before, after every switch and at the end |
| Server program | `50835c62…4193` in the archive, the compiled Lab and the pair, before and after |
| Claude at 149k, 150k, 320k tokens | `149k / 400k` green, `150k / 400k` amber, `320k / 400k` red |
| Text and picture into a sleeping Boxa, Claude and Codex | Typing: 0 requests. Start held, Enter twice and one click: 1 wake request with four fields, 1 start, 0 turns. Released: 1 turn in Full Access in the right Boxa with 1 picture |
| Page reloaded while the Boxa starts | 0 turns, text and picture still there |
| Start fails, both | 0 turns, text and picture kept, message shown, nothing sent later. One Enter then sends once |
| HOST, both | Offers Supervised and Auto. Sent in Auto, Supervised, Auto. The CLI got `auto` and `default`, or `on-request/workspaceWrite` and `untrusted/readOnly`. No wake |
| Permissions lowered while the check waits, both, Boxa and HOST | 0 turns, draft and picture kept, reason shown. Sent again: 1 turn in Supervised |
| Permissions lowered while T3 declines an approval, HOST | Codex: 0 turns, draft kept. Claude: nothing in a higher mode, but defect 2 |

**A tab that stays open across the switch**, tested in both directions:

- It reconnects by itself, keeps its draft and still sends once, with one wake.
- 308 scripts of the package are not in the compiled client, and 312 the other way. When the old tab needs one,
  the server answers with the page and the browser refuses it. T3 then reloads the page, and the user is in
  the new client at the place they wanted.
- A normal reload always brought the new client. No page mixed the two.
- Supervised chosen for HOST in that tab is Auto again after the reload. The clients use different
  keys (`boxa.supervised:` and `boxa.mode:`) in `sessionStorage`.

Screenshots in `shots/`: `sleeping-notice`, `waking`, `panel-150k`, `host-picker`, and the notice in both
clients.

## Differences for the user

"Observed" means the same actions in both clients in this container. The list follows `web_hooks.py` and
`boxa-lab.js` hook by hook.

| Feature | Today's Lab | Candidate | Basis |
| --- | --- | --- | --- |
| **Projekty** in the sidebar, Alt+Shift+P | Opens the panel over T3 | Missing. The panel still works at http://127.0.0.1:39831/ | observed |
| Controls in the panel: start, stop, Compose, worktrees, quit | From T3 | Only from that address. Quit there was not tried | read |
| Terminal of a sleeping Boxa | Asks, starts the Boxa, opens the terminal | The drawer closes at once, no question, no reason. The cursor is back in the message field | observed |
| Ctrl+Alt+J, WezTerm tab | Asks the picker. Here it reported a missing WezTerm | Nothing happens | observed |
| Run arrow on a shell block, running Boxa | Runs once, after the prompt is ready | Ran once. Does not wait for the prompt | observed, waiting read |
| Run arrow, sleeping Boxa | Asks, starts, runs | Nothing runs, no reason | observed |
| Agents checked again after a terminal started a Boxa | Yes | Missing, with the terminal hook | read |
| Lower choice in a Boxa | Stays over turns, a reload, a new tab and a browser restart | Stays over turns and a reload. New tab: Full Access. A browser restart should do the same, by its storage | observed, restart read |
| Lower choice on HOST | Stays over a reload. New tab: the default | The same | observed |
| Preheat | Hints while the page is used. First send to a running Boxa waited 0.11 s | No hints. It waited 1.5 to 1.8 s | observed |
| Sleep notice | Small green line in Czech, no buttons | T3's yellow banner in English with Refresh, provider setup and close | observed |
| Picker gone | HOST falls to Supervised in 3 to 4 s and sends. A Boxa send is refused, draft kept | The same, 4 to 5 s | observed |
| Picker back | Boxa mode after 10 s | After 1 to 2 s | observed |
| Lab restarted, message sent meanwhile | Not sent, draft kept, also not sent later. The next Enter sends once | The same | observed |
| New browser profile | Limits, context and branch switched on, draft context strip kept | T3's defaults | observed |
| Context and cache rows | Czech | English, same numbers and colors | observed |
| Texts of the picker | Czech | Still Czech, so the candidate mixes languages | observed |
| Several models in one message | Only Supervised | Only Supervised | read |
| WSL editors and links, keep-awake, Git settings, provider routes, MCP, history | In `launch.py`, the picker and the launchers | Unchanged if the launcher only gets another server path | read, not run on WSL |

Two statements in `../fork-send/README.md` do not hold for the rendered 0.1.18 Lab: it does **not** forget
a lower Boxa choice after one turn, and a missing picker makes HOST fall to Supervised there too.

## Defects

1. **Candidate: a lower permission choice in a Boxa is lost.** In today's Lab choose Supervised in a Boxa
   thread, switch, open the thread: Full Access. Or choose it in the candidate and open the thread in a new
   tab: Full Access. Reason: the module keeps the choice in `sessionStorage` of one tab, today's Lab in
   T3's own draft in `localStorage`. Replay: `fill` and `switch1` (`lowerMode`), `page`. It raises
   permissions without the user, so it should be decided and fixed before a trial.
2. **Candidate, small: a text can arrive and stay in the draft.** Claude on HOST waits for an approval. Choose
   Auto, send, and lower to Supervised before the server answers. T3 hands the text over as the reason of the
   refusal, inside the running Supervised turn. The module then keeps the draft, so the user may send it
   twice. Replay: `pending`.
3. **Today's Lab: the suspicion of issue 11 is confirmed for Codex.** Same steps with Codex on HOST: the turn
   goes out in Auto (`on-request/workspaceWrite`) with Supervised on screen. The candidate refuses it.
   With Claude it did not happen, T3 gives it the text inside the running Supervised turn. The server was frozen with a signal for
   about two seconds to make the window. Belongs to `t3-lab-permissions/01`. Nothing fixed here.
4. **T3's server, no effect on Boxa:** a file without a suffix is answered with the page. The official client has
   the same file.

In `install.py` I found no defect and changed nothing. One consequence of the missing terminal hook: when
the drawer closed, a command typed for the terminal went into the message field and Enter started the Boxa
and sent it to the agent. That happened to my own test.

## Resources

| | |
| --- | --- |
| Highest usage of the whole Boxa | 1,789 MiB (`page`), 266 to 288 MiB before each step |
| Time | cold 49 s, seed and fill 79 s, three switches 110 s, open tabs 100 s, modules 240 s, comparison 840 s |
| Limits | two CPUs, one step at a time under `guard.sh`, no step stopped by it |
| Disk in the container | Lab with both clients 1.2 GB |

## Not proven here

- Real Containers: cold start time, timeouts, stop during a turn, launch wrappers. The wake here takes
  as long as the check of the agent.
- WSL and native Linux: Windows Chrome and its app window, WezTerm, editors, keep-awake, sleep of the computer.
- Real logins, usage limits, real token reports, long histories.
- Permissions lowered during a picture upload, or in a Boxa while an approval waits. Resume, `/compact`,
  side chats and queued messages do not pass Boxa's check in either client and were not tried.
- `hostComposerMode` "approval-required" with a real HOST turn. All browser tests with agents used "auto".
- Other browsers, two browsers at once, and a switch while a turn runs. Install and rollback refuse a running Lab.
