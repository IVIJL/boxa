"""Descriptor-relative file operations that never follow a symlink.

Everything that touches a path a Container may influence (an outbox, a target
inside a Project) goes through a directory descriptor opened component by
component with ``O_NOFOLLOW``. A swapped symlink therefore fails the open
instead of redirecting a read or a write to another host file.
"""

from __future__ import annotations

import errno
import os
import secrets
import stat
from typing import Optional

__all__ = [
    "FsError",
    "NotRegular",
    "TooLarge",
    "open_dir_nofollow",
    "read_regular_at",
    "read_regular",
    "write_atomic_at",
    "write_atomic",
    "replace_regular_at",
    "fsync_dir",
    "unlink_at",
]

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class FsError(Exception):
    """A path is not what the caller requires."""


class NotRegular(FsError):
    """The entry exists but is not a regular file (symlink, FIFO, dir...)."""


class TooLarge(FsError):
    """The file exceeds the caller's byte limit."""


def open_dir_nofollow(path: str) -> int:
    """Open an absolute directory path, refusing a symlink in any component."""
    if not os.path.isabs(path):
        raise FsError("path must be absolute")
    parts = [p for p in os.path.normpath(path).split(os.sep) if p]
    fd = os.open("/", _DIR_FLAGS)
    try:
        for part in parts:
            try:
                nxt = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise FsError("path component is not a plain directory") from exc
                raise
            # Renamed before it is closed: an interrupt can arrive right after
            # the close, and the handler below must not close it again.
            above, fd = fd, nxt
            os.close(above)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_regular_at(dir_fd: int, name: str, limit: int) -> Optional[bytes]:
    """Read a regular file below ``dir_fd``; ``None`` when it does not exist.

    ``O_NONBLOCK`` keeps a planted FIFO from blocking the open; the type is
    checked on the opened descriptor, so nothing can be swapped in between.
    """
    _check_name(name)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EISDIR, errno.ENXIO):
            raise NotRegular("not a regular file") from exc
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise NotRegular("not a regular file")
        if st.st_size > limit:
            raise TooLarge("file too large")
        chunks = []
        remaining = limit + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > limit:
            raise TooLarge("file too large")
        return data
    finally:
        os.close(fd)


def read_regular(path: str, limit: int) -> Optional[bytes]:
    """:func:`read_regular_at` for an absolute path (no symlinks anywhere)."""
    parent, name = os.path.split(os.path.normpath(path))
    try:
        dfd = open_dir_nofollow(parent)
    except FileNotFoundError:
        return None
    try:
        return read_regular_at(dfd, name, limit)
    finally:
        os.close(dfd)


def fsync_dir(dir_fd: int) -> None:
    os.fsync(dir_fd)


def temp_name(prefix: str = ".boxa-review-") -> str:
    return f"{prefix}{secrets.token_hex(8)}.tmp"


def create_temp_at(dir_fd: int, data: bytes, mode: int = 0o600,
                   name: Optional[str] = None) -> str:
    """Create a new temporary file with ``data``, fsync'ed; return its name."""
    tmp = name or temp_name()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 mode, dir_fd=dir_fd)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fchmod(fd, mode)
        os.fsync(fd)
    finally:
        os.close(fd)
    return tmp


def write_atomic_at(dir_fd: int, name: str, data: bytes, mode: int = 0o600) -> None:
    """Temp file in the same directory, fsync, rename, fsync the directory.

    ``rename`` replaces a pre-planted symlink at ``name`` itself; it never
    writes through it.
    """
    _check_name(name)
    tmp = create_temp_at(dir_fd, data, mode)
    try:
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        unlink_at(dir_fd, tmp)
        raise
    os.fsync(dir_fd)


def write_atomic(path: str, data: bytes, mode: int = 0o600) -> None:
    parent, name = os.path.split(os.path.normpath(path))
    dfd = open_dir_nofollow(parent)
    try:
        write_atomic_at(dfd, name, data, mode)
    finally:
        os.close(dfd)


def replace_regular_at(dir_fd: int, name: str, data: bytes) -> None:
    """:func:`write_atomic_at` for a regular file that exists: the new one has
    its permissions, owner and group, or nothing is changed."""
    _check_name(name)
    old = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    if not stat.S_ISREG(old.st_mode):
        raise NotRegular("not a regular file")
    tmp = create_temp_at(dir_fd, data, old.st_mode & 0o777)
    try:
        new = os.stat(tmp, dir_fd=dir_fd, follow_symlinks=False)
        if (new.st_uid, new.st_gid) != (old.st_uid, old.st_gid):
            os.chown(tmp, old.st_uid, old.st_gid, dir_fd=dir_fd, follow_symlinks=False)
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        unlink_at(dir_fd, tmp)
        raise
    os.fsync(dir_fd)


def unlink_at(dir_fd: int, name: str) -> bool:
    try:
        os.unlink(name, dir_fd=dir_fd)
        return True
    except FileNotFoundError:
        return False


def _check_name(name: str) -> None:
    if not name or name in (".", "..") or "/" in name or "\0" in name:
        raise FsError("invalid file name")
