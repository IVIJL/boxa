# 01 — Build a usable image also with umask 077

Status: ready-for-agent

## Parent

None — found in host test 13 of `protected-changes`, no ADR covers it.

## What to build

`COPY` keeps the modes of the files in the build context. With a checkout made
under `umask 077` (an agent's shell, a careful user) the files are `600` and
`700`, and so they are in the image. The build ends with 0, but the Container's
`node` user cannot run `boxa-review` ("Permission denied") and cannot read the
Python code. The image has to be the same whatever the umask of the checkout was.

## Acceptance criteria

- [ ] Every file and directory the `Dockerfile` copies has a mode that the build sets, not the checkout: readable for everyone who needs it, commands executable. Files that are narrow on purpose stay as narrow as today.
- [ ] A test finds a `COPY` whose mode depends on the checkout, so a new one cannot bring the fault back. It runs without a `docker build`.
- [ ] The image of a normal checkout (`umask 022`) has the same modes as before, or the difference is listed with the reason.
- [ ] It is checked whether `install.sh` and `boxa update` under `umask 077` leave a checkout from which something else fails on the host (a file another user has to read, for example `boxa-agent`). A fault found there is written down in Comments; fix it here only when it is the same small change.
- [ ] Host run: an image built from a checkout with `600`/`700` works for uid 1000. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 13. Evidence: `.scratch/tmp/handoffs/host-test-13-result.md`, "umask 077", and `build-umask077.log` in `.scratch/tmp/host-test-logs-2026-12-25/13-16-17-18/`: `boxa-review`, `boxa-job`, `boxa-entrypoint.sh` were `711 root`, `review/launch.py` `600`, 82 files without read permission for others.

- Today only `/usr/local/share/boxa/mcp` gets `chmod -R a+rX`, and a list of commands gets `chmod +x`, which does not add read permission. A script needs both.
- Weigh `COPY --chmod` against one `RUN chmod`: a `RUN` over large trees writes them into a second layer. `docker build` is not allowed in a Container, so the image itself is proven on the host.
