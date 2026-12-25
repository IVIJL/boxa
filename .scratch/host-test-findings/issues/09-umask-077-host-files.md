# 09 — A narrow umask breaks no file that others read, and no narrow file gets wide

Status: ready-for-agent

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

- [ ] An inventory in Comments: every place in Boxa that sets or relies on a narrow mode or umask, on the host, in the image and at the Container's start, with who must be able to read it and who must not. It includes the WSL `/mnt` guard and the copies made from the image at the start (`/etc/claude-defaults`, `dotfiles`).
- [ ] For each of them it is shown that issue 01 (`0462914`) did not make it wider and did not break it. A test holds the modes of the files that have to stay narrow, when none does yet. A fault found there is fixed here.
- [ ] The fault is reproduced with the real `sudo` before the fix, under `umask 077`, or it is said why that was not possible here and the host guide does it.
- [ ] Every file and directory that Boxa creates with `sudo` and somebody else has to read gets a set mode: the DNS files of `dns-install.sh` on each platform, the Docker repository files of `install.sh`, and what else the search finds. No script changes the umask of the user's shell, and nothing secret is written with a wide mode, not even for a moment.
- [ ] An existing installation with a file that is too narrow is repaired by the next `boxa update` or `boxa doctor --fix`, or it is said why not. A file that already is right is not written again.
- [ ] Under `umask 022` the results are the same as before.
- [ ] Host run. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word: he wants everything fixed, and "if you change umask 077, there has to be certainty that we broke nothing that might need it; if so, we have to test and fix that first".

- The lead: Comments of issue 01, "Not from the checkout, not fixed". It was read in the code and in `sudoers(5)`, not tried.
