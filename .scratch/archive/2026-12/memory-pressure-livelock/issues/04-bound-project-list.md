# 04 — Return a useful Project list when one Container stops responding

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../../../docs/adr/0020-per-project-memory-limits.md)

## What to build

Give `boxa ls` a bounded path from CLI entry. Include the
[synchronous convergence sweep](../../../../../docker-run.sh#L4033),
enumeration, inspection and [per-Project usage](../../../../../docker-run.sh#L3772).
Use a shared monotonic deadline including setup and bounded child cleanup.
Keep healthy rows useful even when one probe stalls. Preserve the differences
between a measurement failure, a stopped Container and an unavailable engine.

## Acceptance criteria

- [x] Specify a total budget independent of Project count and shorter limits on individual probes. Demonstrate with stubbed time and a single short wall-clock timeout check. One stalled first row cannot consume the entire allowance.
- [x] Keep known identities and status visible. Mark missing values unknown, explain incomplete results and signal an engine failure. No false zeroes, false empty list or stale data attributed to a replacement. Preserve successful output and existing callers.
- [x] Account for pre-command work and resource convergence, retaining normal updates and reporting deferrals. Do not silently drop a mutation, relax a limit or broaden access. Bound nested helpers, pipes and client waits. Never assume a timed-out Docker call cancelled server work.
- [x] Test healthy, one unresponsive, all unresponsive, slow pre-sweep, missing or replaced target and many Projects using fakes only. No real host CLI, Docker socket, notification, config edit or Container operation.
- [x] Record portable timeout behavior, including hosts without GNU timeout, and the applicable probe vs whole-call budgets for issue 05. If bounding a path needs changes to a documented user contract, describe the conflict before changing it.

## Blocked by

None — can start immediately.

## Comments

2026-12-28 — First host recovery slice. Work on the CLI source in the checkout, with isolated doubles. No changes to stop or T3 in this slice. See [control-path evidence](../evidence-wsl.md#recovery-path-and-scope).

2026-12-28 — Implemented, uncommitted on `3c4e46d`. New `lib/deadline.sh`, changes in `docker-run.sh` and `lib/resources.sh`. Proof: `tests/project-list.sh`, 106 of 106 passed with fakes in one offline `debian:bookworm-slim` Inner, plus `tests/resource-convergence.sh` 25 of 25 as a regression check, 129 s of the shared test budget, one real wait of 1004 ms. `bash -n` and `shellcheck -x` clean. No documented contract changed: exit 0 with unknown values, nonzero when Docker fails. A silent engine used to hang and now exits 1.

Budgets for [issue 05](05-bound-normal-stop.md), all in `lib/deadline.sh`: whole `boxa ls` 15 s, convergence sweep 7 s from entry, `ps` / `inspect` / `info` and the OOM archive script 3 s, one `docker exec` 2 s, one `docker update` 2 s, child cleanup 0.5 s. A call starts only when its limit plus the grace still fits. Status 124 means timed out with an unknown outcome, 123 means never started. Time source is `/proc/uptime`, wall clock on macOS. GNU `timeout` is not used, the wait is `read -t` and the cleanup a SIGKILL to the command's own process group, so hosts without it take the same path.

Not verified: Ctrl-C cleanup, macOS, bash 4, a real engine or a frozen Container, and the other existing suites (`tests/resources.sh`, `tests/help.sh`, `tests/integration-memory.sh`). For review: probes run in sequence, so after about five stalled Projects later healthy rows read `unknown (not checked)`. Failed MEM cells read `unknown (…)`, `not running now` or `removed meanwhile` where they used to read `-`, notes go to stderr. `ls` defers lowering the limit of a Container that does not answer and names it, other commands still wait without a limit. On a slow engine with many Projects repeated `ls` alone can keep deferring the last ones. `docs/memory.md` does not describe the bounded list yet. Independent review is pending for the whole 02–04 batch.

2026-12-28 — Reopened after the independent review, five reproduced gaps. S1: `tests/project-list.sh` keeps going after a failed setup, a fallback fake received `ps` twice. P1: the pre-check targets the Container by name, so a replacement with another path and 512 MiB was raised to 1 GiB. P2: a failed `docker update` leaves `ls` at exit 0 with empty stderr. P3: an engine timeout after a successful enumeration returns 0 with only `unknown (read failed)`. S2: when the mounts query times out, the first `ls` moves `allowed-domains.conf` without the ADR 0036 warning and the second `ls` no longer checks. Criteria 2, 3 and 4 are unchecked until each is fixed and proven with fakes. `tests/resources.sh` 127 of 127 and `tests/help.sh` 63 of 63 passed in the review. `docs/memory.md` still has to describe the time limit, incomplete results and the MEM column.

2026-12-28 — All five review gaps fixed, uncommitted on `3c4e46d`. Changed this round: `docker-run.sh`, `tests/project-list.sh`, `docs/memory.md`, a comment in `lib/deadline.sh`. Budgets, probe order and `lib/resources.sh` are untouched. Proof in offline `debian:bookworm-slim` Inners without a `docker` binary, files passed in on stdin: `tests/project-list.sh` 186 of 186 (first run 180 and 5 failed, one test bug and one real ordering fault in the new S2 code, both fixed, one repeat), `tests/resource-convergence.sh` 25 of 25, `tests/shared-config.sh` 18 of 18 as a regression check of `prepare_shared_config`, 130 s of the fix batch's test budget. `bash -n`, `shellcheck -x` and `git diff --check` clean.

- S1: the suite stops with exit 2 before the code under test on a failed `mktemp`, write, `chmod` or `ln`, every fake answers a handshake with its own path, also through `env -i`, and the caller's `PATH` no longer reaches the code under test. Six broken setups including `noexec` each ended with zero calls on recording decoys for all five faked commands.
- P1: the sweep lists names with full IDs and uses the ID for path, limits, usage and update. A replacement after the path read and one just before the update both received zero updates. `converge_container_resources` takes the target as an optional sixth argument, other callers keep the name.
- P2: `ls` names each target on stderr and tells apart never sent (123), unconfirmed (124), an update Docker failed, and a failed check or a removed or replaced Container. Exit stays 0, as at HEAD where the case was silent.
- P3: a follow-up `ps` that times out counts as a lost engine, exit 1 where it was 0, rows kept, no more probes. Status 123 keeps `unknown (read failed)` with exit 0 and its own note.
- S2: open names go to `~/.config/boxa/shared-config-check.pending`, next to `shared/` and never in it, written before the move and removed when the check is complete. Only `ls` picks an open check up, inside the 7 s share, and Containers that had no turn go first. The ADR 0036 warning text and stream are unchanged, an incomplete check says so on stderr and points to `boxa ls`.
- Docs: new section "A bounded boxa ls" in `docs/memory.md` with the limits, the MEM cell values, exit status and the notes.

Not verified: a real engine, macOS, bash 4, Ctrl-C, `tests/resources.sh` and `tests/help.sh` after this round (nothing they cover changed). Open for review: the pending file is new host state and ADR 0036 does not mention it yet. Commands other than `ls` still do not report a failed update, as at HEAD. The restart path of an exited Container still addresses it by name. A Container removed normally during `ls` can trigger the harmless "removed or replaced" note. A second independent check of the fixes is pending.

2026-12-28 — Second independent check: `tests/project-list.sh` 186 of 186 including `noexec`, `tests/resources.sh` 127 and `tests/help.sh` 63 repeated, the five earlier cases no longer fail. The owner accepted exit 0 for limit-check notes and exit 1 for a lost engine, and asked for one sentence on `shared-config-check.pending` in ADR 0036. Reopened for two new cases. B: when only the first `docker ps` of the sweep returns 1 and the list itself succeeds, the limit stays at 512 MiB, no update is tried, stderr is empty and `ls` exits 0. C, high before any reuse for stop: Ctrl+C on `boxa ls` ends the CLI in 3 ms but leaves the bounded Docker client and its helper alive in their own process group until they finish by themselves. Criterion 3 is unchecked until both are fixed and proven with fakes.

2026-12-28 — Edge cases B and C fixed. Changed this round: `docker-run.sh`, `lib/deadline.sh`, `tests/project-list.sh`, `docs/memory.md`, ADR 0036. Budgets and probe order are untouched. Proof in offline `debian:bookworm-slim` Inners without a `docker` binary: `tests/project-list.sh` 229 of 229 in one run including `noexec`, `tests/resource-convergence.sh` 25 of 25 and `tests/shared-config.sh` 18 of 18 as regression checks, 27 s of this round's test budget. `bash -n`, `shellcheck -x` and `git diff --check` clean.

- B: an ordinary failure of the sweep's first listing prints "Memory limits were not checked, Docker failed to list the running Containers. The next boxa command checks them again." on stderr, rows and exit 0 stay. A listing that was never sent (123) has its own text, apart from the timeout (124). No update is sent, the next healthy run updates the limit and prints no note. With the engine down the note comes with the existing "Docker is not available" and exit 1.
- C: the supervisor of a bounded call now traps HUP, INT and TERM and sends SIGKILL to the one process group it created for the client, with no wait. `bounded_exec` sets its traps before the supervisor starts, sends it TERM as a second path and then ends itself by the original signal, so the CLI still ends by that signal and runs nothing further. After normal completion the group ID is cleared. Four cases against the whole CLI in its own session (INT, HUP and TERM during the first listing, INT during a limit update) check the group IDs before signalling, then that client and helper are gone within 19–30 ms, no further Docker call followed and a side task in another group survived. The same cases against the previous `lib/deadline.sh` failed for INT and HUP with client and helper still alive after 1 s.
- ADR 0036 has a paragraph on `~/.config/boxa/shared-config-check.pending`. `docs/memory.md` describes the listing notes and Ctrl+C, and carries the issue 03 wording on swap and stall reports.

Not verified: Ctrl+C in a real terminal, a real engine, macOS, bash 4. For [issue 05](05-bound-normal-stop.md): a signal sent to the main PID alone does not reach the supervisor, the client then runs until its own limit plus grace, at most 3.5 s, noted in the `lib/deadline.sh` header and not tested. SIGKILL of boxa still leaves the client behind. The interrupt cases need `/proc` and print SKIP without it. Earlier open points stand: other commands do not report a failed update, and the restart path of an exited Container addresses it by name.

2026-12-28 — Third independent check on `4fa2891`, no blocking finding in code. `tests/project-list.sh` 229 of 229 including `noexec`, `tests/resources.sh` 127 of 127 and `tests/help.sh` 63 of 63, with `tests/memory-context.sh` 755 of 755 overall, same offline setup, no paid calls.

- B: when the first `ps` fails and the normal listing succeeds, rows and exit 0 stay in the helper test and in the whole CLI, the note is on stderr and no update is sent.
- C: group HUP, INT and TERM, and INT during an update: after 27–39 ms no live client or helper, the side task lived. In a private Linux pseudoterminal through `pty.fork` and the Ctrl+C character (ISIG) the test command ended by INT and client and helper were gone after 11 ms.
- Measured for [issue 05](05-bound-normal-stop.md) on `ls` with the 3 s client limit, not a guarantee for stop or other systems: TERM to the main PID alone ends the CLI in 11 ms while client and helper run for 2.93 s. INT to the main PID alone ends the CLI after 2.94 s. A caller shaped like Lab's `subprocess.run` with `DEVNULL` and a 550 ms timeout returns after 551 ms while both processes run until about 3.05 s from start.

Not verified: Windows Terminal, a real engine, macOS, bash 4, a live client, a new image. No real Boxa was stopped.
