# shellcheck shell=bash
# =============================================================================
# Files that Boxa creates as root and another user has to read
# =============================================================================
# sudo adds the caller's umask to its own. Under `umask 077` a plain
# `sudo tee` or `sudo mkdir` therefore gives 600 and 700 of root, and
# systemd-resolved, boxa-agent or the user cannot read the result. The umask
# of the calling shell stays as it is: it also protects the user's own files.
# Never write a secret through this file.

[ -n "${_BOXA_SYSTEM_FILE_SH:-}" ] && return 0
_BOXA_SYSTEM_FILE_SH=1

# sudo with the umask of a normal system.
boxa::sudo_022() {
    (umask 022; sudo "$@")
}

# True when every user can read <path> (and enter it, when it is a directory)
# and the caller can reach it.
boxa::readable_by_all() {
    local want=-0004
    [ ! -d "$1" ] || want=-0005
    [ -n "$(find -L "$1" -prune -perm "$want" 2>/dev/null)" ]
}

# boxa::write_system_file <path> <text>
# Gives <path> the text and the mode 0644. A file that is right already is not
# written again. A closed directory is opened only when it holds nothing but
# this file; otherwise somebody may have closed it on purpose, and a warning
# says so.
boxa::write_system_file() {
    local path="$1" text="$2" dir others
    dir="$(dirname "$path")"
    if ! boxa::readable_by_all "$dir"; then
        boxa::sudo_022 mkdir -p "$dir" || return 1
        if ! boxa::readable_by_all "$dir"; then
            others="$(sudo ls -A "$dir")" || return 1
            case "$others" in
                ""|"${path##*/}")
                    sudo chmod 0755 "$dir" || return 1 ;;
                *)
                    printf 'WARN: %s is closed to other users and holds files that are not from Boxa, so it was left as it is. What reads %s may not get to it. To open it: sudo chmod 755 %s\n' \
                        "$dir" "$path" "$dir" >&2 ;;
            esac
        fi
    fi
    if boxa::readable_by_all "$path" && [ "$(cat "$path" 2>/dev/null)" = "$text" ]; then
        return 0
    fi
    printf '%s\n' "$text" | boxa::sudo_022 tee "$path" >/dev/null || return 1
    # An existing file keeps its mode in tee.
    boxa::readable_by_all "$path" || sudo chmod 0644 "$path"
}
