# 04 — The MCP relay works with /dev/null and a file as stdin

Status: ready-for-agent

## Parent

None — found in host test 16 of `protected-changes`, no ADR covers it.

## What to build

The relay registers its stdin with the default selector, which is epoll on
Linux. epoll refuses `/dev/null` and regular files with `PermissionError`. The
relay ends there, although the server in the broker already runs and answers, so
its output and exit code are lost. Such an input can always be read and ends, so
the relay should send it and then the end of input, as with a closed pipe.

## Acceptance criteria

- [ ] With stdin from `/dev/null` and from a regular file the relay sends the content and the end of input, writes everything the server answers and returns the server's exit code.
- [ ] A large file does not block: the server's output is read while the file is sent, also when the server answers before it has read everything.
- [ ] A pipe, a pty and a socket as stdin behave as before.
- [ ] A closed stdin (`<&-`) does not end in a traceback; what happens is tested.
- [ ] Each new test runs the real relay process with the real kind of stdin and fails without the fix.
- [ ] Host run with `docker exec` without `-i`. Guide: `.scratch/tmp/handoffs/host-test-findings.md`.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 16, steps 3 and 4 (`.scratch/tmp/handoffs/host-test-16-result.md`): `sel.register(stdin)` in `scripts/mcp/relay.py` raised `PermissionError: [Errno 1]`. An MCP client uses pipes, so this shows up in checks and scripts, not in a normal session. The relay is part of the image.
