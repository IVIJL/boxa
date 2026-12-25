# 10 — A failed migration step of setup-claude does not look like success

Status: ready-for-agent

## Parent

None — reported during `protected-changes`, no ADR covers it.

## What to build

`scripts/setup-claude.sh` runs at every start of a Container. When an `mv` of a
migration fails, for example on a full disk or without permission, the script
still ends with 0 and nobody learns that the move did not happen. A failure has to
be visible, and the user's data must be in the old or in the new place, never in
neither.

## Acceptance criteria

- [ ] The fault is reproduced by a test for each migration `mv` before it is changed.
- [ ] After a failed move the script says what failed and where the data is, and does not end with 0. The original data is unchanged, and the next start tries again.
- [ ] It is decided and written down what the caller does with that exit code: a failed migration must not keep the Container from starting, and it must be seen (`docker logs` at least).
- [ ] The other steps of the script still run, or it is said why they must not.
- [ ] A normal start, a first start and a second start behave as before.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word ("I certainly want everything fixed"). Until now it was only a line in the dashboard, row "Protected changes".
