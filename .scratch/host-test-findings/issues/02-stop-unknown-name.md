# 02 — `boxa stop` with an unknown name stops nothing

Status: in-progress

## Parent

None — found in host test 13 of `protected-changes`, no ADR covers it.

## What to build

`boxa stop NAME` for a Container that does not exist prints "is not running" and
then opens the picker with all other boxes and "* Stop all". The flags stay in
force, so with `--clean` one wrong key deletes the volumes of another Project.
Whoever names a box means that box. The command says that there is no such
Container and ends with an error. Without a name the picker stays as it is.

## Acceptance criteria

- [ ] `boxa stop NAME` and `boxa stop NAME --clean` without such a Container stop and remove nothing, open no picker and end with 1. The message names the Container and shows how to see the existing ones.
- [ ] With `--clean` the message says that the data of a Project without a Container is removed with `boxa remove`.
- [ ] `boxa stop` and `boxa stop --clean` without a name open the picker as today.
- [ ] Other commands that take a name and fall back to a picker are listed in Comments. Those that stop or delete something get the same rule; the harmless ones stay.
- [ ] Tests run the command through a real pty and prove that no `docker stop`, `docker rm` or `docker volume rm` was called. `boxa help` and the completions fit.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 13, step 7. During the cleanup only the missing `/dev/tty` kept the owner's boxes from being offered (`.scratch/tmp/handoffs/host-test-13-result.md`). The place is the end of the stop mode in `docker-run.sh`, "No argument or container not found".
