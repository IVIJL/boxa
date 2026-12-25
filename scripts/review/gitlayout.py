"""Layout L3 for a Shared checkout's Git directory (ADR 0040, issue 04).

The host's fixed Git inputs move into a **Protected store**,
``<project>/.git/boxa-protected``. Relative links replace them at their usual
paths. Plain host Git follows the links for reads and writes, so the user's
``git config``, ``git push -u`` and hooks keep working and the layout stays
intact (issue 01: P20, R03, H06).

Host side (``boxa review git-layout ...``):

  * :func:`convert` checks the repository, then moves ``config``,
    ``config.worktree``, ``hooks``, ``commondir``, ``remotes`` and
    ``branches`` (and those of every existing submodule gitdir) into the
    store. Every file enters the store as a fresh copy (link count one, so
    no name made earlier reaches it), then an atomic swap puts the link in
    place, so Git never sees a file missing. Each submodule's ``.git``
    pointer, protected by a read-only mount outside the store, gets a fresh
    inode as well. The full :func:`check` must
    pass before the layout counts as complete. A failure at any step undoes
    the steps done so far; a crash leaves a manifest that :func:`revert`
    completes.
  * :func:`revert` moves everything back. It works from the state on disk,
    so it also finishes an interrupted conversion.
  * :func:`check` verifies the layout on disk and lists what it cannot
    protect (linked worktrees, hooks that call Project files).
  * :func:`mount_plan` lists the Container mounts: the store read-only,
    ``.git`` and every ancestor of a protected entry self-bound so they
    cannot be renamed, each submodule pointer read-only, and the links that
    the Container root phase pins.

Container side:

  * :func:`pin` (root phase only) pins each link with
    ``open_tree(OPEN_TREE_CLONE | AT_SYMLINK_NOFOLLOW)`` and ``move_mount``.
    Unlink and rename of a pinned link fail with ``EBUSY``. It then runs
    :func:`verify_view` and fails when anything is missing.
  * :func:`protect` (root, in the MCP broker's own mount namespace) first
    makes the mounts of the plan that the view lacks, then does the same.
    The broker mounts the Project a second time with an idmap, which covers
    every mount below it (issue 16).
  * :func:`verify_view` checks this process's mount table. A view without
    the mounts (a standalone Dev Container, another Container, a host-engine
    ``docker run``) is reported as unprotected; no protection is claimed
    there.

Unsupported repository layouts are refused before anything changes: a
``.git`` file, a bare repository, ``core.worktree``, ``core.hooksPath``,
includes, linked worktrees, nested submodules, hooks that are symlinks, and
Projects on a Windows drive under ``/mnt``.
"""

from __future__ import annotations

import ctypes
import errno
import json
import os
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import fsops
from .gitcheck import GIT_HOOKS, HELPERS_DIR, STORE_NAME, check_config, check_destinations, \
    check_script, git_env, parse_config

__all__ = [
    "LayoutError",
    "STORE_NAME",
    "MANIFEST_NAME",
    "convert",
    "revert",
    "check",
    "mount_plan",
    "pin",
    "protect",
    "verify_view",
    "environment",
    "ENVIRONMENTS",
    "load_manifest",
    "main",
]

MANIFEST_NAME = "layout.json"
README_NAME = "README.txt"
LAYOUT_SCHEMA = "boxa.git-layout/1"
_MAIN_ITEMS = (("config", "file", None), ("config.worktree", "file", b""),
               ("hooks", "dir", True), ("commondir", "file", b".\n"),
               ("remotes", "dir", True), ("branches", "dir", True))
_SUB_ITEMS = (("config", "file", None), ("config.worktree", "file", b""),
              ("hooks", "dir", True), ("commondir", "file", b".\n"),
              ("remotes", "dir", True), ("branches", "dir", True))
_BACKUP_PREFIX = ".boxa-layout-old-"
# An original directory on its way out: renamed here in one step after the
# link is in place, so a crash while deleting it never leaves a partial
# directory that looks like the original.
_TRASH_PREFIX = ".boxa-layout-trash-"
# A fresh copy of a submodule pointer before it replaces the pointer.
_POINTER_NEW = ".git.boxa-layout-new"

README_TEXT = """\
This directory is the Protected store of a Boxa Shared checkout (ADR 0040).

The Git configuration, hooks and helpers that the host runs live here. A
Container can read them but cannot change, rename or replace them, so a
write such as `git config`, `git remote add`, `git branch -u` or editing a
hook fails there with "Read-only file system" or "Device or resource busy".

To change them from a Container, propose the change for host review:

  boxa-review git status                       explain the protection here
  boxa-review git config <git config args>     propose a configuration change
  boxa-review git hook NAME --new FILE         propose a hook
  boxa-review git helper NAME --new FILE       propose a helper a hook calls
  boxa-review git set-upstream REMOTE/BRANCH   track a branch (automatic when safe)

The user approves or rejects each change on the host. Nothing changes
before that.
"""


class LayoutError(Exception):
    def __init__(self, message: str, code: str = "unsupported") -> None:
        super().__init__(message)
        self.code = code


def _checkpoint(name: str) -> None:
    """Test seam: failure tests raise here to interrupt the conversion."""


# --- small helpers ----------------------------------------------------------------

def _gitdir(project: str) -> str:
    return os.path.join(project, ".git")


def store_dir(project: str) -> str:
    return os.path.join(project, ".git", STORE_NAME)


def _fsync_dir(path: str) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_cfg(path: str) -> list:
    try:
        data = fsops.read_regular(path, 1024 * 1024)
    except fsops.FsError:
        raise LayoutError(f"{path} is not a regular file") from None
    if data is None:
        return []
    entries = parse_config(data)
    if entries is None:
        raise LayoutError(f"{path} is not valid Git configuration")
    return entries


def _cfg_get(entries: list, key: str) -> Optional[str]:
    found = None
    for k, v in entries:
        if k.lower() == key:
            found = v
    return found


def _check_cfg_layout(entries: list, where: str) -> None:
    for key, value in entries:
        low = key.lower()
        section = low.split(".", 1)[0]
        if section in ("include", "includeif"):
            raise LayoutError(f"{where} has {key}; an include reads a file outside the Protected "
                              "store. Remove it or move its content into the configuration.")
        if low == "core.hookspath":
            raise LayoutError(f"{where} sets core.hooksPath = {value!r}. Git would run hooks from "
                              "there instead of the Protected store. Unset it first.")
        if low == "core.bare" and value.strip().lower() in ("true", "yes", "on", "1"):
            raise LayoutError(f"{where}: a bare repository is not a Shared checkout")


def _check_cfg_file(path: str, where: str) -> None:
    """An optional configuration file: absent, or regular and layout-safe."""
    t = _entry_type(path)
    if t not in (None, "file"):
        raise LayoutError(f"{where} is not a regular file")
    if t == "file":
        _check_cfg_layout(_read_cfg(path), where)


def _relink(depth: int, rel_store: str) -> str:
    return "/".join([".."] * depth + [STORE_NAME, rel_store])


@dataclass(frozen=True)
class _Item:
    link: str        # path relative to .git
    store: str       # path relative to the store
    type: str        # file | dir
    created: bool    # did not exist before the conversion
    target: str      # text of the link
    content: Optional[str] = None  # created file content (text)

    def to_doc(self) -> dict:
        return {"link": self.link, "store": self.store, "type": self.type,
                "created": self.created, "target": self.target, "content": self.content}

    @staticmethod
    def from_doc(doc: dict) -> "_Item":
        return _Item(doc["link"], doc["store"], doc["type"], bool(doc["created"]),
                     doc["target"], doc.get("content"))


# --- preflight ----------------------------------------------------------------------

def _entry_type(path: str) -> Optional[str]:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(st.st_mode):
        return "link"
    if stat.S_ISDIR(st.st_mode):
        return "dir"
    if stat.S_ISREG(st.st_mode):
        return "file"
    return "other"


def _check_hooks_dir(path: str, where: str) -> None:
    kind = _entry_type(path)
    if kind is None:
        return
    if kind != "dir":
        raise LayoutError(f"{where} is not a plain directory")
    for name in os.listdir(path):
        t = _entry_type(os.path.join(path, name))
        if t == "link":
            raise LayoutError(f"{where}/{name} is a symlink. A hook that points elsewhere would "
                              "run a file the Container can change. Replace it with a copy first.")
        if t != "file":
            raise LayoutError(f"{where}/{name} is not a regular file")


def _find_submodules(gitdir: str) -> list:
    """Gitdirs below .git/modules as names (``libs/sub``); refuse nesting."""
    root = os.path.join(gitdir, "modules")
    kind = _entry_type(root)
    if kind is None:
        return []
    if kind != "dir":
        raise LayoutError(".git/modules is not a plain directory")
    found = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if "HEAD" in filenames and "objects" in dirnames:
            name = os.path.relpath(dirpath, root)
            if os.path.isdir(os.path.join(dirpath, "modules")):
                raise LayoutError(f"submodule {name} has nested submodules; they are not supported "
                                  "yet (issue 11)")
            found.append(name)
            dirnames[:] = []
            continue
        for d in dirnames:
            if os.path.islink(os.path.join(dirpath, d)):
                raise LayoutError(f"{os.path.join(dirpath, d)} is a symlink")
    return sorted(found)


def _submodule_plan(project: str, gitdir: str, name: str) -> dict:
    sgd = os.path.join(gitdir, "modules", name)
    where = f".git/modules/{name}/config"
    if _entry_type(os.path.join(sgd, "config")) != "file":
        raise LayoutError(f"{where} is missing or not a regular file")
    entries = _read_cfg(os.path.join(sgd, "config"))
    _check_cfg_layout(entries, where)
    _check_cfg_file(os.path.join(sgd, "config.worktree"), f".git/modules/{name}/config.worktree")
    if _entry_type(os.path.join(sgd, "commondir")) is not None:
        raise LayoutError(f".git/modules/{name}/commondir exists; that gitdir shares another "
                          "repository's objects and is not supported")
    for d in ("hooks", "remotes", "branches"):
        _check_hooks_dir(os.path.join(sgd, d), f".git/modules/{name}/{d}")
    if _entry_type(os.path.join(sgd, "worktrees")) == "dir" and \
            os.listdir(os.path.join(sgd, "worktrees")):
        raise LayoutError(f"submodule {name} has linked worktrees; not supported yet (issue 11)")
    worktree = _cfg_get(entries, "core.worktree")
    wt_rel = None
    if worktree:
        wt = os.path.normpath(os.path.join(sgd, worktree))
        if not wt.startswith(project + "/"):
            raise LayoutError(f"submodule {name} has its work tree outside the Project")
        wt_rel = os.path.relpath(wt, project)
        cur = project
        for part in wt_rel.split("/"):
            cur = os.path.join(cur, part)
            if _entry_type(cur) != "dir":
                raise LayoutError(f"{os.path.relpath(cur, project)} (above or at submodule {name}) "
                                  "is not a plain directory")
        pointer = os.path.join(project, wt_rel, ".git")
        if _entry_type(pointer) != "file":
            raise LayoutError(f"{wt_rel}/.git is not a gitdir pointer file")
        data = fsops.read_regular(pointer, 4096) or b""
        text = data.decode("utf-8", "replace").strip()
        if not text.startswith("gitdir: "):
            raise LayoutError(f"{wt_rel}/.git is not a gitdir pointer file")
        target = os.path.normpath(os.path.join(project, wt_rel, text[8:]))
        if os.path.realpath(target) != os.path.realpath(sgd):
            raise LayoutError(f"{wt_rel}/.git does not point at .git/modules/{name}")
    return {"name": name, "gitdir": f"modules/{name}", "worktree": wt_rel,
            "core_worktree": worktree}


def preflight(project: str) -> dict:
    """Check that ``project`` is a supported layout; return the conversion plan."""
    if not os.path.isabs(project) or os.path.realpath(project) != os.path.normpath(project):
        raise LayoutError("the Project path must be absolute and contain no symlinks")
    parts = project.split("/")
    if len(parts) > 2 and parts[1] == "mnt" and len(parts[2]) == 1:
        raise LayoutError("Projects on a Windows drive under /mnt have no evidence for this "
                          "layout (drvfs); keep the Project on the WSL filesystem")
    if not os.path.isdir(project):
        raise LayoutError("the Project path is not a directory")
    gitdir = _gitdir(project)
    kind = _entry_type(gitdir)
    if kind == "file":
        raise LayoutError(".git is a file (a linked worktree or a submodule checkout). Convert "
                          "the main checkout instead.")
    if kind != "dir":
        raise LayoutError("the Project has no .git directory")
    if _entry_type(os.path.join(gitdir, STORE_NAME)) is not None:
        raise LayoutError("the Protected store already exists; run `check`, or `revert` first",
                          code="exists")
    if _entry_type(os.path.join(gitdir, "config")) != "file":
        raise LayoutError(".git/config is missing or not a regular file")
    entries = _read_cfg(os.path.join(gitdir, "config"))
    _check_cfg_layout(entries, ".git/config")
    if _cfg_get(entries, "core.worktree"):
        raise LayoutError(".git/config sets core.worktree; a redirected work tree is not "
                          "supported")
    if _entry_type(os.path.join(gitdir, "commondir")) is not None:
        raise LayoutError(".git/commondir exists; this is not a main Git directory")
    _check_cfg_file(os.path.join(gitdir, "config.worktree"), ".git/config.worktree")
    _check_hooks_dir(os.path.join(gitdir, "hooks"), ".git/hooks")
    for name in ("remotes", "branches"):
        _check_hooks_dir(os.path.join(gitdir, name), f".git/{name}")
    wts = os.path.join(gitdir, "worktrees")
    if _entry_type(wts) == "dir" and os.listdir(wts):
        raise LayoutError("the checkout has linked worktrees. Their pointers cannot be protected "
                          "yet (issue 11); remove them or wait for that issue.")
    subs = [_submodule_plan(project, gitdir, n) for n in _find_submodules(gitdir)]
    items = []
    for name, typ, create in _MAIN_ITEMS:
        exists = _entry_type(os.path.join(gitdir, name)) is not None
        if create is None and not exists:
            raise LayoutError(f".git/{name} is missing")
        content = create.decode() if isinstance(create, bytes) and not exists else None
        items.append(_Item(name, name, typ, not exists, _relink(0, name), content))
    for sub in subs:
        depth = 1 + sub["name"].count("/") + 1
        for name, typ, create in _SUB_ITEMS:
            link = f"{sub['gitdir']}/{name}"
            exists = _entry_type(os.path.join(gitdir, link)) is not None
            if create is None and not exists:
                raise LayoutError(f".git/{link} is missing")
            content = create.decode() if isinstance(create, bytes) and not exists else None
            items.append(_Item(link, link, typ, not exists, _relink(depth, link), content))
    for it in items:
        odir, oname = os.path.split(os.path.join(gitdir, it.link))
        for prefix in (_BACKUP_PREFIX, _TRASH_PREFIX):
            left = os.path.join(odir, prefix + oname)
            if _entry_type(left) is not None:
                raise LayoutError(f".git/{os.path.relpath(left, gitdir)} is left from an earlier "
                                  "conversion; move it away first")
    for sub in subs:
        if sub["worktree"] and _entry_type(os.path.join(project, sub["worktree"],
                                                        _POINTER_NEW)) is not None:
            raise LayoutError(f"{sub['worktree']}/{_POINTER_NEW} is left from an earlier "
                              "conversion; move it away first")
    return {"schema": LAYOUT_SCHEMA, "state": "converting", "project": project,
            "items": [i.to_doc() for i in items], "submodules": subs,
            "created_at": time.time()}


# --- manifest -----------------------------------------------------------------------

def _write_manifest(project: str, doc: dict) -> None:
    fsops.write_atomic(os.path.join(store_dir(project), MANIFEST_NAME),
                       json.dumps(doc, sort_keys=True, indent=1).encode(), 0o644)


def load_manifest(project: str) -> Optional[dict]:
    try:
        raw = fsops.read_regular(os.path.join(store_dir(project), MANIFEST_NAME), 1024 * 1024)
    except (fsops.FsError, OSError):
        raise LayoutError("the Protected store manifest is not a regular file",
                          code="broken") from None
    if raw is None:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        raise LayoutError("the Protected store manifest is not valid JSON", code="broken") from None
    if not isinstance(doc, dict) or doc.get("schema") != LAYOUT_SCHEMA \
            or not isinstance(doc.get("items"), list):
        raise LayoutError("the Protected store manifest has an unknown format", code="broken")
    for it in doc["items"]:
        if not isinstance(it, dict):
            raise LayoutError("the Protected store manifest has an unknown format", code="broken")
        for key in ("link", "store"):
            val = it.get(key)
            if not isinstance(val, str) or val.startswith("/") or ".." in val.split("/") \
                    or os.path.normpath(val) != val:
                raise LayoutError("the Protected store manifest names a path outside .git",
                                  code="broken")
    return doc


# --- convert / revert ------------------------------------------------------------------

def _swap_in_link(directory: str, name: str, target: str) -> None:
    """Atomically replace ``directory/name`` with a symlink to ``target``."""
    tmp = os.path.join(directory, f".boxa-layout-{os.getpid()}-{name.replace('/', '_')}.tmp")
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    os.symlink(target, tmp)
    os.replace(tmp, os.path.join(directory, name))


def _copy_fresh(src: str, dest: str) -> None:
    """Copy a regular file to a new inode with the same mode.

    Everything that enters the Protected store is a copy: a hard link the
    Container made to the original before the conversion would otherwise
    keep a writable name for the protected file.
    """
    sfd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(sfd)
        if not stat.S_ISREG(st.st_mode):
            raise LayoutError(f"{src} is not a regular file", code="failed")
        dfd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600)
        try:
            while True:
                chunk = os.read(sfd, 1 << 16)
                if not chunk:
                    break
                view = memoryview(chunk)
                while view:
                    view = view[os.write(dfd, view):]
            os.fchmod(dfd, stat.S_IMODE(st.st_mode))
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        os.close(sfd)


def _remove_flat_dir(path: str, label: Optional[str] = None) -> None:
    """Remove a directory of regular files (a store copy or a discarded
    original). ``label``: name the steps for the failure tests."""
    for name in sorted(os.listdir(path)):
        entry = os.path.join(path, name)
        if _entry_type(entry) != "file":
            raise LayoutError(f"{entry} is not a regular file; resolve by hand", code="broken")
        os.unlink(entry)
        if label:
            _checkpoint(f"remove:{label}:{name}")
    os.rmdir(path)


def _convert_item(gitdir: str, store: str, item: _Item) -> None:
    orig = os.path.join(gitdir, item.link)
    dest = os.path.join(store, item.store)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    odir, oname = os.path.split(orig)
    if item.created:
        if item.type == "dir":
            os.mkdir(dest, 0o755)
        else:
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            try:
                os.write(fd, (item.content or "").encode())
                os.fsync(fd)
            finally:
                os.close(fd)
        _checkpoint(f"store:{item.link}")
        os.symlink(item.target, orig)
    elif item.type == "file":
        # A fresh copy, then swap the old name for the link: Git sees the
        # file at every instant.
        _copy_fresh(orig, dest)
        _checkpoint(f"store:{item.link}")
        _swap_in_link(odir, oname, item.target)
    else:
        os.mkdir(dest, 0o700)
        os.chmod(dest, stat.S_IMODE(os.lstat(orig).st_mode))
        for name in sorted(os.listdir(orig)):
            _copy_fresh(os.path.join(orig, name), os.path.join(dest, name))
        _fsync_dir(dest)
        _checkpoint(f"store:{item.link}")
        backup = os.path.join(odir, _BACKUP_PREFIX + oname)
        os.rename(orig, backup)
        _checkpoint(f"aside:{item.link}")
        os.symlink(item.target, orig)
        _fsync_dir(odir)
        _checkpoint(f"swap:{item.link}")
        # One rename marks the original as discarded before any file of it
        # goes; revert then knows the store copy is the complete one.
        trash = os.path.join(odir, _TRASH_PREFIX + oname)
        os.rename(backup, trash)
        _fsync_dir(odir)
        _checkpoint(f"discard:{item.link}")
        _remove_flat_dir(trash, label=item.link)
    _fsync_dir(odir)
    _checkpoint(f"link:{item.link}")


def _revert_item(gitdir: str, store: str, item: _Item, interrupted: bool) -> None:
    """``interrupted``: the conversion never completed, so an original that is
    still in place is authoritative and its store copy can go."""
    orig = os.path.join(gitdir, item.link)
    dest = os.path.join(store, item.store)
    odir, oname = os.path.split(orig)
    okind, dkind = _entry_type(orig), _entry_type(dest)
    backup = os.path.join(odir, _BACKUP_PREFIX + oname)
    trash = os.path.join(odir, _TRASH_PREFIX + oname)
    if item.type == "dir" and not item.created and _entry_type(trash) == "dir":
        # Stopped while deleting the discarded original: the link and the
        # complete store copy are in place. Finish the deletion.
        _remove_flat_dir(trash)
        _fsync_dir(odir)
    if item.type == "dir" and not item.created and _entry_type(backup) == "dir":
        # Stopped after moving the original directory aside: put it back and
        # drop the copy.
        if okind == "link":
            if os.readlink(orig) != item.target:
                raise LayoutError(f".git/{item.link} is a link that Boxa did not create",
                                  code="broken")
            os.unlink(orig)
        elif okind is not None:
            raise LayoutError(f".git/{item.link} and {_BACKUP_PREFIX}{oname} both exist; "
                              "resolve by hand", code="broken")
        os.rename(backup, orig)
        if dkind == "dir":
            _remove_flat_dir(dest)
        _fsync_dir(odir)
        return
    if okind == "link":
        if os.readlink(orig) != item.target:
            raise LayoutError(f".git/{item.link} is a link that Boxa did not create", code="broken")
        if dkind == "file" and not item.created:
            tmp = os.path.join(odir, f".boxa-layout-{os.getpid()}-revert.tmp")
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            os.link(dest, tmp)
            os.replace(tmp, orig)  # the link is replaced by the file atomically
            os.unlink(dest)
        else:
            os.unlink(orig)
        okind, dkind = _entry_type(orig), _entry_type(dest)
    if dkind is None:
        return
    if okind is None:
        if item.created and dkind == "dir" and not os.listdir(dest):
            os.rmdir(dest)
        elif item.created and dkind == "file" and \
                (fsops.read_regular(dest, 1024 * 1024) or b"").decode("utf-8", "replace") \
                == (item.content or ""):
            os.unlink(dest)
        else:
            os.rename(dest, orig)  # keep anything the host added since
    elif okind == "file" and dkind == "file" and (
            interrupted or os.lstat(orig).st_ino == os.lstat(dest).st_ino):
        os.unlink(dest)  # the copy was never swapped in, or the revert stopped
    elif okind == "dir" and dkind == "dir" and interrupted and not item.created:
        _remove_flat_dir(dest)  # the copy was never swapped in
    else:
        raise LayoutError(f".git/{item.link} and its stored copy both exist; resolve by hand",
                          code="broken")
    _fsync_dir(odir)


def _renew_pointer(project: str, worktree: str) -> None:
    """Give a submodule's ``.git`` pointer a fresh inode.

    The pointer stays in the work tree behind a read-only mount; a hard
    link made to it before the conversion would otherwise keep a writable
    name for it. The content is unchanged, so revert has nothing to restore.
    """
    wt = os.path.join(project, worktree)
    new = os.path.join(wt, _POINTER_NEW)
    _copy_fresh(os.path.join(wt, ".git"), new)
    _checkpoint(f"pointer-copy:{worktree}")
    os.replace(new, os.path.join(wt, ".git"))
    _fsync_dir(wt)
    _checkpoint(f"pointer:{worktree}")


def revert(project: str) -> list:
    """Move every protected entry back; finish an interrupted conversion."""
    project = os.path.normpath(project)
    gitdir, store = _gitdir(project), store_dir(project)
    if _entry_type(store) is None:
        raise LayoutError("this checkout has no Protected store", code="absent")
    if _entry_type(store) != "dir":
        raise LayoutError(".git/boxa-protected is not a plain directory", code="broken")
    doc = load_manifest(project)
    if doc is None:
        left = [n for n in os.listdir(store)
                if not (n.startswith(".boxa-review-") and n.endswith(".tmp"))]
        if left:
            raise LayoutError("the Protected store has no manifest; restore by hand",
                              code="broken")
        # A conversion interrupted before it wrote its manifest moved nothing.
        for name in os.listdir(store):
            os.unlink(os.path.join(store, name))
        os.rmdir(store)
        return []
    helpers = os.path.join(store, HELPERS_DIR)
    if _entry_type(helpers) == "dir" and os.listdir(helpers):
        raise LayoutError("the Protected store holds approved helpers "
                          f"({', '.join(sorted(os.listdir(helpers)))}). Approved hooks or "
                          "configuration may call them. Move them out of "
                          f"{helpers} and remove the references first.", code="helpers")
    done = []
    interrupted = doc.get("state") != "complete"
    for it in reversed([_Item.from_doc(d) for d in doc["items"]]):
        _revert_item(gitdir, store, it, interrupted)
        done.append(it.link)
    for sub in doc.get("submodules", []):
        new = os.path.join(project, sub.get("worktree") or "", _POINTER_NEW)
        if sub.get("worktree") and _entry_type(new) == "file":
            os.unlink(new)  # a copy that never replaced the pointer
    for sub in sorted((s["gitdir"] for s in doc.get("submodules", [])), key=len, reverse=True):
        path = os.path.join(store, sub)
        while path != store and _entry_type(path) == "dir" and not os.listdir(path):
            os.rmdir(path)
            path = os.path.dirname(path)
    for name in (README_NAME, MANIFEST_NAME):
        try:
            os.unlink(os.path.join(store, name))
        except FileNotFoundError:
            pass
    if _entry_type(helpers) == "dir":
        os.rmdir(helpers)
    left = os.listdir(store)
    if left:
        raise LayoutError(f"the Protected store still holds {sorted(left)}; nothing else was "
                          "lost, resolve by hand", code="broken")
    os.rmdir(store)
    _fsync_dir(gitdir)
    return done


def _host_git_ok(project: str) -> Optional[str]:
    proc = subprocess.run(["git", "--git-dir", _gitdir(project), "config", "--local", "--list"],
                          env=git_env(), capture_output=True, timeout=30)
    if proc.returncode != 0:
        return "host Git cannot read the configuration through the link"
    return None


def convert(project: str) -> dict:
    """Convert ``project``'s .git to layout L3. All or nothing."""
    project = os.path.normpath(project)
    plan = preflight(project)
    gitdir, store = _gitdir(project), store_dir(project)
    before = subprocess.run(["git", "--git-dir", gitdir, "config", "--local", "--list"],
                            env=git_env(), capture_output=True, timeout=30).stdout
    os.mkdir(store, 0o755)
    try:
        _write_manifest(project, plan)
        _checkpoint("manifest")
        for doc in plan["items"]:
            _convert_item(gitdir, store, _Item.from_doc(doc))
        for sub in plan["submodules"]:
            if sub["worktree"]:
                _renew_pointer(project, sub["worktree"])
        os.mkdir(os.path.join(store, HELPERS_DIR), 0o755)
        fsops.write_atomic(os.path.join(store, README_NAME), README_TEXT.encode(), 0o644)
        _checkpoint("complete")
        problem = _host_git_ok(project)
        after = subprocess.run(["git", "--git-dir", gitdir, "config", "--local", "--list"],
                               env=git_env(), capture_output=True, timeout=30).stdout
        if problem is None and after != before:
            problem = "the configuration Git reads changed during the conversion"
        if problem:
            raise LayoutError(problem, code="failed")
        # The full host check must pass before the layout counts as complete.
        errors = _check(project, "", True, pending=True)["errors"]
        if errors:
            raise LayoutError("the check of the converted layout failed: " + "; ".join(errors),
                              code="failed")
        plan["state"] = "complete"
        _write_manifest(project, plan)
        _fsync_dir(store)
    except BaseException as exc:
        try:
            if _entry_type(os.path.join(store, MANIFEST_NAME)) is None:
                # Nothing moved yet: only the empty store (and at most a
                # temporary manifest file) exists.
                for name in os.listdir(store):
                    if name.startswith(".boxa-review-") and name.endswith(".tmp"):
                        os.unlink(os.path.join(store, name))
                os.rmdir(store)
            else:
                revert(project)
        except Exception as rexc:  # noqa: BLE001 - report both, never hide the first
            raise LayoutError(f"setup failed ({exc}) and the rollback did not finish ({rexc}); "
                              "run `boxa review git-layout revert` again", code="failed") from exc
        if isinstance(exc, LayoutError):
            raise LayoutError(f"setup failed and was rolled back: {exc}", code="failed") from exc
        raise
    return plan


# --- host check -------------------------------------------------------------------------

def _single_name(path: str, shown: str, errors: list) -> None:
    """Every protected non-directory (store files, the links, submodule
    pointers) must have exactly one name: another one outside the protected
    mounts would stay writable."""
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) and st.st_nlink > 1:
        errors.append(f"{shown} has {st.st_nlink} names (hard links); a name outside the "
                      "protected mounts would stay writable")


# --- rebase state -----------------------------------------------------------------------------

REBASE_TODO = os.path.join("rebase-merge", "git-rebase-todo")
REBASE_STRATEGY = os.path.join("rebase-merge", "strategy")
SEQUENCER_OPTS = os.path.join("sequencer", "opts")
_TODO_LIMIT = 4 * 1024 * 1024
_OPTS_LIMIT = 64 * 1024
# Merge strategies Git carries out itself: ``ort`` and ``recursive`` in
# process, the others with programs from Git's own exec path, which Git puts
# before ``PATH``. Any other name makes the next pick of a rebase or
# cherry-pick run ``git-merge-NAME``: from ``PATH``, or, for a name with a
# ``/``, as a path below the top of the work tree, which the Container can
# write (issue 15, measured with Git 2.47.3). A revert ignores the strategy.
_GIT_STRATEGIES = frozenset(("ort", "recursive", "resolve", "octopus", "ours", "subtree"))
# The host commands that run what a finding names, by the operation not to
# continue.
CONTINUE_COMMANDS = {"rebase": "git rebase --continue or --skip",
                     "cherry-pick": "git cherry-pick --continue or --skip"}
# Far above any real to-do: the report shows every program line in full. Past
# these bounds it says that it is incomplete instead of hiding the rest.
_SHOWN_LINES = 500
_SHOWN_CHARS = 4000
_INCOMPLETE = ("THIS LIST IS INCOMPLETE. Read the whole to-do yourself before anything else: "
               "git rebase --edit-todo")


def _printable(text: str) -> str:
    """Agent-written text for a terminal: one line, no control characters."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _program_lines(data: bytes) -> list:
    """To-do lines whose command makes Git run a shell line (``exec``, ``x``).

    Git skips leading blanks and takes the first word as the command. Only a
    newline ends a line for Git: ``str.splitlines`` also splits at a form
    feed or U+0085, which would hide the rest of the line Git runs."""
    return [raw.strip() for raw in data.decode("utf-8", "replace").split("\n") if _runs(raw)]


def _runs(line: str) -> bool:
    words = line.strip(" \t").split(None, 1)
    return bool(words) and words[0].lower() in ("exec", "x")


def without_program_lines(data: bytes) -> bytes:
    """The to-do without the lines of :func:`_program_lines`, every other byte
    as it was. Git's to-do has no line continuation, so a line is all there
    is of a command."""
    return b"".join(line for line in re.findall(rb"[^\n]*\n|[^\n]+", data)
                    if not _runs(line.decode("utf-8", "replace")))


def _rebase_gitdirs(gitdir: str) -> list:
    """(shown name, path) of every gitdir that can hold its own rebase state."""
    found = [(".git", gitdir)]
    try:
        found += [(f".git/modules/{n}", os.path.join(gitdir, "modules", n))
                  for n in _find_submodules(gitdir)]
    except LayoutError:
        pass  # reported by the layout check
    wts = os.path.join(gitdir, "worktrees")
    if _entry_type(wts) == "dir":
        found += [(f".git/worktrees/{n}", os.path.join(wts, n)) for n in sorted(os.listdir(wts))
                  if _entry_type(os.path.join(wts, n)) == "dir"]
    return found


def git_carries_out(strategy: str) -> bool:
    """Is this merge strategy Git's own, so that naming it runs no program?"""
    return strategy in _GIT_STRATEGIES


def _strategy_finding(where: str, op: str, name: str) -> Optional[dict]:
    """The finding for a merge strategy Git does not carry out itself."""
    if git_carries_out(name):
        return None
    if len(name) > _SHOWN_CHARS:
        message = (f"{where}: {CONTINUE_COMMANDS[op]} would run a merge program whose name "
                   "is too long to show here; read the file yourself")
        return {"where": where, "op": op, "lines": [name], "complete": False, "message": message}
    else:
        origin = ("a path below the top of the work tree, which the Container can write"
                  if "/" in name else "looked up in PATH")
        message = (f"{where}: {CONTINUE_COMMANDS[op]} would run the merge program "
                   f"{_printable('git-merge-' + name)} ({origin})")
    return {"where": where, "op": op, "lines": [name], "complete": True, "message": message}


def _unknown(where: str, op: str, what: str) -> dict:
    return {"where": where, "op": op, "lines": [], "complete": False, "message":
            f"{where} is not a plain file below a plain directory or is too large to read, "
            f"so {what} unknown"}


def rebase_findings(project: str) -> list:
    """In-progress state that makes host Git run a program the Container chose.

    The agent can write this state in a Shared checkout, also for a rebase
    or cherry-pick the host started, and the layout cannot protect it: an
    empty ``rebase-merge`` on the host already reads as a rebase in
    progress, so the Container cannot get its own. Two kinds run something
    (issues 12 and 15): ``exec`` lines in ``rebase-merge/git-rebase-todo``,
    and a merge strategy in ``rebase-merge/strategy`` or ``sequencer/opts``
    that Git does not carry out itself. Each finding is ``{"where", "op",
    "lines", "complete", "message"}``: ``op`` is the operation not to
    continue (``rebase`` or ``cherry-pick``), ``lines`` holds the raw to-do
    lines or strategy names, the message shows every one of them in full,
    one per row, with control characters replaced. ``complete`` is False
    when the message does not show everything Git would run: a file that
    cannot be read, or text past the bounds of the report."""
    return gitdir_findings(_rebase_gitdirs(_gitdir(os.path.normpath(project))))


def gitdir_findings(gitdirs: list) -> list:
    """:func:`rebase_findings` for given ``(shown name, path)`` gitdirs."""
    findings = []
    for shown, gitdir in gitdirs:
        where = f"{shown}/{REBASE_TODO}"
        try:
            data = fsops.read_regular(os.path.join(gitdir, REBASE_TODO), _TODO_LIMIT)
        except fsops.FsError:
            findings.append(_unknown(where, "rebase", "its commands are"))
            data = None
        lines = _program_lines(data) if data else []
        if lines:
            rows = [f"{where}: {len(lines)} program line(s):"]
            rows += [f"    {_printable(line)[:_SHOWN_CHARS]}" for line in lines[:_SHOWN_LINES]]
            cut = len(lines) > _SHOWN_LINES or any(len(line) > _SHOWN_CHARS for line in lines)
            if cut:
                rows.append(f"    {_INCOMPLETE}")
            findings.append({"where": where, "op": "rebase", "lines": lines,
                             "complete": not cut, "message": "\n".join(rows)})
        where = f"{shown}/{REBASE_STRATEGY}"
        try:
            data = fsops.read_regular(os.path.join(gitdir, REBASE_STRATEGY), _SHOWN_CHARS)
        except fsops.FsError:
            findings.append(_unknown(where, "rebase", "the merge program it names is"))
            data = None
        if data is not None:
            # Git drops the newline it writes after the name.
            name = data.decode("utf-8", "replace")
            found = _strategy_finding(where, "rebase", name[:-1] if name.endswith("\n") else name)
            if found:
                findings.append(found)
        where = f"{shown}/{SEQUENCER_OPTS}"
        try:
            data = fsops.read_regular(os.path.join(gitdir, SEQUENCER_OPTS), _OPTS_LIMIT)
        except fsops.FsError:
            findings.append(_unknown(where, "cherry-pick", "the merge program it names is"))
            data = None
        if data is not None:
            try:
                entries = parse_config(data)
            except (OSError, subprocess.SubprocessError):
                entries = None
            if entries is None:
                findings.append({"where": where, "op": "cherry-pick", "lines": [],
                                 "complete": False, "message":
                                 f"{where} cannot be read as Git configuration, so the merge "
                                 "program it names is unknown"})
            for key, value in entries or []:
                found = (_strategy_finding(where, "cherry-pick", value)
                         if key.lower() == "options.strategy" else None)
                if found:
                    findings.append(found)
    return findings


def check(project: str, home: str = "", host_git: bool = True) -> dict:
    """Verify the layout on disk. ``errors`` mean no protection; ``unprotected``
    names parts the layout does not cover; ``danger`` names rebase state that
    would run a program on the host right now. ``host_git``: also read the
    configuration through the links with Git (not in a Container root phase,
    where Git refuses a repository another user owns)."""
    return _check(project, home, host_git, pending=False)


def _check(project: str, home: str, host_git: bool, pending: bool) -> dict:
    """``pending``: the conversion itself checks its result before it records
    the layout as complete."""
    project = os.path.normpath(project)
    gitdir, store = _gitdir(project), store_dir(project)
    errors, unprotected = [], []
    # ``danger``: host Git would run agent-writable input now, and nothing
    # blocks it. Reported apart from ``unprotected`` so that no caller can
    # show it as one more line of a list.
    result = {"project": project, "errors": errors, "unprotected": unprotected, "danger": []}
    if _entry_type(gitdir) != "dir":
        errors.append(".git is not a directory")
        return result
    if _entry_type(store) != "dir":
        errors.append("there is no Protected store (the checkout is not converted)")
        return result
    try:
        doc = load_manifest(project)
    except LayoutError as exc:
        errors.append(str(exc))
        return result
    if doc is None or (doc.get("state") != "complete" and not pending):
        errors.append("the conversion did not complete; run `boxa review git-layout revert`")
        return result
    for d in doc["items"]:
        it = _Item.from_doc(d)
        orig, dest = os.path.join(gitdir, it.link), os.path.join(store, it.store)
        if _entry_type(orig) != "link" or os.readlink(orig) != it.target:
            errors.append(f".git/{it.link} is not the Boxa link to the Protected store")
        else:
            _single_name(orig, f".git/{it.link}", errors)
        if _entry_type(dest) != it.type:
            errors.append(f"{STORE_NAME}/{it.store} is missing or not a plain {it.type}")
        elif it.type == "dir":
            for name in os.listdir(dest):
                if _entry_type(os.path.join(dest, name)) != "file":
                    errors.append(f"{STORE_NAME}/{it.store}/{name} is not a regular file")
    if _entry_type(os.path.join(store, HELPERS_DIR)) != "dir":
        errors.append(f"{STORE_NAME}/{HELPERS_DIR} is missing")
    for dirpath, dirnames, filenames in os.walk(store):
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            _single_name(path, os.path.relpath(path, os.path.dirname(store)), errors)
    for d in doc["items"]:
        it = _Item.from_doc(d)
        dest = os.path.join(store, it.store)
        if it.type == "file" and it.store.endswith(("config", "config.worktree")) \
                and _entry_type(dest) == "file":
            data = fsops.read_regular(dest, 1024 * 1024) or b""
            res = check_config(data, project, home, where=f"{STORE_NAME}/{it.store}",
                               keep_worktree=submodule_worktree(project, it.store))
            for f in res.findings:
                # Keys that take hooks or includes out of the store defeat the
                # layout; a command that calls Project files leaves only
                # that command unprotected.
                if f.code in ("include", "refused-key", "invalid-config"):
                    errors.append(f.message)
                else:
                    unprotected.append(f.message)
        if it.store.endswith("hooks") and _entry_type(dest) == "dir":
            for name in sorted(os.listdir(dest)):
                path = os.path.join(dest, name)
                if name not in GIT_HOOKS or _entry_type(path) != "file" \
                        or not os.access(path, os.X_OK):
                    continue
                res = check_script(fsops.read_regular(path, 1024 * 1024) or b"", project, home,
                                   where=f"hook {it.store}/{name}")
                for f in res.findings:
                    unprotected.append(f"{f.message}. The hook is kept unchanged; propose a "
                                       "version without it to protect it.")
    if host_git:
        # Where host Git publishes depends on every configuration file of a
        # repository together with the host user's own configuration.
        for repo in [""] + [s["gitdir"] for s in doc.get("submodules", [])]:
            res = check_destinations(project, home, repo)
            unprotected.extend(f.message for f in res.findings)
    helpers = os.path.join(store, HELPERS_DIR)
    if _entry_type(helpers) == "dir":
        for name in sorted(os.listdir(helpers)):
            if _entry_type(os.path.join(helpers, name)) != "file":
                errors.append(f"{STORE_NAME}/{HELPERS_DIR}/{name} is not a regular file")
                continue
            res = check_script(fsops.read_regular(os.path.join(helpers, name), 1024 * 1024)
                               or b"", project, home, where=f"helper {name}")
            unprotected.extend(f.message for f in res.findings)
    for sub in doc.get("submodules", []):
        if sub.get("worktree"):
            ptr = os.path.join(project, sub["worktree"], ".git")
            if _entry_type(ptr) != "file":
                errors.append(f"{sub['worktree']}/.git is not a pointer file")
            else:
                _single_name(ptr, f"{sub['worktree']}/.git", errors)
    wts = os.path.join(gitdir, "worktrees")
    if _entry_type(wts) == "dir":
        for name in sorted(os.listdir(wts)):
            unprotected.append(f"linked worktree {name}: its pointers are writable from the "
                               "Container until a host step pins them (issue 11); do not run "
                               "host Git there")
    known = {s["gitdir"] for s in doc.get("submodules", [])}
    try:
        for name in _find_submodules(gitdir):
            if f"modules/{name}" not in known:
                unprotected.append(f"submodule {name} was added after the conversion; its "
                                   "configuration and hooks are not protected (issue 11)")
    except LayoutError as exc:
        unprotected.append(str(exc))
    result["danger"] = [f["message"] for f in rebase_findings(project)]
    problem = _host_git_ok(project) if host_git else None
    if problem:
        errors.append(problem)
    return result


def submodule_worktree(project: str, member: str) -> Optional[str]:
    """The ``core.worktree`` value a submodule's configuration must keep.

    For ``modules/<name>/config`` this is the value recorded in the layout
    manifest, as Git wrote it at ``submodule add``; None for anything else.
    """
    if not member.startswith("modules/") or not member.endswith("/config"):
        return None
    try:
        doc = load_manifest(project) or {}
    except LayoutError:
        return None
    for sub in doc.get("submodules", []):
        if isinstance(sub, dict) and f"{sub.get('gitdir')}/config" == member:
            return sub.get("core_worktree")
    return None


# --- Container mounts ---------------------------------------------------------------------

def mount_plan(project: str) -> dict:
    """Mounts for the Project's Container, in mount order, and the links to pin."""
    project = os.path.normpath(project)
    doc = load_manifest(project)
    if doc is None or doc.get("state") != "complete":
        raise LayoutError("the checkout is not converted", code="absent")
    gitdir, store = _gitdir(project), store_dir(project)
    binds = [(gitdir, False), (store, True)]
    seen = {gitdir, store}
    for sub in doc.get("submodules", []):
        cur = gitdir
        for part in sub["gitdir"].split("/"):
            cur = os.path.join(cur, part)
            if cur not in seen:
                binds.append((cur, False))
                seen.add(cur)
        if sub.get("worktree"):
            cur = project
            for part in sub["worktree"].split("/"):
                cur = os.path.join(cur, part)
                if cur not in seen:
                    binds.append((cur, False))
                    seen.add(cur)
            binds.append((os.path.join(cur, ".git"), True))
    pins = [os.path.join(gitdir, d["link"]) for d in doc["items"]]
    return {"project": project, "binds": [{"path": p, "readonly": ro} for p, ro in binds],
            "pins": pins}


def docker_args(plan: dict) -> list:
    args = ["-v", f"{plan['project']}:{plan['project']}"]
    for b in plan["binds"]:
        args += ["-v", f"{b['path']}:{b['path']}" + (":ro" if b["readonly"] else "")]
    return args


_SYS_OPEN_TREE = 428
_SYS_MOVE_MOUNT = 429
_SYS_MOUNT_SETATTR = 442
_AT_FDCWD = -100
_OPEN_TREE_CLONE = 0x1
_OPEN_TREE_CLOEXEC = 0x80000
_AT_SYMLINK_NOFOLLOW = 0x100
_AT_EMPTY_PATH = 0x1000
_MOVE_MOUNT_F_EMPTY_PATH = 0x4
_MOUNT_ATTR_RDONLY = 0x1


class _MountAttr(ctypes.Structure):
    _fields_ = [("attr_set", ctypes.c_uint64), ("attr_clr", ctypes.c_uint64),
                ("propagation", ctypes.c_uint64), ("userns_fd", ctypes.c_uint64)]


def _mount_onto_itself(path: str, readonly: bool = False) -> None:
    """Make ``path`` a mount of its own, without the mounts below it. A link
    is mounted itself, not its target. The new mount keeps the idmap and the
    flags of the one it is cloned from, and is read-only before it is
    attached."""
    libc = ctypes.CDLL(None, use_errno=True)
    raw = path.encode()
    fd = libc.syscall(_SYS_OPEN_TREE, _AT_FDCWD, raw,
                      _OPEN_TREE_CLONE | _AT_SYMLINK_NOFOLLOW | _OPEN_TREE_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), f"open_tree {path}: {os.strerror(ctypes.get_errno())}")
    try:
        if readonly:
            attr = _MountAttr(attr_set=_MOUNT_ATTR_RDONLY)
            if libc.syscall(_SYS_MOUNT_SETATTR, fd, b"", _AT_EMPTY_PATH, ctypes.byref(attr),
                            ctypes.sizeof(attr)) < 0:
                raise OSError(ctypes.get_errno(),
                              f"mount_setattr {path}: {os.strerror(ctypes.get_errno())}")
        if libc.syscall(_SYS_MOVE_MOUNT, fd, b"", _AT_FDCWD, raw, _MOVE_MOUNT_F_EMPTY_PATH) < 0:
            raise OSError(ctypes.get_errno(),
                          f"move_mount {path}: {os.strerror(ctypes.get_errno())}")
    finally:
        os.close(fd)


def _unescape_mountinfo(field: str) -> str:
    out, i = [], 0
    while i < len(field):
        if field[i] == "\\" and i + 3 < len(field) and field[i + 1:i + 4].isdigit():
            out.append(chr(int(field[i + 1:i + 4], 8)))
            i += 4
        else:
            out.append(field[i])
            i += 1
    return "".join(out)


def _mounts(mountinfo: str = "/proc/self/mountinfo") -> dict:
    """mount point -> read-only?, for the mounts a path lookup reaches.

    The table also lists mounts that a later mount on a parent directory
    covers; a write does not meet them (issue 16). So each path is walked
    from the root through the parent ids, as the kernel does."""
    table, below = {}, {}
    with open(mountinfo, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.split()
            if len(parts) < 6:
                continue
            table[parts[0]] = (parts[1], _unescape_mountinfo(parts[4]),
                               "ro" in parts[5].split(","))
    for mid, (parent, point, _) in table.items():
        below[(parent if parent in table and parent != mid else None, point)] = mid
    out = {}
    for point in {row[1] for row in table.values()}:
        cur, prefix = None, "/"
        for part in [""] + [p for p in point.split("/") if p]:
            prefix = os.path.join(prefix, part)
            while (cur, prefix) in below:
                cur = below[(cur, prefix)]
        if cur is not None and table[cur][1] == point:
            out[point] = table[cur][2]
    return out


def verify_view(project: str, mountinfo: str = "/proc/self/mountinfo") -> list:
    """Problems that leave this view unprotected; empty when protected."""
    project = os.path.normpath(project)
    try:
        plan = mount_plan(project)
    except LayoutError as exc:
        return [str(exc)]
    mounts = _mounts(mountinfo)
    problems = []
    if project not in mounts:
        problems.append("the Project is not a separate mount here")
    for b in plan["binds"]:
        if b["path"] not in mounts:
            problems.append(f"{b['path']} is not a mount point, so it can be renamed or replaced")
        elif b["readonly"] and not mounts[b["path"]]:
            problems.append(f"{b['path']} is not mounted read-only")
    doc = load_manifest(project) or {}
    targets = {os.path.join(_gitdir(project), d["link"]): d["target"]
               for d in doc.get("items", [])}
    for link in plan["pins"]:
        if link not in mounts:
            problems.append(f"{link} is not pinned, so it can be replaced")
        try:
            if os.readlink(link) != targets.get(link):
                problems.append(f"{link} does not point into the Protected store")
        except OSError:
            problems.append(f"{link} is not a link")
    probe = os.path.join(store_dir(project), f".boxa-probe-{os.getpid()}")
    try:
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        if exc.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
            problems.append(f"the Protected store write probe failed unexpectedly ({exc.strerror})")
    else:
        os.close(fd)
        os.unlink(probe)
        problems.append("the Protected store is writable here")
    # The same content rules as the host check: an include or a key that
    # takes hooks out of the store defeats the protection in this view too.
    problems.extend(e for e in check(project, host_git=False)["errors"] if e not in problems)
    return problems


def pin(project: str, mountinfo: str = "/proc/self/mountinfo") -> list:
    """Container root phase: pin every link, then verify the whole view."""
    plan = mount_plan(project)
    mounts = _mounts(mountinfo)
    for link in plan["pins"]:
        if link in mounts:
            continue
        if not os.path.islink(link):
            raise LayoutError(f"{link} is not a link; refusing to pin", code="broken")
        _mount_onto_itself(link)
    return verify_view(project, mountinfo)


def protect(project: str) -> list:
    """MCP broker's namespace, as root: mount what the plan names and this
    view lacks, then pin and verify like the root phase. A view that already
    has the mounts gets no new one."""
    for b in mount_plan(project)["binds"]:
        if b["path"] in _mounts():
            continue
        if os.path.islink(b["path"]):
            raise LayoutError(f"{b['path']} is a link; refusing to mount it", code="broken")
        _mount_onto_itself(b["path"], b["readonly"])
    return pin(project)


# --- environments -----------------------------------------------------------------------------

ENVIRONMENTS = {
    "wsl-host": ("Git in WSL", True,
                 "The host side of the layout. Host Git follows the links for reads and "
                 "writes and keeps the layout (issue 01: P20, H02-H04, H06)."),
    "boxa-container": ("Git inside the attached Container", True,
                       "Supported when this view has the protected mounts and pins; "
                       "`boxa-review git status` checks that. An editor attached to the "
                       "Container shares its mounts."),
    "devcontainer": ("A standalone Dev Container", False,
                     "It mounts the Project as a plain writable bind without the protected "
                     "mounts and pins, so processes there can change every protected input "
                     "(issue 01: A30, H08). No protection is claimed."),
    "windows-git": ("Windows Git over a UNC path", False,
                    "Git for Windows 2.56.0 over \\\\wsl.localhost cannot read the "
                    "configuration through the link (issue 01: H08), and Windows processes "
                    "write the Project without the Container mounts. Use Git in WSL from the "
                    "Windows editor instead."),
    "linux-host": ("Git on a native Linux host", False,
                   "No evidence yet (issue 01: H05 and the ADR's open points). No protection "
                   "is claimed."),
    "macos-host": ("Git on macOS", False,
                   "No evidence yet (issue 01: H05). No protection is claimed."),
}


def environment(env: Optional[dict] = None, platform: Optional[str] = None,
                exists: Callable[[str], bool] = os.path.exists,
                read: Optional[Callable[[str], str]] = None) -> str:
    """Name the environment this process runs Git in (a key of ENVIRONMENTS)."""
    env = os.environ if env is None else env
    platform = platform or sys.platform

    def _read(path: str) -> str:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                return fh.read(4096)
        except OSError:
            return ""

    read = read or _read
    if platform in ("win32", "cygwin", "msys") or env.get("MSYSTEM"):
        return "windows-git"
    if platform == "darwin":
        return "macos-host"
    in_container = exists("/.dockerenv") or exists("/run/.containerenv")
    if in_container:
        if env.get("BOXA_PROJECT_NAME") or exists("/etc/boxa-shared"):
            return "boxa-container"
        return "devcontainer"
    if env.get("WSL_DISTRO_NAME") or "microsoft" in read("/proc/version").lower():
        return "wsl-host"
    return "linux-host"


def describe(project: str, env_name: str) -> dict:
    """What protection this environment gives for ``project``."""
    label, supported, reason = ENVIRONMENTS[env_name]
    problems = []
    if env_name == "boxa-container":
        problems = verify_view(project)
        supported = not problems
    return {"environment": env_name, "label": label, "supported": supported,
            "reason": reason, "problems": problems}


# --- Container root-phase entry ---------------------------------------------------------------

def main(argv: Optional[list] = None) -> int:
    """``pin PROJECT`` (Container root phase), ``protect PROJECT`` (the MCP
    broker's namespace) or ``verify PROJECT``."""
    actions = {"pin": pin, "protect": protect, "verify": verify_view}
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in actions:
        print("usage: gitlayout (pin|protect|verify) PROJECT", file=sys.stderr)
        return 2
    project = os.path.normpath(argv[1])
    try:
        problems = actions[argv[0]](project)
    except (LayoutError, OSError) as exc:
        print(f"boxa: Git protection: {exc}", file=sys.stderr)
        return 1
    if problems:
        print("boxa: Git protection is NOT in effect here:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print("boxa: Git protection is in effect for this view.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
