"""Life cycle of ``boxa review serve`` (ADR 0040, issue 14).

The launcher starts the server when a protected Container runs and no server
does (:func:`ensure_server`), and so does the Git guard when a Git command
waits for a decision (issue 18). A server started that way ends by itself
when no protected Container runs any more and no Git command waits
(:class:`IdleWatch`), whether the last Container ended with ``boxa stop``,
``docker stop``, a crash or a WSL shutdown.
There is no systemd service.

* A **protected Container** carries the label ``boxa.git-protection=1``. The
  launcher sets it on the host engine when it creates the Container
  (:func:`review.launch.protection_mounts`). Docker cannot change the labels
  of an existing Container, and the agent's Docker engine inside the
  Container is a different engine, so the agent cannot add or remove it.
* ``server.lock`` in the state directory is held (``flock``) by the running
  server for its whole life. The kernel drops it when the process dies, so
  a lock file or a ``server.json`` left behind by a crash never counts. A
  server runs when the lock is held *and* ``server.json`` names a live
  process.
* ``sender.lock`` is held by the server or its watcher and inherited by
  PowerShell senders, even after both die. The next server or watcher waits
  at most ``SENDER_WAIT`` for it, so a hung sender cannot silence them.
* ``lifecycle.lock`` serializes starting and ending. A launcher holds it
  while it looks for a server and starts one; a server holds it while it
  decides to end and removes its ``server.json``. A launcher therefore never
  takes an ending server for a running one, and a server never ends while a
  launcher has just started a protected Container next to it.

Pending proposals live in the state directory and survive the server; the
next server announces them again.
"""

from __future__ import annotations

import fcntl
import os
import re
import subprocess
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

from .paths import Paths, check_locations
from .policy import load_policy
from .store import Store

__all__ = ["PROTECTION_LABEL", "IDLE_INTERVAL", "IDLE_FAILURES", "START_WAIT", "SERVER_LOCK_WAIT",
           "SENDER_WAIT", "MANUAL_START", "protected_containers", "running_server",
           "acquire_server_lock", "acquire_sender_lock",
           "lifecycle_lock", "ensure_server", "IdleWatch"]

PROTECTION_LABEL = "boxa.git-protection"
LIFECYCLE_LOCK = "lifecycle.lock"
SERVER_LOCK = "server.lock"
SENDER_LOCK = "sender.lock"
SERVER_LOG = "server.log"
# How often a launched server looks for protected Containers.
IDLE_INTERVAL = 5.0
# Failed `docker ps` calls in a row after which the server ends: without a
# reachable engine no Container runs.
IDLE_FAILURES = 3
# How long a launcher waits for the server it started to report ready.
START_WAIT = 20.0
SENDER_WAIT = 30.0  # one PowerShell notification, including an orphaned sender
# How long a launched server waits for the lock of a server that is ending,
# which may wait for notifications: it starts none after 40 s (cli.SEND_WAIT),
# and one takes up to 40 s.
SERVER_LOCK_WAIT = 90.0
LIFECYCLE_WAIT = START_WAIT + 10.0
MANUAL_START = "boxa review serve"

_ROOT_RE = re.compile(r"^/r/[0-9a-f]{16}$")

Query = Callable[[], Optional[list]]


def protected_containers() -> Optional[list]:
    """IDs of the running protected Containers on the host engine, or None
    when ``docker ps`` fails."""
    try:
        proc = subprocess.run(["docker", "ps", "-q", "--filter", f"label={PROTECTION_LABEL}=1"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.split()


def _acquire_lock(state_dir: str, name: str, wait: float) -> Optional[int]:
    fd = os.open(os.path.join(state_dir, name),
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))


@contextmanager
def lifecycle_lock(state_dir: str, wait: float) -> Iterator[bool]:
    """Yields True when the lock is held, False after ``wait`` seconds."""
    fd = _acquire_lock(state_dir, LIFECYCLE_LOCK, wait)
    try:
        yield fd is not None
    finally:
        if fd is not None:
            os.close(fd)


def acquire_server_lock(state_dir: str, wait: float) -> Optional[int]:
    """The server's own lock; None when held for longer than ``wait`` seconds."""
    return _acquire_lock(state_dir, SERVER_LOCK, wait)


def acquire_sender_lock(state_dir: str, wait: float) -> Optional[int]:
    """The senders' lock, held until every inherited copy of its fd is closed."""
    return _acquire_lock(state_dir, SENDER_LOCK, wait)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def running_server(store: Store) -> Optional[dict]:
    """``server.json`` of the running server, or None.

    None also covers a server that is starting or ending (lock held, no
    valid ``server.json``) and a crashed one (``server.json`` and the lock
    file left behind, lock free)."""
    try:
        fd = os.open(os.path.join(store.root, SERVER_LOCK),
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        # A shared probe: it fails only while a server holds the lock.
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        pass
    finally:
        os.close(fd)
    info = store.read_server_info()
    if not info or not isinstance(info.get("pid"), int) or not isinstance(info.get("port"), int) \
            or not isinstance(info.get("instance"), str) \
            or not isinstance(info.get("root"), str) or not _ROOT_RE.match(info["root"]):
        return None
    return info if _pid_alive(info["pid"]) else None


def _spawn(paths: Paths, argv: list) -> tuple:
    """Start the server detached: its own session (no terminal, no hangup
    from the launcher's terminal), stdio on a log file in the state
    directory (no pipe of the launcher or T3 kept open), cwd outside any
    Project."""
    log_path = os.path.join(paths.state_dir, SERVER_LOG)
    try:
        os.replace(log_path, log_path + ".1")  # keep the previous run's log
    except FileNotFoundError:
        pass
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600)
    # The server runs in another directory, so a relative override from the
    # launcher's environment would name a different file there.
    env = dict(os.environ, BOXA_REVIEW_STATE_DIR=paths.state_dir,
               BOXA_REVIEW_INBOX_DIR=paths.inbox_root, BOXA_REVIEW_POLICY=paths.policy_path)
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=fd, stderr=fd, env=env,
                                cwd=paths.state_dir, start_new_session=True, close_fds=True)
    finally:
        os.close(fd)
    return proc, log_path


def ensure_server(paths: Paths, serve_argv: list, query: Query = protected_containers,
                  start_wait: float = START_WAIT) -> tuple:
    """Start the server when a protected Container runs and none does.

    Returns ``(state, detail)``: ``("running", info)``, ``("idle", None)``
    when no protected Container runs, ``("started", info)``, or
    ``("failed", reason)``. It never raises for a failed start; the caller
    reports it and goes on."""
    if not os.path.lexists(paths.policy_path):
        return "idle", None
    store = Store(paths)
    try:
        # The same location check as the server's, before anything is created.
        check_locations(paths, load_policy(paths).roots)
        store.ensure()
    except Exception as exc:  # noqa: BLE001 - any failure is reported, never fatal
        return "failed", f"the review state {paths.state_dir} is not usable: {exc}"
    with lifecycle_lock(paths.state_dir, LIFECYCLE_WAIT) as held:
        if not held:
            return "failed", "another launcher is still starting it"
        info = running_server(store)
        if info:
            return "running", info
        containers = query()
        if containers is None:
            return "failed", "`docker ps` could not list the protected Containers"
        if not containers:
            return "idle", None
        try:
            proc, log_path = _spawn(paths, serve_argv)
        except OSError as exc:
            return "failed", f"it could not be started: {exc}"
        deadline = time.monotonic() + start_wait
        while True:
            info = running_server(store)
            if info:
                return "started", info
            rc = proc.poll()
            if rc is not None:
                return "failed", f"it exited with code {rc}; see {log_path}"
            if time.monotonic() >= deadline:
                return "failed", (f"it did not report ready within {start_wait:.0f} s; "
                                  f"see {log_path}")
            time.sleep(0.05)


class IdleWatch:
    """The launched server's check whether a protected Container still runs.

    :meth:`ended` decides under the life-cycle lock and, when no protected
    Container runs, removes the server's ``server.json`` before it releases
    the lock, so the next launcher starts a new server instead of trusting
    this one."""

    def __init__(self, store: Store, instance: str, query: Query = protected_containers,
                 interval: float = IDLE_INTERVAL) -> None:
        self.store = store
        self.instance = instance
        self.query = query
        self.interval = interval
        self.failures = 0
        self.next_check = time.monotonic() + interval
        self.reason = ""

    def due(self) -> bool:
        return time.monotonic() >= self.next_check

    def ended(self) -> bool:
        self.next_check = time.monotonic() + self.interval
        with lifecycle_lock(self.store.root, self.interval) as held:
            if not held:
                return False
            containers = self.query()
            if containers:
                self.failures = 0
                return False
            if containers is None:
                self.failures += 1
                if self.failures < IDLE_FAILURES:
                    return False
                self.reason = (f"`docker ps` failed {self.failures} times in a row; no Container "
                               "runs without the engine")
            else:
                self.reason = "no protected Container runs any more"
            self.store.clear_server_info(self.instance)
            return True
