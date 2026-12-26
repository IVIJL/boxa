# 04 — The MCP relay works with /dev/null and a file as stdin

Status: done

## Parent

None — found in host test 16 of `protected-changes`, no ADR covers it.

## What to build

The relay registers its stdin with the default selector, which is epoll on
Linux. epoll refuses `/dev/null` and regular files with `PermissionError`. The
relay ends there, although the server in the broker already runs and answers, so
its output and exit code are lost. Such an input can always be read and ends, so
the relay should send it and then the end of input, as with a closed pipe.

## Acceptance criteria

- [x] With stdin from `/dev/null` and from a regular file the relay sends the content and the end of input, writes everything the server answers and returns the server's exit code.
- [x] A large file does not block: the server's output is read while the file is sent, also when the server answers before it has read everything.
- [x] A pipe, a pty and a socket as stdin behave as before.
- [x] A closed stdin (`<&-`) does not end in a traceback; what happens is tested.
- [x] Each new test runs the real relay process with the real kind of stdin and fails without the fix.
  Exception: the pipe, pty and socket session tests also pass on the old relay, because they hold behaviour that must not change. They fail when those inputs are treated like a file.
- [x] Host run with `docker exec` without `-i`.
  Passed 2026-12-26 on `f5404d9`, see the comment.

## Blocked by

None — can start immediately.

## Comments

**2026-12-25:** Created on the owner's word from host test 16, steps 3 and 4 (`.scratch/tmp/handoffs/host-test-16-result.md`): `sel.register(stdin)` in `scripts/mcp/relay.py` raised `PermissionError: [Errno 1]`. An MCP client uses pipes, so this shows up in checks and scripts, not in a normal session. The relay is part of the image.

**2026-12-25, implementation (not reviewed):** When epoll refuses stdin, the relay reads it whenever the broker socket can take more. A chunk the socket does not take waits, and the relay keeps reading the server's output meanwhile. A closed stdin counts as an empty input: the server gets the end of input at once.

- One code path sends every kind of stdin, so two things also change for a pipe. The old relay hung when a server wrote a lot before it read a large input. It also lost the exit code when the server ended with input still unsent. Both work now.
- A file that cannot be read (opened only for writing) ends with `cannot read stdin: ...` and exit 1. A directory as stdin is refused by Python itself before the relay starts.
- Tests: 13 new in `tests/test_mcp_broker.py` (`RelayStdinKindTests`), the real relay process over a real broker. All MCP broker, relay, runner, trust, Docker adapter and entrypoint tests: 155 passed. The new class passed 6 more times in a row.
- Mutations: the old relay fails 10 of 13. Sending the whole file before reading output fails the echo and answer-first tests. Treating every stdin like a file fails pipe, pty and socket. Ending the session on a failed send fails the test of a server that never reads.
- Also run with `docker exec` without `-i` in a disposable Container (`golang:1.22`, code copied in, broker as the same user): the output and exit 7 arrive; the old relay gives `PermissionError` and exit 1. The host run with the real image and catalog is still open.

**2026-12-25, Codex final review of the batch** (`b655457..9bdeeb8`, `gpt-6.1-sol`, effort high, thread `01a2ad97-521a-7e50-8cd6-3c27d1c4ba00`): clean in round 1.

**2026-12-26, host run:** step 4. With `/dev/null`, a file and a closed stdin the server's whole output and exit 7 arrive, no traceback. Record: `.scratch/tmp/handoffs/host-test-findings-result.md`.
