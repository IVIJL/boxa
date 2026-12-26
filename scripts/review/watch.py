"""The process that outlives a killed review server (issue
host-test-findings 15).

A link in a notification leads to one running server. A server that ends in
order takes its notifications back (:meth:`review.service.ReviewService.farewell`);
one that is killed cannot. So ``boxa review serve`` starts a small process next
to it that only waits, and does the same in its place.

It waits on a pipe whose other end the server alone holds. The kernel closes
that end whatever ends the server, so there is no polling and no pid that could
be used again. A server that ends in order writes a word first, and then there
is nothing to do.

After taking the server's lock it takes sender.lock, inherited by each
PowerShell sender, and passes it to its own senders too. The next server also
waits for that lock, even if both the old server and watcher were killed. Each
wait gets at most SENDER_WAIT; a hung sender must not silence notifications.
The whole takeover gets one SEND_WAIT deadline, including that wait: after it
no desktop call starts, and what was not sent stays due for the next server.
A call already started gets at most another 30 seconds.

Where a quiet replacement would take the popup off the screen, the replacement
is an alert: somebody who was away must still find it there. An orderly end
stays quiet.

It does not start a server. While it works it holds the server's lock, so it
never touches the notifications of a server started meanwhile: that one waits
for the lock, or has it already and replaces them itself.

Limit: what ends both at once, such as ``wsl --shutdown``, leaves the
notifications as they are.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import time
from typing import Optional

from . import lifecycle
from .paths import Paths
from .platform import Platform, RealPlatform
from .service import ReviewService

__all__ = ["SEND_WAIT", "Watch", "take_over", "main"]

SEND_WAIT = 40.0  # after this no further notification is started, as at an orderly end
# The kernel frees the lock of a killed server a moment before or after the pipe.
LOCK_WAIT = 1.0
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CODE = ("import sys; sys.path.insert(0, sys.argv[1]); from review.watch import main; "
         "sys.exit(main())")


class Watch:
    """The server's side: starts the process and tells it about an orderly end."""

    def __init__(self, paths: Paths, instance: str) -> None:
        # Its own session: neither Ctrl-C nor the end of the terminal reaches it.
        self._proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", _CODE, _SCRIPTS_DIR], stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, cwd="/", start_new_session=True)
        self._tell(json.dumps({"paths": dataclasses.asdict(paths), "instance": instance}) + "\n")

    def _tell(self, text: str) -> None:
        try:
            self._proc.stdin.write(text.encode())
            self._proc.stdin.flush()
        except OSError:
            pass  # it is gone; the server works without it

    def end(self) -> None:
        self._tell("done\n")
        try:
            self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _log(text: str) -> None:
    try:
        print(f"boxa-review: {text}", file=sys.stderr, flush=True)
    except OSError:
        pass  # the terminal of the server is gone


class _Expired(Exception):
    """The takeover's deadline passed; what was not sent stays due."""


class _Desktop:
    """No desktop call starts after the shared deadline, including removals.
    What the killed server had on the screen comes back to the screen."""

    def __init__(self, platform: Platform, until: float) -> None:
        self._platform, self._until = platform, until

    def _check(self) -> None:
        if time.monotonic() >= self._until:
            raise _Expired

    def warn(self, title: str, body: str, tag: str = "", quiet: bool = False) -> bool:
        self._check()
        return self._platform.warn(title, body, tag,
                                   quiet=quiet and not self._platform.quiet_hides)

    def notify(self, *args, **kw) -> bool:
        self._check()
        return self._platform.notify(*args, **kw)

    def clear(self, tags: list) -> None:
        self._check()
        self._platform.clear(tags)


def take_over(paths: Paths, instance: str, platform: Platform, log=_log) -> bool:
    """What the killed server ``instance`` could not do. False when the next
    server runs already."""
    lock_fd = lifecycle.acquire_server_lock(paths.state_dir, LOCK_WAIT)
    if lock_fd is None:
        return False
    until = time.monotonic() + SEND_WAIT
    sender_fd = None
    try:
        sender_fd = lifecycle.acquire_sender_lock(
            paths.state_dir, min(lifecycle.SENDER_WAIT, max(0, until - time.monotonic())))
        platform.sender_fds = (sender_fd,) if sender_fd is not None else ()
        log("the review server was killed; its notifications now name the terminal command")
        svc = ReviewService(paths, log=log)
        svc.store.clear_server_info(instance)
        desktop = _Desktop(platform, until)
        svc.farewell(desktop, until)
        # A state the server found and did not get to announce, or was just
        # announcing: no server may come for a long time.
        svc.notify_rebase(desktop)
    except _Expired:
        pass
    finally:
        platform.sender_fds = ()
        if sender_fd is not None:
            os.close(sender_fd)
        os.close(lock_fd)
    return True


def main(platform: Optional[Platform] = None) -> int:
    try:
        order = json.loads(sys.stdin.readline())
    except ValueError:
        return 1
    try:
        if sys.stdin.read():
            return 0
        take_over(Paths(**order["paths"]), order["instance"], platform or RealPlatform(
            [os.path.join(_SCRIPTS_DIR, "review.sh"), "open"]))
    except Exception as exc:  # noqa: BLE001 - nobody is left to tell but the log
        _log(f"the notifications of the killed server were not replaced ({exc.__class__.__name__})")
        return 1
    return 0
