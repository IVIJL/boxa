# 01 — `boxa remove` handles a Project whose Container is stopped

Status: done

## Parent

None — not covered by an ADR. Related:
[delete-data-by-name 02](../../delete-data-by-name/issues/02-remove-needs-the-name.md),
whose questions stay.

## Why

Host test 19, 2026-12-27: after `docker stop boxa-boxa19probe`, `boxa remove` ended
with Docker's own error `volume is in use`, exit 1. It passed after
`docker rm boxa-boxa19probe`. `boxa remove` refuses only a running Container
(`is_project_running` uses `docker ps` without `-a`), but a stopped one holds the
volumes too. `boxa stop` removes the Container, so this happens after a plain
`docker stop`, a crash or a restart of Docker.

Read in the code, not tried: `* Remove all` calls `remove_target ... || true`, which
turns `set -e` off inside. A failed `docker volume rm` is then followed by
`Removed volume: ...`, the settings of the Project are deleted, and the command
exits 0 although the volumes are still there.

## What to build

**Owner decision, 2026-12-27:** `boxa remove` removes a stopped Container together
with the data. The user has named the Project, and without its volumes the Container
is of no use. The question of the picker lists the Container among what is deleted.

## Acceptance criteria

- [x] With a stopped Container, also one that was created and never started, `boxa remove NAME` and the choice in the picker remove the Container and then the data, and say so. The question of the picker names the Container when there is one. No raw Docker error is shown.
- [x] A running or paused Container is refused as today, and nothing is deleted.
- [x] The Container is checked under each name the Project resolves to, as the check for a running one does.
- [x] A volume that cannot be deleted is an error that names it. `Removed volume` is printed only for a deleted one, the settings of that Project stay, and the exit code is 1.
- [x] `* Remove all` goes on with the other Projects after an error, names those that failed at the end, and exits 1.
- [x] Tests cover each point and fail on the code before the change. `tests/remove.sh`, `tests/test_remove_pty.py` and `shellcheck` pass.
- [x] Host run: a disposable Project, `docker stop`, then `boxa remove`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-27, triage:** From finding 2 of host test 19.

**2026-12-27, implemented (native Opus 5.6), not reviewed yet:** Only the host run
remains.

Built: `boxa remove` does all checks first, then removes the stopped Container with
`docker rm` as `boxa stop` does, never by force, then the volumes, then the rest. A
Container that started meanwhile, or that Docker does not remove, is an error and no
data is deleted. A volume that cannot be deleted is named with Docker's reason. The
other volumes are still tried. After that the routes, HTTPS files, settings and the
ssh-agent stay, and a second run removes the rest. The help text says the new rules.

Proof: `tests/remove.sh` 137 checks passed, 33 of them fail on the code before.
`tests/test_remove_pty.py` 20 tests passed, 5 of them fail on the code before. The new
cases that also pass on the old code guard what stays: the refusal of a running or
paused Container, a cancelled question, invalid settings. Also passed:
`test_stop_name_pty.py` 25, `stop-all.sh` 94, `help.sh` 63, `shellcheck -x`. A real
Docker with a disposable Container and volumes: running refused, stopped and
created-only removed, a volume held by another Container is the named error. The old
code failed there with `volume is in use`.

Choices where the spec is silent:

- When Docker does not answer, the removal is refused, also for a Project that has
  only settings. Otherwise the settings could go while the volumes stay.
- The question of `* Remove all` says "its Container, when it is stopped" and does not
  name each one. The question for one Project names it. For a running Container it
  says nothing, because the removal is refused after it.
- In `* Remove all` an entry whose data went with an entry before it is not a failure.
  An ssh-agent that cannot be stopped is one, and now gives exit code 1.
- The picker does not offer a Project that has only a stopped Container, no volumes
  and no settings. `boxa remove NAME` removes it. Boxa creates the volumes with the
  Container, and Docker keeps them while it exists, so this should not occur. To list
  every `boxa-*` Container would let `* Remove all` delete ones that are no Project.

Not proven: a paused Container on a real Docker (the Docker in the Container cannot
pause; the tests use the stand-in), a Container that starts between the check and the
removal on a real Docker, macOS.

**2026-12-27, final review** (Codex, `ab931ce..e01fa0c`, both issues of the batch): clean in round 1, "No discrete correctness issues were identified". Open: the host run, written down as `host-test-23.md` in `.scratch/tmp/handoffs/`.

**2026-12-27, host run** (WSL2, `e01fa0c`): passed. The running Container was refused with exit code 1 and kept its 5 volumes. After `docker stop`, `boxa remove` deleted the Container, the volumes and the settings with exit code 0.

**2026-12-27, found in the host run and fixed.** From a directory `boxa-agent` may not enter, `boxa remove` could not list the agent-browser logs, warned and left them there. `find` now starts in `/`. `tests/remove.sh` has a test that fails on the code before, with a stand-in for `sudo` that fails as the real `find` did on the host.
Commit `1dd592c`; Codex review clean in round 1. Not repeated on a host.
