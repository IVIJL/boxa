# 12 — The test of a foreign CSRF token always uses a foreign one

Status: ready-for-agent

## Parent

None — a fault of a test, no ADR covers it.

## What to build

`test_missing_or_foreign_csrf_refused` in `tests/test_review_session.py` makes a
foreign token by replacing the last character of the real one with `0`. When that
character already is `0`, the token is the real one and the test fails, about once
in 16 runs. The server is right.

## Acceptance criteria

- [ ] The foreign token differs from the real one in every run, still by one character only.
- [ ] Shown with a real token that ends in `0`: the old test fails, the new one passes.
- [ ] Other tests that change a random value the same way are searched for and fixed.
- [ ] The production code does not change.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word ("I certainly want everything fixed").
