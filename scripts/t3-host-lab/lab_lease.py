"""Boxa Keep-awake client and private, pipe-scoped Lab helpers."""
import http.client
import ipaddress
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import threading
from urllib.parse import urlencode

import lab_daemon
import t3
from wsl_keep_awake import HOLD, POWERSHELL

PORT = 17777
TTL = 120


def mode():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config") / "boxa/keep-awake.conf"
    if not config.is_file():
        return None
    values = dict(line.split("=", 1) for line in config.read_text().splitlines() if "=" in line)
    if values.get("enabled") != "true" or values.get("optout") == "true":
        return None
    return values.get("autostart", "system")


def addresses():
    yield "127.0.0.1"
    if not t3.is_wsl():
        return
    # Match the WSL default route used by lib/keep-awake-probe.sh. Do not
    # accept an address or port from a browser, project or environment.
    for row in Path("/proc/net/route").read_text().splitlines()[1:]:
        fields = row.split()
        if len(fields) >= 4 and fields[1] == "00000000" and int(fields[3], 16) & 2:
            ip = ipaddress.IPv4Address(bytes.fromhex(fields[2])[::-1])
            if ip.is_private and not ip.is_loopback and not ip.is_unspecified:
                yield str(ip)
            return


def request(address, action, session):
    conn = http.client.HTTPConnection(address, PORT, timeout=.6)
    try:
        path = "/v1/status"
        if action != "status":
            path = "/v1/" + action + "/t3-lab?" + urlencode(
                {"session": session, "ttl": TTL, "src": "lab"})
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            return False
        body = json.loads(response.read(65536))
        if not isinstance(body, dict):
            return False
        if action == "status":
            return type(body.get("isInhibited")) is bool and isinstance(body.get("activeHolders"), list)
        return body.get("status") == "ok"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def find_daemon():
    return next((ip for ip in addresses() if request(ip, "status", "")), None)


def powershell(script):
    # Identical private interop boundary to T3's sleep adapter. Script text
    # is packaged with Boxa and never interpolates runtime or project data.
    return sp.Popen([POWERSHELL, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                     "-Command", script], cwd=os.path.dirname(POWERSHELL),
                    env={k: os.environ[k] for k in ("WSL_INTEROP",) if k in os.environ},
                    stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL, start_new_session=True)


def start_daemon():
    if t3.is_wsl():
        return powershell(Path(__file__).with_name("lab-keep-awake.ps1").read_text(encoding="ascii"))
    if not (Path.home()/".local/lib/boxa/keep-awake/keep-awake").is_file():
        raise FileNotFoundError("Missing Keep-awake daemon")
    return sp.Popen([sys.executable, "-IB", lab_daemon.__file__], cwd="/",
                    stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL, start_new_session=True)


def release_daemon(proc, quitting, stop=False):
    # The supervisor may outlive this picker when a terminal started later.
    # No PID lookup, no forced termination on a failed health check.
    try:
        if stop or quitting:
            proc.stdin.write(b"stop\n" if stop else b"quit\n")
    except OSError:
        pass
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
    try:
        proc.wait(timeout=5 if stop else 1)
    except sp.TimeoutExpired:
        threading.Thread(target=proc.wait, daemon=True).start()


def direct_hold():
    # Also covers installs without the optional Boxa daemon / relay.
    if t3.is_wsl():
        return powershell(HOLD)
    return sp.Popen(["/usr/bin/systemd-inhibit", "--what=idle:sleep", "--mode=block",
                     "--who=Boxa T3 Lab", "--why=Background work", "/usr/bin/cat"],
                    cwd="/", stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL)


def close_child(proc):
    if proc is None:
        return
    if proc.stdin is not None:
        proc.stdin.close()
    elif proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except sp.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)
