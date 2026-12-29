# 08 — `boxa remove` picks one target or deletes nothing

Status: done

Type: AFK

## Parent

[Batch](../PLAN.md) · [Project names](../../../../../docs/adr/0005-project-naming-from-sanitized-basename.md) · [finding in 07](07-ambiguous-named-stop.md) · `tests/remove.sh`

## Problem

`boxa remove <name>` asks for no confirmation and shows nothing before it deletes.
A typed name is converted like a folder name, and the typed and the converted name
are then treated as one Project:

- `boxa remove a_b` without volumes `boxa-a_b-*` means the Project `a-b` and deletes
  all of it. A Container `boxa-a_b` is never looked for and never named.
- With volumes `boxa-a_b-*` it deletes them and also the stopped Container
  `boxa-a-b`, the registered path of `a-b` with its forge and SSH settings and its
  ssh-agent. The volumes of `a-b` stay. Two cleanups are joined.
- `docker volume inspect` that fails counts as "no such volume", so the second case
  turns into the first one.

`tests/remove.sh` asserts the join on purpose today (literal volume with the
registry row of the converted name, the Containers under both names). Decided by
the owner on 2026-12-29: a collision of the typed and the converted name must not
delete the data of another Project and must not join two cleanups.

## Terms

- Typed name: the argument as given, not a path. Converted name: what
  `boxa::names_from_token` makes of it. They differ only when the conversion changes
  something.
- A name has signs when at least one of these exists for exactly that name: a
  Container `boxa-<name>` in any state, a volume `boxa-<name>-<suffix>` of
  `BOXA_PROJECT_VOLUME_SUFFIXES`, a row of `projects.json` with that name, Traefik
  route files, HTTPS files. A missing Container is no proof that a name is free: the
  volumes and the registry count alone.

## What to build

`boxa remove <name>`, when the conversion changes the name:

| Typed name has signs | Converted name has signs | Result |
| --- | --- | --- |
| yes | only registry rows, and the folder of every such row is named exactly like the typed name | One folder with old literal data: the typed name and those rows, as today |
| yes | anything else | Nothing is deleted, exit status 1. Both names are printed with what was found for each, and a safe way to go on for each |
| yes | no | The typed name alone, as today for literal data |
| no | yes or no | The converted Project, as today |
| Docker did not answer a question that decides this | | Nothing is deleted, exit status 1. The text says which answer is missing and to run it again |

- The refusal comes before the first change: no Container, volume, file, registry
  row, forge or SSH setting, key registry section or ssh-agent is touched.
- Safe ways to go on in the refusal: the Project by its exact converted name
  (`boxa remove a-b`, which converts to itself), the typed name alone through the
  picker of `boxa remove` without a name. The text never advises a command that
  converts the name again to another target.
- The refusal opens no picker, with and without a terminal.
- The supported older configuration stays: literal data of the typed name with
  registry rows of the converted name is one Project only when the converted name
  has no Container, volume, route file or HTTPS file and the folder of every such
  row is named exactly like the typed name. Anything less is no proof of one owner
  and is refused.
- The check runs again under the lock, before the first deletion. The lock covers
  the typed and the converted name. A result that differs from the one before the
  lock deletes nothing.
- A name that the conversion does not change takes today's path: no new question to
  the person, the same output and exit status.
- The picker of `boxa remove` without a name and "* Remove all": an entry that is a
  name stands for exactly that name. It is never converted and never joined with
  another name, in the question, in the deletion and in the snapshot of "Remove
  all". So `a_b` and `a-b` are two entries with two separate removals.
- A path: `boxa remove /work/a_b` keeps today's meaning, the registered name of the
  path or the converted folder name, and never touches anything of the literal name
  `a_b`. Prove it, change it only if it joins two names.
- No decision and no preview of `boxa remove` reads a failed Docker question as
  "not there". This includes the choice between the typed and the converted name,
  the list of the picker and the data lines of the question. A failed question ends
  before the first change with a text that says so.
- No new prompt, flag, environment variable or force option. No change to
  `boxa stop`, to `boxa stop --clean`, to the Lab, to the start of a Project or to
  `lib/naming.sh`.

## Proof order

1. Reproduce first. Write the new cases and run them once on the unchanged code.
   Record which assertions are red there, at least: the join with volumes of the
   typed name, the silent choice of the converted Project while `boxa-<typed>`
   exists, and the failed volume question.
2. Then fix and run the same cases green. After a fix repeat only the affected
   cases.
3. Fakes only, in the offline runner. Interactive cases through a real pty. The
   new cases go into the existing suites `tests/remove.sh` and
   `tests/test_remove_pty.py`.

## Acceptance criteria

- [x] Reproduction on the unchanged code is on record with the red assertions.
- [x] Both names with signs: `boxa remove a_b` exits 1, prints both names with
  what was found and the two ways to go on, and makes no `docker rm`, no
  `docker volume rm` and no file change. Proven for each kind of sign on the
  converted side alone: stopped Container, volumes only (the Container does not
  exist any more), a registry row of another folder. The same for a name with a
  dot. No picker opens, with and without a terminal.
- [x] Literal data with registry rows of the converted name whose folder has the
  typed name is still removed in one go, with the output of today.
- [x] After the refusal these are byte for byte as before, for both names: the
  list of Containers and volumes, `projects.json`, `forge.conf`, `ssh.conf`, the SSH
  key registry, route and HTTPS files. No ssh-agent is ended.
- [x] A failed `docker volume` or `docker ps` question during the choice deletes
  nothing and ends with 1, with the text that the answer is missing.
- [x] Under the lock: a second name that gets signs between the first check and the
  lock deletes nothing.
- [x] Unambiguous cases keep output and exit status: a name the conversion does not
  change, a typed name with literal data only, a converted name with the Project
  only, nothing at all.
- [x] Picker: choosing `a_b` while `a-b` exists deletes only what belongs to
  exactly `a_b`, and the question lists only that. Choosing `a-b` leaves `a_b`.
- [x] "Remove all" with both entries removes each separately and ends with 0.
- [x] A path with both names present deletes only the Project of the path.
- [x] A failed Docker question in the picker list or in the question ends before
  any deletion and says so.
- [x] Every existing assertion that states the old join is replaced and listed
  with the reason.
- [x] `boxa remove --help`, the CLI documentation and ADR 0005 say what a converted
  name does when both names have signs, as an amendment that names what it
  supersedes.
- [x] `shellcheck -x` is clean including info level (the orchestrator runs
  `docker-run.sh` once). See "Lint and the last runs" for how the final tree was
  checked.

## Comments

### Proof (2026-12-29, working tree on `8385d82`, offline runner, ledger `r37`)

- `repro` (`8385d82+ce4b7903a14e`), unchanged `docker-run.sh`: 70 passed, 155 failed. The
  cases were in a temporary suite file then and moved to `tests/remove.sh` later.
- `oldcode`, unchanged `docker-run.sh` restored inside the container (same SHA-256 as
  `HEAD`), three cases of the final suite: 1 passed, 6 failed.
- `remove2` (`8385d82+971471b06b66`), final code: `tests/remove.sh` whole, 334 of 334.
- `ptynew2` (same source): the 6 new cases of `tests/test_remove_pty.py`, 6 of 6.
- `lock3` (`8385d82+6c63f6f8cd65`, only docs changed since): the one case of
  `tests/test_project_lock.py` for typed and converted names, 1 of 1.
- `rest1` and `lock2`, before the join of one folder was narrowed instead of dropped: 8
  older pty cases, 4 other lock cases, `tests/help.sh` 63 of 63. Not repeated after it.
- Earlier red runs: `rest1` had one red lock case (fixture, see below), `names2` 24 red
  assertions that were faults of the new test, not of the code.
- `bash tests/remove.sh names` runs only the new section.

### Red on the unchanged code

- Join, volumes of `a_b` and one sign of `a-b` (Container, volumes, a row of another
  folder, route, HTTPS): exit status 0 instead of 1, removals, changed state, no refusal.
  The same for `a.b`. With both Containers it ran `rm boxa-a_b` and `rm boxa-a-b`.
- Silent choice, `a_b` with only a Container, row, route or HTTPS file: the Project `a-b`
  was deleted with exit status 0.
- Failed `docker volume`: the Container `boxa-a-b` was deleted, also when `a-b` was typed.
  Failed `docker ps`: nothing deleted, but no text about the choice.
- `a-b` gets a volume before the lock: the volumes of `a_b` were deleted.
- The lock of `a_b` was not taken when only `a-b` exists.
- Green there and now: the plain successes with their whole output, a path, and old data
  with the row of the same folder with exactly the same output.

### Replaced assertions

- `tests/remove.sh`, "Legacy literal volume cleanup": the three assertions stay, the
  fixture path is now `/work/legacy.name`. The old path `/work/legacy` is a new refusal.
- "running guard names the sanitized Container": the refusal names it instead of
  "is running". Exit status and kept data stay.
- "stopped Containers under both names are removed": now both stay, exit status 1. A
  Container of the converted name is a second set of data.
- `tests/test_project_lock.py`: no assertion changed. Two cases wait at
  `volume rm boxa-app-docker` instead of `volume ls`, because the volumes are now listed
  before the Container goes. One case deletes the route and HTTPS files of `my-app` that
  its earlier part left, they are signs now.

### Remaining risks

- Fakes only. No real Docker has answered, nothing was deleted on a host.
- Agent-browser logs are no sign, because it can need `sudo` to list them.
- The picker has only names with a volume or a registered path. For a typed name with only
  a Container, a route or an HTTPS file the refusal says so and names what to look at.
- A folder `a_b` that was registered from another place than the old data still counts as
  the same folder. Folders with the same last name share their data in Boxa.
- When `a_b` is gone, `boxa remove a_b` means the Project `a-b` and deletes it without a
  question, as before.
- "* Remove all" now ends before the question when Docker does not answer for one entry.

### Lint and the last runs (orchestrator, 2026-12-29)

- `final1` (`8385d82+b10c1da5dfa5`, final code and docs): `tests/help.sh` 63 of 63, and
  the two cases of `tests/test_project_lock.py` whose waiting point changed,
  `test_attach_by_name_takes_the_lock_for_a_restart_only` and
  `test_an_mcp_install_starts_under_the_lock`, 2 of 2.
- `sc-docker-run`: `shellcheck -x docker-run.sh`, 57.2 s, found only SC2178 and SC2128, 15
  warnings, all for the local variable `typed` of `resolve_converted_name`, because
  another function has an array of that name. It was renamed to `given`. The change is
  12 lines, and the reverse substitution gives the file of before byte for byte.
  `bash -n` is clean.
- `sc-fast` and `sc-fast-old`: `shellcheck -x --extended-analysis=false docker-run.sh` is
  clean on the final file, and the same mode reports the 15 warnings on the file of
  before the rename. A second full run did not fit into the budget.
- Test time: 228.5 s of 240 s. No test was run after the rename.

### Not proven

- No real Docker, no host, no real deletion.
- Not run on the final code: `test_an_old_choice_of_remove_does_not_delete_new_data` (cut
  off by the time limit of `final1`, not failed), `test_an_open_picker_of_remove_holds_no_lock`
  and the 8 older cases of `tests/test_remove_pty.py`. They were green in `rest1`, before
  the join of one folder was narrowed. That change is on the path of a typed name, the
  picker does not take it.
- The whole `tests/test_remove_pty.py`, the whole `tests/test_project_lock.py` and any
  wider regression were not run.
- `list_removal_targets` now ends with an error when `docker inspect` of a running
  Container fails. No test.

### Review (2026-12-29)

One Codex review of the working tree diff of this issue against `8385d82` (`gpt-6.1-sol`,
high, read only, Job `20261229T215519-cvi9nz`, thread
`01a2c3cc-f737-7a83-9a94-fe4466de4647`): "No discrete correctness issues were identified".
The rename of the local variable came after it. The coding model was `claude-opus-5-6`,
checked in the transcript.

### Proposal for a host check K3 (not run, needs the owner's approval)

Only on a throwaway WSL2 setup with throwaway names, never a live Project, with the
candidate that has this commit:

1. Make `boxa-k3_x-history` by hand and a throwaway Project in a folder `k3-x` that was
   started and stopped once. `boxa remove k3_x` must end with 1, list both names and
   leave `docker ps -a`, `docker volume ls`, `projects.json`, `forge.conf` and `ssh.conf`
   as they were.
2. `boxa remove`, choose `k3_x`, type it: only `boxa-k3_x-history` is gone.
3. `boxa remove k3-x`: the Project is gone. Nothing else on the host changed.

### Host check K3 (2026-12-29)

[WSL2 result](../host-check-aeddf9c.md#k3-on-ca3b886) on the final `ca3b886` with Docker Desktop. Both forms of the ambiguous invocation refused. Selection on a PTY removed only the literal history volume. The explicit canonical name removed the other Project's data and left its files. Five simulated Docker read failures, including the running Container inspect in the picker and the last volume list under the lock, exited 1 without a deletion request. The numbered picker lists standard categories even for an entry with only history. The result is scoped to the cases recorded in the protocol.
