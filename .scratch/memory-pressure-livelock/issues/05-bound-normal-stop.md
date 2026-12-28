# 05 — Bound ordinary shutdown and report uncertain outcomes

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md) · [ADR 0035](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

Bound the ordinary `boxa stop` path through the
[shutdown helpers](../../../docker-run.sh#L2877) and
[callers](../../../docker-run.sh#L6427). Keep configured Compose grace and
the existing contract for verified targets. Separate a failed Inner cleanup
from an unknown outer stop result. Work from CLI entry, including convergence,
browser, network and Allow-for closeout, OOM sweep and final verification.

## Acceptance criteria

- [x] Use finite, documented budgets for probes, teardown and final checks. Respect legitimate service grace periods. Bound concurrent and sequential work, including child processes. If configured grace conflicts with an outer caller deadline, expose the mismatch without shortening it silently.
- [x] Match the exact Project, immutable outer ID and start generation. Recheck before consequential actions. A confirmed ended target, failed Inner cleanup, missing target, paused Container, replacement and unresponsive engine have distinct tested outcomes. Known exception: when Docker answers the first inspect with an error, there is no identity to compare and the stop goes on by name, as at `d01cc75`.
- [x] Preserve ADR 0035 for ordinary cleanup failures on a verified target. No force fallback, indiscriminate removal, volume cleanup or successful completion on an unknown result. A timeout does not imply server cancellation. Report unfinished work with a safe verification step.
- [x] Cover single, interactive, --all and --clean paths, existing callers and [Lab's 480 s boundary](../../../scripts/t3-host-lab/controls.py#L84) using fakes. A stalled item cannot prevent reporting other targets. No real Project stop.
- [x] Document any necessary ADR change before altering established behavior. Add a separate disposable host check to the [host plan](../host-checks.md) if a branch cannot be proven with command doubles.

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
