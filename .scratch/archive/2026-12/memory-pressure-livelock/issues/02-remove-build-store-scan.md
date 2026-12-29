# 02 — Finish the build without scanning the Docker store

Status: done

## Parent

[P0 plan](../P0.md) · [Issue 01](01-bound-inner-workloads.md) · [ADR 0020](../../../../../docs/adr/0020-per-project-memory-limits.md)

## What to build

Remove the optional build-cache summary and its heading in
[build.sh](../../../../../build.sh#L425). Timing out the CLI may leave expensive
work in the daemon. Keep the image summary and the running-Container notice.
Do not replace the scan with another inventory operation or change the build,
image cleanup or daemon settings.

## Acceptance criteria

- [x] On success the image summary and previous-image notice still work. No cache heading, skipped message or store scan remains.
- [x] A failing build still returns its error without a success summary. No branch invokes a store-wide size scan.
- [x] A small isolated test intercepts Docker before any daemon access and checks the invocation log on both paths. Run syntax checks and targeted ShellCheck if available. No actual build, cleanup or store scan.

## Blocked by

None — can start immediately.

## Comments

2026-12-28 — This removes the Boxa-owned caller from the August incident. Direct user commands and concurrent application processes remain possible.

2026-12-28 — Implemented, uncommitted on `3c4e46d`. `build.sh` ends after the image summary and the running-Container notice. Proof: `tests/build-summary.sh`, 25 of 25 passed in one offline `debian:bookworm-slim` Inner with a fake `docker` that logs every call and rejects unknown ones, 6 s of the shared test budget. `bash -n` and `shellcheck -x` clean. Not verified: a real build, and the new test was not run against the old `build.sh`. Independent review is pending for the whole 02–04 batch.

2026-12-28 — Reopened after the independent review (S1). `tests/build-summary.sh` keeps going when its own setup fails: with `chmod` failing for the test `docker` only, a second recording fake later in `PATH` received `images` and `build`. Criterion 3 is unchecked until the suite stops before the script under test on a failed `mktemp`, fake build or fake check, and proves zero calls to a fallback fake. The earlier 25 of 25 stands for criteria 1 and 2.

2026-12-28 — S1 fixed in `tests/build-summary.sh` only, uncommitted on `3c4e46d`. `build.sh` now sees a `PATH` with just the fake and links to seven tools, so a broken fake is an error and cannot reach another `docker`. Before any case the suite asks the fake for a handshake through the same `env -i` and stops with exit 2 on a failed `mktemp`, fake build or handshake. Proof: 41 of 41 in one offline `debian:bookworm-slim` Inner without a `docker` binary, files passed in on stdin, 1 s of the fix batch's test budget. Four broken-setup cases (`mktemp` fails, `chmod` fails, `chmod` lies, temp dir on `noexec`) each end with exit 2, no case run and zero calls on a recording decoy placed later in `PATH`. A copy with the caller's `PATH` restored and the handshake removed gave the decoy 19 calls, so the assertion does see a fall-through. `bash -n` and `shellcheck -x` clean. Not verified: a machine with a real Docker client, macOS, a real build. A second independent check of the fixes is pending.

2026-12-28 — The second independent check repeated `tests/build-summary.sh`, 41 of 41 including `noexec`, and found nothing further here.
