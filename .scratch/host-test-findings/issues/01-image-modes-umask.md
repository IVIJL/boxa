# 01 — Build a usable image also with umask 077

Status: done

## Parent

None — found in host test 13 of `protected-changes`, no ADR covers it.

## What to build

`COPY` keeps the modes of the files in the build context. With a checkout made
under `umask 077` (an agent's shell, a careful user) the files are `600` and
`700`, and so they are in the image. The build ends with 0, but the Container's
`node` user cannot run `boxa-review` ("Permission denied") and cannot read the
Python code. The image has to be the same whatever the umask of the checkout was.

## Acceptance criteria

- [x] Every file and directory the `Dockerfile` copies has a mode that the build sets, not the checkout: readable for everyone who needs it, commands executable. Files that are narrow on purpose stay as narrow as today.
  Proven from the Dockerfile and its documentation; the built image itself belongs to the host run.
- [x] A test finds a `COPY` whose mode depends on the checkout, so a new one cannot bring the fault back. It runs without a `docker build`.
- [x] The image of a normal checkout (`umask 022`) has the same modes as before, or the difference is listed with the reason.
- [x] It is checked whether `install.sh` and `boxa update` under `umask 077` leave a checkout from which something else fails on the host (a file another user has to read, for example `boxa-agent`). A fault found there is written down in Comments; fix it here only when it is the same small change.
- [x] Host run: an image built from a checkout with `600`/`700` works for uid 1000. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.
  Passed 2026-12-26 on `f5404d9`, see the comment.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 13. Evidence: `.scratch/tmp/handoffs/host-test-13-result.md`, "umask 077", and `build-umask077.log` in `.scratch/tmp/host-test-logs-2026-12-25/13-16-17-18/`: `boxa-review`, `boxa-job`, `boxa-entrypoint.sh` were `711 root`, `review/launch.py` `600`, 82 files without read permission for others.

- Today only `/usr/local/share/boxa/mcp` gets `chmod -R a+rX`, and a list of commands gets `chmod +x`, which does not add read permission. A script needs both.
- Weigh `COPY --chmod` against one `RUN chmod`: a `RUN` over large trees writes them into a second layer. `docker build` is not allowed in a Container, so the image itself is proven on the host.

**2026-12-25, implementation (not reviewed):**

- Single files: `COPY --chmod=755` for commands, `644` for the rest. Trees (`dotfiles`, `config/claude`, `scripts/mcp`, `jobs`, `review`): plain `COPY` and a later `RUN chmod -R u=rwX,go=rX`. The long `RUN chmod +x` list is gone.
- Why not one way for all: an octal `--chmod` gives the directories of a tree the mode of the files, a symbolic one needs Dockerfile frontend 1.14. The second layer of the `RUN` holds about 1.5 MB.
- Current BuildKit source gives a parent directory that `COPY --chmod=644` creates the mode 644, so nobody can enter it (0.8, 0.12 and 0.20 used 755). The target directories are therefore made by `mkdir -p` before.
- No copied file is narrow on purpose. The narrow ones (`/home/boxa-mcp`, `.ssh`, `.Xauthority`, `sudoers.d/x11-forward`) are made by `RUN` and did not change.
- Modes of a `umask 022` build: no difference expected. The 44 single files that exist in the image of the box this ran in have exactly the modes set now; the 2 others (`boxa-review`, `boxa-git-protection`) are newer than that image. The five trees from `git archive` under 077 and 022 are equal after the `chmod`. A 002 checkout now gives 644/755 instead of 664/775.
- `tests/test_dockerfile_modes.py` (8 tests) finds a mode from the checkout, an octal mode on a tree, a symbolic mode, a missing target directory and a wrong mode. The old Dockerfile gives 50 problems, one for each `COPY`. Three older tests follow the new text.
- Host under `umask 077`, by reading: what `boxa-agent`, root and the Git guard use is staged with `install -m` or under `umask 022`, and `docker cp` is followed by `chmod 755`. One fault from the checkout: `ensure-completions.sh` ran `sudo cp`, so `_boxa` in a system directory was `600 root` and the user's zsh could not read it. Fixed with `install -m 0644`, test in `tests/test_provisioning.sh`.
- Not from the checkout, not fixed: `sudo` adds the caller's umask to its own (`sudoers(5)`), so under 077 the files that `dns-install.sh` writes with `sudo tee` (`resolved.conf.d/boxa.conf`, `/etc/resolver`, the NetworkManager drop-in) and `docker.list` from `install.sh` would be `600 root`. `systemd-resolved` does not run as root, so `*.test` would probably not resolve. Read in the code, not tried; needs its own issue.
- Tests: `test_dockerfile_modes`, `test_codex_awake`, `test_mcp_broker_entrypoint`, `test_mcp_broker_namespace` 63 OK; `test_provisioning.sh` 74 passed; review tests 535 run, one failure in `test_missing_or_foreign_csrf_refused`, which replaces the last character of a random token with `0` and fails when it already is `0` (1 in 16). Not touched here; alone 3 times OK.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 2. The image from a `600`/`700` checkout runs `boxa-review` and `boxa-job` and has no path that uid 1000 cannot read. Its modes are those of the image from a normal checkout (161 rows). The normal image had 33 rows more, all `__pycache__` from the tests run in that checkout before: issue [16](16-dockerignore-pycache.md). Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
