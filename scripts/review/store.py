"""Host review state: proposals, snapshots, journals, tickets, history.

Layout under the state directory (mode 0700, never mounted anywhere)::

    lock                    flock serializing every state change
    server.lock             held by the one running ``boxa review serve``
    server.json             {instance, port, pid} of the running server
    proposals/<id>.json     one record per proposal or restore, all states
    blobs/<sha256>          content snapshots (base and proposed bytes)
    journal/<op-id>.json    an activation in flight (see :mod:`review.apply`)
    tickets/<sha256>        single-use browser launch tickets (hash only)
    tickets/<sha256>.used   what a link of the running server led to, after it
                            was used: it only explains
    tickets/<sha256>.ended  the same for a link that ended before anybody used it
    temp/<name>/            the temporary files of one running command, which
                            holds a flock on it
    danger.json             which rebase or cherry-pick states were announced
                            and which the owner keeps (see :mod:`review.danger`)
    danger.lock             held while one of them is announced or changed

A record keeps ``base_sha256`` and ``new_sha256``; the bytes live in
``blobs``. Records and blobs are deleted :data:`RETENTION_SECONDS` after the
record's last change. Secret-bearing records never keep blobs past their
decision.
"""

from __future__ import annotations

import atexit
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Optional

from . import fsops
from .paths import Paths

__all__ = [
    "RETENTION_SECONDS",
    "TICKET_TTL_SECONDS",
    "PENDING",
    "APPLIED",
    "REJECTED",
    "STALE",
    "SUPERSEDED",
    "StoreError",
    "Store",
    "proposal_digest",
    "sha256",
    "new_id",
    "since_boot",
]

RETENTION_SECONDS = 30 * 24 * 3600
TICKET_TTL_SECONDS = 120
MAX_BLOB_BYTES = 256 * 1024

PENDING = "pending"
APPLIED = "applied"
REJECTED = "rejected"
STALE = "stale"
SUPERSEDED = "superseded"

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class StoreError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_id() -> str:
    return secrets.token_hex(16)


def since_boot() -> float:
    """Seconds on a clock nobody sets, the same for every process of this boot.
    It goes on while the machine sleeps; on macOS ``CLOCK_MONOTONIC`` does."""
    return time.clock_gettime(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))


def proposal_digest(kind: str, op_id: str, project_key: str, target_id: str,
                    destination: str, scope: str, base_sha256: Optional[str],
                    new_sha256: str) -> str:
    """The value a decision binds: operation, base, new bytes, destination, scope."""
    doc = json.dumps([kind, op_id, project_key, target_id, destination, scope,
                      base_sha256, new_sha256], separators=(",", ":"))
    return hashlib.sha256(b"boxa-review-decision/1\0" + doc.encode()).hexdigest()


class Store:
    def __init__(self, paths: Paths, clock: Callable[[], float] = time.time) -> None:
        self.paths = paths
        self.root = paths.state_dir
        self.clock = clock
        self._tlock = threading.RLock()
        self._depth = 0
        self._lock_fd: Optional[int] = None

    # --- layout -------------------------------------------------------------

    def ensure(self) -> None:
        os.makedirs(os.path.dirname(self.root), exist_ok=True)
        try:
            os.mkdir(self.root, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(self.root)
        if not stat.S_ISDIR(st.st_mode):
            raise StoreError(f"review state {self.root} must be a real directory, not a symlink")
        if st.st_uid != os.getuid():
            raise StoreError(f"review state {self.root} is not owned by you")
        if st.st_mode & 0o077:
            os.chmod(self.root, 0o700)
        for sub in ("proposals", "blobs", "journal", "tickets", "temp"):
            path = os.path.join(self.root, sub)
            try:
                os.mkdir(path, 0o700)
            except FileExistsError:
                if not stat.S_ISDIR(os.lstat(path).st_mode):
                    raise StoreError(f"{path} must be a directory") from None

    def _p(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Serialize state changes across threads and processes (re-entrant)."""
        with self._tlock:
            if self._depth == 0:
                fd = os.open(self._p("lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600)
                fcntl.flock(fd, fcntl.LOCK_EX)
                self._lock_fd = fd
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0 and self._lock_fd is not None:
                    fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
                    os.close(self._lock_fd)
                    self._lock_fd = None

    # --- JSON helpers -------------------------------------------------------

    def _write_json(self, path: str, doc: Any) -> None:
        fsops.write_atomic(path, json.dumps(doc, sort_keys=True, indent=1).encode())

    def _read_json(self, path: str) -> Optional[dict]:
        try:
            raw = fsops.read_regular(path, MAX_BLOB_BYTES)
        except fsops.FsError:
            return None
        if raw is None:
            return None
        try:
            doc = json.loads(raw)
        except ValueError:
            return None
        return doc if isinstance(doc, dict) else None

    # --- blobs --------------------------------------------------------------

    def put_blob(self, data: bytes) -> str:
        digest = sha256(data)
        path = self._p("blobs", digest)
        if not os.path.exists(path):
            fsops.write_atomic(path, data)
        return digest

    def get_blob(self, digest: Optional[str]) -> Optional[bytes]:
        if not digest or not _SHA_RE.match(digest):
            return None
        data = fsops.read_regular(self._p("blobs", digest), MAX_BLOB_BYTES)
        if data is not None and sha256(data) != digest:
            raise StoreError("a stored snapshot does not match its digest")
        return data

    def delete_blob(self, digest: Optional[str]) -> None:
        if digest and _SHA_RE.match(digest):
            try:
                os.unlink(self._p("blobs", digest))
            except FileNotFoundError:
                pass

    # --- records ------------------------------------------------------------

    def save(self, rec: dict) -> None:
        if not _ID_RE.match(rec.get("id", "")):
            raise StoreError("invalid record id")
        # The agent's note is free text and may hold a secret. It is needed
        # only while the user decides, so history never keeps it.
        if rec.get("state") != PENDING and rec.get("note"):
            rec["note"] = ""
        # A host check may name a key of the configuration, with a URL in it.
        if rec.get("state") != PENDING and rec.get("secret") and rec.get("host_notes"):
            rec["host_notes"] = []
        rec["updated_at"] = self.clock()
        self._write_json(self._p("proposals", rec["id"] + ".json"), rec)

    def load(self, rec_id: str) -> Optional[dict]:
        if not isinstance(rec_id, str) or not _ID_RE.match(rec_id):
            return None
        return self._read_json(self._p("proposals", rec_id + ".json"))

    def records(self) -> list:
        out = []
        for name in sorted(os.listdir(self._p("proposals"))):
            if name.endswith(".json") and _ID_RE.match(name[:-5]):
                rec = self.load(name[:-5])
                if rec is not None:
                    out.append(rec)
        out.sort(key=lambda r: r.get("created_at", 0))
        return out

    def pending(self) -> list:
        return [r for r in self.records() if r.get("state") == PENDING]

    # --- journal ------------------------------------------------------------

    def write_journal(self, op_id: str, doc: dict) -> None:
        self._write_json(self._p("journal", op_id + ".json"), doc)

    def journals(self) -> list:
        out = []
        for name in sorted(os.listdir(self._p("journal"))):
            if name.endswith(".json") and _ID_RE.match(name[:-5]):
                doc = self._read_json(self._p("journal", name))
                if doc is not None:
                    out.append(doc)
        return out

    def remove_journal(self, op_id: str) -> None:
        dfd = fsops.open_dir_nofollow(self._p("journal"))
        try:
            fsops.unlink_at(dfd, op_id + ".json")
            os.fsync(dfd)
        finally:
            os.close(dfd)

    def private_temp(self) -> str:
        """A directory for the temporary files of this process, until it ends.
        The checks of a proposal write its content to one, and in the system's
        directory nobody would know what a killed process left. The caller
        holds :meth:`lock`, so no other process finds it without its flock."""
        folder = tempfile.mkdtemp(dir=self._p("temp"))
        fcntl.flock(fsops.open_dir_nofollow(folder), fcntl.LOCK_EX)  # open until the end
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        return folder

    def drop_temps(self, outboxes: list) -> None:
        """Remove what a killed process left while it wrote a record, a
        snapshot, a journal or a status file. Everybody writes those under
        :meth:`lock`, and whoever calls this holds it. Then the directories of
        :meth:`private_temp` whose process is gone."""
        for name in os.listdir(self._p("temp")):
            folder = self._p("temp", name)
            try:
                dfd = fsops.open_dir_nofollow(folder)
            except (OSError, fsops.FsError):
                continue
            try:
                fcntl.flock(dfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(folder, ignore_errors=True)
            except BlockingIOError:
                pass  # in use
            finally:
                os.close(dfd)
        for path in [self._p(sub) for sub in ("proposals", "blobs", "journal")] + outboxes:
            try:
                dfd = fsops.open_dir_nofollow(path)
            except (OSError, fsops.FsError):
                continue
            try:
                for name in os.listdir(dfd):
                    if name.startswith(".boxa-review-") and name.endswith(".tmp"):
                        try:
                            fsops.unlink_at(dfd, name)
                        except OSError:
                            pass  # a Container can put a directory into its outbox
            finally:
                os.close(dfd)

    # --- server info and launch tickets ------------------------------------

    def write_server_info(self, doc: dict) -> None:
        self._write_json(self._p("server.json"), doc)

    def read_server_info(self) -> Optional[dict]:
        return self._read_json(self._p("server.json"))

    def clear_server_info(self, instance: str) -> None:
        info = self.read_server_info()
        if info and info.get("instance") == instance:
            try:
                os.unlink(self._p("server.json"))
            except FileNotFoundError:
                pass

    def create_ticket(self, instance: str, next_path: str,
                      ttl: Optional[float] = TICKET_TTL_SECONDS) -> str:
        """Mint a single-use launch secret; only its hash is written. Without
        a ``ttl`` it lives until :meth:`drop_ticket` or the end of the server."""
        secret = secrets.token_urlsafe(32)
        # ``ends`` counts. A server from before an update reads ``expires``.
        doc = {"instance": instance, "ends": None if ttl is None else since_boot() + ttl,
               "expires": None if ttl is None else self.clock() + ttl, "next": next_path}
        dfd = fsops.open_dir_nofollow(self._p("tickets"))
        try:
            name = sha256(secret.encode())
            tmp = fsops.create_temp_at(dfd, json.dumps(doc).encode())
            os.rename(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        finally:
            os.close(dfd)
        return secret

    def consume_ticket(self, secret: str, instance: str) -> Optional[str]:
        """Exchange a launch secret once. Returns its ``next`` path or None.

        The unlink is the consumption: of two concurrent exchanges only one
        removes the file, so a replay always fails. What stays is a note of
        where the link led, which opens nothing.
        """
        if not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
            return None
        name = sha256(secret.encode())
        dfd = fsops.open_dir_nofollow(self._p("tickets"))
        try:
            try:
                raw = fsops.read_regular_at(dfd, name, 4096)
            except fsops.FsError:
                raw = None
            if raw is None:
                return None
            if not fsops.unlink_at(dfd, name):
                return None
            fsops.write_atomic_at(dfd, name + ".used", raw)
        finally:
            os.close(dfd)
        try:
            doc = json.loads(raw)
        except ValueError:
            return None
        ends = doc.get("ends", 0)
        if doc.get("instance") != instance or (ends is not None and since_boot() > ends):
            return None
        nxt = doc.get("next", "/")
        return nxt if isinstance(nxt, str) else "/"

    def has_ticket(self, secret_hash: str) -> bool:
        return os.path.exists(os.path.join(self._p("tickets"), secret_hash))

    def drop_ticket(self, secret_hash: str) -> None:
        """End a link. One that was used already stays a used one."""
        path = os.path.join(self._p("tickets"), secret_hash)
        try:
            os.rename(path, path + ".ended")
        except FileNotFoundError:
            pass

    def spent_ticket(self, secret: str, instance: str) -> Optional[tuple]:
        """``(page, was it used)`` of a link that opens nothing any more; None
        when it is unknown."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
            return None
        for end in (".used", ".ended"):
            doc = self._read_json(self._p("tickets", sha256(secret.encode()) + end)) or {}
            if doc.get("instance") == instance and isinstance(doc.get("next"), str):
                return doc["next"], end == ".used"
        return None

    def prune_tickets(self) -> None:
        tdir = self._p("tickets")
        instance = (self.read_server_info() or {}).get("instance")
        for name in os.listdir(tdir):
            path = os.path.join(tdir, name)
            try:
                doc = self._read_json(path) or {}
                if instance is None or doc.get("instance") != instance:
                    over = self.clock() - os.lstat(path).st_mtime > TICKET_TTL_SECONDS
                else:
                    # One without an end belongs to a notification of the running
                    # server, and a spent one explains itself until it ends.
                    ends = doc.get("ends", 0)
                    over = ends is not None and since_boot() > ends \
                        and not name.endswith((".used", ".ended"))
                if over:
                    os.unlink(path)
            except FileNotFoundError:
                pass

    # --- retention ----------------------------------------------------------

    def gc(self) -> list:
        """Delete records older than the retention and unreferenced blobs.

        Returns the ids of deleted records. A pending record that reaches
        the retention is dropped as "no answer": nothing is applied. One with a
        journal stays, because its approval may have been interrupted after the
        change was applied, and recovery needs the record.
        """
        removed = []
        with self.lock():
            now = self.clock()
            live_blobs = set()
            journals = self.journals()
            interrupted = {doc.get("record_id") for doc in journals}
            for rec in self.records():
                last = max(rec.get("created_at", 0), rec.get("decided_at") or 0)
                if now - last > RETENTION_SECONDS and rec["id"] not in interrupted:
                    os.unlink(self._p("proposals", rec["id"] + ".json"))
                    removed.append(rec["id"])
                    continue
                if rec.get("state") == PENDING or not rec.get("secret"):
                    live_blobs.update(b for b in (rec.get("base_sha256"), rec.get("new_sha256")) if b)
            for doc in journals:
                live_blobs.update(b for b in (doc.get("expected_sha256"), doc.get("new_sha256")) if b)
            for name in os.listdir(self._p("blobs")):
                if _SHA_RE.match(name) and name not in live_blobs:
                    self.delete_blob(name)
            self.prune_tickets()
        return removed
