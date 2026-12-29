# 02 — Stop verified Projects when a legacy name appears in the list

Status: ready-for-agent

## Parent

[Batch](../PLAN.md) · [Project names](../../../docs/adr/0005-project-naming-from-sanitized-basename.md) · [Shutdown](../../../docs/adr/0035-compose-aware-inner-shutdown.md)

## What to build

In a structurally valid Docker response, a single unsupported name must
not discard the whole list for `boxa stop --all` or the picker. Distinct
legacy names can map to the same sanitized name. Retain the exact originals.

## Acceptance criteria

- [ ] Separate invalid inventory from an individual unsupported row in
  `_boxa::stop_list`, `list_stop_targets`, pinning, the picker and batch results.
  No action on a failed, partial or malformed inventory or contradictory IDs.
  Never silently report an empty list on a failed query.
- [ ] Continue all verified targets. For a legacy name, stop only an
  independently proven Boxa with unambiguous Project metadata, workspace
  mount and Inner volume, exact original name, full ID and the same start.
  Preserve the ordinary graceful path wherever verified. A prefix alone is
  insufficient. Do not convert a legacy name to select a different Container,
  infer deletion targets from it, or loosen the manual force verifier.
- [ ] If ownership cannot be proved, leave that object untouched. List its
  original name safely, reason, actual known state and next step. A running
  unresolved target makes a bulk result partial and nonzero. Distinguish
  already stopped objects. Do not confuse a cancelled or successful individual
  selection with a bulk action. Keep shared infrastructure while a Project
  may still be running.
- [ ] Keep creation, naming, path collisions, volume names and the data lock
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

Record proof and remaining risks here.
