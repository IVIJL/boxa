# Offline result of the batch 01 to 04

2026-12-29 · [Plan](PLAN.md) · [Host plan for 05](HOST.md) · Base `954c71aef7ce46a4f387e604e29b86474cccd9d2`

The code candidate is `aeddf9c0d7146aacecf585d3f5cda1561943d728`. Later commits change
only the tracker. Nothing was pushed, installed, deployed or restarted. The installed
Boxa stays on `3c4e46d`. Issue 05, the host check, is open and needs its own approval.

## Commits

| Commit | Content |
| --- | --- |
| `19150b0` | Tracker: the plan and five issues, the feature Active. |
| `0d21384` | 01: a stop and a removal never ask for a password. |
| `07f58db` | 02: one name that is no Project name no longer discards the list of all. |
| `5a73f4c` | 03: the recovery window of an interactive stop, `lib/stop-recovery.sh`. |
| `24ac56e` | 04: recovery of a Stop, Stop all and Quit in the T3 Lab host panel. |
| `5a0084f` | Fixes of the two review findings in 03 and 04. |
| `aeddf9c` | One stale assertion of `tests/stop-bounds.sh`, no change of the product. |

`954c71a..aeddf9c` without `.scratch`: 29 files, 5906 lines added, 664 removed. Every
coding and fixing agent was native Opus 5.6, read from its transcript, with no background
call.

## Review

One Codex review of `954c71a..24ac56e` as a Boxa Job, `gpt-6.1-sol` requested with high
effort (the result does not name the model used), read only, thread
`01a2c2dc-e861-7220-a3e4-630ca00f8242`.

- Job `20261229T173306-0l6d09`, 198.8 s: two findings, both P2.
  - A Quit checked all targets before the first stop, so a fault of one Project left the
    others without a stop.
  - An emergency stop with an error answer could still run the cleanup of Traefik and DNS.
- Both fixed in `5a0084f`, each with a test that fails on the old code.
- Job `20261229T174018-7ue0mi`, 37.3 s, same thread, on `5a0084f`: both fixed,
  "No discrete correctness issues were identified". The reviewer also judged that the one
  shared cleanup of the Lab after all targets, also after an emergency stop, is a
  consistent and documented difference from the CLI window, which keeps Traefik and DNS.
- The reviewer ran nothing. `aeddf9c` changes five assertions of one test and was not
  reviewed again.

## Final regression

One run of every suite, in a throwaway offline container without a Docker binary, socket,
network or mount, as uid 65534, source over stdin. Tested source `5a0084f` (hash of the
packed tree `4c2baea8150c`). Preflight: jq 1.7, Node 22.24.0, Python 3.11.2 with a pty,
ssh-agent, no `sudo` binary, so every `sudo` was a double.

| Suite | Result | Time |
| --- | --- | --- |
| `tests/stop-bounds.sh` | 1639 passed, 1 failed, see below | 105.8 s |
| `tests/stop-all.sh` | 95 passed | 7.8 s |
| `tests/compose-aware-shutdown.sh` | 61 passed | 0.5 s |
| `tests/remove.sh` | 143 passed | 13.2 s |
| `tests/project-lock.sh` | 71 passed | 1.9 s |
| `tests/naming.sh` | 97 passed | 0.2 s |
| `tests/test_project_lock.py` | 37 tests OK | 77.1 s |
| `tests/test_stop_expected.py` | 11 tests OK | 6.0 s |
| `tests/test_stop_name_pty.py` | 29 tests OK | 42.0 s |
| `tests/test_stop_force_pty.py` | 51 tests OK | 34.9 s |
| `tests/test_remove_pty.py` | 20 tests OK | 34.4 s |
| `scripts/t3-host-lab/test_stopping.py` | 35 tests OK | 0.9 s |
| `scripts/t3-host-lab/test_controls.py` | 28 tests OK | 0.4 s |
| `scripts/t3-host-lab/test_exit_lab.py` | 18 tests OK | 0.3 s |
| `scripts/t3-host-lab/test_lab.py` | 26 tests OK | 0.3 s |
| `scripts/t3-host-lab/test_picker.cjs` | OK | 0.3 s |
| `tests/stop-recovery.sh` (new) | 44 passed | 0.1 s |
| `tests/test_stop_recovery_pty.py` (new) | 25 tests OK | 21.7 s |
| `tests/test_noninteractive_cleanup.py` (new) | 16 tests OK | 16.8 s |
| `tests/help.sh` (not in the plan, the help changed) | 63 passed | 3.1 s |
| `tests/agent-browser-broker.sh` (not in the plan, the broker changed) | 532 passed | 8.0 s |

No test was skipped. The word "skip" in the logs is part of test names and messages.

The one failure: "picker with an odd name in the list: no action, no picker" still asserted
the rule that issue 02 replaced. The product was right. `aeddf9c` replaces it with five
assertions of the new contract. Only that case ran again (`5a0084f+0c2ff3f846dd`, 5 of 5).
**The whole `tests/stop-bounds.sh` was not run again after that edit.**

Lint on `5a0084f`: `shellcheck -x docker-run.sh` is clean (67.8 s, it follows the sourced
libraries). `shellcheck -x` is clean for `lib/stop-recovery.sh`,
`scripts/agent-browser-broker.sh`, `scripts/closeout-agent-browser-on-stop.sh`,
`scripts/deliver-allow-for-notification.sh`, `tests/stop-recovery.sh` and, on `aeddf9c`,
`tests/stop-bounds.sh`.

## Budget

713.8 s of 720 s, counted in one ledger across all agents with setup, lint, failed runs and
cleanup. The two phases of the final regression took 378.2 s. Everything else took
335.6 s: the test kit, the focused runs of 01 to 04, the fixes and all lint. Of that,
59.4 s went to two attempts to lint `docker-run.sh` that were cut off before the end. The ledger and all logs are in
`.scratch/tmp/reliable-shutdown/offline/` (`ledger.tsv`, `out/final-A/logs/`,
`out/final-B/logs/`). That directory is not versioned.

## Not covered

- Everything ran against doubles. No real engine, `sudo`, `ufw`, X display, browser,
  running Lab, WSL mount, suspend, macOS or native Linux.
- 03: `helper-failed` followed by a look, Ctrl+C during the check before the window, the
  streamed helper of old images inside a window, the picker entry "Stop all" with a window.
- 04: no test shows that no MCP or provider path reaches the recovery steps. It was read.
- 02: no real Container with such a name. `tests/naming.sh` passed, the lock suites passed.
- Times of 120 s and 480 s ran on simulated clocks only.

## Open for the owner

1. **The internal recovery steps.** `stop <project> --expect-id --expect-started
   --recovery-emergency` sends an emergency stop without a terminal. It is not in the help,
   runs only on the host and proves the target again, but it cannot prove that a person
   agreed. The consent is held by the Lab server. A host process of the same user could
   already run `docker stop`. ADR 0035 (eleventh amendment) and ADR 0039 say so. The owner
   has not confirmed this boundary.
2. **`boxa stop a_b`** still means the Project `a-b`, also while a Container `boxa-a_b`
   exists. The messages warn. Should it be refused then?
3. **A Quit with a Project that the catalog check refuses** now stops the other Projects and
   leaves the Lab open. Before the review fix it refused the whole Quit at once.
4. **A page of the panel loaded before a Lab update** can confirm a stop without the text
   about the forced end. The docs ask for a reload.

State on 2026-12-29, after the host check: the owner confirmed 1 and 3, see the
[host evidence](host-check-aeddf9c.md). 2 is fixed in `6869d7e`
([07](issues/07-ambiguous-named-stop.md)): a name that fits two Containers is refused. 4 is
fixed in `dcda63e` ([06](issues/06-outdated-panel-confirmation.md)): a confirmation from a
page with another dialog is refused. Both are offline with fakes, one Codex review clean,
130.7 s of 240 s of test time. `boxa remove a_b` has a similar risk and is not changed, see 07.

## Remaining risks

- Docker has no stop conditioned on the start time. A restart between the last check and
  the stop is not seen.
- The CLI window exists only on Linux for a command typed at the prompt of the terminal's
  own shell. A program that types into such a shell looks like the owner.
- A Lab that ends during a countdown forgets it and sends nothing. During a countdown the
  picker refuses other actions as busy.
- An explicit `boxa agent-browser stop` with a wrong password still drops the state file.
  `boxa remove` ends with 0 when logs are left. A new `boxa agent-browser start` is refused
  while a process of the old session runs.
- A proven Container with a legacy name keeps its volumes under the old name.
