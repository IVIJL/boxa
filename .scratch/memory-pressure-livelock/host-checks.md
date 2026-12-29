# Host validation of memory-pressure changes

2026-12-28 · Planned, not run · [P0](P0.md) · [Baseline already captured](evidence-wsl.md) · [Run on 4de4096](host-checks-result.md) · [Run on cd287fa](host-checks-cd287fa.md) · [H5 on 8843f5f](host-checks-8843f5f.md)

This is a later release gate, separate from the first coding batch. It is
not a command to run host tests now. The host operator must approve the
specific disposable Project and operations, including any shutdown. Do not
reuse a working Project, its volumes, a development stack or the active Lab.

## Before the host run

- Record the revision, environment, measured time budget, test IDs, cleanup
  owner and rollback plan. First require a clean focused run with doubles.
  Check free headroom and an independent way to stop the disposable test.
  If attribution or isolation is uncertain, defer. No privileged changes.
- Use one throwaway Project with a unique name and independent storage. Put
  a sentinel in its persistent volume. Track a separate idle control service.
  Use an isolated test configuration. Do not replace the live clone, image
  tag, CLI, T3 installation or a real user's settings.
- No real memory exhaustion, store scan, parallel builds, paid prompts,
  machine-wide stress, CPU cap, swap change or daemon tuning. Simulate
  thresholds and timing faults. Start small and bound the whole session.
  Abort on worsening pressure, unresponsive control or identity mismatch.

## Checks by slice

| Check | Evidence to keep |
| --- | --- |
| H1. Platform | On WSL and later native Linux / Omarchy, note cgroup version, scope, driver, capacity, swap and which counters are readable. Record unsupported cases explicitly. |
| H2. Observation | Verify the two agent hook paths with local fixture inputs and compare healthy latency to baseline. Confirm the quiet path, one report, recovery and rearm. Label synthetic output. No claim about a real stuck client from fixtures. |
| H3. Listing | Compare a healthy list with one delayed synthetic probe and with an unavailable engine double. Measure total CLI time including sweeps. Verify unknown values, partial results and no changes to unrelated Projects. |
| H4. Normal stop | After approval, use the throwaway Project only. Confirm Compose ordering, service grace and data continuity. Prove batch and destructive branches with doubles. No live all-Project or clean operation. |
| H5. Emergency | Separate approval and exact typed confirmation for the disposable Project. First cancel at the prompt. After the approved trial, inspect the stopped object, retained volume, remaining closeout and restart behavior. Verify the sentinel and unrelated service. Use doubles for stale ID, late reply and daemon outage. |
| H6. Observer | Only in the isolated prototype. Compare idle cost, one and several Projects, TERM/INT latency, output backpressure, stale and missed samples, absent Lab, and detection vs notification time. Measure wakeups over time before proposing an always-running poll. |
| H7. Managed work | Two harmless contenders. Simulate launcher loss and an uncertain control reply. A dedicated enrolled task may expire under its explicit test deadline. The other service and an unrelated Job survive. Verify reservation recovery and no user-wide signals. |

### H4a. Limits of the normal stop (issue 05)

A separate disposable check, not run. `tests/stop-bounds.sh` proves the decisions
of `boxa stop` with a fake `docker`. These branches need a real engine. Use the
throwaway Project of H4, one branch at a time, and simulate every delay with a
sleeping process, never with memory pressure:

- An inner cleanup that outlives its limit. Confirm that the helper keeps
  running in the Container after its client has ended, that the outer Container
  and the volume stay, and that a second `boxa stop` finishes.
- Compose services with a configured `stop_grace_period`, two services in one
  project and one unmanaged Inner container. Compare the real time of the
  cleanup with the derived limit. Confirm that Docker reports the grace of a
  Compose service as `Config.StopTimeout`. Already read on engine 29.10.2, on
  the metadata of throw-away Containers only: an unset timeout makes
  `{{.Config.StopTimeout}}` fail in the outer template (`map has no entry for
  key "StopTimeout"`), `{{json (index .Config "StopTimeout")}}` gives `null`,
  `45` and `0`, and the template of the inner check gives `<nil>` without an
  error. Do not expect an empty value.
- A really paused Container: Docker's answer to `exec` and to `stop`, the line
  that names it, the removal.
- An outer stop that ends after its client. Confirm that the next check by full
  ID shows the end and the removal goes on.
- Ctrl+C in a real terminal during the inner cleanup of this one Project. No
  Docker client may be left, and the terminal stays usable. Ctrl+C during
  `stop --all` is proven with doubles only: H4 forbids a live `--all` and a
  live `--clean`.
- An Agent-browser session whose closeout needs `sudo`, with and without cached
  credentials.
- SIGKILL of the CLI as T3 Lab's timeout does it, against this Project only.
- Partly read already, by Codex on `f09c98d`, through a real `docker exec` into
  its own throw-away Inner container: the wrapper commands, the return of both
  outputs, a confirmed failure and a client ended during the cleanup. The inner
  Docker and everything that was stopped or removed were fakes, and the user was
  65534. This check stays open for the real image with the user `node`.
- The acknowledgement of the steps inside through a real `docker exec`: the
  check of the inner Docker, the check for the helper and the cleanup, with the
  installed helper and with the streamed one. Then a client of the cleanup that
  is killed while the helper sleeps inside: the result must be `UNKNOWN`, and
  the outer Container and the volume stay.
- The real shape of the answers that the identity checks parse: the full ID in
  `docker ps -a --no-trunc`, `State.StartedAt` also of a Container that was
  never started, `Config.StopTimeout` when it is negative,
  the names in `docker volume ls`, and Docker's refusal to remove a running
  Container or a volume in use. Read them, change nothing with them.

### H5a. Steps for the emergency stop (issue 06)

Not run. H5 above stays the frame: separate approval, the throwaway Project only,
first a cancel at the prompt. `tests/test_stop_force_pty.py` proves the decisions
of `boxa stop <project> --force` with a fake `docker` that prints what the query
template should give. These steps are what the fakes cannot show:

- Read only, before any stop: run the query of the command against the throwaway
  Container and compare its lines with what the suite assumes. One line each for
  the ID, the name, the start time, the state and the hostname, only the two
  `BOXA_PROJECT_` variables from the environment, every `-v` as Docker shows it in
  `HostConfig.Binds`, then one line `auto false` from `HostConfig.AutoRemove`. Do
  this on WSL and later on native Linux and on Docker Desktop for macOS. If Docker
  shows the Project path or the volume in another form than `boxa` passed it, or no
  plain `false` for `AutoRemove`, the command refuses every real Project, and that
  is a finding, not a reason to loosen the check. Codex ran the template on Docker
  29.10.2 inside the development Box against its own offline inner object. That
  does not replace this step: the host form of the binds with a named volume is
  not seen yet.
- Refusals on the host with zero Docker calls: a path, a name from the current
  directory, `--clean`, `--all`, no terminal, the command inside a Container, where
  `/etc/boxa/identity.json` alone must be enough.
- A Container with the right name and without the marks, made by hand for this
  check, is refused. So is one made with `--rm`, and one that was created and
  never started.
- The approved stop itself: the time from the confirmation to the end, the state
  and the exit code of the Container, the same ID in `docker ps -a`, the same list
  of volumes before and after, no call to an unrelated Project, no sweep started.
- After it: plain `boxa` in the Project folder, as the report says, starts the same
  Container. Never the name of the Project as the first argument. Then the state
  of the Inner containers and of a sentinel file written before the stop, then an
  ordinary `boxa stop <project>` and what it removes.
- Not on a live Project and not under real memory pressure. A blocked engine and
  a late answer stay with doubles.

Run in part on 2026-12-29 on `cd287fa`, see [the result](host-checks-cd287fa.md). The
refusals with zero Docker calls and the three objects made by hand passed. The read of
a real Container did not: Docker Desktop in WSL2 shows the Project path with a
translated source, so the command refused every valid Project before the prompt. That
is the finding that the first step names. [Issue 06](issues/06-manual-emergency-stop.md)
is open again for it. The confirmation, the stop and everything after it are not run.

**Repeat of H5 after the fix of the translated path.** Run on 2026-12-29 on `8843f5f`
after the check by Codex and the approval of the owner, **pass**, see
[the result](host-checks-8843f5f.md). The read, the cancel, the approved stop, the
start after it and the ordinary stop passed with one disposable Project.
[Issue 06](issues/06-manual-emergency-stop.md) is `done`. Not run: the second Project
under `/mnt/c`, native Linux and macOS. The plan as it was written: Docker Desktop in WSL2,
one disposable Project on the root file system of the calling distribution, nothing
of value in it, the frame of H5 above.

- Read only, before the command: the bind line of the Project path in the answer of
  the query, the entries of `/proc/self/mountinfo` whose mount point is the counterpart
  under `/mnt/wsl/docker-desktop-bind-mounts/`, how many there are and whether their
  device and root agree, and `stat -c '%f %d %i'` of the counterpart and of the Project
  path. Note the time of that `stat`. After the check of `d44116d` also: whether the
  device of that `stat` is the `major:minor` of those entries (`stat -c '%Hd:%Ld'` where
  the tool has it), which file system the Project is on, and whether any line of the
  table has a space after the ` - ` separator beyond its three fields, as 9p may print
  in its options. The fix after that check takes such a line and refuses a line with a
  missing field.
- The command up to the prompt: the header shows the Project path, another word
  cancels, no stop is sent. Note the time to the prompt against the 0.18 s of the
  refusals on `cd287fa`.
- If such a path is at hand without any change to the host: a second disposable
  Project under `/mnt/c` or on another disk is refused before the prompt with its
  reason. No mount is made, changed or removed by hand, a changed mapping stays with
  doubles.
- Then the approved stop and what follows, as in the steps above: the time from the
  typed name to the end, the state and the exit code, the same ID, the same volumes,
  no call to another Project, plain `boxa` in the folder, the Inner containers and the
  sentinel, the ordinary stop.
- Note whether the counterpart is still a mount after the stop. Nothing depends on it.
- Not on a live Project, not under real memory pressure, no second distribution set up
  for this, no remote context.

### H4b. A start against a deletion (issue 11)

Planned, not run. `tests/test_project_lock.py` proves the refusals with a fake
`docker`. Separate approval, one disposable Project that was created for this check
and holds nothing of value, on WSL first. Never `--clean`, `remove`, `--all` or
force on a live Project, and no `remove` from the list, because the list has the
real ones.

- Read only: `~/.local/state/boxa/project-locks` is private, no Container mounts it,
  and after ordinary work it has only the link `generation` for each name (`m1|done|…`)
  and entries of ended commands.
- An ordinary start, a second `boxa` in another terminal while the first is still in
  its setup, and one after it. One Container, the same output as before, no entry
  left when the shell is open. Compare the time of a start with the version before.
- `boxa stop <test project> --clean` in one terminal and a start in another while the
  inner cleanup of a synthetic Compose service with a longer grace runs, then a start
  at the time of the deletion. Then the reverse: `--clean` during the start. The
  refused command changes nothing, the repeated one succeeds, and afterwards all
  volumes, the route and the HTTPS file of the running Container exist.
- The same with a start from T3 Lab: the Czech message, and the T3 history volume with
  its label after the repeat.
- SIGKILL of the start of the test Project, then a start and a stop: no block.
- `boxa remove <test project>` by name, stopped before: the same output as before. With
  agent-browser logs on the host the `sudo` password is asked for once, before the first
  deletion, and the logs of the test Project are gone.
- Only with fakes, not on the host: an old choice in the list of `remove`, SIGKILL of the
  main process during a deletion, two checkouts with the same last name, and a Container
  that is replaced while `boxa mcp install` ends.
- Read only, on one real Container: the `inspect` template of `check_container_path`
  gives the ID, one `env BOXA_PROJECT_HOST_PATH=` line and the `bind` line of the
  Project path.
- Two disposable directories with the same last name: the start of the second is
  refused while the Container of the first runs and after it was stopped, with the
  path of the first in the message, and the first opens as before.
- Deferred by name: macOS (`ps`, `kern.bootsessionuuid`, a file system that ignores
  case) and native Linux / Omarchy, the same steps there.

Run on 2026-12-29 on `4de4096`, see [the result](host-checks-result.md). One finding,
fixed afterwards and proven with fakes: a new caller entered the Container that a
confirmed `stop --clean` was shutting down.

**Repeat of that finding only.** Run on 2026-12-29 on `cd287fa`, passed, see
[the result](host-checks-cd287fa.md). The steps as they were planned, for a later
repeat: separate approval by the owner, on the revision with the fix, one disposable
Project as above, nothing else of H4b.

- One Inner Compose service without network that marks TERM, waits 13 s and marks its
  end, with 24 s of grace. Start `boxa stop <test project> --clean` by name. A named
  `stop <project> --clean` is the request itself and acts at once, it does not wait
  for the name to be typed. Only the list at the end of the command asks for it.
- After the TERM mark and before the end mark, with the outer Container running and
  the lock held by the living clean: `boxa <test directory>` and `boxa <test name>` in a
  second pty, and `projects.regular_container(root, wake=True)` of the candidate Lab in
  a separate process. Expected: exit 1 with "is stopping the Project … and deleting its
  data right now" and the command to repeat, no shell, the Czech refusal of Lab, no
  identity `docker exec`, and the same lock entries and `generation` as before.
- The clean ends with 0 and deletes only the test resources. Then the repeated start
  and the repeated wake of Lab succeed with all volumes.
- Controls: an attach to the running test Container before the clean and during a
  held start opens the shell as before. Compare the time of an attach with `4de4096`.
- No model, prompt, live Lab or browser. Outside the fix and no failure: a shell that
  was open before the clean, a clean that takes the lock after the look, `docker exec`
  without boxa.

### H4c. The stop from T3 Lab (issue 10)

Planned, not run. The proofs use a fake `docker` and fixed delays, so nothing is known
about the real time. Separate approval, one disposable Project that was created for
this check. Several Projects stay with fakes only: no live "Zastavit všechny", no
`--all` and no "Ukončit T3 a Boxy".

- Same conditions for `ce03330` and the new version: the same image, the same idle
  host, the Lab restarted after each change of the version, three runs each. Note the
  version, the platform and the load.
- First one idle Project without Inner containers, then the same Project with a small
  synthetic Compose stack.
- Measure from the click on the confirmation to the result in the panel. Take apart
  the time of the CLI, of the services inside, and of the panel (the rest). The goal
  is 30 s for a healthy Project. It is a goal and not a limit: a longer time is a
  finding, no grace is shortened for it.
- The preview shows the full ID and the exact start time, the panel shows the steps
  while they run, and a second window shows the same.
- Restart the test Project from a terminal between the preview and the confirmation.
  The Lab must ask for a new preview and stop nothing.
- Traefik and DNS go on while another Project runs.
- A Job that begins after the confirmation and before the check under the lock of
  the Container. Hold that lock with another operation of the test Project, confirm the
  stop, start a small Job in the test Project, then let the lock go. The panel must
  say "Vynecháno, po potvrzení začal Boxa Job" and the Project keeps running, for a
  stop and for a restart. A Job that starts after the stop was sent is not this case:
  it ends with the Boxa, and the check cannot see it.
- A small Job that runs before the preview: the one confirmation names it with the
  warning that its work ends, and after the confirmation the Boxa stops. No second
  dialog.
- The list of Projects makes no `docker exec` for Jobs while it is drawn or refreshed.
- Drop the connection of a second window during a stop from the first. The second
  window must not report the result of the first as its own.
- A restart is shown as done only after the Boxa runs again.

## Exit and report

Remove only the agreed test artifacts after verification. Never infer ownership
from a name or delete volumes as a convenience. If a probe times out, reconcile
identity and state before any further operation. Record pass, fail, skipped
or unknown separately, with actual timings and leftovers. Preserve a minimal
sanitized record in this directory. No environment dumps, tokens or user data.

A successful fixture does not establish recovery in a saturated VM. If further
performance experiments are needed, propose a separate isolated machine and
budget first. Hold the release of any path that can act on the wrong Project,
lose a volume, weaken ordinary shutdown or block PID 1. One time-boxed broader
regression run follows the batch review only after its scope is agreed.
