# 12 — The test of a foreign CSRF token always uses a foreign one

Status: done

## Parent

None — a fault of a test, no ADR covers it.

## What to build

`test_missing_or_foreign_csrf_refused` in `tests/test_review_session.py` makes a
foreign token by replacing the last character of the real one with `0`. When that
character already is `0`, the token is the real one and the test fails, about once
in 16 runs. The server is right.

## Acceptance criteria

- [x] The foreign token differs from the real one in every run, still by one character only.
- [x] Shown with a real token that ends in `0`: the old test fails, the new one passes.
- [x] Other tests that change a random value the same way are searched for and fixed.
- [x] The production code does not change.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word ("I certainly want everything fixed").

**2026-12-25, implementation (not reviewed):**

- The last character of the foreign token is now `1` when the real one ends in `0`, else `0`.
- Proof: the old and the new test ran against the real server with its key changed until the token of the page ended in each of the 16 digits. Old: fails for `0` only. New: passes for all 16. This was a throwaway script; no extra test was added.
- Searched all of `tests/` for values changed by one character, for fixed tokens and digests, and for the words forged, foreign and wrong: no other test does it. The others use a whole constant (`"0" * 64`), which a random value does not hit in practice.
- `tests.test_review_session`: 32 pass. No production code changed.

**2026-12-25, Codex final review, second part** (`aac30ad..f5404d9`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 3. Round 2 had one finding [P2], a test of issue 09 wrote into the caller's `projects.json` when `XDG_CONFIG_HOME` is set; fixed in `cacab22`.
