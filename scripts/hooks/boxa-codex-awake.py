"""Codex terminal activity in a Boxa. Run with /usr/bin/python3 -I."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from urllib.parse import urlencode

IDENTITY = Path("/etc/boxa/identity.json")
INTERVAL = 90
EVENTS = {"UserPromptSubmit": "+", "PreToolUse": "*", "Stop": "-", "Interrupt": "-", "SessionEnd": "!"}


def owner():
    # The CLI can run a hook directly or through a shell. T3 monitors its
    # app-server itself, including waits for approval and background work.
    pid = os.getppid()
    while pid > 1:
        proc = Path("/proc") / str(pid)
        if (proc / "comm").read_text().strip() in {"codex", "codex-exec"}:
            argv = (proc / "cmdline").read_bytes().split(b"\0")
            if argv[1:2] == [b"app-server"]:
                return None
            return pid
        pid = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[1])
    return None


def signal_daemon(session, busy):
    # Only loopback inside the Container. No proxy, redirects or prompt data.
    action = "busy" if busy else "idle"
    query = urlencode({"session": session, "ttl": 900, "src": "codex-hook"})
    conn = http.client.HTTPConnection("127.0.0.1", 17777, timeout=1)
    try:
        conn.request("GET", f"/v1/{action}/codex?{query}")
        conn.getresponse().close()
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()


def monitor(inbox, process, session):
    import select
    turn = None
    while True:
        ready, _, _ = select.select([process, inbox], [], [], INTERVAL)
        if process in ready:
            break
        if not ready:
            if turn is not None:
                signal_daemon(session, True)
            continue
        event = inbox.recv(64)
        action, key = event[:1], event[1:]
        if action == b"!":
            break
        if action in (b"+", b"*"):
            # A subagent can share the session. Its tool event must not
            # replace the main turn whose Stop releases this lease.
            if action == b"+" or turn is None:
                turn = key
            signal_daemon(session, True)
        elif action == b"-" and turn is not None and (not key or key == turn):
            turn = None
            signal_daemon(session, False)
    if turn is not None:
        signal_daemon(session, False)


def notify(project, payload):
    action = EVENTS.get(payload.get("hook_event_name"))
    session = payload.get("session_id")
    if not action or not isinstance(session, str) or not session:
        return
    pid = owner()
    if pid is None:
        return
    # One private abstract socket per Codex process and session. The kernel
    # releases it with the monitor. No pid files or shared profile writes.
    tag = hashlib.sha256(f"{pid}:{session}".encode()).hexdigest()[:16]
    address = "\0boxa-codex-awake-" + tag
    turn = payload.get("turn_id")
    event = action.encode() + (hashlib.sha256(turn.encode()).digest() if turn else b"")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
        sender.settimeout(0.1)
        try:
            sender.sendto(event, address)
            return
        except ConnectionRefusedError:
            if action not in ("+", "*"):
                return
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as inbox:
            try:
                inbox.bind(address)
            except OSError:
                # A concurrent hook may have bound the only listener.
                sender.sendto(event, address)
                return
            with os.fdopen(os.pidfd_open(pid), "rb", buffering=0) as process:
                sender.sendto(event, address)
                subprocess.Popen(
                    [sys.executable, "-I", __file__, str(inbox.fileno()), str(process.fileno()),
                     project[:220] + "-" + tag],
                    pass_fds=(inbox.fileno(), process.fileno()), start_new_session=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4:
            with socket.socket(fileno=int(sys.argv[1])) as channel:
                monitor(channel, int(sys.argv[2]), sys.argv[3])
        elif IDENTITY.is_file():
            name = json.loads(IDENTITY.read_text())["project"]
            if isinstance(name, str) and name:
                notify(name, json.load(sys.stdin))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        # A failed optional indicator must never interrupt the agent.
        pass
