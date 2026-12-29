# WSL host trial of normal shutdown and memory reporting

2026-12-29 · [Host plan](host-checks.md) · Candidate `4de4096b328bc81dd9be848232d240ff5238b3b0`

H1–H4 passed in the scope below. H4a passed for the branches exercised. The Agent-browser and sudo cases remain open. This trial does not qualify the release on its own.

## Scope and isolation

- The fixture ran from 11:16:52 to 11:29:30 CET, 12 min 38 s of a 30 min budget. The operator was Codex on WSL. The owner allowed one disposable Project and its cleanup. The focused review and the regression with doubles preceded this run.
- I ran the candidate CLI from a temporary Git archive with a private HOME and configuration. A wrapper scoped Docker discovery to the fixture and restricted actions to the test target. The check for other running Boxas could read names. The wrapper logged calls and injected the delays below. Times include the CLI, its sweeps and the wrapper.
- I created `boxa-p0-check` directly in Docker from the local Boxa image `305b1dc01648` with an isolated directory and a fresh named volume, no network and no personal profiles. I used minimal setup for sub-IDs and identity, the real rootless Docker startup and user `node` (1000). The first attempt lacked capabilities needed by newuidmap. I discarded that container and used the normal Boxa capabilities on the fixture. The test did not cover the complete launcher, image build or normal login.
- The independent control was an idle Alpine container. Recovery was by recorded full ID, expected name and ownership label with a separate Docker client. I checked the control and the original three unrelated services throughout. No real memory exhaustion, store scan, paid query, shared stack change, project-wide stop, emergency stop or Boxa data deletion command ran.

## H1–H3

| ID | Outcome | Observation |
| --- | --- | --- |
| H1 | Pass on WSL | Ubuntu 24.04, kernel 6.18.58.1-microsoft-standard-WSL2, Docker Desktop engine 29.10.1, cgroup v2, cgroupfs, 6 vCPU. WSL had 15,996 MiB RAM, 13,760 MiB available initially, 4,096 MiB swap, 4,089 MiB free. |
| H1 | Pass in the test Container | 2 GiB limit, swap.max 0, cpu.max max 100000, read-only cgroup namespace at `0::/`. Read memory.current, memory.events, memory.events.local, local and system memory PSI and /proc/meminfo. No max or OOM events in sampled fixture counters. Inner Docker 29.10.2, cgroup driver none, overlayfs, Compose v5.8.1. |
| H2 | Pass for both configured hook invocations | Checked managed Claude and Codex command paths. Mounted the candidate hook read-only at the registered path and called it with local JSON inputs. Session start and healthy calls stayed quiet. Synthetic counters produced a local contention report at t=111 s, silence at 121, recovery at 141 and another report at 151 for both clients. No live agent or real stall. |
| H3 | Pass for a scoped listing | Healthy 0.418 s, exit 0, 84.8m/2g 4%. Delaying just the memory probe by 12 s gave a row with `unknown (no answer)` and the two-second warning after 2.382 s, exit 0. The Project stayed visible. Multi-Project fairness was outside this run. |
| H3 | Pass on synthetic discovery failures | An unavailable engine returned 1 in 0.132 s. A silent one returned 1 in 6.132 s. Both reported unknown state. The actual engine remained available. |

H2 elapsed time in milliseconds per healthy PostToolUse subprocess, including process startup. Each path used four warmups and 30 interleaved samples per version against the live cgroup.

| Invocation | 3c4e46d median / p95 | 4de4096 median / p95 |
| --- | --- | --- |
| Claude | 2.537 / 2.799 | 3.675 / 4.329 |
| Codex | 2.577 / 3.085 | 3.785 / 4.134 |

## H4 and H4a

- **H4 passed.** The installed helper matched the checkout. A normal named stop returned 0 in **3.802 s**. Inner cleanup to next inspect took 2.151 s. Docker reported StopTimeout values of 8 s for API, 4 s for DB and 5 s for the unmanaged service. The largest group sum was 12 s and the derived limit was 120 s. TERM reached the unmanaged service and API, both finished, then DB received TERM and finished. The outer object was removed. Recreation with the same volume preserved its marker and showed no remaining Inner containers.
- **H4a deadline passed.** A test wrapper slept 135 s before the real helper. The unmodified 120 s limit returned 1 with UNKNOWN in 121.137 s. The helper was still alive, the Container and volume remained, and the helper subsequently finished. No outer stop or removal was sent. After the interruptions below, another ordinary stop of that same Container succeeded.
- **H4a interruptions passed.** With separate short sleeps, losing only the cleanup docker exec client returned UNKNOWN and exit 1 in 0.266 s after the signal. Ctrl+C through a Linux pty returned control in 0.004 s, left no client and accepted input on that same pty. SIGKILL to the main CLI left its in-flight client alive at 150 ms. It ended with the helper. In all three cases I verified completion, no later stop or removal, and an intact marker. No physical Windows terminal or live T3 timeout was involved.
- **H4a streamed helper passed.** I moved the installed wrapper aside inside the disposable Container. The CLI selected the fallback over stdin through real docker exec and stopped one unmanaged Inner container. Probe, helper check, cleanup and outer removal succeeded in 11.891 s, exit 0. The marker survived recreation.
- **H4a paused passed.** The engine rejected exec with status 1. The CLI named the paused Container, warned of unclean inner shutdown, stopped and removed the outer object, and returned 1 in 1.247 s. The marker survived.
- **H4a late completion passed with controlled timing.** I delayed sending the real stop by 17.8 s within its 19 s client budget (4 s configured plus 15 s margin). The target took 2.2 s after TERM. At the next check the client had gone and the target had yet to finish. I delayed delivery of that check until Docker reported the end. The CLI verified the same run by full ID and removed it, exit 0 in 21.660 s. This proves the branch when the next check sees an ended run. The CLI does not wait indefinitely for that state.
- Two earlier timing attempts were inconclusive for that branch. A missing variable in the test wrapper made it exit early. The CLI saw a running object, reported failure and retained it. After independently confirming the end, a retry succeeded in 1.060 s. A path comparison against a symlink then missed the intended interruption and produced an ordinary stop. Only the controlled deadline above counts as proof of late completion.
- **H4a metadata passed.** Real Docker returned a full 64-character ID, `created`, `0001-01-01T00:00:00Z` and StopTimeout -1 for a never-started disposable object. The volume listing matched the recorded name. During teardown Docker refused ordinary removal of the running test object and of its mounted test volume, each with exit 1. After each refusal the same object and marker were intact.
- **Skipped.** Agent-browser closeout with and without cached sudo, H4b, H4c, H5/H5a, H6, H7, native Linux and macOS. No live Lab UI timing, actual memory saturation or proof of autonomous recovery.

## Cleanup

Codex removed only the test objects, independent control, verified unmounted test volume and private temporary tree. No labeled test containers or volumes remained. The unrelated Boxa, DNS and Traefik were running with unchanged IDs, start times and memory settings. The installed clone stayed at `3c4e46d`. T3 did not need a restart. No deployment, commit or push.

## H4b — start and deletion on WSL, 2026-12-29

**Partial pass on 4de4096. Review the running-Container attach case before release.**
Concurrent creation and deletion of Project resources excluded each other in
this trial. A new shell and the Lab's readiness check could still enter a
Container during the inner shutdown of an already accepted clean. No unintended
volume loss or damage to the checkout was observed.

### Reproduced twice — a new caller enters a Project being deleted

1. Use the sole disposable Project on the candidate. Start one Inner Compose
   service from a local Alpine image with no network. Have the service mark
   receipt of TERM, wait 13 s and mark its exit. Give it 24 s of grace.
2. Start a named `stop --clean`. After the TERM marker but before the end
   marker, verify the live Project lock. At this point Docker reports the
   outer Container running.
3. In a separate Linux pty invoke the candidate with the Project directory.
   Also call the candidate Lab's `projects.regular_container(root, wake=True)`
   on the same path in a separate process. No active Lab, model or T3 chat
   is needed. Observe whether a shell opens and whether the function returns
   a Container ID or raises the busy error.
4. First run, Project originally started by CLI. A real zsh ran as node and
   the Lab function returned successfully. The same lock was held afterwards.
   The clean exited 0 after 20.259 s including a deliberate barrier before
   the first volume removal.
5. Second run, Project originally started through the Lab function, including
   the history volume. At +1.52 s after the service marker a new shell had
   executed a command. By +2.23 s the Lab function had returned the running
   ID. The shell's harmless 40 s sleep was cut short at +13.57 s with exit
   137. The clean exited 0 after 20.328 s including the deletion barrier.
   This was a commanded shutdown. There is no evidence of an OOM here.
6. After the outer object disappeared, hold the first volume deletion. Both
   the directory start and the Lab wake now refuse. The CLI suggests a manual
   retry. The Lab raises “S Boxou projektu právě pracuje jiný příkaz boxa.
   Nic se nespustilo. Až skončí, zkus to znovu.” The launcher returned 75,
   mapped by the Lab to ControlError. No claim about a browser toast or the
   delivery of a real prompt.

**Why the two phases differ.** At this revision `docker-run.sh:10325–10330`
attaches before `take_start_lock`. The name path at 10358–10364 is similar
by inspection. In `scripts/t3-host-lab/projects.py:63–95` a running Container
skips the launcher, and the T3 lock does not coordinate with the CLI Project
lock. See also `wake.py:153` and `controls.py:180`. The test exercised the Lab
function and the directory path. It did not send a message or test the
name-only attach. The previous behavior during deletion was not measured.

**Decision for the owner and issue 11.** Ordinary attach was explicitly kept.
I recommend treating a clean or removal already in progress as an exception
for new callers. Refuse a new attach or readiness decision for that Project
with a manual retry, before starting work. Preserve normal attach, do not
hold the lock for the lifetime of a shell, and do not queue deletion. Add
a deterministic test while the outer Container still runs, then repeat this
host case. Nothing in this run authorizes changing that behavior.

### Other checks

| H4b case | Evidence |
| --- | --- |
| Start and attach | One successful timed pair through a pty per revision. ce03330 took 11.063 s for startup and 1.312 s for attach. 4de4096 took 11.557 s and 1.375 s. Includes the wrapper, initialization, a node identity command and shell exit. Different cache states and only one sample per revision. No performance conclusion. |
| Two callers | Before creation the second start refused in 0.330 s. During setup with a running object another terminal attached to the same ID. After setup the same ID was still used. One container was created. |
| Clean during startup | Held at the setup step of a terminal start and a Lab start. Both cleans refused with exit 1 in 0.606 s and 0.602 s. No stop, removal, new volume or change to the checked Project files. |
| Startup during actual deletion | At the first volume removal the CLI refused in 0.268 s. Lab refused in 0.601 s and 0.719 s across the two runs. After release the authorized clean removed only the test resources. The Project source marker survived. |
| Retry through Lab | Success in 12.349 s. Five normal volumes plus T3 history with the SHA-256 of the absolute Project path under `io.boxa.t3.project`. Checked certificate chain and hostname, public key match, private key mode 0600, metadata, TLS file and both websecure routes. No HTTPS request to a shared proxy. |
| T3 history scope | The fresh history directory was root-owned 0755 and a direct node write was denied. The separate in-Container server path changes ownership in `scripts/t3.py:ensure_server`. Lab does not launch that server here. The label and mount passed. No claim about writing chat history. |
| Named remove | After ordinary stop in 2.453 s all six volumes remained. During named remove, terminal and Lab starts refused in 0.272 s and 0.664 s. Remove finished in 5.067 s including the barrier, exit 0. All six volumes, generated routes, TLS material and registry entry disappeared. The checkout marker remained. |
| Lost start | Twice sent SIGKILL only to the verified test launcher at the network inspection under the start lock. After the child ended no manual unlock was needed. A complete repeat reached zsh in 11.221 s and ordinary stop took 2.503 s. Both stale entries belonged to ended processes and groups. |
| Locks and identity | No production lock root yet on installed 3c4e46d. Private test lock directories were 0700. No lock mount. At shell entry only a done generation and, after interruption, dead owner entries remained. Real inspect returned full ID, one expected path variable and the Project bind. WSL showed translated mount sources as well as a literal source across runs. |

### Scope, harness and cleanup

- 11:39:16–11:49:51 CET, 10 min 35 s of 30 min. Same host and Boxa image
  as H1. Codex ran the real launchers on temporary Git archives with a private
  HOME. Test-only Docker interposition isolated the named Project, redirected
  shared volumes and the allow-for log mount to private storage, used a separate
  Docker bridge and injected barriers. It verified ownership before removals.
  Existing proxy metadata was read only. Notification and OOM background sweeps
  were disabled in the temporary copies. No user login, host trust installation
  or production route change. The certificate was issued by a private mkcert CA.
- Test setup issues excluded from the timing comparison were a too-short Docker
  creation timeout and a wrapper syntax error. A first recovery assertion excluded
  even dead lock owners. It was corrected to check the processes and groups,
  then the complete recovery ran. Compose needed the explicit Project working
  directory and a fresh local image load after the earlier clean.
- Skipped real sudo and Agent-browser archive changes. The test denied sudo
  and named remove warned that it could not enumerate host archives. No
  Agent-browser session or log was created. The two-checkout scenario remains
  with doubles as specified in the more restrictive H4b instruction. No macOS,
  native Linux, browser automation, UI stop, H4c or emergency stop.
- Cleanup verified zero test containers, volumes or networks. Removed the
  temporary tree, including private CA keys. The unrelated Boxa, DNS and
  Traefik retained their IDs, start times and limits. T3 stayed open.
  No code, installed clone or tracker changes, commit or push.

## H4c — the Lab panel on WSL, 2026-12-29

**Pass for the single-Project scenarios below on `4de4096`.** The timings do
not show a meaningful slowdown for an ordinary stop in this fixture. An
auxiliary browser container hit severe resource pressure after the timings.
I aborted that run. See the incident and the separate retry below. The H4b
attach finding remains open.

### Timing from accepting the dialog to the result in the panel

All values are seconds except load. UI is the time to the last observed
outcome notice for the action, measured with the browser clock. CLI sums
the time of the host stop subprocesses, including shared cleanup when split
out. Inner measures the synchronous inner cleanup exec inside that CLI time.
Other CLI is CLI minus inner. Panel is UI minus CLI, including controller
checks, transport, updates and the test relay. Medians are per column.

| Revision | Work | Run | UI | CLI | Inner | Other CLI | Panel | WSL load 1 min |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ce03330 | idle | 1 | 3.291 | 2.571 | 0.130 | 2.441 | 0.720 | 0.45 |
| ce03330 | idle | 2 | 3.427 | 2.672 | 0.141 | 2.531 | 0.755 | 1.24 |
| ce03330 | idle | 3 | 3.352 | 2.626 | 0.135 | 2.491 | 0.726 | 1.46 |
| 4de4096 | idle | 1 | 3.365 | 2.200 | 0.139 | 2.061 | 1.164 | 1.29 |
| 4de4096 | idle | 2 | 3.288 | 2.233 | 0.129 | 2.104 | 1.055 | 1.22 |
| 4de4096 | idle | 3 | 3.347 | 2.221 | 0.132 | 2.089 | 1.126 | 1.78 |
| ce03330 | stack | 1 | 4.999 | 4.278 | 1.660 | 2.618 | 0.721 | 2.30 |
| ce03330 | stack | 2 | 4.948 | 4.230 | 1.641 | 2.589 | 0.718 | 2.63 |
| ce03330 | stack | 3 | 4.950 | 4.233 | 1.632 | 2.601 | 0.718 | 2.15 |
| 4de4096 | stack | 1 | 4.903 | 3.868 | 1.699 | 2.169 | 1.035 | 2.16 |
| 4de4096 | stack | 2 | 4.899 | 3.862 | 1.643 | 2.219 | 1.037 | 1.91 |
| 4de4096 | stack | 3 | 4.984 | 3.866 | 1.635 | 2.231 | 1.119 | 2.30 |

- Idle UI median 3.352 → 3.347. Stack UI median 4.950 → 4.903.
  The panel portion rose from 0.726 to 1.126 and from 0.718 to 1.037.
  The CLI portion fell from 2.626 to 2.221 and from 4.233 to 3.866.
  Each candidate click included two Job checks after the preview, one
  project stop and one shared cleanup command. Each baseline click had
  one CLI command. All twelve stopped the fixture, retained six volumes
  and finished well under the 30 s goal. No shortened grace.
- Three samples per condition, different loads, warm caches, serial order.
  No conclusion about a speedup or multi-Project wall time. One networkless
  Alpine Compose service recorded TERM, waited 1.2 s, marked completion
  and exited within its 24 s grace. Both markers were required.

### Functional results on the candidate

- **Pass, identity and progress.** The rendered preview showed the actual
  full ID and the exact StartedAt. After a terminal-side Docker restart
  between preview and confirmation, the ID stayed the same and StartedAt
  changed. The panel requested a new confirmation. Zero stop CLI calls,
  same replacement run still active. The six timed candidate stops each
  showed eight distinct progress strings, including elapsed-time changes.
- **Pass, Job starts after confirmation.** Hold the same Container lock,
  confirm in the panel and wait for the pending operation. Start a real
  seven-second sleep via boxa-job under node. Verify the Job, release
  the lock. Both stop and restart reported “Vynecháno, po potvrzení
  začal Boxa Job.” No CLI stop or restart, same ID and StartedAt, both
  Jobs reached done with exit 0.
- **Pass, Job present before preview.** The panel warned of lost work
  in one dialog for a disposable 75 s sleep. One confirmation, one stop
  in 3.547 s, no second dialog. The Job reported interrupted after
  recreation. Refreshing the project list in both windows issued zero
  Job probes in the checked intervals, even with a Job running.
- **Pass, restart and second window.** With an eight-second service delay,
  both windows showed a restart in progress. The passive window observed
  the inner shutdown at 3 and 8 s and a stopped row at 11 s while the
  restart header still indicated work. Once the old ID disappeared,
  done and ok were still false. The first window reported success at
  25.339 s, the replacement had a different ID and was running, and the
  second window showed running. The Inner service did not auto-start.
- **Pass, lost connection.** Two previews of the same target had distinct
  operation IDs. During the first window's stop, break delivery of the
  second window's confirmation before it reaches the handler. Closing
  one response connection initially produced a busy message. That attempt
  failed the harness expectation of a single delivered request. On the
  controlled retry the relay saw and dropped two attempts for the second
  confirmation. Only the first window's confirmation reached the server.
  Exactly one Project stop. The first window reported success. The second
  displayed “Spojení se přerušilo a výsledek této akce není jistý. Ověř stav
  Box v seznamu.” It retained that notice after the list refreshed to
  stopped. No attribution of the first window's success to the second.
  This case covers a lost request, not every possible loss after delivery.

### Host scope, incident and cleanup

- 12:05:04–12:22:00 CET, 16 min 56 s of a 30 min budget. Same WSL2 host,
  engine and local Boxa image as H1, 2 GiB Project limit. One disposable
  Project, separate HOME, private CA, routes, volumes, data and network.
  As in H4b the Docker wrapper restricted calls to the test resources,
  allowed checks of the other running services and disabled unrelated
  notifications and sweeps in the test copies. No rejected wrapper calls.
- Used fresh Lab processes for each revision and scenario group from Git
  archives. Real T3 0.1.18 server, picker HTTP handler, controls, CLI,
  nested Docker and Boxa Jobs. Two visible pages in isolated headless
  Chromium, panel opened directly, actions via DOM clicks. The browser
  had no host mounts or network attachment during tests. A restricted
  relay carried panel requests over stdio to a loopback test server.
  No Windows desktop interaction or connection to the user's Lab.
- **Aborted auxiliary browser run, after all 12 stop timings.** During
  setup for the lost-connection retry, the reused Chromium fixture stalled
  before the click. Docker stats showed 592.31% CPU, 1.326 of 1.367 GiB
  and 851 tasks for the browser container. System memory PSI full avg10
  exceeded 90% despite over 11 GiB available. The test Project was around
  98 MiB and below 1% CPU, with zero local memory PSI total, max and OOM
  events when checked. The isolated browser was stopped by its verified
  ID. Docker reported exit 143 and OOMKilled false. System PSI totals
  stopped increasing and full avg10 returned to zero. Accumulation of
  browser processes is possible. Its cause was not established.
- The separate final lost-connection check used a fresh process tree,
  260-task limit on the browser container and an external watchdog.
  Sampled peaks were 428 MiB and 106 tasks. No further pressure observed.
  For future UI tests use a fresh disposable browser per run and monitor
  it separately. The incident is not a measurement of Boxa recovery.
- **Cleanup verified.** Codex checked ownership, mount references and
  the independent control, then removed the browser fixture, control,
  six Project volumes, five private stand-ins for shared volumes, bridge,
  temporary source trees, profiles, test CA and all other fixture files.
  No test containers, volumes or networks remained. The unrelated Boxa,
  Traefik and DNS retained IDs, start times and limits. No live Lab restart,
  deployment, commit, push or change to installed `3c4e46d`.
- **Skipped.** Windows Chrome and the embedded RC1 frame, real agent
  credentials and paid prompts, live bulk stop, quit, emergency stop,
  a real 480 s wait, H5–H7, macOS and native Linux. Earlier HTTP and
  simulated-clock evidence remains separate from this host test.
