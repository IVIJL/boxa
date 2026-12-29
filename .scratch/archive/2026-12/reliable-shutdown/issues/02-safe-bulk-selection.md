# 02 — Stop verified Projects when a legacy name appears in the list

Status: done

## Parent

[Batch](../PLAN.md) · [Project names](../../../../../docs/adr/0005-project-naming-from-sanitized-basename.md) · [Shutdown](../../../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

In a structurally valid Docker response, a single unsupported name must
not discard the whole list for `boxa stop --all` or the picker. Distinct
legacy names can map to the same sanitized name. Retain the exact originals.

## Acceptance criteria

- [x] Separate invalid inventory from an individual unsupported row in
  `_boxa::stop_list`, `list_stop_targets`, pinning, the picker and batch results.
  No action on a failed, partial or malformed inventory or contradictory IDs.
  Never silently report an empty list on a failed query.
- [x] Continue all verified targets. For a legacy name, stop only an
  independently proven Boxa with unambiguous Project metadata, workspace
  mount and Inner volume, exact original name, full ID and the same start.
  Preserve the ordinary graceful path wherever verified. A prefix alone is
  insufficient. Do not convert a legacy name to select a different Container,
  infer deletion targets from it, or loosen the manual force verifier.
- [x] If ownership cannot be proved, leave that object untouched. List its
  original name safely, reason, actual known state and next step. A running
  unresolved target makes a bulk result partial and nonzero. Distinguish
  already stopped objects. Do not confuse a cancelled or successful individual
  selection with a bulk action. Keep shared infrastructure while a Project
  may still be running.
- [x] Keep creation, naming, path collisions, volume names and the data lock
  intact. No renaming, migration, broad removal or new prerequisites for
  existing healthy Projects. Document the replacement for the all-or-nothing
  name rule in ADR 0035 and the user documentation.

## Proof

Use the [offline rules](../PLAN.md). In the relevant cases of
`bash tests/stop-all.sh`, `bash tests/stop-bounds.sh` and
`python3 tests/test_stop_name_pty.py`, assert exact calls and untouched targets.
Cover `boxa-a_b`, `boxa-a-b`, a dotted name, a healthy third Project, an
already ended legacy object, unrelated lookalike, shared infrastructure,
name reuse, malformed listing and cancellation. Include a positive legacy
fixture or document precisely why the old identity cannot be proved.
Keep the refusal fixtures that test malformed data.

## Blocked by

Run after [01](01-noninteractive-cleanup.md) to serialize edits in the CLI.

## Comments

### Proof (2026-12-29, working tree on `0d21384`, offline runner)

- `02-names` (`0d21384+e1bcaee6f2d9`): the sections "A listing that fails" and "Names in
  the listing of all" of `tests/stop-bounds.sh`, cut out and run alone, 107 of 107. Five
  named cases of `tests/test_stop_name_pty.py`, 5 of 5.
- `02-rest` (`0d21384+1671baa82282`): the section "A translated Project path", 8 of 8.
  Two cases of `tests/test_stop_force_pty.py` for the unchanged emergency stop, 2 of 2.
  `tests/stop-all.sh` 79 passed, then cut by the time limit of the run, no failure.
- `02-stopall-rest` (same source): the rest of `tests/stop-all.sh`, 16 of 16.
- `shellcheck -x tests/stop-bounds.sh` is clean, and an excerpt of the changed parts of
  `docker-run.sh`. The whole `docker-run.sh` was not linted here.

### Decision on the old identity

It can be proved with what Docker gives: the marks of the emergency stop with exactly the
original name. There is a positive fixture for `boxa-a_b` and `boxa-foo.bar`. No released
Boxa makes such a Container (the first release already had the strict names, and the older
`devbox` had another prefix), so a real one is most likely foreign and stays untouched.

### Remaining risks

- Fakes only. No real Container with such a name was seen.
- `boxa stop a_b` still means the Project `a-b`, also when a Container `boxa-a_b`
  exists. That is the folder name rule, which existing tests assert. The messages warn.
- The proof of a translated path (WSL2) is made once, before the picker, and not again
  right before the stop. ID and start time are checked before every step.
- After the stop of a proven Container its volumes stay under the old name. A new start of
  that folder uses the volumes of the sanitized name.
- The whole `tests/stop-bounds.sh`, `tests/test_stop_name_pty.py` and
  `tests/test_stop_force_pty.py` run in the final regression.

### 2026-12-29, check by the orchestrator before the commit

The coding agent was native Opus 5.6 (`claude-opus-5-6` in its transcript, no background
call). It used 33.8 s of tests. The status is `done` on the focused proof above. The whole
suites and the lint of the whole `docker-run.sh` belong to the final regression of the
batch. One question is open for the owner and is outside this issue: whether
`boxa stop a_b` should be refused while a Container `boxa-a_b` exists.

### 2026-12-29, the final regression found one stale assertion

The whole `tests/stop-bounds.sh` on `5a0084f` passed 1639 of 1640. The one failure was the
case "picker with an odd name in the list" in a section that the focused runs of this issue
did not hold. It still asserted the rule that this issue replaced: no action and no picker.
The product is right. The case now asserts the new contract for the same fixture: the
chosen Project is stopped by its own ID with exit 0, `boxa-foo.bar` keeps running and is
only inspected, the picker opens once, the Container is named above the list as left alone
and is not offered. Run `06-picker-odd` (`5a0084f+0c2ff3f846dd`): 5 of 5, and
`shellcheck -x tests/stop-bounds.sh` is clean. The whole suite was not run again after this
edit of five assertions.
