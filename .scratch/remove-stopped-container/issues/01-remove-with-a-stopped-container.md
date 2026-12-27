# 01 — `boxa remove` handles a Project whose Container is stopped

Status: ready-for-agent

## Parent

None — not covered by an ADR. Related:
[delete-data-by-name 02](../../archive/2026-12/delete-data-by-name/issues/02-remove-needs-the-name.md),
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

- [ ] With a stopped Container, also one that was created and never started, `boxa remove NAME` and the choice in the picker remove the Container and then the data, and say so. The question of the picker names the Container when there is one. No raw Docker error is shown.
- [ ] A running or paused Container is refused as today, and nothing is deleted.
- [ ] The Container is checked under each name the Project resolves to, as the check for a running one does.
- [ ] A volume that cannot be deleted is an error that names it. `Removed volume` is printed only for a deleted one, the settings of that Project stay, and the exit code is 1.
- [ ] `* Remove all` goes on with the other Projects after an error, names those that failed at the end, and exits 1.
- [ ] Tests cover each point and fail on the code before the change. `tests/remove.sh`, `tests/test_remove_pty.py` and `shellcheck` pass.
- [ ] Host run: a disposable Project, `docker stop`, then `boxa remove`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-27, triage:** From finding 2 of host test 19.
