# shellcheck shell=bash
# =============================================================================
# The look at a translated Project path (ADR 0035, fifth amendment)
# =============================================================================
# Is <mount> a mount of the directory <Project path> in this WSL distribution?
# `boxa stop <project> --force` asks this when Docker Desktop in WSL2 gave the
# source of the Project path in a translated form. The kernel must say it in the
# mount table, and both must be the same directory now, on the device of that
# table.
#
# docker-run.sh runs this file as a process of its own through
# _boxa::bounded_call, never as a part of itself. So one limit covers all of it:
# the platform, the table, and `stat`, which a dead path can block.
#
# Prints one line and exits 0:
#   same <major>:<minor> <inode>   yes, this directory
#   no <word>                      no, _boxa::stop_force_prove_alias knows the words
# Anything unexpected is a no, and any other output or status counts as one.
#
# A Project that is not on the root of its file system, like one on another
# mounted disk, has another path in the table and is refused.
#
# Usage: bash stop-force-proof.sh <mount> <Project path>
# =============================================================================

# shellcheck source-path=SCRIPTDIR source=host-platform.sh disable=SC1091
source "${BASH_SOURCE[0]%/*}/host-platform.sh" || exit 1

_stop_force_proof::no() {
    printf 'no %s\n' "$1"
    exit 0
}

# Decode the octal escapes of a field of mountinfo in place. Returns 1 for any
# other backslash.
# Usage: _stop_force_proof::unescape <variable>
_stop_force_proof::unescape() {
    local field="${!1}" backslash=$'\\'
    [[ "$field" == *"$backslash"* ]] || return 0
    field=${field//"${backslash}040"/ }
    field=${field//"${backslash}011"/$'\t'}
    field=${field//"${backslash}012"/$'\n'}
    [[ "${field//"${backslash}134"/}" != *"$backslash"* ]] || return 1
    field=${field//"${backslash}134"/"$backslash"}
    printf -v "$1" '%s' "$field"
}

_stop_force_proof::main() {
    local LC_ALL=C mount="$1" path="$2"
    local line point root device found='' found_root='' stats number inode
    # id parent major:minor root point options [optional fields] - type source
    # options. Only the last field may have spaces: 9p in WSL2 does not escape
    # them, as in `path=C:\Program Files\...` of a mount of Docker Desktop.
    # So its first character is enough, and a long one costs no time.
    local entry='^[0-9]+ [0-9]+ ([0-9]+:[0-9]+) ([^ ]+) (/[^ ]*) [^ ]+ ([^ ]+ )*- [^ ]+ [^ ]+ [^ ]'
    # The raw mode in hex starts with 4 for a directory. The other bits of it are
    # permissions, they do not tell directories apart. A device of at most 18
    # digits fits the arithmetic of the shell.
    local directory='^4[0-9a-f]{3} (0|[1-9][0-9]{0,17}) ([0-9]{1,20})$'
    local -a lines=()

    [ "$(host_platform::detect)" = wsl2 ] || _stop_force_proof::no platform

    { mapfile lines < /proc/self/mountinfo; } 2>/dev/null || _stop_force_proof::no table
    # A last line without its newline was not read to its end.
    [ "${#lines[@]}" -gt 0 ] || _stop_force_proof::no table
    [[ "${lines[-1]}" == *$'\n' ]] || _stop_force_proof::no table
    for line in "${lines[@]}"; do
        [[ "${line%$'\n'}" =~ $entry ]] || _stop_force_proof::no table
        device="${BASH_REMATCH[1]}" root="${BASH_REMATCH[2]}" point="${BASH_REMATCH[3]}"
        _stop_force_proof::unescape point || _stop_force_proof::no table
        [ "$point" = "$mount" ] || continue
        _stop_force_proof::unescape root || _stop_force_proof::no table
        if [ -n "$found" ] && [ "$found $found_root" != "$device $root" ]; then
            _stop_force_proof::no mixed
        fi
        found="$device" found_root="$root"
    done
    [ -n "$found" ] || _stop_force_proof::no unmounted
    [ "$found_root" = "$path" ] || _stop_force_proof::no other

    # `stat` does not follow a link here.
    stats="$(stat -c '%f %d %i' "$mount" "$path" 2>/dev/null)" || _stop_force_proof::no unread
    mapfile -t lines <<< "$stats"
    [ "${#lines[@]}" -eq 2 ] || _stop_force_proof::no differ
    [[ "${lines[0]}" =~ $directory ]] || _stop_force_proof::no differ
    number="${BASH_REMATCH[1]}" inode="${BASH_REMATCH[2]}"
    [[ "${lines[1]}" =~ $directory ]] || _stop_force_proof::no differ
    [ "${BASH_REMATCH[1]} ${BASH_REMATCH[2]}" = "$number $inode" ] || _stop_force_proof::no differ
    # The layout of a device number in Linux: the low 12 bits of the major number
    # are at 8 and the rest at 44, the low 8 bits of the minor at 0 and the rest
    # at 20.
    device="$(((number >> 8 & 0xfff) | (number >> 32 & 0xfffff000)))"
    device+=":$(((number & 0xff) | (number >> 12 & 0xffffff00)))"
    [ "$device" = "$found" ] || _stop_force_proof::no device
    printf 'same %s %s\n' "$device" "$inode"
}

[ "$#" -eq 2 ] || exit 2
_stop_force_proof::main "$@"
