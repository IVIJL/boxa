# 21 — Check the host Python once, and bring Boxa's own when it does not fit

Status: in-progress

## Parent

[ADR 0040 — Review protected changes while sharing a Git checkout](../../../docs/adr/0040-protected-changes-in-a-shared-checkout.md) (proposed) for the Git guard. The installer part is not covered by an ADR.

## What to build

Boxa needs Python on the host for the review, the Git guard, MCP, T3 and the
Agent-browser. The installer installs git and jq when they are missing, but
never looks at Python. Each script takes the first `python3` in `PATH`, so a
missing or old one shows up later, in the middle of something else.

**The guard checks the wrong Python.** `boxa review git-guard install` tests
the `python3` from `PATH`, but the installed guard runs with
`/usr/bin/python3`. A good system Python is refused because of another one in
`PATH`, and a bad system Python can pass. The check has to ask the
interpreter that will run the guard, and name its path, its version and what
is missing.

**The guard needs less.** `os.pidfd_open` is used in one place, to wait for
Git when the guard itself died. Replace it, so that Python 3.9 is enough.

**One choice of Python for all host commands.** The installer looks for a
Python that fits and Boxa uses that one everywhere on the host:

1. The system Python, when it is new enough. Boxa installs nothing into it.
2. Otherwise Boxa offers its own: a fixed version from python-build-standalone
   (the builds `uv` uses), checked against a SHA-256 kept in this repo. `uv`
   is not needed. Nothing goes through the system's package manager and
   `PATH` does not change.
3. When the owner declines, the features that need Python stay off and each
   says why. The rest of Boxa works.

The guard has a stricter rule. Its Python and every directory above it belong
to root, because whoever can write the interpreter can switch the guard off.
A Python in the home directory, also one from `uv`, is never used for the
guard. Boxa's own Python for the guard is a root-owned copy next to the
guard, installed with the same confirmation.

## Acceptance criteria

- [x] The guard installer checks the interpreter the guard will run with. A `python3` in `PATH` that is old, broken or lacks a function changes nothing about the result.
- [x] A refusal names the interpreter's path, its version, what is missing and what to do.
- [x] The guard runs on Python 3.9 without `os.pidfd_open`. When the guard is killed, the Containers still stay paused until its Git ends; the test cases for that pass unchanged.
- [x] `install.sh` and `boxa update` check Python, and `boxa doctor` reports which one Boxa uses. The minimum version is written in one place and tested against the host scripts.
- [x] Without a fitting Python the installer offers Boxa's own and says what is downloaded, from where, how big it is and where it goes. With `--yes` the behaviour is decided and documented.
- [x] A download with a wrong checksum is not unpacked and not used. An interrupted install leaves no half-installed Python in use.
- [x] Nothing is written into the system Python or a `uv` Python, no system package is installed, and `python3` in the user's shell stays the same one.
- [x] No host script of Boxa calls another Python than the chosen one.
- [x] The guard refuses an interpreter that is not owned by root all the way up, with either Python.
- [x] Uninstall removes Boxa's own Python, both copies. Removing the guard removes the guard's copy.
- [x] On WSL2 Boxa needs neither Python nor Git installed in Windows, and the installer never offers or asks for them. The documentation says so, and that VS Code needs its WSL extension instead.
- [ ] Run on Ubuntu with an old `uv` Python first in `PATH`, on a system without `python3`, and on a clean Omarchy. Guide: `.scratch/tmp/handoffs/host-test-21.md`.
  Ubuntu with an old `uv` Python: passed 2026-12-25. Open: a system without `python3`, and a clean Omarchy (steps 4 and 5 of the guide), put off until the planned installation on Omarchy.

## Blocked by

None. The guard part touches the code of issue [17](17-safe-continue.md) (implemented, host test open).

## Open questions

- The guard has no evidence on native Linux and macOS yet, and `docs/protected-git.md` says its installation refuses there. Until that changes, the Omarchy run covers the installer and the other host commands, not the guard.
- macOS: `os.pidfd_open` exists only on Linux and `/usr/bin/python3` there comes with Apple's command line tools. Decide whether the guard supports macOS at all.
- Who raises the fixed version when Python gets a security fix, and how existing installations get it.
- Whether the guard fix goes first as its own small change. It needs no download and unblocks hosts like this one.

## Comments

**2026-12-25:** Created on the owner's word during the host tests, from the host agent's proposal. His conditions: the installer should cope with this on other machines too, perhaps with its own Python; it must also work when `uv` is missing; nobody's system Python may get dirty.

- Evidence, WSL2 with Ubuntu 24.04: the guard installer refused with "Python 3.9 or newer is needed" on Python 3.12. The `python3` in `PATH` was a `uv` build 3.12.11 without `os.pidfd_open`. The system Python was not looked at. After `uv` was updated to 0.14.0 and its Python to 3.12.16, the same installer passed.
- `install.sh` has no Python check. Whether a clean Omarchy has `python3` was not tested.
- `scripts/hooks/boxa-codex-awake.py` also uses `os.pidfd_open`, but it runs inside the Container with the image's Python and is not part of this issue.
- Owner, the same day: Boxa must work on a Windows machine without Python and Git; everything runs in WSL. A search of the repo found no call of a Windows Python or Git, so this only has to stay true. He had installed both because Source Control did not work; the cause was the missing WSL extension of VS Code. A folder opened through `\\wsl.localhost` with Git for Windows also goes around the Git guard (`docs/protected-git.md`, "Windows Git over a UNC path").

**2026-12-25, owner:** Ordered issues 20, 21 and 22 as one AFK batch with native Opus 5.6.

The open questions above have no answer from the owner. The host agent proposes these defaults for the batch; the owner can change them:

- macOS and native Linux stay as they are for the guard: its installation refuses there. The Python choice for all other host commands covers them.
- The fixed Python version and its checksums live in one file of the repo. A security update is an ordinary Boxa release, and `boxa update` offers the new build.
- The guard's own check and the removal of `os.pidfd_open` come first, as a separate commit.
- `--yes` may install Boxa's own Python for the user. It never installs anything as root for the guard.

**2026-12-25, implementation:** Two commits. The first has the guard's check and Python 3.9 (`bfe02ed`), the second everything else. Design in [ADR 0041](../../../docs/adr/0041-one-python-for-the-host-commands.md) (proposed), user text in `docs/host-python.md`. The four defaults above were used as the host agent's defaults, not as the owner's confirmation.

- **Built:** `lib/host-python.sh` chooses, `lib/host-python.conf` has the minimum versions, the pinned build (CPython 3.13.18+20261215) and four checksums, `scripts/ensure-host-python.sh` is the elective step `host-python` for `install.sh`, `boxa update`, `boxa doctor` and uninstall. The guard's copy is part of `guardhost.py`.
- **"The system Python"** is `/usr/bin/python3`, never `PATH`. On macOS it counts only when `xcode-select -p` names tools with a `python3`; Boxa does not start the stub. macOS is played by a test with a stand-in `uname`; no Mac was used.
- **Minimum:** 3.11 for the host commands: `tomllib` in the MCP code, whose suites fail to import on 3.9.25 and 3.10.21 and pass on 3.11.16 and 3.13.5. 3.9 for the guard: its 60 tests pass with the guard on 3.9.25 and on a 3.12.11 without `os.pidfd_open`.
- **`--yes`** installs Boxa's own Python in the home and nothing for the guard. Without a terminal and without `--yes` nothing is installed.
- **Inventory of literal `python3`:** host scripts have none left except the constants in `lib/host-python.sh`, `git-guard.sh` and `guard.py`. Run in the Container with the image's Python: `job.sh`, `jobs/`, `hooks/`, `mcp-broker.sh`, `mcp-run.sh`, `stage-mcp-secrets.sh`, `setup-claude.sh`, `git-protection.sh`, `review-submit.sh`, `ensure-glab-config.sh`, and `docker exec` calls in `t3_updates.py` and the T3 Lab. The Lab's own scripts start each other with `sys.executable`. A test compares every host file with that list.
- **Deviation:** there is a third copy. Agent-browser's helpers run as `boxa-agent`, who cannot read a private home, so on Linux they get a root-owned copy, only while Boxa uses its own Python. Uninstall removes all three.
- **Proven in disposable containers without a network, with a small stand-in archive:** consent on a real terminal, one `sudo`, owners and modes of every file, an archive swapped after the question, a damaged copy, a raised pin, uninstall, `boxa doctor`, `install.sh`'s step alone, the block of `boxa update` alone. **By hand with the real download** in one container without any `python3` and with another `python3` first in `PATH`: Boxa's own in 3.5 s, then the guard with its copy (it asked before a planted rebase program), the copy for `boxa-agent` with a private home, and removal.
- **Cost:** the choice adds 8 ms to a host command with the system Python and 13 ms with Boxa's own. The archive stays with the build, so about 130 MB on disk.
- **Found, not changed:** a signal that reaches a waiting guarded command between `os.close(fd)` and `fd = nxt` in `fsops.open_dir_nofollow` is lost: the cleanup closes the descriptor twice and its `OSError` hides the interruption. The command waits on and runs nothing. It is older than this issue and made `test_a_killed_or_interrupted_command` fail 3 times in repeated runs, all with the guard on 3.9; 17 runs on 3.13 passed, but the cause does not depend on the version.
- **Not exercised:** a real Mac, ARM64, a whole `install.sh` and `boxa update`, a real `sudo` password, Omarchy.

**2026-12-25, Codex final review, round 1:** One finding [P2], reproduced with a failing test and fixed.

- **The check only looked whether a module is there** (`lib/host-python.sh`). A Python with `ctypes` but without `_ctypes` passed, and so did one without `_sqlite3` or `_ssl`. The check now loads these three C parts. `http`, `json` and `tomllib` need none. Importing the six modules whole takes 35 ms instead of 18 (9 before), at every host command.
- The guard's own check was right: it imports everything the guard uses. Tried with `_ctypes`, `termios` and `select` missing.
- Tests: 1 new in `test_host_python.py`. All review tests and `test_host_python.py`: 526, 0 skipped.

**2026-12-25, Codex final review of the batch 20-22** (`f55bd12..7c47ce3`, `gpt-6.1-sol`, effort high, thread `01a2acc9-9d67-7200-b37d-f8e485d22515`): clean in round 3. Open: host test 21 (`.scratch/tmp/handoffs/host-test-21.md`).

**2026-12-25, host test 21 on `7c47ce3`, Ubuntu part: passed** (`.scratch/tmp/handoffs/host-test-21-result.md`).

- With `uv` Python 3.8.20 first in `PATH`, `boxa doctor` named `/usr/bin/python3` 3.12.3, and `review list`, `mcp list` and `t3 --help` ran. The guard installed with `/usr/bin/python3` and without a copy of its own. Its removal left nothing.
- The files of the `uv` Python were compared from after step 2 on, because the guide's `find` did not follow a symlink. For step 2 only their change times speak.

**2026-12-25, owner:** Confirmed that `install.sh --yes` may install Boxa's own Python in the user's home ("yes, I agree, leave it like that"). The other three defaults were not asked about separately.
