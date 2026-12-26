# 09 — A narrow umask breaks no file that others read, and no narrow file gets wide

Status: done

## Parent

None — found while implementing [01](01-image-modes-umask.md), no ADR covers it.

## What to build

`sudo` adds the caller's umask to its own. When the owner or his agent runs Boxa
with `umask 077`, files written with `sudo tee` or `sudo mkdir` get `600` and `700`
and belong to root. Another user then cannot read them: `systemd-resolved` its
drop-in for `*.test`, `apt` the list and the key of the Docker repository. Files
that others have to read need a mode that Boxa sets.

The other direction matters as much to the owner: some files are narrow on
purpose (secrets, SSH keys, tokens, the WSL `/mnt` guard with `umask=077`), and
nothing in this feature may make them wider or break something that relies on
them being narrow. First prove what is there, then change it.

## Acceptance criteria

- [x] An inventory in Comments: every place in Boxa that sets or relies on a narrow mode or umask, on the host, in the image and at the Container's start, with who must be able to read it and who must not. It includes the WSL `/mnt` guard and the copies made from the image at the start (`/etc/claude-defaults`, `dotfiles`).
- [x] For each of them it is shown that issue 01 (`0462914`) did not make it wider and did not break it. A test holds the modes of the files that have to stay narrow, when none does yet. A fault found there is fixed here.
- [x] The fault is reproduced with the real `sudo` before the fix, under `umask 077`, or it is said why that was not possible here and the host guide does it.
- [x] Every file and directory that Boxa creates with `sudo` and somebody else has to read gets a set mode: the DNS files of `dns-install.sh` on each platform, the Docker repository files of `install.sh`, and what else the search finds. No script changes the umask of the user's shell, and nothing secret is written with a wide mode, not even for a moment.
  Exception: the macOS and Fedora branches ran on no such system. The macOS writer ran on Linux; the Fedora one (`dnf config-manager`) is only read.
- [x] An existing installation with a file that is too narrow is repaired by the next `boxa update` or `boxa doctor --fix`, or it is said why not. A file that already is right is not written again.
  Not repaired, with the reason in Comments: `docker.list`, the mkcert certificate in the system store and `/etc/wsl.conf`.
- [x] Under `umask 022` the results are the same as before.
  One wanted difference: a new `/etc/wsl.conf` is 644. It was 600 under every umask, see Comments.
- [x] Host run. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.
  Passed 2026-12-26 on `f5404d9`, see the comment.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word: he wants everything fixed, and "if you change umask 077, there has to be certainty that we broke nothing that might need it; if so, we have to test and fix that first".

- The lead: Comments of issue 01, "Not from the checkout, not fixed". It was read in the code and in `sudoers(5)`, not tried.

**2026-12-25, implementation (not reviewed):**

Inventory. "01" says what issue 01 (`0462914`) did to it. That commit changed only the `Dockerfile`, `ensure-completions.sh` and tests, so host code outside that script is untouched by it.

| Place | Mode | Must read it | Must not | 01, and what holds it |
| ----- | ---- | ------------ | -------- | --------------------- |
| WSL `/mnt` guard, `umask=077` in `/etc/wsl.conf` | drives closed to group and others | the user | `boxa-agent` | untouched; `tests/wsl-mount-guard.sh` holds the text |
| `/etc/wsl.conf` itself | was 600, a new one is now 644 | WSL as root, this step as the user | nobody, no secret from Boxa | untouched; fault found, see below |
| SSH: Agent key, Key registry, pointers, agent env, sockets (`lib/ssh.sh`) | 600 in 700 | the user | others | untouched; `ssh.sh`, `test_forge_checklist_pty` |
| Forge personas and tokens (`lib/forge.sh`) | 600 in 700 | the user | others | untouched; `persona.sh`, `test_forge_*`, `test_persona_migration_pty` |
| `claude-token` | 600 | the user | others | untouched; was 644 until the `chmod`, fixed; new test |
| Project certificate key, `lib/cert.sh` | 600 in 700 | the user, Traefik as root | others | untouched; new test |
| mkcert CA key and its directory | 400, directory by the user's umask | the user | others | untouched; new test |
| MCP stores on the host | secrets 600; profile and marker 644 in 755 | broker (`boxa-mcp`) reads the profile | node and others the secrets | untouched; `test_mcp_apply`, `_add`, `_readiness`, `_broker_entrypoint` |
| Review state, inbox, guard state (`scripts/review/`) | 600 in 700 | the user | others | untouched; `test_review_policy`, `_launch` |
| Git guard, Boxa's Python and helpers for `boxa-agent` | 755/644 of root | everybody | nobody | untouched, set their own mode; `test_review_guardhost` |
| T3 web key, T3 Lab | 600 in 700, `umask 077` in their own process | the user | others | untouched; new test for the web key, `test_lab.py` for the Lab |
| Keep-awake state, `projects.json`, `~/.ssh/config` from `install.sh` | 600 | the user | others | untouched; new test |
| Job keys and records in the Container | 700 | node | others | same code as before; new test for the keys |
| `/var/log/boxa/allow-for`, `pending`, `oom` / `.tmp` | 755 / 700 | the user; `.tmp` only root | node must not reach `.tmp` | untouched; new test |
| `/var/lib/boxa-agent/profiles`, `downloads` / netlog archive | 700 / 750 of `boxa-agent` | `boxa-agent`; the archive also its group | others | untouched; new test |
| Files staged for `boxa-agent` (allowlist, mode, proxy log) | 640 | `boxa-agent`, its group | others | untouched; new test for allowlist and mode |
| Image: `/home/boxa-mcp`, `.ssh`, `known_hosts`, `.Xauthority`, `sudoers.d/x11-forward` | 700, 700, 600, 600, 440 | their owner | others | made by `RUN`, outside both trees of `chmod -R`; new test |
| Image: `/etc/claude-defaults` and what `setup-claude.sh` copies from it to `~/.claude` | 644/755 | node | no secret in it | same modes as a normal build had; an existing file is never touched |
| Image: `dotfiles` and what chezmoi makes of it | `~/.config` 700, `atuin/config.toml` 600 | node | others | chezmoi takes the mode from the name (`private_`), not from the source. Tried with the real chezmoi 2.72: a 644/755 and a 600/700 source give the same 18 modes |
| Image: `scripts/{mcp,jobs,review}`, `lib` | 644/755 | node, `boxa-mcp` | no secret in it, public code | same modes as a normal build |
| Start: `/run/boxa-mcp` with `secrets`, `host` | 700, files 400 | `boxa-mcp` | node | untouched; `test_mcp_broker_entrypoint`, `test_mcp_staging` |
| Start: broker socket, Docker socket | 660 in 2770, 600 | node through `boxa-bridge`; node | others | untouched; `test_mcp_broker`, `test_mcp_docker_adapter` |
| Start: `glab` configuration (`umask 077`) | 600 | node | others | untouched; `test_ensure_glab_config` |
| Start: `/etc/gitconfig`, copy of the host's `~/.gitconfig` | was the host's mode | node | others, when the host file is closed (it can hold a token) | untouched by 01; fault found, see below |
| Start: `identity.json`, `run-id`, CA certificate | 644 | everybody | nobody | untouched, set their own mode |

So 01 made nothing wider that is narrow on purpose, and nothing that needs a narrow mode reads the files it changed.

Reproduced under `umask 077` with the real `sudo` 1.9.13 in a `debian:bookworm-slim` container: `sudo tee` 600, `sudo mkdir -p` 700 with its parents, `sudo install -m` and its parents right, `sudo cp` of a `mktemp` file 600 also under 022. The real `systemd-resolved`, started as its own user, got `EACCES` for the drop-in and its directory; with the fix it opens the file. `apt-get install` of 11 packages plus `useradd` and `groupadd` under 077 and 022: 10,828 files and directories compared, one differs (`/var/log/apt/eipp.log.xz`), so package installs need nothing.

Faults and what was built:

- DNS files on the three platforms: `boxa::write_system_file` in the new `lib/system-file.sh`. The mode is 644 and the directory 755; a right file is not written again. The resolver is still restarted each time, as before. A closed directory is opened only when nothing but Boxa's file is in it; otherwise it stays closed and a warning gives the command.
- `docker.list` gets 644, the Fedora repository file is made under `umask 022` in a subshell.
- `/var/lib/boxa-agent` and `/var/log/boxa` became 700 of root when agent-browser made them first. `boxa-agent` could then not reach its profile, and it was never repaired.
- mkcert calls `sudo tee` itself: its certificate in the system store was 600. It now runs under `umask 022` in a subshell. Its own directory is made before with the user's umask, so that does not get wider.
- `/etc/wsl.conf`: Boxa created it 600 under every umask. If the owner then added to it and the step ran before `wsl --shutdown`, it could not read the file, took it for one without `[automount]` and overwrote it, so for example `[boot] systemd=true` was lost. It now reads the text through `sudo` and writes nothing when that fails. An existing file keeps its mode.
- `/etc/gitconfig` in the Container: with a host `~/.gitconfig` of 600 every `git` there ended with `fatal: unable to access '/etc/gitconfig': Permission denied` (tried). It is now `640 root:node` then, and `644 root:root` as before when the host file is open. Open: an MCP server that runs `git` as `boxa-mcp` still fails with a closed host file. Opening the file for it would show it a token.
- `claude-token` was written with the user's umask and narrowed afterwards. It is now 600 from the first byte.

Repair of an existing installation: `boxa update` and `boxa doctor` (also without `--fix`) now see a DNS file that others cannot read, not only a missing one, and write it again. `/var/log/boxa` is opened by the step `allow-for-host-state`, `/var/lib/boxa-agent` by the next `boxa agent-browser start`, `/etc/gitconfig` at the next start of the Container after an image build. Not repaired: `docker.list` (apt works as root, an ordinary user gets one warning line; Boxa does not touch the apt files after the installation), the mkcert certificate (programs read the bundle `ca-certificates.crt`, which is 644; only a lookup by directory fails), `/etc/wsl.conf` (only WSL as root and this step read it, and the step now can).

Umask of the caller: no script changes it. `umask 022` stands only in subshells around one `sudo`.

Tests: new `tests/test_system_files.py` (19; a host in a `golang:1.22` container with a stand-in for `sudo` that treats the umask like the real one), 2 more in `test_dockerfile_modes`, 1 more in `test_t3_web`. 27 mutations, each caught. All `tests/*.sh` without `integration-*` pass (41 files), review tests 536 run, no failure. `shellcheck` clean.

**2026-12-25, Codex final review, second part** (`aac30ad..f5404d9`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 3. Round 2 had one finding [P2], a test of issue 09 wrote into the caller's `projects.json` when `XDG_CONFIG_HOME` is set; fixed in `cacab22`.

**2026-12-26, host run:** step 6. `boxa doctor` found the DNS file with mode 600 and set it to 644 with the same content; `*.test` resolved as before. With `~/.gitconfig` at 600 the Container has `640 root:node` and Git works there. The Windows part of `dns-install.sh` was skipped, because `powershell.exe` was not in the `PATH` of the agent's shell; it writes none of the files of this issue. Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
