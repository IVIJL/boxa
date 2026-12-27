"""Keep T3's host-only MCP registrations out of Boxa provider launches.

Pinned to T3 0.1.18. Both names are reserved by T3. The Container's own
launch wrappers add its MCP profile later (ADR 0028).

T3 also relays servers from its own settings under the names their owner
chose: HTTP servers it signs in to and, since 0.1.18, command servers. Such
an entry points at the same host endpoint and carries the thread's T3 bearer,
so it goes too. Command servers set to start with every session stay.
"""
import json
import os
import select
from urllib.parse import urlsplit

RESERVED = ("t3-code", "t3-code-direct")
PORT = 39830
CLAUDE_SERVERS = {"mcp_set_servers": "servers", "initialize": "mcpServers"}


def host_endpoint(server):
    url = server.get("url") if isinstance(server, dict) else None
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
        return parts.hostname in ("127.0.0.1", "localhost", "::1") and parts.port == PORT
    except ValueError:
        return False


def strip_servers(servers, prefix=""):
    if not isinstance(servers, dict):
        return False
    before = len(servers)
    for name in [n for n, server in servers.items() if n.startswith(prefix)
                 and (n.removeprefix(prefix) in RESERVED or host_endpoint(server))]:
        del servers[name]
    return len(servers) != before


def claude_args(args):
    """Claude SDK passes inline JSON. Never open a path supplied as an argument."""
    result = []
    it = iter(args)
    for arg in it:
        if arg == "--":
            result.extend([arg, *it])
            break
        if arg == "--mcp-config":
            raw = next(it, None)
            if raw is None:
                result.append(arg)
                break
        elif arg.startswith("--mcp-config="):
            raw = arg.split("=", 1)[1]
        else:
            result.append(arg)
            continue
        if raw.lstrip().startswith("{"):
            config = json.loads(raw)
            if strip_servers(config.get("mcpServers")):
                if config == {"mcpServers": {}}:
                    continue
                raw = json.dumps(config, separators=(",", ":"), ensure_ascii=False)
        if arg == "--mcp-config":
            result.extend([arg, raw])
        else:
            result.append("--mcp-config=" + raw)
    return result


def filter_frame(kind, line):
    """Only T3 -> agent configuration, never tool results, prompts or output."""
    if b"t3-code" not in line and str(PORT).encode() not in line:
        return line
    msg = json.loads(line)
    if not isinstance(msg, dict):
        return line
    if kind == "codex" and msg.get("method") in ("thread/start", "thread/resume", "thread/fork"):
        params = msg.get("params")
        if isinstance(params, dict) and strip_servers(params.get("config"), "mcp_servers."):
            return json.dumps(msg, separators=(",", ":")).encode() + b"\n"
    if kind == "claude" and msg.get("type") == "control_request":
        request = msg.get("request")
        if (isinstance(request, dict) and request.get("subtype") in CLAUDE_SERVERS
                and strip_servers(request.get(CLAUDE_SERVERS[request["subtype"]]))):
            return json.dumps(msg, separators=(",", ":")).encode() + b"\n"
    return line


def _pump(kind, dest):
    # Watch the reader too: a stopped docker exec must release this helper
    # even if T3 has not closed its input. Handle split and batched frames.
    poll = select.poll()
    poll.register(0, select.POLLIN)
    poll.register(dest, 0)  # POLLERR / POLLHUP when Docker goes away
    pending = bytearray()
    while True:
        if any(fd == dest.fileno() for fd, _ in poll.poll()):
            return
        chunk = os.read(0, 65536)
        if not chunk:
            if pending:
                dest.write(filter_frame(kind, bytes(pending)))
            return
        parts = chunk.split(b"\n")
        pending.extend(parts[0])
        if len(parts) == 1:
            continue
        dest.write(filter_frame(kind, bytes(pending) + b"\n"))
        for part in parts[1:-1]:
            dest.write(filter_frame(kind, part + b"\n"))
        pending = bytearray(parts[-1])
        dest.flush()


def filter_stdin(kind):
    # Keep docker exec as the process T3 signals and waits for. stdout/stderr
    # stay direct. The helper owns only the input pipe, never a transcript.
    reader, writer = os.pipe()
    if os.fork() == 0:
        os.close(reader)
        os.close(1)
        try:
            with os.fdopen(writer, "wb") as dest:
                _pump(kind, dest)
        except BrokenPipeError:
            pass
        except Exception:  # noqa: BLE001
            # Never include private input in a traceback from this child.
            os.write(2, b"Boxa Lab: could not process provider input.\n")
            os._exit(1)
        os._exit(0)
    os.close(writer)
    os.dup2(reader, 0)
    os.close(reader)


def prepare(kind, args):
    if kind == "codex" and args[:1] == ["app-server"]:
        filter_stdin(kind)
    elif kind == "claude":
        args = claude_args(args)
        if "--input-format=stream-json" in args or any(
                flag == "--input-format" and args[i + 1] == "stream-json"
                for i, flag in enumerate(args[:-1])):
            filter_stdin(kind)
    return args
