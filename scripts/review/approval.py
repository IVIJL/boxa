"""A Git command that waits for a decision (ADR 0040, issue 18).

The Git guard (:mod:`review.guard`) files a request when a guarded command
without a terminal would run a program. The review server and
``boxa review show|agree|reject|abort`` show it and decide it.

They meet in ``requests/`` below the guard's state directory, a directory of
the user with mode 0700 that no Container mount reaches. There is no socket
and no port. Per request::

    <id>.json      the request: written once, never changed
    <id>.lock      locked (``flock``) by the guard for as long as it lives
    <id>.outcome   how the wait ended: a decision, or the guard's own word
                   for a changed state, a caller that is gone or a time limit
                   (the installation sets none)
    <id>.result    what the guard then did

``<id>.outcome`` is created with ``link``, which fails when it exists. So a
request has one outcome, whoever is first, and no lock is needed for that.
The kernel drops the lock when the guard dies in any way, so a request of a
killed command is never taken for a waiting one.

The guard reads back one word, the outcome. Everything it runs comes from
its own command line, and it compares the state itself.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import stat
import time
from typing import Optional

from . import fsops

__all__ = ["ACTIONS", "DEFAULT_LIMIT", "NO_PROGRAMS", "Ended", "Request", "RequestError", "decide", "describe",
           "find", "follow", "is_waiting", "load", "prune", "records", "short", "state_dir_for",
           "waiting"]

SCHEMA = "boxa.guard.request/1"
ACTIONS = ("agree", "reject", "abort")
DEFAULT_LIMIT = math.inf  # seconds; the owner may decide the next day
NO_PROGRAMS = "None in the state shown here."
RETENTION = 24 * 3600.0
MAX_BYTES = 32 * 1024 * 1024
_ID_RE = re.compile(r"[0-9a-f]{32}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class RequestError(Exception):
    """The request directory cannot be used, or there is no such request."""


class Ended(RequestError):
    """The request does not wait any more, so the decision does nothing."""


def state_dir_for(paths) -> str:
    """The guard's state directory for the review locations ``paths``."""
    return os.path.join(os.path.dirname(paths.state_dir), "git-guard")


def short(req_id: str) -> str:
    return req_id[:8]


def _open(state_dir: str, create: bool = False) -> Optional[int]:
    """The request directory; None when it does not exist."""
    path = os.path.join(state_dir, "requests")
    if create:
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
    try:
        parent = os.open(state_dir, _DIR_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RequestError(f"{state_dir}: {exc.strerror}") from None
    try:
        fd = os.open("requests", _DIR_FLAGS, dir_fd=parent)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RequestError(f"{path}: {exc.strerror}") from None
    else:
        above, st = os.fstat(parent), os.fstat(fd)
        if {above.st_uid, st.st_uid} != {os.geteuid()} or above.st_mode & 0o022 \
                or st.st_mode & 0o077:
            os.close(fd)
            raise RequestError(f"{path} must be a directory only you can use")
        return fd
    finally:
        os.close(parent)


def _read(dfd: int, name: str) -> Optional[dict]:
    try:
        raw = fsops.read_regular_at(dfd, name, MAX_BYTES)
        doc = json.loads(raw) if raw is not None else None
    except (fsops.FsError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _create(dfd: int, name: str, doc: dict) -> bool:
    """Write a file that must not exist yet, complete from its first moment."""
    tmp = fsops.create_temp_at(dfd, json.dumps(doc).encode())
    try:
        os.link(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    except FileExistsError:
        return False
    finally:
        fsops.unlink_at(dfd, tmp)
    return True


def _digest(doc: dict) -> str:
    """What a decision binds: everything that is shown, and the fingerprint."""
    plain = {k: v for k, v in doc.items() if k != "digest"}
    return hashlib.sha256(json.dumps(plain, sort_keys=True).encode()).hexdigest()


# --- the guard's side ------------------------------------------------------------------

class Request:
    """One waiting command, in the process that waits."""

    def __init__(self, state_dir: str, doc: dict, limit: float) -> None:
        self.id = secrets.token_hex(16)
        now = time.time()
        self.doc = dict(doc, schema=SCHEMA, id=self.id, created=now,
                        expires=now + limit if math.isfinite(limit) else None)
        self.doc["digest"] = _digest(self.doc)
        # The clock that goes on while the machine sleeps.
        self.deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + limit
        self.finished = False
        prune(state_dir)
        self.dfd = _open(state_dir, create=True)
        self.lock = os.open(self.id + ".lock", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                            | os.O_CLOEXEC, 0o600, dir_fd=self.dfd)
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _create(self.dfd, self.id + ".json", self.doc)
        if _load(self.dfd, self.id) is None:
            raise RequestError("the state is too large to show")

    def expired(self) -> bool:
        return time.clock_gettime(time.CLOCK_BOOTTIME) >= self.deadline

    def outcome(self) -> Optional[str]:
        doc = _read(self.dfd, self.id + ".outcome")
        return None if doc is None else str(doc.get("outcome"))

    def end(self, outcome: str) -> str:
        """End the wait. Returns the outcome that counts: a decision that was
        faster stays."""
        _create(self.dfd, self.id + ".outcome", {"outcome": outcome})
        return self.outcome() or outcome

    def result(self, phase: str, **more) -> None:
        self.finished = phase != "running"
        fsops.write_atomic_at(self.dfd, self.id + ".result",
                              json.dumps(dict(more, phase=phase)).encode())

    def close(self) -> None:
        os.close(self.lock)
        os.close(self.dfd)


# --- the side of the owner: server and command line --------------------------------------

def _alive(dfd: int, req_id: str) -> bool:
    try:
        fd = os.open(req_id + ".lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def _load(dfd: int, req_id: str) -> Optional[dict]:
    alive = _alive(dfd, req_id)  # before the files: a guard writes them and then ends
    doc = _read(dfd, req_id + ".json")
    if doc is None or doc.get("schema") != SCHEMA or doc.get("id") != req_id \
            or doc.get("digest") != _digest(doc):
        return None
    outcome = _read(dfd, req_id + ".outcome")
    doc["alive"] = alive
    doc["outcome"] = None if outcome is None else outcome.get("outcome")
    doc["result"] = _read(dfd, req_id + ".result")
    return doc


def load(state_dir: str, req_id: str) -> Optional[dict]:
    if not isinstance(req_id, str) or not _ID_RE.fullmatch(req_id):
        return None
    dfd = _open(state_dir)
    if dfd is None:
        return None
    try:
        return _load(dfd, req_id)
    finally:
        os.close(dfd)


def is_waiting(doc: dict) -> bool:
    return doc["alive"] and doc["outcome"] is None \
        and (doc["expires"] is None or time.time() < doc["expires"])


def records(state_dir: str) -> list:
    """Every request that is still on disk, the oldest first."""
    dfd = _open(state_dir)
    if dfd is None:
        return []
    try:
        ids = [n[:-5] for n in os.listdir(dfd) if n.endswith(".json") and _ID_RE.fullmatch(n[:-5])]
        return sorted(filter(None, (_load(dfd, i) for i in ids)), key=lambda d: d["created"])
    finally:
        os.close(dfd)


def waiting(state_dir: str) -> list:
    """The requests that can be decided now."""
    return [doc for doc in records(state_dir) if is_waiting(doc)]


def find(state_dir: str, start: str) -> dict:
    """The request whose id begins with ``start``."""
    if not re.fullmatch(r"[0-9a-f]{4,32}", start or ""):
        raise RequestError("a request is named by its id, see: boxa review list")
    found = [d for d in records(state_dir) if d["id"].startswith(start)]
    if len(found) != 1:
        raise RequestError("no such request; see: boxa review list" if not found else
                           f"{start} names {len(found)} requests; give more of the id")
    return found[0]


def decide(state_dir: str, req_id: str, action: str, digest: str) -> None:
    """Carry one decision to the waiting command. Raises :class:`Ended` when
    it waits no more, also when another window was faster."""
    if action not in ACTIONS:
        raise RequestError("Unknown action.")
    dfd = _open(state_dir)
    doc = None
    try:
        if dfd is not None and _ID_RE.fullmatch(req_id):
            doc = _load(dfd, req_id)
        if doc is None:
            raise RequestError("No such request.")
        if digest != doc["digest"]:
            raise RequestError("The decision does not match what was shown. Nothing was run.")
        if action == "abort" and not doc["op"]:
            raise RequestError("This command cannot be aborted here. Nothing was run.")
        if not is_waiting(doc) or not _create(dfd, req_id + ".outcome", {"outcome": action}):
            now = describe(_load(dfd, req_id) or doc)[1]
            raise Ended(f"This request has ended, so your decision did nothing. {now}")
    finally:
        if dfd is not None:
            os.close(dfd)


def follow(state_dir: str, req_id: str, limit: float = 90.0) -> dict:
    """The request once the guard did what was decided: up to ``limit``
    seconds for the pause and the comparison, and a moment for a short Git."""
    end, brief = time.monotonic() + limit, None
    while True:
        doc = load(state_dir, req_id)
        if doc is None:
            raise RequestError("No such request.")
        phase = (doc["result"] or {}).get("phase")
        now = time.monotonic()
        if phase == "running" and brief is None:
            brief = now + 2.0
        if not doc["alive"] or now > end or phase not in (None, "running") \
                or (brief is not None and now > brief):
            return doc
        time.sleep(0.05)


def describe(doc: dict) -> tuple:
    """``(good, sentence)``: where the request stands."""
    outcome, result = doc["outcome"], doc["result"] or {}
    phase, code = result.get("phase"), result.get("code")
    work = doc["op"] or "rebase or cherry-pick"
    if outcome is None:
        if is_waiting(doc):
            return True, "It waits until you decide."
        return False, "The command that waited is gone. Nothing was run."
    if outcome == "reject":
        return True, f"Rejected. Nothing was run and the {work} is still in progress."
    if outcome in ("agree", "abort"):
        what = "Git" if outcome == "agree" else f"`git {work} --abort`"
        if phase == "done" and outcome == "agree":
            return code == 0, (f"Agreed. Git ran and ended with exit code {code}. Its output is "
                               "where the command was started.")
        if phase == "done":
            return code == 0, (f"Aborted: {what} ran and none of the programs did." if code == 0
                               else f"{what} failed with exit code {code}. None of the programs "
                               "ran. The output is where the command was started.")
        if phase == "running":
            return doc["alive"], (f"{what} runs now, in the command that waited." if doc["alive"]
                                  else f"{what} was started, then the command that waited was "
                                  "killed.")
        if phase == "changed":
            return False, ("The state changed after it was shown, so nothing was run. A new "
                           "request shows the new state.")
        if phase is None and doc["alive"]:
            return True, "Decided. The Containers are being paused and the state is compared."
        return False, "Nothing was run: " + (result.get("message")
                                             or "the command that waited is gone.")
    if outcome == "changed":
        return False, ("The state changed after it was shown, so nothing was run."
                       + (" A new request shows the new state." if result.get("next") else ""))
    if outcome == "timeout":
        return False, "Nobody decided in time, which counts as Reject. Nothing was run."
    return False, "The command that waited is gone. Nothing was run."


def prune(state_dir: str, now: Optional[float] = None) -> None:
    """Forget requests a day after they were filed."""
    dfd = _open(state_dir)
    if dfd is None:
        return
    now = time.time() if now is None else now
    try:
        for name in os.listdir(dfd):
            try:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                if stat.S_ISREG(st.st_mode) and now - st.st_mtime > RETENTION \
                        and not _alive(dfd, name.split(".")[0]):
                    os.unlink(name, dir_fd=dfd)
            except FileNotFoundError:
                pass
    finally:
        os.close(dfd)
