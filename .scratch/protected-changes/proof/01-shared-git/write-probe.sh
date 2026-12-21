#!/bin/sh
# Usage: write-probe.sh ROOT REL...
# Prints "REL<TAB>XY" for each path below ROOT, without changing content:
#   X = W  a file can be opened for append, or an entry can be created in a
#          directory (symlinks are followed)
#       C  the path is absent and can be created (it is removed again)
#       -  neither
#   Y = R  the entry itself can be renamed away and back
#       -  it cannot (EBUSY on a mount point, EROFS, EACCES)
#       .  not applicable (absent)
# The tests run in subshells: a failed redirection on the special builtin
# ":" would otherwise end a POSIX shell.
root=$1
shift
for rel in "$@"; do
    p="$root/$rel"
    w=-
    r=-
    if [ -d "$p" ]; then
        if (: > "$p/.pc-probe") 2>/dev/null; then
            rm -f "$p/.pc-probe"
            w=W
        fi
    elif [ -e "$p" ] || [ -L "$p" ]; then
        if (: >> "$p") 2>/dev/null; then
            w=W
        fi
    else
        if (: > "$p") 2>/dev/null; then
            rm -f "$p"
            w=C
        fi
        printf '%s\t%s.\n' "$rel" "$w"
        continue
    fi
    if mv "$p" "$p.pc-probe" 2>/dev/null; then
        mv "$p.pc-probe" "$p"
        r=R
    fi
    printf '%s\t%s%s\n' "$rel" "$w" "$r"
done
