# WSL host checks on aeddf9c

2026-12-29 · [Issue 05](issues/05-host-release-check.md) · [Host plan](HOST.md) · [Offline result](RESULT.md)

**Archive note (2026-12-29).** Issues 01 through 08 are complete within their recorded scope. The original findings below were followed by the [H recheck](#h-recheck-on-d1c2a25--2026-12-29), [H7](#h7-recheck-on-6f9af38), [K1 and K2](#k1-and-k2-on-6869d7e) and [K3](#k3-on-ca3b886). The last code checked was `ca3b886` on WSL2. The limitations of I and J still apply.

**A through G passed within the scope below. H exposed a false emergency countdown after cancellation. I and J have partial evidence. Hold release for H1.** The owner decides separately.

## Scope and isolation

- The owner authorized preparing the fixture, stopping the test Project normally and starting it again for A. The owner separately approved B and C, then continuation through the remaining safe checks on disposable resources only. Live operations and publication remain outside scope.
- Code `aeddf9c0d7146aacecf585d3f5cda1561943d728`, HEAD `826083623ee5833e99d66e52c3d9656352d061ca`. No diff outside the tracker. Reference `3c4e46dce924b2419c513f757ac8d79c52d6a0e2` matched the clean installed clone. Both CLI versions ran from Git archives. The CLI files matched the corresponding commits. Detached notification and OOM sweeps were disabled in the private archives.
- Ubuntu 24.04 on WSL2, Docker Desktop 29.10.1, existing image `305b1dc01648`, Inner Docker 29.10.2. One new Project `rs05-8260836-a` with 2 GiB and no extra swap, private HOME, config, network, CA outside system trust, six Project volumes and five private substitutes for shared volumes. A second directory remained empty. No second T3 server ran during A through G. Later tests used one private instance at a time. The candidate's `regular_container` startup path was used throughout, with the local T3 0.1.18 binary mounted read-only.
- The Docker wrapper scoped the inventory, checked the full ID and test label, constrained each stop and removal to its authorized ID, and stood in for shared infrastructure. The reference requested the name and the candidate requested the ID. The wrapper passed the verified ID to Docker for both. The old and new CLI each ran at the prompt of an interactive Bash session on a pty under WSL. The child was the terminal foreground group leader and its parent the session leader. No host sudo was used in A. A stand-in would deny it and logged no invocation.
- Setup had two failures before timing. The wrapper initially failed to flush a simulated Traefik listing, so startup refused port 80. The corrected wrapper used an internal-only bridge. The image then refused initialization because it could not detect the host network. Removed that exited fixture by its verified ID and replaced its empty bridge with a separate ordinary Docker bridge. The real firewall initialization succeeded. The Compose probe used no network. No production service or firewall change.

## A · Healthy named shutdown

One comparison, reference first. Each run had a fresh Inner Compose probe with a 24 s stop grace and a two-second TERM handler. The CLI needed no further input. Times include the guard and Docker client overhead. They are single observations, not a latency guarantee.

| CLI | Exit | Time to outer request | Stop elapsed | Inspect / exec / stop / rm calls | Subsequent startup |
| --- | ---: | ---: | ---: | --- | ---: |
| `3c4e46d` | 0 | 3.769 s | 4.425 s | 2 / 4 / 1 / 1 | 11.242 s |
| `aeddf9c` | 0 | 3.945 s | 4.709 s | 8 / 4 / 1 / 1 | 11.159 s |

The candidate took 0.284 s longer in this pair. Both services recorded ready, TERM and end, in order. Both ordinary stops removed the original Container after exactly one outer stop, without a countdown, emergency request or automatic restart. The explicit new starts returned 0. All six volumes retained their names and creation times. The sentinel inside the history volume and the Project marker survived both cycles. The Inner service list was empty after both starts. TLS key mode, certificate verification and test routes passed. The first mount appeared literal, the subsequent two were translated by WSL.

| Point | Outer ID | StartedAt (UTC) |
| --- | --- | --- |
| Before reference stop | `9062ab1abf09b802624264b2673782923c9ad25814834cae15f3dc66d79e187a` | 2026-12-29T18:07:22.87316336Z |
| After reference, before candidate stop | `77f17ce69e0e5405eb5a3049a8021cdaa1bd70893caa5ae596e060c46a2be597` | 2026-12-29T18:08:31.09296943Z |
| After candidate, before parking | `5ffebdeb2d0e118ebe9cf67dc3b42d496fa59651221436b511c1906302854e06` | 2026-12-29T18:09:06.769540204Z |

After checking the data, an ordinary named stop of the idle fixture took 2.379 s and returned 0. No test Container remained. The eleven private volumes, empty test network, private tree and call logs were retained for the next check. Final teardown remains open. The live development Boxa, DNS and Traefik had identical IDs, start times and limits before and after. The live T3 and picker retained their PIDs, process start ticks and loopback listeners. No access to their APIs, no update or restart.

## B · Stop and removal without a password prompt

On 2026-12-29 the owner approved B for `rs05-8260836-a` only. Real Docker Desktop in the same WSL environment as A. The CLI, broker and browser closeout script matched the candidate. A guard checked each requested change against the fixture. The CLI ran under a new interactive Bash on a pty each time, with no answers to prompts.

| Operation | Elapsed | Exit | Evidence |
| --- | ---: | ---: | --- |
| Ordinary stop without browser state | 2.372 s | 0 | No sudo call. One stop by full ID, one removal, all six volumes retained. |
| Stop with simulated Agent-browser cleanup denial | 2.683 s | 0 | Two noninteractive probes were refused. One stop by full ID, one removal, six volumes retained. |
| Named removal with no archived logs | 2.039 s | 0 | No sudo call. Six verified Project volumes, private routes, HTTPS artifacts and test registry entry removed. Source files survived. No Docker stop or exec. |

The two starts took 11.139 s and 11.138 s. Both recovered the history sentinel and the six original volume creation times. Neither had an Inner workload.

| Before stop | Full ID | StartedAt (UTC) |
| --- | --- | --- |
| No browser state | `fe8a64e0363463e1c78da5a0603225b695f97425e183983ffa84ccde4fdef024` | 2026-12-29T18:20:27.493413191Z |
| Synthetic session | `94a91383278ede53e338b7913a200f77f43901a09a1cd27987490f59d879a520` | 2026-12-29T18:21:06.909133014Z |

- A separate read-only probe with real `sudo -n -k /usr/bin/test -e` on the test witness succeeded on a fresh pty while ignoring cached credentials. This establishes permission for that command only. No global invalidation or sudo policy change.
- The CLI tests guarded sudo via PATH. For the failure case a synthetic session in the private HOME used unreachable process IDs, no display, no live relay and no firewall grant. The guard recorded both `sudo -n test` probes and simulated refusal. Neither probe touched real browser files. The actual broker retained the session state. The CLI reported that log and profile files were unchecked, repeated the incomplete cleanup after the stop and printed `Finish it: boxa agent-browser stop rs05-8260836-a`. No interactive invocation occurred.
- Two harness preparation errors in generated Python were fixed before the simulated stop. Neither ran a stop or removal. Each operation above ran once.
- Before removal the guard verified name, label, creation time and absence of consumers for each of the six volumes. After removal the synthetic session record was still present. It was parked outside the test HOME for J. No real session was opened. A live browser, actual denied sudo, display access, firewall access and removal of existing archived logs remain unverified on this host.
- At the end of B no test Container or Project volume remained. Five shared substitutes and the empty private network still match the setup inventory. The private tree is kept for C through J. The live development Boxa, DNS, Traefik, T3 and picker retained their original IDs or PIDs and start times. No change to the live installation.

## C · Early recovery after a real cleanup timeout

Passed on WSL2. After B removed the original volumes, the same disposable Project started once in 11.708 s with six fresh labeled volumes and a new history sentinel. The outer ID was `191302d61b8b4e451bbf73a2bec8134bb23eb54df3de38923ec0145ae8e6d904`, started at `2026-12-29T18:32:04.461622093Z`. The ID and start stayed fixed through the last check before the ordinary stop. The Inner Compose service `rs05check-probe-1` used no network and had 24 s of stop grace.

A test wrapper held the real shutdown helper inside the original `docker exec` for 121.713 s. The CLI, its deadlines, its late-result file, the terminal and Docker were real. The delay did not require a slow engine or memory pressure. One setup command had a duplicate heredoc terminator. The generated files were verified before use. A separate post-stop query for an optional image field was corrected before the read-only sentinel check. Only one stop ran.

| Elapsed from the prompt | Observed |
| ---: | --- |
| 1.378 s | One cleanup request entered the wrapper. |
| 121.688 s | The CLI reported that inner cleanup had exceeded 120 s and might still be running. It said no outer stop had been sent, showed a check command, explained the risk and counted down from 120 s to 119 s. |
| 123.036 s | Released the wait after verifying that the same service was still running. |
| 125.639 s | The helper had returned 0. The service recorded ready, TERM and end in order. The original CLI result file said `done 0` before the keypress. |
| 125.977 s | Sent `r` once, before the first automatic 15 s recheck. |
| 126.105 s | The CLI checked the late result once and reported that ordinary shutdown could continue. |
| 126.575 s | One ordinary `docker stop` by the original full ID. |
| 127.088 s | One ordinary `docker rm` by the same ID after exit. |
| 127.344 s | Exit 0, 1.367 s after the keypress. |

The guarded CLI trace had four lists, eleven inspections, five execs including the late check, one stop and one removal. No repeated cleanup, emergency request, kill, sudo call or automatic restart. The ID and name were absent afterward. All six volumes retained their names, creation times and labels. A one-shot offline reader mounted only the test history volume read-only and verified the sentinel after removal. The reader exited and was removed. The Project witness survived.

At the end of C no test Container remained. The network was empty. The six volumes and five private substitutes were kept for the following checks. The live development Boxa, DNS and Traefik retained their IDs, start times and limits. T3 and picker retained their process identities and listeners. The installed clone stayed on `3c4e46d`. The automatic 15 s check and expiry of the second 120 s countdown were not exercised in C.

## D · Cancel at the terminal

Passed. After the C stop the same Project started in 11.091 s and recovered the history sentinel. The outer ID was `81a54c0cc5431570cf0a8db01abaa0408aac21a3181f067f3647ea129fe889e5`, started at `2026-12-29T18:49:13.297396628Z`. One new isolated Compose service per attempt. The same gated helper and real deadlines as C.

| Key | Window after | Key after | Prompt after key | CLI exit |
| --- | ---: | ---: | ---: | ---: |
| `c` | 121.694 s | 122.662 s | 0.131 s | 1 |
| Ctrl+C | 121.684 s | 122.656 s | 0.247 s | 1 |

Both showed 120 s and 119 s remaining. Each CLI started one cleanup, sent no outer stop and made zero further Docker calls after the key. It explained that inner cleanup had already started and could continue. Terminal settings matched the initial prompt and a new command typed on that pty returned the expected marker and status. After the CLI returned, the test released the existing cleanup. In each run the helper finished once with `done 0` and the service logged TERM and end. The same outer ID, start time, all six volumes and the history sentinel survived both cancellations. Cancelling does not undo work already sent.

## E · Unattended expiry and ordinary restart

Passed with real time. Same outer ID and start as D. The private guard delayed the one inner cleanup beyond both limits. No keystroke or CLI override during the countdown.

- Recovery first appeared at 121.709 s. Seven checks of the pending result. The wrapper passed exactly one `docker stop -t 10` with that full ID at 242.039 s, 120.330 s after the window opened. One final inspect followed. No later exec, kill or removal by this stop.
- Exit 0 at 244.685 s. Docker showed the same ID and start, exited with code 0, OOMKilled false. The gated helper never entered the real shutdown script. This probe recorded TERM and end during the outer stop. Other services have no guarantee of a graceful exit. Shared infrastructure was simulated and left alone.
- A plain CLI start from the Project directory returned an interactive shell as UID 1000 in 7.412 s. One start, same ID, new start time `2026-12-29T18:59:00.5367592Z`, no recreation. The guard resolved the requested name to the verified ID. All six volumes and the history sentinel survived. The same Inner service was present and exited. The test explicitly started it again for F.

## F · No automatic stop from a script, a pipe or a destructive cleanup

Passed. Same outer ID and second start time from E throughout. A real foreground terminal ran a Bash script, a pipeline with the CLI reading from it, then an interactive named stop with `--clean`. Each inner cleanup reached its actual 120 s timeout.

| Case | Elapsed | Result |
| --- | ---: | --- |
| Bash script | 121.836 s | UNKNOWN, exit 1 |
| Pipe | 121.856 s | UNKNOWN, exit 1 |
| Named stop with `--clean` | 121.892 s | UNKNOWN, exit 1 |

No countdown, outer stop, removal, or deletion of data. Each message gave a status check by ID and explicit retry command. The destructive variant kept the switch in its retry advice. The three pending helpers were released separately after CLI exit. Each completed once. After each run the outer identity, volume times, sentinel and Project witness matched. The initial pipe harness mistook the terminal resize redraw for the returned prompt. That attempt made only one list call. Waiting for the actual result fixed the harness.

## G · A lookalike alongside a real Project

Passed. The bulk CLI had a deliberately unavailable default socket. Only the guard could reach Docker and only the inventory query could list the two fixtures together. Stop and removal were restricted to the one real test Project by full ID, start and label. No live bulk operation ran.

- The original ID and second start time from E matched through the stop. One ordinary cleanup, one stop and one removal. The Inner service logged TERM and end. The six volumes remained, with the sentinel checked again at the next startup.
- The second fixture was an inert, offline sleep process without Boxa metadata, named `boxa-rs05_59fadbc43`, ID `cd2dbbd42640f88890fef22a5a125a000379c9bf5dfdf5bc9ecc0de45699070e`, started at `2026-12-29T19:06:36.300732014Z`. Read-only inspections only. It retained that ID, start and running state after the CLI ended. It later exited on its own and auto-removed.
- Exit 1 in 5.039 s. `LEFT ALONE` identified the exact name, state, hostname mismatch and how to inspect the ID. `INCOMPLETE` named it again after reporting the healthy stop. The similar name did not prevent that stop.

## H · Recovery in the isolated panel

**Finding H1. The server refused the stale action, but the panel can still offer it and count down after cancellation.** Treat this as a user-facing release issue. The tested cancellation did protect the Project.

After G the same Project started in 11.073 s with ID `0fa04589a79b87392f21579b4cf57765ee94abc5d8f08b6fb723ea01ee46c5f8`, started at `2026-12-29T19:06:53.837826548Z`. The ID and start stayed fixed throughout H, J and the negative Quit check in I. The six labeled volumes, history sentinel, test service and witness were still present.

- Real T3 0.1.18 with private data, empty server HOME and a new loopback port per run. Real picker HTTP handler on a separate port, with a test session, restricted endpoints and a catalog containing the fixture. The guard delayed the inner Docker probe past its 10 s limit. No real engine freeze or pressure. The file-only warning in the first run used the synthetic state from B.
- Separate HTTP clients saw the same operation and recovery window, 120 s then 118 s after fetching the page assets and listing again. Reconnecting to progress kept the same ID and remaining time. Czech stage, reason, next step and risk were present. The actual picker renderer showed all three choices in isolated DOM tests. These were HTTP clients and DOM fixtures. No desktop, real browser tabs, browser pairing or RC1 frame.
- Cancel returned the operation error describing the cancelled action. The row said the Project was still running and preparation might already have closed Allow-for or Agent-browser. A later `now` for the same window got HTTP 409. No outer stop or removal was sent, and the Lab remained available.
- **Observed on the first run without injected scheduling.** Progress said `done=true`, `ok=false`, `state=cancelled`, `sent=false` and still included `recovery.left=118`. Rendering that exact response showed “Znovu ověřit”, “Zastavit nouzově teď” and “Skrýt”. Three simulated seconds later the text still warned of an emergency stop in 115 s.
- A second run without browser leftovers cleared the window normally. Delaying only the worker's final `RECORD.row(..., window=None)` by 650 ms reproduced the stale countdown without leftovers, still present 2.5 s after cancellation. No candidate file was edited. This depends on ordering.
- In `scripts/t3-host-lab/stopping.py` the cancellation loop can settle a waiting turn before the worker clears the window. `Record.finish` marks it done and `Record.row` then ignores the late update. `picker.js` renders any remaining recovery object. Suggested regression test with a barrier in the worker, asserting no recovery after settlement, including after reload and while another target is finishing. Keep the existing refusal of stale actions.

## I · Isolated Quit

Passed for the real stall, the unverified outcome and the observed closing order. Partial for the second Project and desktop integration. The real fixture was the same start as H.

- **Unknown result.** The guard returned an error for the CLI's targeted identity inspection. The handler returned HTTP 409, reported an unverified outcome and showed a status check by full ID. No stop, removal, or automatic retry. The fixture, isolated T3 and picker guard were still running. The test subsequently closed only its isolated server.
- **Expiry.** A synthetic healthy target ran through the same scheduler, with a stub for its Docker work, so that no second real Boxa was needed. It finished about 1.07 s after the start of confirmation, while the real fixture waited on a deliberately delayed inner Docker probe. The Lab stayed available throughout the countdown. At 120.637 s after the first observed recovery window the guard passed one `docker stop -t 10` by full ID to the real engine. No kill or removal.
- The actual CLI and handler reported the real fixture as kept and the simulated target as stopped. The real fixture had the same ID and start, exited with code 0, OOMKilled false. All six volumes remained. The history sentinel was independently read from the volume mounted read-only after exit.
- The isolated T3 process and its listener had ended before the picker sleep guard closed. Its thread joined before the simulated window close callback. HTTP returned success. The test Lab had keep-awake disabled, so the real guard thread ran without touching any native daemon. No Windows window was opened. Shared infrastructure was absent from the test inventory at Quit. A second real Boxa, a native lease and an actual Windows app close remain unverified.

## J · Agent-browser warnings

Partial. The B fixture had only unchecked log and profile files, without any real access grant. Restoring that state for H and simulating both noninteractive sudo denials produced `files-unknown` in the actual stop report and the operation row. **After restarting the isolated Lab it was gone.** This does not meet the literal J expectation for every leftover. The implementation and `docs/t3.md` deliberately distinguish old files from possible open access. Align the plan with that distinction or decide to change the behavior. No real sudo, display grant or firewall change during these checks.

To test a possible open access separately, a synthetic `browser firewall-rule` line went through the candidate report parser for the same fixture. After restarting the real test server and picker the notice had the same ID and kind. The renderer offered “Beru na vědomí”. Acknowledging that ID via HTTP cleared progress and the on-disk notice. This did not test a real firewall rule or its cleanup.


## Guard call traces

Each letter below records a Docker invocation by the guarded command in order. Adjacent runs are compressed. P lists Containers, I inspects one or more, X executes inside, S stops, R removes, A starts, V is a volume command, N is a network command, M is an image command, L reads logs, U runs a Container and D gets engine information. Simulated responses and delayed probes count. Independent verification queries are outside these traces. The Hpre trace joins two additional H runs and the page loads before Hpanel. Only the test commands are recorded. No environment, credentials, or raw server logs.

| Run | Trace |
| --- | --- |
| `Aref` | `P I2 P X4 S R P2` |
| `Anew` | `P I2 P I2 X I X2 I X I S I R P2` |
| `Bnormal` | `P I2 P I2 X I X2 I X I S I R P2` |
| `Bdenied` | `P I2 P I2 X I P X2 I X I S I R P2` |
| `Bremove` | `P V P2 V P2 V7` |
| `Cstop` | `P I2 P I2 X I X2 I X I3 X I S I R P2` |
| `Dkey` | `P I2 P I2 X I X2 I X I2` |
| `Dint` | `P I2 P I2 X I X2 I X I2` |
| `Eexpiry` | `P I2 P I2 X I X2 I X I3 X I X I X I X I X I X I X I3 S I` |
| `Eresume` | `P4 I P N P I P2 I2 D2 I A I X L I X L I X L I X L I X L I X3 I2 X3` |
| `Fscript` | `P I2 P I2 X I X2 I X P2` |
| `Fpipe` | `P I2 P I2 X I X2 I X P2` |
| `Fclean` | `P I2 P I2 X I X2 I X P2` |
| `Gbulk` | `P I2 P I4 X I X2 I X I S I R P2` |
| `Hpanel` | `P I X P I X P I X2 I2 X I P X I2 P I X` |
| `Hpre` | `P I X P I X P I X P I X P I X P I X2 I2 X I X I2 P I X P I X P I X P I X P I X2 I2 X I X I2 P I X` |
| `Iunknown` | `P I X P I X2 P I X2 I P2` |
| `Iquit` | `P I X P I X2 P I X2 I2 X I X I4 X I2 X I2 X I2 X I2 X2 I4 S I2 P5` |

## Decisions and outstanding proof

The owner agreed to Lab handling consent for internal recovery on the host. A local failure after confirmation should leave other eligible Projects free to stop. A running Boxa outside the catalog still blocks the entire Quit preview in this revision. The isolated catalog did not exercise this last case.

Before release, fix H1, reconcile the J criterion, handle ambiguous named stops when both original and normalized names exist, and reject outdated panel confirmations lacking the emergency warning. No changes to the candidate here. No induced memory pressure, actual engine outage, desktop, real Agent-browser session or native Linux or macOS confirmation. All timings are individual observations on WSL2. G and I each required a correction to quoting in the temporary guard before their first execution. No live bulk stop, Quit, update or push.

## Final cleanup

After the checks the guard confirmed the exited test ID, owner label and start time, all volume labels and creation times, and the empty private network by ID and label. Removed the exited test Container by full ID without force, six Project volumes, five private substitutes and the test network. No matching Docker object by label or name before or after deletion of the private tree. The lookalike and read-only helper Containers had already auto-removed. No test Lab listener or process remained. Deleted the temporary HOME, test configuration, private CA and key, isolated data, test guards and raw logs. The traces above are the retained run record.

The development Boxa, DNS and Traefik still had the same IDs, start times and limits as at setup. T3 PID 1241 and picker PID 1397 retained their start ticks and loopback listeners. No change to the installed clone. Docker Desktop still had nine WSL bind references to deleted paths immediately afterward. Eight were empty directories. The other matched the 1,643-byte public test certificate by digest. No private key remained there. No manual unmount, Docker restart or WSL restart.

## H recheck on d1c2a25 · 2026-12-29

**Hold release for H7.** The stale countdown after cancellation of one operation is fixed in the tested paths. A late write from the cancelled operation can now be shown to hide a different operation's live countdown. The second operation still permits cancellation. We cancelled it before expiry.

The owner authorized H1–H8 including one emergency shutdown of the disposable Project and cleanup. These are local check numbers for this repeat. H7 is the added overlap case and H8 corresponds to optional item 7 in the recheck handoff. A–G were not repeated.

### Isolation

- WSL2. Candidate `d1c2a25c1a22a4172efb05384cd21e3385d74bde` from a Git archive, separate HOME, temporary CA outside system trust, separate configuration, no notification or OOM sweep. One Project `rs05-h1-d1c2a25-a`, image `305b1dc01648`, 2 GiB memory and memory plus swap, private bridge and eleven volumes tagged for this run. The guard restricted Docker to the fixture and rejected stop and removal throughout H1–H7. H8 allowed a single timed stop on the exact ID only after checking owner, original start, running state and elapsed time.
- Full ID `71643c6d939f4022be78943ca65e920c70d9719ad65558edb334b11d72361392`, started `2026-12-29T19:40:32.550511753Z`. The real Inner engine 29.10.2 ran a disposable service with no network. The guard delayed the inner Docker probe past the normal 10 s budget. The engine itself was healthy. No deliberate memory pressure.
- Real T3 0.1.18 with private state on ephemeral loopback ports. Candidate picker handler with limited endpoints and a test session. Separate HTTP connections and actual picker rendering with the repository DOM double in a read-only offline Node container. No real desktop tabs, Windows app, user pairing, models, real Agent-browser permissions or native sleep lease. The window callback was simulated.
- Harness notes. A quoting error in the first temporary guard failed its syntax check before launch. The first attempt to reload the synthetic warning after restart failed because the harness reused its signing-key variable as a string. The isolated server exited, then a fresh harness verified the saved notice and acknowledgement. These errors required no product changes. The two cancellation runs were not repeated for the notice.

### H1–H6

| Check | Evidence |
| --- | --- |
| H1 · Waiting | Both HTTP clients saw the same operation, window and 120 s. A reload kept the window and showed 118 s. The real renderer showed the reason, countdown, risk and all three choices. |
| H2 · Cancel | With normal scheduling the reply already had `recovery=null`, `cancel=false`, `sent=false`, no timer and no emergency controls. The first subsequent progress returned the final cancelled result. It stayed cleared on reload. |
| H3 · Late cleanup | Same result with the worker's final clear delayed by 650.4 ms. Verified the final state before the delayed worker returned and again after it returned. |
| H4 · Stale choices | Both `now` and `check` returned HTTP 409 after each cancellation. The ID, start, service, history sentinel, Project witness and six Project volumes stayed intact. |
| H5 · Earlier bad response | Original raw JSON had been removed with the previous fixture. Reconstructed the documented shape from this run's settled response and the waiting recovery object with 118 s left. After three simulated seconds, the renderer from `aeddf9c` still offered both emergency controls and showed 115 s. The renderer from `d1c2a25` showed only “Skrýt”. |
| H6 · Cleanup notice | Injected a synthetic `browser firewall-rule` line via the actual report parser while H3 was waiting. “Beru na vědomí” survived cancellation, the worker, reload and a restart of the private Lab and picker. Acknowledging the same ID cleared both the HTTP list and the saved record. No actual firewall action. |

**Timing detail for H2 and H3.** Neither immediate cancel response met the literal `done=true` expectation. Both had `done=false`, `ok=false` and `state=working`, with no recovery controls. The first subsequent progress had `done=true`, `ok=false`, `state=cancelled`, `sent=false` and `recovery=null`. “Skrýt” appeared at that point. Neither response showed a timer or emergency choices after three simulated seconds. The server closes the gate and returns a snapshot without waiting for settlement. Assert immediate withdrawal of the choices and eventual settlement separately.

### H7 · Confirmed cross-operation write

1. Began stop A (`f250fb649d702ac7`) and waited for its live recovery window. Interposed a barrier on the old worker's final `RECORD.row(name, window=None)` only. Cancelled A through the picker and saw its completed cancelled result.
2. With the old worker still waiting, began a new confirmed stop B (`1cc4bc722d87879a`) through the same picker on the same ID and start. B had a different window, 120 s left, the warning and all three choices.
3. Released A's write after 12.368 s. B was still working. Both progress and the reloaded Project list had `recovery=null`. The renderer lost the timer, risk, recheck and emergency-now buttons. Only “Zrušit vypnutí” remained.
4. Under the lock of B's gate, the gate was open with B's window still registered and 118 s remaining. Cancelled B. Both stale choices then returned 409. No outer stop or removal was attempted. We did not let a hidden countdown expire. The risk of an unseen automatic stop follows from the still-active worker and timer, not from observing such a stop in H7.

The barrier forces an ordering and does not establish its frequency. In `scripts/t3-host-lab/stopping.py` at this revision, `Record.begin` replaces the rows at lines 159–167. `Record.row` at 169–175 looks up the current row by name. The old cleanup at line 871 can therefore clear B's window while B's own worker at 826–865 still uses its own window. Guard writes by their original operation under the record lock. Test two consecutive operations on one unchanged Container, including the late close and late open paths. Preserve independent notices of possible open access. Do not wait for a stranded worker.

### H8 · Isolated Quit with real expiry

A fresh test Lab preview contained exactly one Project, the test ID and start above, no Job and a 120 s fallback. The guard forwarded exactly one `docker stop -t 10` with that full ID **120.643 s after observing the active countdown**. The operation took about 138 s from confirmation through HTTP completion, including the initial stalled probe and Lab shutdown. No second stop, kill, removal or restart during the action.

The operation returned `done=true`, `ok=true`, `state=kept`, `sent=true`, `recovery=null`, `closed=true` and one stopped Project. Docker reported the original ID and start, exited at `2026-12-29T19:46:28.918191307Z` with exit 0 and OOMKilled false. The test service recorded TERM and end, which is not evidence that the ordinary Compose cleanup ran. The six Project volumes retained their identities and timestamps. A separate offline helper read the history sentinel from a read-only mount after exit. The isolated T3 listener went away before the test sleep guard joined, then the simulated window close callback ran.

Guard totals excluding independent checks and fixture setup or cleanup. H1–H7 had 22 lists, 42 inspections and 34 exec requests including four delayed probes. No stop, removal or blocked mutation. H8 had eight lists, 24 inspections, 13 exec requests including six delayed probes, and the one timed stop. No sudo request.

### Cleanup and decision

Verified the owner label, full ID, start, exited state, exclusive volumes, creation times, labels and empty private network before removal. Removed the exited test Container without force, six Project volumes, five substitutes for shared volumes and the private bridge. No Docker objects matched the run label or fixture names afterward. Test servers, helpers, temporary HOME, private CA, test data and raw logs are gone. Docker Desktop retained nine WSL bind references to deleted paths immediately afterward. Eight were empty and the ninth matched the 1,647-byte public test certificate by digest. No private key remained in those references. No unmount or restart.

The running development Boxa, DNS and Traefik retained their IDs, start times and limits. T3 PID 1241 and picker PID 1397 retained their start ticks and listeners. The installed clone stayed at `3c4e46d`. No live Quit, update, deployment or push. Issue 05 stays open. Resolve H7 before release. Earlier open points outside H remain separate.

## H7 recheck on 6f9af38

2026-12-29 · **PASS for both orderings on WSL2.** This supersedes the H7 hold on `d1c2a25`. The H1 fix continued to hold. The owner authorized these two cases and cleanup only. Release is a separate decision.

### Review and scope

Read-only review of `d1c2a25..6f9af38` found no remaining defect in the six H7 checks. The record compares the original Gate under the same lock as the row update. The CLI, probe and worker pass that Gate. The request lock serializes action completion. A late warning can still persist a separate notice by Project. The single-notice limitation is unchanged. Read the red and green logs from the offline run. Did not repeat its suites.

Used a Git archive of `6f9af3870a28b8732a995cc9f4b1cdc3ace1871c`. HEAD `2a5d047` differs only under `.scratch/`. The installed clone stayed at `3c4e46d`. Private HOME, configuration, CA outside system trust, separate bridge and eleven volumes, notification and OOM sweeps disabled in the private copy. Docker Desktop 29.10.1, image `305b1dc01648`, 2 GiB and no extra swap, Inner Docker 29.10.2. One isolated Project `rs05-h7-6f9af38-e07d-a`, full ID `ec86db8001f4624dc20eaf70a2561c9b6c42ba1e489510a1c6bd0e2174d75d90`, start `2026-12-29T20:43:38.264526297Z`. One Inner Compose service without a network.

Real T3 0.1.18 with private state on loopback and the candidate picker handler with a test session. Independent HTTP connections. Only the test Project was visible. A guard refused stops and removals throughout H7 and delayed the inner Docker probe past its 10 s limit. The engine itself was healthy. A quoting error in the disposable guard failed its syntax check before the Lab started. The corrected guard passed that check. No candidate file changed.

### Two consecutive stops on one unchanged start

In each case a barrier held one write by worker A. We cancelled A and waited for the request to finish while its worker stayed held. After B opened its own recovery window we released A and verified the worker finished without a thread error. In the late-open case the first window ID came from the registered window, since A had not yet published it to the row.

| A write held | Held for | A operation / window | B operation / window | B seconds after release / reload / manual check |
| --- | ---: | --- | --- | --- |
| Close, `window=None` | 12.195 s | `29fb8bfcbc7cfd34` / `2ab11c0e24fb6920` | `2b3d521aa5c61300` / `8d364155c3f37915` | 120 / 119 / 109 |
| Open, `window=<A>` | 12.342 s | `5b7acd2c31ea9e3b` / `b6bfc3599cc63093` | `f39bbba5dee80dff` / `16f1f43cd6ecc45b` | 120 / 119 / 109 |

- Each B retained its own window, reason, next step, risk, text and three choices after the late write and a fresh listing. A's identifiers and the combination of B's operation with A's window both returned HTTP 409 for `now` and `check`. The valid check for B returned 200 and increased the look count from one to two. The countdown continued.
- All four cancellation replies already had `recovery=null`, `cancel=false`, `sent=false` and were still working. After the corresponding control request returned 409 for cancellation, the next progress showed `done=true`, `ok=false`, `cancelled`, `sent=false`. Both old choices for both operations returned 409 after B ended. No hidden timer, restart or outer stop.
- The shipped picker rendering functions consumed 12 captured states per case plus two fresh renders each in the repository DOM double, in a read-only offline Node container. The three enabled choices were “Znovu ověřit”, “Zastavit nouzově teď” and “Zrušit vypnutí”. Only “Skrýt” remained on the completed row. No real desktop tabs or Windows app.
- Guard totals for H7 over 74.04 s from first to last logged call, excluding setup, independent probes and teardown, were 20 lists, 42 inspections and 34 exec requests including six delayed probes. Zero stop, kill, removal, blocked call or sudo request. The outer and Inner IDs stayed unchanged with restart counts zero. The outer start, service marker, volume timestamps and history sentinel matched. No other host checks or expiry repeated. The real expiry evidence remains H8 on `d1c2a25`.

### Cleanup and remaining scope

The private T3 process exited with status 0 and both private listeners went away. Only then did teardown stop the identified test service and the verified test Container. The service recorded TERM and end, the outer exit was 0 with OOMKilled false. Removed that Container without force, six Project volumes, five private substitutes and the private network. Removed the temporary tree including test keys. No matching Docker object by name or owner label. Docker Desktop still had nine WSL bind references to deleted paths, eight empty directories and one 1,647-byte public test certificate verified by digest. No private key among them. Left Docker-managed mounts alone.

The live development Boxa, DNS and Traefik retained their IDs, start times and limits. T3 and picker retained their PIDs, process start ticks and listeners. No use of their APIs. H7 is clear within this scope. The previous limitations for I and J remain. The updated J wording distinguishes files from possible open access. Ambiguous names and old panel confirmations still need review before release. No push, update or deployment.

## K1 and K2 on 6869d7e

2026-12-29 · [06](issues/06-outdated-panel-confirmation.md) · [07](issues/07-ambiguous-named-stop.md) · WSL2 with Docker Desktop 29.10.1 and Inner 29.10.2. **Both host checks passed within the scope below.** Code from a Git archive of `6869d7ef76dd114fc13723cb275fd90e77433fa3`. Tracker HEAD at the start was `8385d82`. No changes to the installed clone at `3c4e46d`.

The owner authorized just the disposable projects, an isolated Lab and `--clean`. The real test Boxa `boxa-rs05-k-f4f8-a-b` had a private HOME, CA, bridge and volumes, a 2 GiB limit and one networkless Compose service. The installed T3 0.1.18 binary used an empty private data directory. The private server and picker listened only on loopback. The picker used a temporary control session. Notifications and keep-awake were disabled. A Docker guard scoped the inventory, substituted shared infrastructure and logged calls. Out-of-band checks read actual IDs, start times and data. There was no access to the live Lab API.

### K1 · Confirmations across a panel update

Each row used one real preview. Every invalid request got HTTP 409 with “Tato stránka je starší než T3 Lab. Načti ji znovu a akci zopakuj. Nic se nezastavilo.” The operation record stayed unchanged and the guard saw no further call to Docker between preview and refusal. The running ID and start matched after every refusal.

| Action | Refused on that preview | Current format with the same token |
| --- | --- | --- |
| Stop | Old body, dialog 2, fallback 119, omitted fallback | CLI reached, 120 s shown, cancelled |
| Stop all | Same four | CLI reached, 120 s shown, cancelled |
| Restart | Old body, dialog 2, unexpected fallback 120 | CLI reached, unverified, no restart |
| Quit | Same four as Stop | CLI reached, 120 s shown, cancelled, Lab still up |

All 15 refusals came before execution. The four confirmations with dialog 1 and the preview's fallback (absent on Restart) each started the matching operation. The guard delayed the Inner probe once per operation to exercise the real CLI timeout. The final HTTP 409 responses after deliberate cancellation or probe failure came from those operations, distinct from rejection of an old dialog. All rows ended with `sent=false`. Zero stop, removal, kill or blocked requests in K1. The service, sentinel and six Project volumes survived. No real expiry repeated. Tested the HTTP bodies and served assets, without a desktop browser or real old tab.

### K2 · Named stop with two possible targets

The second Container `boxa-rs05-k-f4f8-a_b` was an ordinary isolated sleep with no volumes or network. Docker returned both IDs for the CLI's literal filter `name=^(boxa-rs05-k-f4f8-a-b|boxa-rs05-k-f4f8-a_b)$`. The guard passed this filter through unchanged. An initial harness run refused the read-only inspect on the sleep. That run was excluded. The guard then allowed inspection of the verified peer only and all four checks ran without a blocked call.

| Input to stop | No terminal | PTY without input |
| --- | --- | --- |
| `rs05-k-f4f8-a_b` | exit 1, 0.66 s | exit 1, 0.64 s |
| `rs05-k-f4f8-a_b --clean` | exit 1, 0.63 s | exit 1, 0.63 s |

All four named both Containers, offered no interactive picker and sent no exec, stop, kill or removal request to either. Both full IDs and starts matched, the Inner service stayed up and the six volumes, sentinel, TLS files and routes matched after each run.

The explicit `boxa stop rs05-k-f4f8-a-b` then returned 0 in 5.13 s. The Compose service recorded TERM and completed its handler. Docker received one stop and one removal by full ID for the Boxa (`301f7beb1af0` prefix), neither for the peer (`17718c9c85ef` prefix). The peer retained its start time. All six Project volumes remained. A read-only offline check read the sentinel after removal. Times are single observations including the guard. This check did not run `boxa remove` or test its separate name resolution.

### Cleanup

The private T3 and picker exited and released both ports. Teardown stopped and removed the verified peer by full ID, removed all 11 labelled test volumes and the private network, and deleted the temporary tree including CA keys. Docker listed no matching objects by label or name. Docker Desktop retained nine WSL bind references to deleted paths, eight empty directories and one 1,643-byte public test certificate verified by digest. No manual unmount or Docker restart. Live Boxa, DNS and Traefik retained their IDs, starts and limits. Live T3 and picker retained their PIDs, process starts and listeners. No sudo request, push, deployment or release decision.

## K3 on ca3b886

2026-12-29 · [08](issues/08-safe-remove-target.md) · **Passed on WSL2** with Docker Desktop 29.10.1 and Inner Docker 29.10.2. The owner approved `boxa remove` on disposable test targets only. The CLI came from a Git archive of `ca3b886cb1dfafe0319d84a509b6d5c9b261018d`, including the final local variable rename.

### Scope

The Project `rs05-k3-3139-x` used a temporary HOME, CA, private bridge, six Project volumes and five private substitutes for shared volumes. The second name `rs05-k3-3139_x` owned only a manual history volume. Each history volume had its own sentinel. The fixture used its own registration, Forge and SSH sections, HTTPS files and routes. A Docker guard scoped the inventory, recorded requests and allowed only the expected operation on verified test objects. No Docker daemon or network outage was induced. Five specific failed reads were simulated at the CLI boundary.

### Results

| Check | Observation |
| --- | --- |
| Running Project, picker could not inspect its Container | Exit 1 before the menu. No deletion. ID, start, service, config and data unchanged. |
| Normal stop of the Project | Exit 0 in 4.76 s. The Inner Compose service recorded TERM and completed its handler. One stop and one removal by full test ID. Both sentinels still readable. |
| Typed `boxa remove rs05-k3-3139_x` | Exit 1 in 0.63 s both without a terminal and on a PTY. Listed both names and their data, advised the canonical name or exact picker choice. No picker opened. |
| Failed Container lookup or volume list for the typed name, failed volume list when opening the picker | Each exited 1 without a deletion request. Both sentinels were still readable after the refusals. |
| Numbered PTY picker, selected 2 and typed `rs05-k3-3139_x` | Exit 0 in 1.03 s. Exactly one successful volume deletion, the literal history volume. The six Project volumes, main sentinel, registration, Forge and SSH settings, routes, certificates and checkout files stayed intact. |
| Failed volume list for the canonical name under the lock immediately before deletion | Exit 1 before the first deletion. All remaining volumes and the checked files matched the preceding state. |
| Explicit `boxa remove rs05-k3-3139-x` | Exit 0 in 1.61 s. Exactly the six expected Project volumes removed. Registration, both config sections, routes and TLS files gone. The checkout witness and service log kept their original inodes and contents. |

The five failed-read cases and both name collisions made no deletion request. No guard rejection or sudo request occurred. Checks included volume names, creation times and owner labels, file digests, inodes and modification times, plus read-only checks of the sentinels. Timings are single observations including the guard.

### Remaining scope and cleanup

The numbered picker displayed the standard list of categories including Inner Docker, Jobs and T3 even for the literal entry with only history. The actual deletion matched the selected owner. Consider distinguishing possible categories from items found. No fzf, Remove all, real SSH agent, Agent-browser archives, concurrent replacement or real engine stall was tested. The documented behavior of repeating the converted spelling after the literal data is gone was not used for cleanup.

The remaining five private volumes, private bridge and temporary tree including CA keys were removed. Final Docker inventories were empty for the test label and names. Docker Desktop retained nine WSL bind references to deleted paths, eight empty directories and one 1,647-byte public test certificate verified by digest. No manual unmount or restart. The live development Boxa, DNS and Traefik retained their IDs, start times and limits. T3 and picker retained their PIDs, process starts and listeners. No use of the live Lab API. The installed clone stayed at `3c4e46d`. Nothing pushed, deployed or archived.
