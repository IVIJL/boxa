"""Private Linux child supervisor, independent of the picker's signal handlers."""
import http.client
import json
import os
from pathlib import Path
import select
import subprocess as sp
import sys


def terminal():
    for pid in os.listdir("/proc"):
        if pid.isdecimal():
            try:
                entry = Path("/proc")/pid
                if (entry.stat().st_uid == os.getuid()
                        and (entry/"comm").read_bytes().strip() == b"wezterm-gui"):
                    return True
            except OSError:
                continue
    return False


def holders():
    conn = http.client.HTTPConnection("127.0.0.1", 17777, timeout=1)
    try:
        conn.request("GET", "/v1/status")
        response = conn.getresponse()
        if response.status == 200:
            items = json.loads(response.read(65536))["activeHolders"]
            if isinstance(items, list):
                return len(items)
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return None


def follow(child, pipe):
    # A closed pipe also handles abrupt picker death. A regular quit has
    # already stopped all Boxas. Other exits allow independent leases to drain.
    while child.poll() is None:
        if select.select([pipe], [], [], 1)[0]:
            word = os.read(pipe, 16)
            if word == b"stop\n" or (word == b"quit\n" and not terminal()):
                return
            break
    misses = 0
    while child.poll() is None:
        if not terminal():
            count = holders()
            misses = misses + 1 if count is None else 0
            if count == 0 or misses >= 24:
                return
        try:
            child.wait(timeout=5)
        except sp.TimeoutExpired:
            pass


def main():
    binary = Path.home()/".local/lib/boxa/keep-awake/keep-awake"
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state") / "boxa/keep-awake"
    child = sp.Popen([binary, "-port", "17777", "-log-file", state/"keep-awake.log"],
                     cwd="/", stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        follow(child, sys.stdin.fileno())
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except sp.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
