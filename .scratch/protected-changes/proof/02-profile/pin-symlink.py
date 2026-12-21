"""Pin a symlink in place: mount a clone of the symlink onto itself.

Usage: python3 pin-symlink.py PATH
       python3 pin-symlink.py --umount PATH...

open_tree(OPEN_TREE_CLONE | AT_SYMLINK_NOFOLLOW) clones the symlink itself
and move_mount() without MOVE_MOUNT_T_SYMLINKS attaches it on the same
dentry. The link still resolves normally, but inside this mount namespace
the entry becomes a mount point: unlink and rename fail with EBUSY. Needs
CAP_SYS_ADMIN over the mount namespace (the Container root phase); a
process in a child user namespace inherits it as a locked mount.

--umount detaches each PATH with umount2(MNT_DETACH | UMOUNT_NOFOLLOW), so
a pinned symlink itself is unmounted instead of its target (umount(8)
follows the link). It prints the paths it detached and a count of
refusals per errno.

(Copied from proof 01; --umount added for proof 02.)
"""

import ctypes
import errno
import os
import sys

SYS_OPEN_TREE = 428
SYS_MOVE_MOUNT = 429
AT_FDCWD = -100
OPEN_TREE_CLONE = 0x1
AT_SYMLINK_NOFOLLOW = 0x100
OPEN_TREE_CLOEXEC = 0x80000
MOVE_MOUNT_F_EMPTY_PATH = 0x4
MNT_DETACH = 0x2
UMOUNT_NOFOLLOW = 0x8


def umount(paths):
    libc = ctypes.CDLL(None, use_errno=True)
    refused = {}
    for path in paths:
        if libc.umount2(path.encode(), MNT_DETACH | UMOUNT_NOFOLLOW) == 0:
            print("umount:" + path)
        else:
            err = errno.errorcode.get(ctypes.get_errno(), "?")
            refused[err] = refused.get(err, 0) + 1
    print("umount-refused:" + (",".join(f"{k}x{v}" for k, v in sorted(refused.items())) or "none"))
    return 0


def main() -> int:
    if sys.argv[1] == "--umount":
        return umount(sys.argv[2:])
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
