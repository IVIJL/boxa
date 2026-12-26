# 16 — The build does not copy `__pycache__` into the image

Status: done

## Parent

None — found in the host run of issue [01](01-image-modes-umask.md), no ADR covers it.

## What to build

There is no `.dockerignore`, and the `Dockerfile` copies the whole directories
`scripts/mcp/`, `scripts/jobs/` and `scripts/review/`. Compiled Python files of
the host get into the image, so two images of one commit differ by what ran on
the host before. The effect is small.

## Acceptance criteria

- [x] A `.dockerignore` keeps `__pycache__` and `*.pyc` out of the image. Everything the `Dockerfile` copies today is still there.
- [x] A test holds it without a `docker build`.
- [x] Host run: no `__pycache__` under `/usr/local/share/boxa` in an image from a checkout in which the tests ran.
  Passed 2026-12-26 on `5dcdcb9`: 69 `.pyc` files in the source, 0 in the image.

## Blocked by

None — can start immediately.

## Comments

**2026-12-26:** Created from the host run, step 2: 33 rows more in one of two images, all `__pycache__`. `ivijl/boxa:latest` has them too.

**2026-12-26, owner:** "3x yes, do it all at once and then /cr", on the proposals for 14 (also `boxa remove`), 15, 16 and 17.

**2026-12-26, implementation:** `.dockerignore` with `**/__pycache__` and `**/*.pyc`, nothing else. `test_dockerfile_modes.py` holds exactly these two rules, so no other rule can hide a file the build needs.

**2026-12-26, Codex final review of 14 to 17** (uncommitted diff on `e7ad9fd`, `gpt-6.1-sol`, effort high, thread `01a2b192-1ab9-75e1-96b4-255c0a98f46a`): clean in round 2. Round 1 had one finding [P1], in 14, fixed.
