# 05 — The broker's fallback tests do not depend on the host's mount

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed), issue [16](../../../../protected-changes/issues/16-mcp-broker-view.md)

## What to build

Two tests of `tests/test_review_broker.py` pass in the Container and fail on the
host: `test_the_fallback_view_keeps_the_inherited_protection` and
`test_a_fallback_view_that_does_not_verify_stops_the_broker`. They borrow the
`mount` of the machine they run on. When the filesystem refuses an idmap,
util-linux 2.39.3 leaves a plain bind of the Project behind, 2.41.5 (the image)
mounts nothing. The protection held on the host too: all writes and replacements
failed. What the tests expect is wrong there, not the broker's script.

## Acceptance criteria

- [x] Both tests prove the protection itself (the writes and replacements fail; a damaged protection stops the broker), whichever of the two versions of `mount` is used.
- [x] They still fail when the protection step or the verification is taken out of the script (shown by mutation).
- [x] The behaviour of 2.39.3 is reproduced in the Container, with that version or with a stand-in that leaves the bind behind, so that the difference is tested here and not only on the host.
- [x] Production code changes only if the reproduction shows a write that gets through. In that case stop and report it to the owner first.
- [x] Host run: `tests.test_review_broker` passes with the host's util-linux. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.
  Passed 2026-12-25 on `f5404d9` with util-linux 2.39.3, see the comment.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 16, step 0. Measured there: 54 inherited rows in the mount table, 75 after the refused idmap (`.scratch/tmp/handoffs/host-test-16-result.md`; `fallback.txt` and `broker-tests-fail.log` in `.scratch/tmp/host-test-logs-2026-12-25/13-16-17-18/`).

- In the second test the damaged protection was covered: the script mounted the protection again over the bind that was left. Decide whether "stops the broker" is still the right expectation for that case, or "runs with an intact protection".

**2026-12-25, implementation (not reviewed):** Only `tests/test_review_broker.py` changed. No write got through in either case, so the production code stays as it is.

- Cause: not the version number but the way `mount` binds. With the new mount API libmount sets the idmap on a detached tree, and a refused idmap mounts nothing. With mount(2) the plain bind comes first and stays. Measured on ramfs in an inner container: 2.41.5 and Debian's 2.39.3-6 leave nothing; both leave one bind (`rw,relatime`, the row the host showed) with `LIBMOUNT_FORCE_MOUNT2=always`. That the host's 2.39.3 uses mount(2) by default is a conclusion from this, not measured.
- Reproduction: both fallback tests now run with the default and with `LIBMOUNT_FORCE_MOUNT2=always`, so the real `mount` leaves the bind and no stand-in is needed. A test fails if the forced run leaves none. The old tests under that setting fail in the same two places as on the host.
- First test: the Git directory and the submodule pointer are world-writable, so the mount has to refuse, not the owner. All 8 writes and 3 replacements fail with `Read-only file system` or `Device or resource busy`, and the files stay the same. The mount table is compared only when no bind was left.
- Second test, decision on the open question: an include in the store stops the broker in both cases. A store mount turned writable stops it when nothing was left. When the bind was left, it covers the damaged mount and the script makes a new read-only one, so the right expectation is "runs with an intact protection", and all writes and replacements are tried there too.
- Tests: `test_review_broker` 7 pass; also 7 pass with Debian's 2.39.3 borrowed instead, by default and with mount(2) forced everywhere. All review tests: 535 run, no failure.
- Mutations, each in a copy: protection step out, and protection step skipped only in the fallback (both tests fail); store bind made writable (both fail); verification out, and no exit on failure (the second test fails; the first starts from an intact view, so only the second can show these).

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 1. `test_review_broker` 7 pass, 0 skipped. Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
