# 05 — Bound ordinary shutdown and report uncertain outcomes

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0035](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Bound the ordinary `boxa stop` path through the
[shutdown helpers](../../../../../docker-run.sh#L2877) and
[callers](../../../../../docker-run.sh#L6427). Keep configured Compose grace and
the existing contract for verified targets. Separate a failed Inner cleanup
from an unknown outer stop result. Work from CLI entry, including convergence,
browser, network and Allow-for closeout, OOM sweep and final verification.

## Acceptance criteria

- [x] Use finite, documented budgets for probes, teardown and final checks. Respect legitimate service grace periods. Bound concurrent and sequential work, including child processes. If configured grace conflicts with an outer caller deadline, expose the mismatch without shortening it silently.
- [x] Match the exact Project, immutable outer ID and start generation. Recheck before consequential actions. A confirmed ended target, failed Inner cleanup, missing target, paused Container, replacement and unresponsive engine have distinct tested outcomes.
- [x] Preserve ADR 0035 for ordinary cleanup failures on a verified target. No force fallback, indiscriminate removal, volume cleanup or successful completion on an unknown result. A timeout does not imply server cancellation. Report unfinished work with a safe verification step.
- [x] Cover single, interactive, --all and --clean paths, existing callers and [Lab's 480 s boundary](../../../../../scripts/t3-host-lab/controls.py#L84) using fakes. A stalled item cannot prevent reporting other targets. No real Project stop. Lab's boundary is proven at the CLI with a simulated timeout of the caller. What Lab shows and the identity it passes belong to [issue 10](10-lab-stop-warning-and-identity.md).
- [x] Document any necessary ADR change before altering established behavior. Add a separate disposable host check to the [host plan](../host-checks.md) if a branch cannot be proven with command doubles. ADR 0035 has four amendments. H4a is in the host plan and stays open before a release.

## Blocked by

[04 — bounded listing](04-bound-project-list.md) for shared deadline and pre-command handling.

## Comments

2026-12-28 — Owner approved bounded recovery. A force operation is a separate explicit request. Preserve the normal Compose-aware path.

2026-12-28 — Design before coding, by the orchestrator. Rule of thumb: when every Docker call answers, success or error, `boxa stop` does the same consequential actions in the same order with the same output and exit status as at `d01cc75`. New behaviour exists only for a call that gives no answer in time, for a target whose identity changed and for an engine that does not answer.

Budgets, constants in `lib/deadline.sh`, each call also gets the existing 0.5 s cleanup grace:

| Step | Limit |
|---|---|
| Work before the command, from CLI entry: Memory limit sweep and shared-config check | 10 s share, own constant, not the `ls` one |
| `ps`, `inspect` | 3 s, as in `ls` |
| Short `exec` probe | 2 s, as in `ls` |
| Allow-for teardown in the Container | 15 s |
| Agent-browser closeout script as a whole | 20 s |
| Inner readiness probe, which also reads the configured stop grace of the Inner containers | 10 s |
| Inner cleanup helper | the larger of 120 s and the largest per-group sum of configured grace plus 60 s. A group is one Compose project, or all unmanaged Inner containers. Unset grace counts as Docker's 10 s |
| Outer `docker stop` | the Container's own stop timeout, 45 s for boxa Containers, plus 15 s |
| OOM sweep script before a removal | 10 s |
| `docker rm`, `docker volume rm`, each | 10 s |
| Stop of idle Traefik and DNS, each | 25 s |

No step is cut short to fit a caller. When the worst case from CLI entry passes 480 s, the wait of T3 Lab, stop says so before the inner cleanup starts.

Outcomes per target, exit status stays 0 or 1:

| Situation | Result |
|---|---|
| Ended and removed | `Stopped:` as today, 0 |
| Already ended at the start | removed without inner cleanup, as today, 0 |
| Inner cleanup failed with an answer, paused included | ADR 0035 as today: outer stop, removal, error, 1. Paused is named |
| Container or inner cleanup gave no answer in time | unknown. No outer stop, no removal, no data deletion, no `Stopped:`. Says that the cleanup may still run inside, gives the check command and the rerun, 1 |
| Outer stop gave no answer in time | one bounded inspect of the same ID. Ended in the same generation: go on. Otherwise unknown, nothing removed, 1 |
| OOM sweep or removal gave no answer in time | unknown, no data deletion, 1 |
| Gone meanwhile | note, nothing more for it |
| Another ID under the name, or a new start time | left alone, own error, 1 |
| Engine gives no answer to the first listing or inspect | "Docker did not answer", nothing stopped, never the "no such Container" branch or the picker, 1 |

Every Docker action after the first inspect addresses the full ID. Identity, ID plus `State.StartedAt`, is read again before the inner cleanup, the outer stop, the removal and the data deletion. A timed-out best-effort closeout, Allow-for or Agent-browser, is named and does not decide. Idle Traefik and DNS stop only after a listing that answered and was empty. In a batch every target has its own worker, a stalled one costs only its own limits, and workers start nothing new once the main process is gone. TERM, INT or HUP to the main process alone ends the running clients too. SIGKILL of the main process, which is what Lab's timeout does, leaves a client to its own limit and starts nothing after it.

Not in this slice: `--force`, automatic kill, retries, a change of grace, limits, PID 1, the in-image helper or Lab code.

2026-12-28 — Implemented, uncommitted on `d01cc75`. Changed: `lib/deadline.sh`, `docker-run.sh`, new `tests/stop-bounds.sh`, amendment in ADR 0035, "Graceful shutdown" in `docs/docker-in-docker.md`, H4a in the host plan. Proof in offline `debian:bookworm-slim` Inners without a `docker` binary, files passed in on stdin, 330 s of test time including baselines and failed first runs:

- `tests/stop-bounds.sh` 393 of 393 in 33 s: outcomes and limits in virtual time against the whole CLI, picker cases on a real pty through `script`, TERM, INT and HUP to the main process alone, group signals, and SIGKILL in the shape of Lab's `subprocess.run`. Two broken setups stop with exit 2 and zero calls on a decoy.
- `tests/stop-all.sh`, not changed, 93 of 94, same as before the change. The one failure needs python3, which the Inner does not have. `tests/project-list.sh` 229 of 229 with `noexec`, `tests/compose-aware-shutdown.sh` 61, `tests/resource-convergence.sh` 25, `tests/shared-config.sh` 18. `tests/help.sh` 62 of 63, the one failure needs python3 too. `tests/remove.sh` 135 of 143, same as before, the eight failures need `ssh-agent`.
- One-off comparison with `d01cc75`, 27 answered Docker situations times 11 command lines: same actions, order, output and exit status. The only difference is the new line that names a paused Container.

Beyond the design table: a volume or idle Traefik or DNS without an answer in time is named and gives exit 1, the Closeout notification has a 10 s limit, and a Container that is gone under `--clean` gives exit 1 because its data stays. The note about the 480 s counts one Container alone, so a large `--all` prints none.

Not verified: a real engine, real Compose grace, a real paused Container, Ctrl+C in a real terminal, macOS, and `tests/test_stop_name_pty.py`, which needs python3. A `sudo` password prompt in the Agent-browser closeout now fails instead of asking. These are in H4a.

2026-12-28 — Fixed, uncommitted: the `sudo` password for the Agent-browser closeout is asked again. `boxa stop` runs `sudo -v` in its foreground shell before the guarded work, only with a session file of a Container to stop, a terminal and no valid ticket, never on macOS; without the password the stop goes on. This replaces the sentence above about a prompt that fails. Proof: `tests/stop-bounds.sh` 411 of 411 in 39 s in the same offline Inner, with a fake `sudo` that reads the password from a real pty. A real `sudo` ticket reused by the closeout stays in H4a.

2026-12-28 — Checked by the orchestrator on the final tree. Both coding runs were native Opus 5.6 at high effort, read from their transcripts. In an offline `golang:1.22` container, the second local image, which has python3 and no `docker` binary: `tests/stop-bounds.sh` 411 of 411 with no SKIP, `tests/test_stop_name_pty.py` 25 of 25 on a real pty, `tests/project-list.sh` 225 of 225 without the `noexec` mount. `tests/stop-all.sh` gives 93 of 94 on this tree and on `d01cc75` alike: the one failure is a start case that needs `jq`, not python3 as noted above. `bash -n`, `shellcheck -x` and `git diff --check` are clean. Test time of the slice 513 s of 720 s. The pty suite is therefore no longer part of H4a. No independent review yet.

2026-12-28 — Independent review of `1bd1260` found blocking problems, the issue is back to `in-progress` and the acceptance criteria are the original ones again, all open. The exception added to the second criterion during the implementation, "an error of the first inspect goes on by name", was not approved and is withdrawn. The comments above stay as history, where they say "as at `d01cc75`" for an unverified target they no longer hold. Findings, from `.scratch/tmp/handoffs/memory-p0-05-review.md`:

- A, criterion 2. The first listing threw the ID away, so a replacement between the listing and the first inspect got the helper, the stop and the removal. An inspect that answered with an error led to actions by name, at the first check and at every later one. A failed `ps` was read as "no such Container". The Agent-browser closeout ran by name before any identity check. In a batch a target went on to its next phase after a failure.
- B, criterion 3. Under `--clean` the data was deleted and "data removed" was printed after a refused stop or removal, after a replacement under the same name, and after a volume that did not answer.
- C, criterion 1. A stop grace that could not be read in full was taken as none, so the cleanup got the 120 s limit and the note about the 480 s was missing.
- D, criteria 1 and 4. T3 Lab drops the output of `boxa stop`, so the note about the 480 s does not reach its user, and it passes only the name. `sudo` was asked for a leftover session file before any target was identified.

Decision of the owner, 2026-12-28: fix them as proposed, with the stricter behaviour for a target that is not verified. Lab itself is not changed here, see [issue 10](10-lab-stop-warning-and-identity.md).

2026-12-28 — Fixes of the review findings, coded by native Opus 5.6 at high effort, read from its transcript. The issue stays `in-progress` and its criteria stay open until the independent check. The rule for exceptional states: nothing is done to a target whose identity is not verified, nothing is removed without a verified end, nothing is deleted without a confirmed removal, no success is reported for an unconfirmed action. The ordinary successful path keeps its actions, order, output and exit status, it only asks Docker more often. ADR 0035 has a second amendment.

- A. The first listing keeps the full ID. A target is name, full ID, start time and stop timeout, pinned before the picker, the typed name and the `sudo` password. The same run is confirmed again at the start of the work and before the Allow-for teardown, the Agent-browser closeout, the inner cleanup, the outer stop and the removal. An error, an empty or a malformed answer is `UNVERIFIED` and ends the work on that target, never by name. Only an answered empty listing proves absence, a failed listing is no longer "no such Container" and opens no picker. The broker gets the verified ID in `BOXA_AGENT_BROWSER_CONTAINER_ID` for what it does in the Container, without the variable it behaves as before. One decision function, `_boxa::stop_settle`, serves the single path and the batch. A lost or killed worker is unknown, a failed target does not enter its next phase.
- B. The removal needs the same run in state `exited`, `created` or `dead`. A refused `docker rm` gives no `Stopped:` line. Data is deleted only after an answered proof that the ID is gone and the name is free, volume by volume with the name checked before each one, and it ends at the first missing answer or error with a list of what was deleted, what is not confirmed and what was not touched. Routes and HTTPS files go last.
- C. The probe checks the status of the inner `ps` and `inspect` and one line per listed ID, with one re-read inside the same 10 s. A grace that cannot be read in full means no cleanup and no outer stop.
- D. `sudo` is asked only for a pinned, existing target with a session file. Lab is not changed, its limits are in `docs/docker-in-docker.md` and in [issue 10](10-lab-stop-warning-and-identity.md).

Proof, all in offline containers without a `docker` binary, files on stdin, 441 s of the 720 s test budget (322 s by the coding agent, 119 s by the orchestrator): `tests/stop-bounds.sh` 845 of 845, `tests/test_stop_name_pty.py` 26 of 26 on a real pty, `tests/project-list.sh` 225 of 225, `tests/stop-all.sh` 94 passed and the one known failure that needs `jq`. `tests/compose-aware-shutdown.sh` 31 passed and 30 failed without `jq`, the same set on `1bd1260`, and it does not run `docker-run.sh`. The "61 of 61" in the comment above cannot be reproduced without `jq` and should be read as unverified. `bash -n`, `shellcheck -x` and `git diff --check` are clean. The reviewer's own isolation has `jq` and `ssh-agent`, this one has neither.

Changed on answered paths, beyond the findings: a failed `docker volume rm` is reported with exit 1 where it was skipped silently, a failed first listing always ends with 1 and not with Docker's status, and a target that is gone after a failed `docker stop` gets the note and exit 0 without `--clean`. In `lib/deadline.sh` a client whose exit status got lost counts as "no answer" and no longer as error 1, which `boxa ls` shares.

Open for the check and the owner:

- A Docker client that is killed, or whose connection breaks, during the inner cleanup returns a status that reads as a failed cleanup, and ADR 0035 then goes on to the outer stop. A status above 128 could be read as "no result" instead. Not changed here.
- The deletion of routes and HTTPS files still ignores errors of `rm`, so `data removed` does not prove that those files are gone.
- `boxa` holds no lock while it creates a Container. A start between a check of the name and the deletion after it can lose that volume or the routes and HTTPS files. A short time also stays between every identity check and its action. Both are documented.
- The note about the 480 s counts from the start of the command, the time of a person included.
- Criterion 4 stays open for the Lab part: fakes prove the CLI side only.
- Not verified: a real engine and the real shape of its answers, real Compose grace, real `sudo`, macOS, delivery through Lab. See H4a.

2026-12-28 — Second independent check of `bb9ac43` by Codex: 1 256 checks of five suites passed, with `jq` also `stop-all.sh` 95 and `compose-aware-shutdown.sh` 61 on that revision. Targeted tests still found three groups of problems. The status stays `in-progress`, all criteria stay open.

Fixed in this round, the ordinary successful path keeps its actions, order, output and exit status:

- 1. A lost Docker client during the inner steps read as a failed cleanup, and the stop went on to the outer stop, the removal and the deletion. The check of the inner Docker, the check for the helper, the installed helper and the streamed one now run in a wrapper that acknowledges its own end with a nonce. Only a complete acknowledgement counts. Without one there is one look at the same ID: ended and paused keep their rules, a running target is `UNKNOWN` with exit 1 and nothing more is done to it. The checkout helper is used only after a confirmed absence. ADR 0035 has a third amendment.
- 2a. The check that the main process still runs is back before every local file of `--clean`.
- 2b. `stop --clean` deletes routes, then HTTPS files, ends at the first one that stays and reports a partial file cleanup with exit 1. `boxa remove` keeps its best-effort deletion.
- 3. A named target needs an empty list or one row with exactly its name, a batch only names of Projects without a name or ID twice. `StartedAt` must be a real RFC 3339 time, the state a known one, the stop timeout a number, not set (10 s) or unlimited. An unlimited timeout of the Container or of an Inner container gets its own error and no action, an ended Container is still removed. The outer inspect reads the timeout with `{{json (index .Config "StopTimeout")}}`. A silent first listing or pinning prints a check command.

Proof, fakes only, offline containers without a `docker` binary, 415 s of the 720 s budget (276 s by the coding agent, 139 s by the orchestrator): `stop-bounds.sh` 1200 of 1200, `test_stop_name_pty.py` 26 of 26, `stop-all.sh` 94 and the one known failure without `jq`. `project-list.sh` and `compose-aware-shutdown.sh` do not depend on the change and were not run again. One old case of `stop-bounds.sh` changed its expectation: its fake killed its parent, finished the cleanup and acknowledged success, the fake is now really lost.

Beyond the findings: without an acknowledgement a `restarting` Container keeps the ADR path like a paused one, the error of the first listing now says "an error or unusable data", errors of the client of the helper check are shown.

Open for the check and the owner:

- A killed client of the outer `docker rm` or `docker volume rm` still reads as "Docker answered with an error". Nothing is deleted after it, the wording can be wrong.
- `boxa remove`, which the note about a partial file cleanup recommends, still ignores errors of these files.
- An ended Inner container with an unlimited stop timeout blocks the stop too, the inner template does not read the state.
- The note for an unlimited outer timeout suggests `docker stop -t <seconds>`, which skips the inner cleanup.
- The race with a Container created between a check and its action stays, see [issue 11](11-coordinate-start-and-clean.md).
- Not verified: the wrapper through a real `docker exec`, a real engine apart from the reading of `StopTimeout`, real Compose grace, real `sudo`, macOS, delivery through Lab ([issue 10](10-lab-stop-warning-and-identity.md), H4a).

2026-12-28 — Third independent check of `f09c98d` by Codex: 1 321 checks passed in one run with `jq` (`stop-all.sh` 95, `test_stop_name_pty.py` 26, `stop-bounds.sh` 1200). Codex also ran the exact wrapper commands through a real `docker exec` into its own throw-away Inner container without a network: the probe, the installed and the streamed helper, a confirmed failure, and a client ended during the cleanup. That is a partial proof of the transfer, not H4a: the inner Docker, the socket, every stop, removal and volume were fakes, the user was 65534 and not `node`, no Project was stopped. The status stays `in-progress`, all criteria stay open.

Fixed in this round, the ordinary successful path keeps its actions, order, output and exit status:

- A. The listing of all Containers accepts only names that `boxa::sanitize` leaves unchanged (new `boxa::is_project_name` in `lib/naming.sh`). One other name, also as the only row, makes the listing unusable: no picker, no action, exit 1, the message names it. A named stop converts a folder name as before. A valid name is no proof of ownership.
- B. A cleanup that never ran has not failed. No helper in the Container and no readable one in the checkout, a helper that is there but cannot be used, and one that cannot be started (126, 127) end the work on the target with exit 1: no outer stop, no removal, no deletion. Healthy targets of a batch go on. `absent` needs nothing at the path and a directory that can be searched.
- Exactly one complete valid acknowledgement counts, for the cleanup only `0` to `255` without leading zeros. An invalid or a second one is a missing result, and no mark is shown. Client statuses 123 and 124 stay `UNKNOWN` also after a complete `0`.
- The main process is checked before the final success line and before idle Traefik and DNS, on the single and the batch path. This does not take back an action that has started.
- An ended outer Container with timeout `-1` gets no `docker stop`, its identity and state are checked and it is removed. A living one is refused. An Inner container with a negative grace is refused also when it has ended.
- Texts: no advice of `docker stop -t`, errors of `docker rm` and `docker volume rm` say that the result is not confirmed, `boxa remove` is only an option with its caveat. ADR 0035 has a fourth amendment.

Proof, fakes only, offline containers without a `docker` binary, 417 s of the 720 s budget (258 s by the coding agent, 159 s by the orchestrator): `stop-bounds.sh` 1617 of 1617, `test_stop_name_pty.py` 26 of 26, `naming.sh` clean, `stop-all.sh` 94 and the one known failure without `jq`. The new cases fail on `f09c98d` as intended (305). The reviewer's real `docker exec` was not repeated.

Beyond the items: a valid acknowledgement with a lost client status or with errors that were cut short is now a missing result, an empty checkout helper counts as none, the line "Stopping container …" is not printed for an ended target with timeout `-1`.

Open for the check and the owner:

- A Container with a name from before the LDH rule (`_` or `.`) now blocks `stop --all` and the picker until it is renamed or removed by hand. No migration was added. Whether old states need one is a decision before a release.
- `boxa stop _` still becomes the name `boxa-` on the named path, existing behaviour.
- The race between a check and its action stays, see [issue 11](11-coordinate-start-and-clean.md).
- Not verified: H4a, the user `node` in the real image, a real engine apart from the reading of `StopTimeout` and Codex's partial transfer check, real Compose grace, real `sudo`, macOS, delivery through Lab ([issue 10](10-lab-stop-warning-and-identity.md)).

2026-12-28 — Targeted check of `2165168` by Codex, and the close. Codex found no difference in `git diff --check`, passed `naming.sh` 97 of 97 and `stop-all.sh` 95 of 95 with `jq`, and repeated its own cases of the third review: mixed names refuse the whole listing, two missing helpers keep the target and all data, an ended target with timeout `-1` gets only the removal, a lost, invalid or doubled acknowledgement and the reserved 123 and 124 are followed by nothing, 126 and 127 end without deletion, a confirmed failure of a helper that ran (1, 255) keeps ADR 0035, a batch finishes only the healthy neighbour, and a main process that ended during the last removal claims no success. It did not repeat the 1617 assertions or the pty suite, those numbers stay the author's. It accepted the conservative 126 and 127, the cut-short output as a missing result and the missing "Stopping container …" line for an ended target with an unlimited timeout.

One finding was left: an installed helper of zero length with mode 0755 passed as `present`, the wrapper ran the empty file, bash returned 0 and the cleanup was acknowledged as `0`, so `stop --clean` in the test CLI removed the target and its data. Seen only with fakes, never on a live Project. Fixed as Codex verified it: the probe in the Container also asks `-s`, the same condition as for the helper of the checkout, so an empty file is `unusable` and ends the work on the target with exit 1. No streamed substitute, no check of content.

Proof, fakes only, an offline container without a `docker` binary: the section "No helper ran" of `stop-bounds.sh` 153 of 153, with the new case for the plain stop and `--clean` (19 assertions). The same section against `docker-run.sh` of `2165168` fails 12 of them, as intended. 17 s of the 720 s budget. The whole suite, the pty suite and the other suites were not repeated. `bash -n`, `shellcheck -x` and `git diff --check` are clean.

Closed as `done` after four independent checks. Still open before a release, none of it blocks 06: H4a and H5 on a disposable host target, the user `node` in the real image, real Compose grace, real `sudo`, macOS. Names from before the LDH rule (`_` or `.`) block `stop --all` and the picker, no migration, renaming or removal was added, and `boxa stop _` still becomes `boxa-` on the named ordinary path. Issues [10](10-lab-stop-warning-and-identity.md) and [11](11-coordinate-start-and-clean.md) stay `needs-triage`.
