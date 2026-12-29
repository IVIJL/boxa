# Closing record: final review, one wider regression and the archive, 2026-12-29

[P0](P0.md) · [Host checks, plan](host-checks.md) · [H1 to H4c on 4de4096](host-checks-result.md) · [H4b again on cd287fa](host-checks-cd287fa.md) · [H5 on 8843f5f](host-checks-8843f5f.md)

The owner closed the feature on 2026-12-29. This file is the last evidence before the
archive. It records no release: nothing was pushed, built, installed or restarted, the
installed clone stayed on `3c4e46d`.

## The candidate

`2a43d4ae981fa04eac733b3f48c947d9e3c0a3fd`, 43 commits on top of `3c4e46d`. The scope
for a release on WSL2 with Docker Desktop is issues 02 to 06, 10 and 11. Every issue 01
to 11 is `done`, the finished experiments included: [07](issues/07-trial-live-pressure-warning.md)
and [09](issues/09-cancel-only-enrolled-work.md) have negative answers,
[08](issues/08-admit-one-owned-run.md) is a model against a fake engine. Nothing of 07
to 09 is in production code. The feature ends no task by itself and gives no guarantee
that a Box survives memory exhaustion.

## Final review

One review of the whole feature by Codex (`gpt-6.1-sol`, effort high, requested) as a
Boxa Job, read only, range `3c4e46d..8e253d4`, 41 commits. One finding, P2, in
[issue 11](issues/11-coordinate-start-and-clean.md): `boxa mcp install` took a failed
`docker ps` under its lock for a stopped Container and could stop a Container that
another caller had started. Fixed in `32a68f5` by native Opus 5.6 at high effort and
confirmed by reading in the same review thread: "No discrete correctness issues were
identified" for `3c4e46d..32a68f5`, 42 commits. `2a43d4a` adds the tracker only. The 26
earlier local commits up to RC1 of the T3 client were not part of this review.

## One wider regression on `2a43d4a`

Approved by the owner with a fixed limit of 720 s. 25 suites of 25 ended with status 0,
367 s in all with preparation and cleanup. Each suite ran once, one after another. The
input was `git archive` of the exact commit through stdin into one throw-away offline
container per group: no `docker` binary, no socket, no network, no mount, user 65534,
read-only root. Before the suites the tools were checked by use: jq 1.7 with its loader
and libraries, Node 22.24, Python 3.11.2 with a pty, `ssh-agent` with a key. Doubles
only. `HEAD` was the same before and after. The raw logs of this run were not kept, the
numbers below are from the summary lines read during the run.

| Suite | Passed | Failed | Time |
| --- | --- | --- | --- |
| `tests/test_project_lock.py` | 37 | 0 | 75.1 s |
| `tests/project-lock.sh` | all, no count printed | 0 | 1.9 s |
| `tests/test_stop_force_pty.py` | 51 | 0 | 37.6 s |
| `tests/stop-bounds.sh` | 1636 | 0 | 104.7 s |
| `tests/stop-all.sh` | all, no count printed | 0 | 7.6 s |
| `tests/test_stop_expected.py` | 11 | 0 | 5.8 s |
| `tests/memory-context.sh` | 297 without jq and 39 with jq | 0 | 2.2 s |
| `tests/build-summary.sh` | all, no count printed | 0 | 0.2 s |
| `tests/project-list.sh` | 225, no case of it needs jq | 0 | 8.4 s |
| `tests/resource-convergence.sh` | all, no count printed | 0 | 0.1 s |
| `tests/shared-config.sh` | all, no count printed | 0 | 0.2 s |
| `tests/compose-aware-shutdown.sh` | all, no count printed | 0 | 0.5 s |
| `tests/test_t3.py` | 12 | 0 | 3.1 s |
| `scripts/t3-host-lab/test_routing.py` | 7 | 0 | 0.1 s |
| `scripts/t3-host-lab/test_lab.py` | 26 | 0 | 0.4 s |
| `scripts/t3-host-lab/test_controls.py` | 24 | 0 | 0.3 s |
| `scripts/t3-host-lab/test_exit_lab.py` | 13 | 0 | 0.2 s |
| `scripts/t3-host-lab/test_stopping.py` | 17 | 0 | 0.6 s |
| `scripts/t3-host-lab/test_picker.cjs` | its one line of checks OK | 0 | 0.1 s |
| `scripts/t3-client/test_lab_client.py` | 15 | 0 | 3.5 s |
| `tests/test_stop_name_pty.py` | 26 | 0 | 40.2 s |
| `tests/remove.sh` | all, no count printed | 0 | 12.6 s |
| `tests/test_remove_pty.py` | 20 | 0 | 34.0 s |
| `tests/naming.sh` | all, no count printed | 0 | 0.2 s |
| `tests/ssh.sh` | all, no count printed | 0 | 7.3 s |

The 37 cases of the lock include all three MCP scenarios, also the new
`test_an_mcp_install_leaves_a_container_started_before_its_lock_alone`. No suite hit its
limit and none was left out. The suites without a printed count are not added to any
total.

Three notes on that run:

- **Two optional checks were probably skipped.** `tests/build-summary.sh` and
  `tests/project-list.sh` check their own broken setup with a directory that cannot
  execute only when `BOXA_TEST_NOEXEC_DIR` is set, and the run did not set it. They
  guard the test, not the product. Codex then ran them apart on the same commit: an
  offline inner container without Docker and a socket, only the original preparation
  and the call `assert_setup_stops noexec` taken from both scripts, the files from
  `git archive`, `BOXA_TEST_NOEXEC_DIR=/dev/shm` with `noexec` verified in
  `/proc/mounts`. Two cases with four assertions each passed in 0.618 s with the
  container. Both broken setups ended with status 2 and the expected message, no case of
  the suite ran and the fallback doubles got no call. This is a separate targeted proof
  and no second run of the 25 suites.
- **`_boxa::record_project: command not found` in `tests/resource-convergence.sh`** is a
  gap in the doubles of that test. From its line 183 the script takes only
  `restart_exited_container` out of `docker-run.sh` and has no stand-in for
  `_boxa::record_project`. The product has that function, defined before its call.
  Codex compared the extracted function and the test with `3c4e46d`: the same. It is no
  new regression, it is not fixed here, and the passing case proves nothing about the
  write to the registry.
- **RC1 of the T3 client has a narrow proof only.** The 15 cases of the installer ran
  on a synthetic package, in a container that also had Node, git and a compiler, unlike
  `scripts/t3-client/test-install.sh`. No build, no real T3, no browser. The modules,
  patches, pins and `trust.json` under `scripts/t3-client/` are the same as on
  `3c4e46d`, only two doubles of its e2e changed.

## What the evidence covers

The results of the host stay with their exact revisions: H1 to H4c on `4de4096`, H4b
again on `cd287fa`, H5 on `8843f5f`, all on WSL2 with Docker Desktop and one disposable
Project. After H5 only `scripts/mcp-cli.sh` and `tests/test_project_lock.py` changed
outside the tracker.

No evidence for: Omarchy and other native Linux, macOS, a real stall, an engine that
does not answer, `sudo` in the closeout of the Agent-browser, a live bulk stop and the
quit from Lab, an MCP install under the lock on a host, a real `boxa update`. The
doubles prove decisions of the code, not the behaviour of a real Docker.

## What a release still needs

Not done, for the owner on the host: the push, `boxa update` of the installed clone,
an image rebuild and a new Container for every Project, because the hook of issue 03 is
the one change inside the image and a restart of an existing Container keeps the old
hook, then a restart of the idle Lab. Everything else of the feature arrives with the
host clone.

## The archive

The feature moved to `.scratch/archive/2026-12/memory-pressure-livelock/` with this
commit. Links between the moved documents and the rest of the repo were rewritten,
nothing else in them changed.

The programs under `trial-07/`, `trial-08/` and `trial-09/` are kept as they were
written. Their `run.sh` look for the repo three directories above themselves and
`trial-07/classify.sh` names the hook by a relative path, so they do not run from the
archive. To reproduce a trial, take the original layout from `git archive` of the exact
candidate `2a43d4a`. They are records of finished experiments and must not be
activated or installed.
