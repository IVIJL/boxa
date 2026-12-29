# 07 — Refuse a named stop that fits two Containers

Status: done

Type: AFK

## Parent

[Batch](../PLAN.md) · [Project names](../../../../../docs/adr/0005-project-naming-from-sanitized-basename.md) · [Shutdown](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md) · [02](02-safe-bulk-selection.md) · [finding in 05](05-host-release-check.md)

## Problem

`boxa stop a_b` converts the name like a folder name and asks Docker only for
`boxa-a-b`. When `boxa-a_b` exists too, the command stops `boxa-a-b`, ends
with 0 and never mentions the Container that has exactly the typed name. With
`--clean` it also deletes the data of the Project `a-b` without a typed
confirmation, because the Project counts as named in full.
`tests/stop-bounds.sh` asserts this today ("a folder name is still converted").
Decided by the owner on 2026-12-29: refuse the ambiguous case.

## What to build

- `boxa stop <name>` and `boxa stop <name> --clean`: when the conversion
  changes the typed name and both Containers exist, `boxa-<typed name>` and
  `boxa-<converted name>`, in any state, the command stops nothing, deletes
  nothing and ends with 1. It names both Containers and says for each how to go
  on safely: the Project by its exact name, the other one through the picker of
  `boxa stop` without a name, where a name that is no Project name has to
  prove itself as today. With `--clean` say that `--clean` cannot be used for a
  name that is no Project name, as the existing list does.
- The refusal is the same with and without a terminal. No picker opens.
- When Docker does not say whether the Container with the typed name exists,
  the target is not known to be the only one: stop nothing and say so.
- The check uses the same guarded, bounded way to ask Docker as the pinning of
  targets. It adds no new unbounded call.
- Unambiguous cases stay as today, with the same output and exit codes: a name
  that the conversion does not change, a converted name whose exact Container
  does not exist, only the exact Container without the converted one, and no
  Container at all.
- No change to `boxa stop --all`, to the picker without a name, to the verified
  stop that the Lab uses, to `boxa remove`, to the start of a Project or to how
  names are derived.
- Read `boxa remove <name>` for the same kind of risk and describe what you
  find in your report. Do not change it.

## Acceptance criteria

- [x] With `boxa-a_b` and `boxa-a-b` present, `boxa stop a_b` exits 1 without
  a helper, stop or removal call, and names both Containers with the two ways to
  go on. The same for a name with a dot.
- [x] The same with `--clean`: nothing stopped, no data deleted, and the text
  says that nothing was deleted.
- [x] The same refusal with a terminal, without a picker.
- [x] An unanswered or failed lookup of the exact name stops nothing.
- [x] `boxa stop a-b` with both present stops only `boxa-a-b` as today. A
  converted name with only the converted Container stops it as today. Only the
  exact Container keeps today's messages and picker.
- [x] The existing assertion of `tests/stop-bounds.sh` that states the old
  contract is replaced, and that case can be run without the whole suite.
- [x] The CLI documentation and ADR 0005 say what a converted name does when
  the exact name exists too, as an amendment that names what it supersedes.
- [x] `shellcheck -x` is clean including info level (run by the orchestrator).

## Comments

### Proof (2026-12-29, working tree on `2b0d27a`, offline runner, ledger `r36b`)

- `names1` (`2b0d27a+f6749295ecd5`): the new section "A name that fits two Containers" of
  `tests/stop-bounds.sh` 58 of 58, two new cases of `tests/test_stop_name_pty.py` 2 of 2.
  Red check in the same run: with the one line removed that asks for the typed name too,
  the section fails 27 of 58. After this run only a comment of `docker-run.sh`, one test
  label and docs changed.
- `unchanged1` (`2b0d27a+f9195c20ff6c`): the sections "Cases" 55 of 55, "The engine gives no
  answer" 105 of 105 and "Names in the listing of all" 68 of 68, an unknown section ends
  with 2, three older cases of `tests/test_stop_name_pty.py` 3 of 3.
- `shellcheck -x tests/stop-bounds.sh` is clean. `docker-run.sh` was parsed with `bash -n` by
  the agent. The orchestrator ran `shellcheck -x docker-run.sh` once on the final tree:
  clean, 75.4 s, label `sc-docker-run`.
- One section runs alone: `bash tests/stop-bounds.sh 'A name that fits two Containers'`.

### Remaining risks

- Fakes only. The question for two names uses the filter `name=^(boxa-a-b|boxa-a_b)$`. No
  real Docker has answered it here.
- When only `boxa-a_b` exists, one more bounded `docker inspect` of it runs before the
  picker or the error. The output is the same.
- A Container `boxa-a_b` that is created after the listing is not seen.
- The whole `tests/stop-bounds.sh` and `tests/test_stop_name_pty.py` were not run.

### `boxa remove a_b` has the same kind of risk (read only, no test, not changed)

It asks for no confirmation and shows nothing before it deletes, only a line for each
deleted item. A running, paused or restarting Container of a name it resolved stops it.

- Without volumes `boxa-a_b-*` it means the Project `a-b` and deletes its stopped
  Container, volumes, routes, HTTPS files, browser logs, settings and ssh-agent. It does
  not look for the Container `boxa-a_b` and never names it.
- With volumes `boxa-a_b-*` it deletes that data, and also the stopped Container
  `boxa-a-b`, the registered path of `a-b` with its forge and SSH settings, and its
  ssh-agent. The volumes, routes and HTTPS files of `a-b` stay.
- An error of `docker volume inspect` counts as "no such volume", so the second case can
  turn into the first one.

### Review (2026-12-29)

One Codex review of both commits `2b0d27a..6869d7e` (`gpt-6.1-sol`, high, read only, Job
`20261229T211918-83aixh`, thread `01a2c3ac-053e-7a42-8312-42e8212dc692`): "No discrete
correctness issues were identified". Committed as `6869d7e`. Not checked on a host. Nothing is
pushed or deployed.

### Host check K2 (2026-12-29)

[WSL2 result](../host-check-aeddf9c.md#k1-and-k2-on-6869d7e) on `6869d7e`. Docker Desktop returned both real candidates for the unmodified two-name filter. All four combinations of PTY or no terminal and ordinary stop or `--clean` refused with exit 1 and no change of data or running targets. An explicit canonical name stopped only the Project, with a graceful Inner shutdown. This result covers `stop` only. The separate `remove` finding above remains outside K2.
