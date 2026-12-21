"""Pin a symlink in place: mount a clone of the symlink onto itself.

Usage: python3 pin-symlink.py PATH

open_tree(OPEN_TREE_CLONE | AT_SYMLINK_NOFOLLOW) clones the symlink itself
and move_mount() without MOVE_MOUNT_T_SYMLINKS attaches it on the same
dentry. The link still resolves normally, but inside this mount namespace
the entry becomes a mount point: unlink and rename fail with EBUSY. Needs
CAP_SYS_ADMIN over the mount namespace (the Container root phase); a
process in a child user namespace inherits it as a locked mount.
"""

import ctypes
import os
import sys

SYS_OPEN_TREE = 428
SYS_MOVE_MOUNT = 429
AT_FDCWD = -100
OPEN_TREE_CLONE = 0x1
AT_SYMLINK_NOFOLLOW = 0x100
OPEN_TREE_CLOEXEC = 0x80000
MOVE_MOUNT_F_EMPTY_PATH = 0x4


def main() -> int:
    path = sys.argv[1].encode()
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.syscall(SYS_OPEN_TREE, AT_FDCWD, path,
                      OPEN_TREE_CLONE | AT_SYMLINK_NOFOLLOW | OPEN_TREE_CLOEXEC)
    if fd < 0:
        print("open_tree:", os.strerror(ctypes.get_errno()), file=sys.stderr)
        return 1
    if libc.syscall(SYS_MOVE_MOUNT, fd, b"", AT_FDCWD, path,
                    MOVE_MOUNT_F_EMPTY_PATH) < 0:
        print("move_mount:", os.strerror(ctypes.get_errno()), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
