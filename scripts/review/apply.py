"""Journaled, atomic activation of an approved version, and crash recovery.

Steps of :func:`activate` (each followed by a named checkpoint)::

    1. recheck: the target still holds exactly the expected base
    2. journal: write journal/<op>.json naming destination, base, new, temp
                                                       -> "journaled"
    3. temp:    write the new bytes from the host's own snapshot into a
                temporary file in the destination directory, fsync
                                                       -> "temp-written"
    4. recheck again, then rename temp over the target, fsync the directory
                                                       -> "renamed"
    5. record:  the caller's ``finish`` marks the record applied
                                                       -> "recorded"
    6. remove the journal

The rename is the single activation point. A crash before it leaves the old
version active, a crash after it leaves the new version active; there is no
partial content in between. :func:`recover` runs at service start, before each
decision and in each ``boxa review`` command that lists or shows: it deletes a
leftover temp file, then decides by the target's current digest whether the
rename happened (finish the record) or not (the decision did not take effect;
the proposal returns to pending and needs a new approval).
"""

from __future__ import annotations

import os
import stat
from typing import Callable, Optional

from . import fsops
from .store import MAX_BLOB_BYTES, Store, StoreError, sha256

__all__ = ["Conflict", "activate", "recover", "CHECKPOINTS", "current_digest"]

CHECKPOINTS = ("journaled", "temp-written", "renamed", "recorded")


class Conflict(Exception):
    """The target is not in the state the decision was made against."""


def _checkpoint(name: str) -> None:
    """Test seam: crash tests replace this to kill the process at ``name``."""


def _read_current(dfd: int, name: str) -> Optional[bytes]:
    try:
        return fsops.read_regular_at(dfd, name, MAX_BLOB_BYTES)
    except fsops.NotRegular:
        raise Conflict("the target is not a regular file") from None
    except fsops.TooLarge:
        raise Conflict("the target is larger than the review limit") from None


def _open_parent(destination: str) -> tuple:
    parent, name = os.path.split(destination)
    try:
        return fsops.open_dir_nofollow(parent), name
    except (fsops.FsError, FileNotFoundError, NotADirectoryError):
        raise Conflict("the target directory is missing or not a plain directory") from None


def current_digest(destination: str) -> tuple:
    """``(digest or None, bytes or None)`` of the target; Conflict if unusable."""
    dfd, name = _open_parent(destination)
    try:
        data = _read_current(dfd, name)
    finally:
        os.close(dfd)
    return (None if data is None else sha256(data)), data


def activate(store: Store, journal: dict, finish: Callable[[], None]) -> None:
    """Activate ``journal['new_sha256']`` at ``journal['destination']``.

    ``journal`` carries ``op_id``, ``destination``, ``expected_sha256`` (None
    for "no file") and ``new_sha256`` plus anything :func:`recover` needs to
    finish the caller's record. Raises :class:`Conflict` when the target no
    longer matches; nothing is changed then.
    """
    content = store.get_blob(journal["new_sha256"])
    if content is None:
        raise StoreError("the approved snapshot is missing from host storage")
    dfd, name = _open_parent(journal["destination"])
    try:
        current = _read_current(dfd, name)
        if (None if current is None else sha256(current)) != journal["expected_sha256"]:
            raise Conflict("the target changed since the diff was shown")
        try:
            mode = stat.S_IMODE(os.stat(name, dir_fd=dfd, follow_symlinks=False).st_mode)
        except FileNotFoundError:
            mode = journal.get("mode_new", 0o644)
        tmp = fsops.temp_name()
        store.write_journal(journal["op_id"], dict(journal, temp=tmp))
        _checkpoint("journaled")
        fsops.create_temp_at(dfd, content, mode, name=tmp)
        _checkpoint("temp-written")
        try:
            current = _read_current(dfd, name)
            if (None if current is None else sha256(current)) != journal["expected_sha256"]:
                raise Conflict("the target changed while the change was being applied")
            os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        except Exception:
            fsops.unlink_at(dfd, tmp)
            store.remove_journal(journal["op_id"])
            raise
        # An interrupt may come before or after the rename. The journal stays,
        # so :func:`recover` finds out which.
        os.fsync(dfd)
        _checkpoint("renamed")
    finally:
        os.close(dfd)
    finish()
    _checkpoint("recorded")
    store.remove_journal(journal["op_id"])


def recover(store: Store, on_applied: Callable[[dict], None],
            on_not_applied: Callable[[dict], None]) -> list:
    """Resolve every journal left by a crash. Returns ``(op_id, outcome)``."""
    outcomes = []
    with store.lock():
        for journal in store.journals():
            op_id = journal.get("op_id")
            outcome = "not-applied"
            current_sha = None
            try:
                dfd, name = _open_parent(journal["destination"])
            except Conflict:
                dfd = None
            if dfd is not None:
                try:
                    tmp = journal.get("temp")
                    if isinstance(tmp, str) and tmp.startswith(".boxa-review-") and "/" not in tmp:
                        try:
                            if stat.S_ISREG(os.stat(tmp, dir_fd=dfd, follow_symlinks=False).st_mode):
                                fsops.unlink_at(dfd, tmp)
                                os.fsync(dfd)
                        except FileNotFoundError:
                            pass
                    try:
                        current = _read_current(dfd, name)
                    except Conflict:
                        current = None
                    current_sha = None if current is None else sha256(current)
                    if current is not None and current_sha == journal.get("new_sha256"):
                        outcome = "applied"
                finally:
                    os.close(dfd)
            journal = dict(journal, current_sha256=current_sha)
            if outcome == "applied":
                on_applied(journal)
            else:
                on_not_applied(journal)
            store.remove_journal(op_id)
            outcomes.append((op_id, outcome))
    return outcomes
