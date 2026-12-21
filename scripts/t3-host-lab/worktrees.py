"""Read a worktree snapshot inside the selected running Boxa as node."""
import json
import os
from pathlib import Path
import subprocess as sp
import time

MAX_ROWS = 32


def git(path, *args):
    return sp.check_output([
        "/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false",
        "-c", "core.hooksPath=/dev/null", "-c", "submodule.recurse=false",
        "-C", path, *args,
    ], stdin=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3)


def records(raw):
    # -z keeps tabs, spaces and newlines in filenames unambiguous. Do not
    # expose lock reasons, Git diagnostics or changed filenames to the web.
    for block in raw.split(b"\0\0"):
        if not block:
            continue
        fields = {}
        for field in block.split(b"\0"):
            key, _, value = field.partition(b" ")
            fields[key] = value
        yield fields


def local_tree(root, path):
    if not path.is_relative_to(root) or ".." in path.parts:
        return False
    if not path.is_dir() or path.resolve(strict=True) != path:
        return False
    if path == root:
        return True
    marker = path / ".git"
    if marker.is_symlink() or not marker.is_file():
        return False
    with marker.open("rb") as source:
        pointer = source.read(4097)
    if len(pointer) > 4096 or not pointer.startswith(b"gitdir: "):
        return False
    admin = (path / os.fsdecode(pointer[8:].rstrip(b"\r\n"))).absolute()
    admin = Path(os.path.normpath(admin))
    if admin.parent != root / ".git/worktrees" or admin.resolve(strict=True) != admin:
        return False
    common = admin / "commondir"
    if common.is_symlink() or not common.is_file():
        return False
    with common.open("rb") as source:
        return source.read(4097).rstrip(b"\r\n") == b"../.."


def inspect_tree(root, item, deadline):
    path = Path(os.fsdecode(item[b"worktree"]))
    branch = item.get(b"branch", b"").removeprefix(b"refs/heads/")
    label = path.relative_to(root) if path.is_relative_to(root) else path
    row = {"path": os.fsencode(label).decode(errors="replace"),
           "branch": branch.decode(errors="replace") or "HEAD " + item.get(b"HEAD", b"")[:10].decode(),
           "main": path == root, "locked": b"locked" in item, "state": "unknown",
           "ignored": False, "kib": None}
    if b"prunable" in item:
        row["state"] = "prunable"
        return row
    try:
        if time.monotonic() >= deadline:
            return row
        if not local_tree(root, path):
            row["state"] = "outside"
            return row
        status = git(path, "status", "--porcelain=v1", "--untracked-files=normal",
                     "--ignored=matching", "--ignore-submodules=none")
        changes = status.splitlines()
        row["ignored"] = any(line.startswith(b"!! ") for line in changes)
        row["state"] = "dirty" if any(not line.startswith(b"!! ") for line in changes) else "clean"
        # Main may contain every linked tree, dependencies and the common
        # object database. Its size would double-count the linked checkouts.
        if path != root and time.monotonic() < deadline:
            size = sp.check_output(["/usr/bin/du", "-skx", "--", path], timeout=2,
                                   stdin=sp.DEVNULL, stderr=sp.DEVNULL)
            row["kib"] = int(size.split(b"\t", 1)[0])
    except (OSError, ValueError, RuntimeError, sp.SubprocessError):
        pass  # Unknown is distinct from clean. Never guess a missing size.
    return row


def snapshot(root):
    if not (root / ".git").is_dir() or (root / ".git").is_symlink():
        return {"items": [], "more": 0}
    raw = git(root, "worktree", "list", "--porcelain", "-z")
    entries = list(records(raw))
    if not entries or entries[0].get(b"worktree") != os.fsencode(root):
        raise ValueError("Unexpected Git root")
    deadline = time.monotonic() + 6
    return {"items": [inspect_tree(root, entry, deadline) for entry in entries[:MAX_ROWS]],
            "more": max(0, len(entries) - MAX_ROWS)}


if __name__ == "__main__":
    print(json.dumps(snapshot(Path.cwd())))
