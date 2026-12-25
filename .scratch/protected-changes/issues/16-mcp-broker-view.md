# 16 — Keep the Git protection in the MCP broker's view

Status: done

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed)

## What to build

The MCP broker runs in its own mount namespace and remounts the Project
there with a plain, non-recursive `mount --bind` and an idmap
(`scripts/mcp-broker-namespace.sh`). A non-recursive bind covers every mount
below the Project, so the read-only Protected store and the pinned links
are probably gone in that view, and an MCP server can rewrite `config`,
hooks and helpers. This follows from how bind mounts work and was read from
the code in issue 13. It was not measured. Measure it, then make the
broker's view as protected as the agent's.

## Acceptance criteria

- [x] Measure first, on a disposable converted checkout in an inner container that builds the broker's namespace the way the entrypoint does: a process in the broker's view, running as the broker's user, tries to write a protected `config`, a hook, a helper and a store file, and to replace a pinned link. Record what succeeds. If nothing does, record why, change no code and close the issue on that evidence.
- [x] After the idmapped remount the broker's namespace gets the same protection mounts and pins as the Container root phase, from the same code (`gitlayout`), and the same verification. Every write of criterion 1 then fails in the broker's view the way it fails for the agent.
- [x] A failed mount, pin or verification in the broker's namespace stops the broker with the reason. It never starts with an unprotected view of an opted-in Project. The agent's own start is not weakened by this.
- [x] The fallback path for a filesystem without idmap support (the inherited view, read-only in effect for the broker's user) is checked as well: state whether it already has the protection mounts and prove it with a test.
- [x] A Project without the opt-in gets exactly today's broker namespace: no new mount, no new process.
- [x] The MCP servers still read and write the work tree of an opted-in Project as before. Each new test fails without its fix. `docs/protected-git.md` names the broker's view under what is protected.
- [x] Host run on WSL2 with a real Container and a real MCP server writing to `.git/config`: refused.
  Host test 16, step 3: every write to the Git store failed, the work tree stayed writable; without the policy (step 4) the same writes passed.

## Blocked by

None — can start immediately. Issue [13](13-launcher-wiring.md) built the launcher side.

## Comments

**2026-12-22:** Created on the owner's word after the batch 13-15. Reported by the agent that implemented issue 13, confirmed by the orchestrator's reading of `scripts/mcp-broker-namespace.sh` (the remount is `mount --bind -o X-mount.idmap=…`, not recursive). It blocks issue 10: with this open the Git protection does not hold against anything that runs through MCP.

**2026-12-24, implementation (issue 16, not reviewed):** The MCP broker's view of an opted-in Project now has the same protection mounts and pins as the agent's, or the broker does not start.

- Measured first (criterion 1), code unchanged. Kernel `6.18.58.1-microsoft-standard-WSL2`, inner rootless engine 29.7.2, `golang:1.22` (Git 2.39.5, `unshare`/`setpriv` 2.38.1), `mount` 2.41.5 borrowed from this Container (Git 2.47.3 converted the checkout). The real `boxa-git-protection` and `mcp-broker-namespace` ran behind the entrypoint's `unshare --mount --propagation private`; only the broker program was a stand-in. As `boxa-mcp` in the broker's view:
  - Succeeded: `git config core.fsmonitor`, an append to `.git/config`, to a hook, to a helper, to a submodule's `config` and to a submodule's `.git` pointer, and a new file in the store. The agent's same writes failed with `Read-only file system`.
  - Failed with `Device or resource busy`: removing a pinned link and renaming `.git/modules`. The covered mounts still belong to the namespace, and the kernel refuses to unlink or rename a name that is a mount point anywhere in the caller's namespace, also when another mount covers it.
- Order and propagation: the idmapped bind lies on top of the Project mount, so everything the launcher and the root phase mounted below it is covered but stays in `/proc/self/mountinfo` with the same paths. `gitlayout` read that table as "the last mount on a path wins" and took the covered mounts for effective ones; only its write probe noticed. `_mounts` now walks each path through the parent ids and counts only what a lookup reaches. This also makes the agent's check stricter, never weaker.
- Fix: `gitlayout.protect` (`boxa-git-protection protect`) makes the mounts of `mount_plan` that the view lacks, then runs the existing `pin` and `verify_view`. A mount cloned below the idmapped one keeps its idmap; the store is set read-only before it is attached. `mcp-broker-namespace` calls it after the remount and before the drop to `boxa-mcp`, only on the launcher's `BOXA_GIT_PROTECTION=1`. A failure ends the script with the reason in the Container's log; the agent's start and view do not change. The view verifies as root and as `boxa-mcp`, and the agent's mount table is the same before and after the broker starts.
- Fallback (criterion 4): it already has the protection mounts. On ramfs, which refuses an idmap with `EINVAL`, a failed `mount` leaves no mount behind and the broker's table equals the inherited one. World-writable hook and helper files are refused there with `Read-only file system`, so the mount refuses, not the owner. The fallback view is verified as well and stops the broker when it does not hold.
- Without the opt-in (criterion 5): the broker's table is the inherited one plus exactly one idmapped row, and `boxa-git-protection` is not called.
- Tests: `tests/test_review_broker.py` (7, real inner containers), one case in `test_review_gitlayout.py`, 3 in `test_mcp_broker_namespace.py`. Review suite 282 pass, 0 skipped (274 before); the two broker suites 50 pass. Nine mutation runs each failed at least one test: no protect step, no exit on failure, marker ignored, fallback not verified, a plain bind left by a failed idmap, covered mounts counted, store bind writable, no verification, no binds in `protect`. `test_without_the_new_mounts_the_server_writes_every_input` keeps the measurement of criterion 1 as the control.
- Deviations: the inner engine does not own the filesystem of its bind mounts, so the kernel refuses an idmap there; the tests use a copy of the checkout on a tmpfs inside the container instead of ext4. The real broker program, a real server and ext4 are left to the host run.

**2026-12-25, Codex final review of the feature, round 1 to 3 (b5952b2..HEAD), no finding in this issue; round 3 clean.

**2026-12-25, closed on host evidence:** host test 16 passed (`.scratch/tmp/handoffs/host-test-16-result.md`, code of `e8f8b0d`). Two fallback tests of `test_review_broker` fail with the host's util-linux 2.39.3; the protection held there too, only what the tests expect is wrong. The image has 2.41.5.
