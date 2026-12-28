# Local work dashboard

Read this file at the start of every agent session. It is the live index for
local PRDs, issues and handoffs; GitHub Issues is not used for Boxa work.

## Dashboard

### Active

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Memory-pressure livelock | [P0 and issues 02–09](memory-pressure-livelock/P0.md#implementation-queue) · [Measurements](memory-pressure-livelock/monitoring.md) · [Host checks](memory-pressure-livelock/host-checks.md) | **P0 approved, issues 02–08 done, 07 as a finished experiment with two negative answers, 08 done as an isolated prototype against a fake engine, local commits `027dea0..` on top of `3c4e46d`, no push, nothing live.** Batch [02](memory-pressure-livelock/issues/02-remove-build-store-scan.md)–[04](memory-pressure-livelock/issues/04-bound-project-list.md) is closed after three independent checks, 755 of 755. [05](memory-pressure-livelock/issues/05-bound-normal-stop.md) bounds `boxa stop` and is `done` after three independent reviews and a targeted check by Codex (`1bd1260`, `bb9ac43`, `f09c98d`, `2165168`, `2845a9a`). Every step has a time limit, a call without an answer is an unknown result. Nothing is done to a target without a verified name, full ID and start time, nothing is removed without a verified end, no data is deleted without a confirmed removal. A step inside the Container counts only with exactly one valid acknowledgement, a cleanup that never ran ends the work on the target, also for an empty helper. The listing of all accepts only canonical Project names. ADR 0035 has four amendments. Proven with fakes in offline containers, 1617 of 1617 plus the pty suite on `2165168`, Codex ran the wrapper through a real `docker exec` into its own throw-away container. Open before a release: [H4a and H5](memory-pressure-livelock/host-checks.md) on a disposable host target, the user `node` in the real image, real Compose grace, `sudo`, macOS, old names with `_` or `.` that block `stop --all`, the hook takes effect only after an image rebuild. [10](memory-pressure-livelock/issues/10-lab-stop-warning-and-identity.md) and [11](memory-pressure-livelock/issues/11-coordinate-start-and-clean.md) stay `needs-triage`. [06](memory-pressure-livelock/issues/06-manual-emergency-stop.md), the manual emergency stop `boxa stop <project> --force`, is `done` after an independent and a targeted check by Codex (`3c3c101`, `2391f6a`): one typed confirmation on a terminal, identity by the marks of the Container and not by its name alone, the name must be the one derived from the Project path, a Container that never started or has `--rm` is refused, one `docker stop -t 10` by full ID under a total of 36 s, the Container and volumes stay, no sweep, exec, kill or removal (fifth amendment of ADR 0035). The advice afterwards never names the Project as the first argument of `boxa`. Proven with a fake `docker` on a real pty, 32 of 32, plus eleven cases by Codex outside the suite. Codex ran only the query on Docker 29.10.2 inside the Box, no live emergency stop, H5 and its steps H5a are not run. For triage before a release: a Project named like a command clashes with the advice `boxa <project>` in the general help and docs. [07](memory-pressure-livelock/issues/07-trial-live-pressure-warning.md), an isolated trial of a live warning, is `done` by the owner's decision as a finished experiment with two no-go answers, criteria 1 and 3 stay unchecked on purpose (`3996c8e`, `74fad48`): [fixture and results](memory-pressure-livelock/trial-07/RESULTS.md) under `.scratch/` only, no production code, image, configuration or ADR. Detection is a no-go for activation in PID 1: 2.25–5 s and no false warning with clean samples, but the sampler lives in the stalled cgroup, misses the target at one sample per 2 s and is held by a read that does not return. Delivery is a no-go: standard output can hold the loop and its TERM, a one-record file is safe but has no reader outside the Container. Sampling only while a Job runs does not see ordinary commands. The independent check by Codex on `3996c8e` confirmed both verdicts and found three points, all taken in: the trial launcher removes a leftover only with proof of its own full ID and run token, a short spike warns at 51 of 100 offsets between samples so "short spikes stay quiet" is refuted, and the second level does not prove ten continuous seconds, so its timer must not go into 08 or 09. The targeted check on `74fad48` found nothing more. [08](memory-pressure-livelock/issues/08-admit-one-owned-run.md), a trial admission of one explicitly requested heavy run per Project, is `done` as an isolated prototype after an independent check, a targeted check and two confirmations by Codex (`324b26a`, `be2e532`, `1b1e069`, `fdea9ac`): [program and results](memory-pressure-livelock/trial-08/RESULTS.md) under `.scratch/` only, nothing installed or shipped. One record per Project bound to a run token, the Container run id, the engine and one dedicated Inner container whose name is the same for every run of the Project, so the engine refuses a second one too. `create`, `start` and the removal are recorded before they are sent, `create` and `start` never twice, the removal once. Only an answer of the engine about that container, or a record that proves no container can follow, frees the slot. A dead launcher, a PID, a free lock or a deleted record do not. Capacity is an estimate from Effective memory usage against the live Memory limit, not a limit. It stops nothing. The independent check by Codex on `324b26a` passed 37 of 37 and found faults in four groups outside the suite, all taken in: the last stderr line `admit: RESULT` is the result, `NOT-STARTED` needs a proof and a removal after an allowed start gives `RESULT-UNKNOWN`, a lost record is never an end, the target is verified before `start` and before the removal, a sample is dropped after any wait, the record is checked against a closed shape, an unanswered `create` holds the slot. The targeted check on `be2e532` passed 55 of 55 and found three more faults and one needless wait, all taken in: the step to `creating` relies on a reading taken after the engine answered, a record whose fields contradict each other is `STATE` and frees nothing, only a known state word of a row counts and only an empty listing means absence, and a client ends at once after a removal the engine refused. The confirmation on `1b1e069` accepted all four and found one more case, taken in: a refused `create` no longer proves that there is no container, only a verified empty listing for the token of the run frees the slot, and a container the engine made all the same is removed once without force by the launcher or a later `recheck` before anything is free. Proven against a fake engine only: 66 of 66 in one run on `1b1e069`, 30.9 s, then only 20 targeted cases after the last change, 20 of 20 in 12.3 s, the other 51 of 71 not repeated on purpose, cases by the same agent. Codex confirmed the last change on `fdea9ac` with 7 of 7 scenarios of its own in 9.24 s, overlapping with the 20, so no run has all 71 green on one commit. The five criteria count as met for the prototype only, that is no approval to install it. Not proven: any real engine, also that Docker ever answers `create` with an error and still makes the container (a point for H7), real T3, real pressure, the total time of a client against the limit of a T3 shell call. Also open: whether a container can appear after a refused `create` and a verified empty listing, and the slots held with no built-in way out (unknown engine, damaged record, orphaned container, unanswered request). Next: [09](memory-pressure-livelock/issues/09-cancel-only-enrolled-work.md). Do not start 10–11. | 2026-12-28 |
| T3 Lab web client and delegation between Projects | [ADR 0043](../docs/adr/0043-t3-lab-web-client.md) · [ADR 0042](../docs/adr/0042-t3-boxa-collaboration.md) · [RC1 rules](t3-boxa-collaboration/RC1.md) · [Proof](t3-boxa-collaboration/proof/README.md) | RC1 of the client built from source is ready and tested in isolation, Codex review clean, nothing pushed. **Next: the owner's [host trial](t3-boxa-collaboration/HOST-rc1.md)**, package in `.scratch/tmp/t3-client-rc1/`. The compiled Lab stays the default until then. Batch `75b39a1..924e0e3`: [13](t3-boxa-collaboration/issues/13-client-home-modes-send.md), [14](t3-boxa-collaboration/issues/14-preheat-and-speed.md), [15](t3-boxa-collaboration/issues/15-other-send-paths.md) and [17](t3-boxa-collaboration/issues/17-terminal.md) with checks left for the host, [16](t3-boxa-collaboration/issues/16-projects-panel-and-look.md), [18](t3-boxa-collaboration/issues/18-opt-in-install-and-rc1.md). Done: [02](t3-boxa-collaboration/issues/02-port-lab-0-1-18.md) live on `77fd544`, owner to try its [interactive checks](t3-boxa-collaboration/proof/port-0.1.18/HOST.md) when convenient. Experiments [10](t3-boxa-collaboration/issues/10-fork-context-prototype.md), [11](t3-boxa-collaboration/issues/11-fork-send-prototype.md), [12](t3-boxa-collaboration/issues/12-build-and-deliver-web-client.md). On hold: [01](t3-boxa-collaboration/issues/01-restrict-thread-cooperation.md) and [03](t3-boxa-collaboration/issues/03-upstream-authorization.md)–09. No publication or live delegation. | 2026-12-28 |

### Planned

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| T3 Lab permissions during a pending send | [Issue 01](t3-lab-permissions/issues/01-honor-lower-mode-on-send.md) · [Evidence](t3-boxa-collaboration/proof/client-delivery/e2e-notes.md#defects) | Put off by the owner on 2026-12-27 in favor of the new client. Confirmed for Codex on HOST and not fixed in the compiled Lab. Triage again if the new client is not adopted. | 2026-12-27 |
| Boxa dashboard in the browser | [Issue 01](boxa-dashboard/issues/01-live-dashboard-design.md) · [Notes](boxa-dashboard/NOTES.md) | Grill live Project controls, network logs, CLI updates and the rebase approval flow with Claude. Draft a PRD and proposed ADR for independent review before implementation. | 2026-12-22 |
| Forge access broker | `forge-access-broker/NOTES.md` | Grill the `glab`, `gh` and Git transport threat model, then decide whether to create a PRD. | 2026-08-28 |

### Waiting for human

| Feature | Artifact | Next action | Last reviewed |
| ------- | -------- | ----------- | ------------- |
| Protected changes | Issues [22](protected-changes/issues/22-guard-output-in-editors.md) → [21](protected-changes/issues/21-host-python.md) → [20](protected-changes/issues/20-danger-notification-page.md) | AFK batch 22 → 21 → 20 implemented 2026-12-25 (native Opus 5.6; `95a20a3`; `bfe02ed`, `c1c2825`; `01da6fa`, `b5777ab`; review fixes `a890468`, `b9120c0`, `caf9e69`, `7c47ce3`; Codex final review clean in round 3; 528 tests in the Container). Host tests 20 to 22 run 2026-12-25 on `7c47ce3`: 22 is `done`. 20 is `done` since the host run of [host-test-findings 15](archive/2026-12/host-test-findings/issues/15-danger-way-on.md) on 2026-12-26. 21 waits for a system without `python3` and a clean Omarchy, together with the planned installation there. The owner confirmed on 2026-12-25 that `install.sh --yes` may install Boxa's own Python in the home; the other defaults of 21 were not asked about. ADR 0041 is proposed. Issues 01-04, 12-20, 22 and 23 done; 13-18 closed 2026-12-25 on host tests, with one open exception in 14 (another WSL automount root). 05 is `ready-for-agent`: native Opus 5.6, after Omarchy; 06-11 not started, 10 waits for 06, 09 and 11; [19](protected-changes/issues/19-terminal-review.md) is `done` (`38cc90e`; review fixes `4989846`, `1276b26`, `35a938c`, `7187a26`, `21c600b`; Codex final review clean in round 6; 585 review tests in the Container; host run passed 2026-12-27); [23](protected-changes/issues/23-proposal-notification-link.md), the one-time link in a proposal's notification, is `done` (`e01fa0c`, native Opus 5.6; Codex final review clean in round 1; 601 review tests in the Container; host run passed 2026-12-27); the owner decided on 2026-12-27 that the notification that replaces a used link pops up (`dd8f796`; Codex review clean in round 1), not seen on a real desktop yet; an installed Git guard needs `boxa review git-guard install` once after the update. No owner decision waits; those of 2026-12-26 are in the comments of 05, 13, 14, 15 and 19. Opt-out scope decided: Git protection per Project, profile protection per installation. Without host evidence from 02-04: HP3 (real login, concurrent refresh), HP4 (macOS), WSL mirrored mode, native Linux with `notify-send`, Windows Git over UNC against L3. Nothing is enabled on the live installation. Defects found on the way and in the host tests are issues 01-17 in [host-test-findings](archive/2026-12/host-test-findings/issues/), all done and archived. | 2026-12-27 |
| Keep-awake during long-running agent work | `keep-awake-long-running-agent/issues/01-long-running-agent-awake-lease.md` | Fix committed (`f12cc71`). The Windows firewall rule was missing and is back since the `boxa update` of 2026-12-26. Run the recorded live WSL soak on the host (one operation over 20 minutes, Windows must not sleep); on pass promote the issue to `done` and archive the feature. | 2026-12-26 |

### Cancelled

| Feature | Record | Reason |
| ------- | ------ | ------ |
| Pre-sleep Container stop, including macOS | `cancelled/presleep-stop/CANCELLED.md` | The power-event approach was unreliable and the implementation was removed. |

### Archive

Completed feature bundles live under `archive/<YYYY-MM>/`. They are historical
evidence, not open work, and agents exclude them from issue discovery.

## Workflow

The main agent owns this dashboard and issue status even when a subagent does
the implementation.

1. New work gets a stable `.scratch/<feature-slug>/` directory and a dashboard
   row with one concrete next action.
2. Starting an issue means setting `Status: in-progress` and moving its feature
   row to **Active**.
3. Completion means finishing the workflow's proof and review, checking only
   acceptance criteria actually proven, setting `Status: done`, and updating
   this dashboard in the same turn.
4. When every issue is terminal and no follow-up remains, move the whole feature
   to `archive/<YYYY-MM>/` immediately and remove its active/planned row.
5. An explicitly abandoned feature moves to `cancelled/` with a short decision
   record. Cancelled work is preserved to prevent the same dead end from being
   rediscovered.
6. A transient handoff needed by another Boxa session goes in
   `.scratch/tmp/handoffs/`, which is visible through the shared Project mount.
   Promote future work into a versioned feature note, spec or PRD.

## Workflow integrations

- `afk-feature-workflow` keeps the feature Active, closes each verified issue
  in its slice commit, runs one final whole-feature review, then archives the
  feature in a final closeout commit. Explicit invocation authorizes those
  commits, never push.
- `ccode` uses the runtime's delegation backend (Claude → a `boxa-job` Codex
  job inside the Container, ADR 0037; Codex → native Codex subagent). Issue-backed work becomes `in-progress` and stays
  Active because `ccode` does not review or commit.
- `/cr` / `review-fix-commit` finishes issue-backed `ccode` work: after clean
  review and proof it updates the issue/dashboard, archives a completed feature,
  and includes that closeout in its authorized commit.

## Temporary workspace

`.scratch/tmp/` is the only ignored subtree. Put disposable logs, dumps,
generated datasets, screenshots, one-off scripts and transient handoffs there.
Store no secrets, even in ignored files. Everything outside `tmp/` is part of
the versioned local tracker; accepted architectural decisions still belong in
`docs/adr/`.
