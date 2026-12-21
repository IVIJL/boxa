# 01 — Start a local T3 environment inside a Project Container

Status: done

## Parent

ADR 0004 and ADR 0028. Phase 1 covers local use in WSL.

## What to build

Open a Project in the T3 web UI from Windows. Run the server and existing agent wrappers as node in the Container. Preserve T3 state across ordinary Boxa stops. Leave remote networking and firewall UI for later.

## Acceptance criteria

- [x] Start and reopen a disposable Project with a loopback-only browser connection.
- [x] Exercise a real Codex and Claude turn via T3 in that Project.
- [x] Preserve the environment and thread history across container recreation.
- [x] Test safe targeting and unchanged ordinary shell attach.

## Blocked by

None.

## Comments

2026-12-17. Reviewed launcher, mount validation, history lifecycle, provider paths
and loopback relay. Tested T3 0.1.16 on Ubuntu 24.04 WSL and Docker Desktop.
Codex and Claude each verified Container identity and wrote the expected cwd
in a separate Project file. User confirmed both chats and new threads in the
Windows browser. A second disposable Project retained its environment, port
and initial thread ID through stop and recreation, then was removed.

Six host unit tests plus naming, help, auto-mode, launch wrappers, stop-all,
remove, Compose shutdown, port conflict, shellcheck and diff checks passed.
The real Traefik listener required an isolated ss fixture in stop-all.
The native Windows picker has not been exercised interactively. Scope ends
at local browser access. Remote control and firewall UI are separate work.
