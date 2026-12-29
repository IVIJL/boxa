# shellcheck shell=bash
# =============================================================================
# Boxa Project lock: a start of a Project and a deletion of its data exclude
# each other (ADR 0035, sixth amendment)
# =============================================================================
# Sourced by docker-run.sh, scripts/mcp-cli.sh and scripts/t3.py. The key of the lock is the
# sanitized name that the Container, the volumes, the routes and the HTTPS files
# are named after, so two paths with the same data have the same lock.
#
# A lock is never waited for. The second operation is refused at once and says
# how to repeat it. The same holds when the lock cannot be taken safely.
#
#   boxa::project_lock_acquire start "$BOXA_PROJECT_NAME" || refuse and end
#   ... change things ...
#   boxa::project_lock_release
#
# A shell in a running Container takes no lock. Before it is opened, one look
# (boxa::project_lock_deleting) says whether the Project is being deleted.
#
# On disk: $HOME/.local/state/boxa/project-locks/p-<name>/<N>, a symbolic link
# whose text says who holds the lock. The path ignores XDG_STATE_HOME on purpose,
# so all commands of one account agree about it. No Container mounts it.
#
# `ln -s` creates the entry with its text in one step and fails when the number
# is taken. The highest entry decides: a living owner holds the lock, a dead one
# does not. To take it is to create the next number. The release deletes the own
# entry. A dead owner's entry is never deleted to get the lock, so two commands
# that see the same dead owner cannot both win.
#
# An owner is its PID with its start time and the boot, so neither a reused PID
# nor a restart of the host blocks a Project. Its age is never looked at. When the
# owner led its process group, a rest of the group still counts as the owner: a
# killed `boxa` can leave a Docker client that goes on. A command that deletes
# therefore takes the lock in a group of its own, see _boxa::run_guarded.
#
# Next to the entries is the link `generation`. Its text is never the same twice
# and changes when a lock is taken and again before it is released. A person can
# take long to confirm a deletion, and the lock is free meanwhile. So `boxa remove`
# notes the texts before it shows a choice (boxa::project_lock_look) and deletes
# only when they are still the same (boxa::project_lock_unchanged). Same names and
# paths would not show that the data was deleted and made again.
#
# Not covered: Docker used without boxa, another account or home directory, and a
# request that the engine goes on with after its client is gone.
# =============================================================================

# Entries of dead owners that stay. More than one, because a command that read an
# old number must still find the newer ones.
_BOXA_PROJECT_LOCK_KEEP=8

# "<entry>\n<its text>" of every lock held, and the text of its `generation`
# before this process took it, empty when there was none.
_BOXA_PROJECT_LOCK_HELD=()
_BOXA_PROJECT_LOCK_PREVIOUS=()

# Texts of `generation` that boxa::project_lock_look found, one in a line.
_BOXA_PROJECT_LOCK_SEEN=$'\n'
_BOXA_PROJECT_LOCK_UNCHANGED=''
_BOXA_PROJECT_LOCK_MARKS=0

_BOXA_PROJECT_LOCK_ROOT="$HOME/.local/state/boxa/project-locks"

# Why the last acquire failed: busy (the owner lives), rest (only its process
# group does) or unsafe.
_BOXA_PROJECT_LOCK_REASON=''
_BOXA_PROJECT_LOCK_NAME=''      # Project name whose lock was refused
_BOXA_PROJECT_LOCK_HOLDER=''    # start | clean | remove | mcp
_BOXA_PROJECT_LOCK_PROCESS=''   # PID, or the process group for `rest`
_BOXA_PROJECT_LOCK_DETAIL=''    # what is unsafe
_BOXA_PROJECT_LOCK_UNKNOWN=''   # 1 when the record of the owner is not understood

_boxa::project_lock_unsafe() {
    _BOXA_PROJECT_LOCK_REASON=unsafe
    _BOXA_PROJECT_LOCK_DETAIL="$1"
    return 1
}

# --- Processes ---------------------------------------------------------------

_boxa::process_from_proc() { [ -r /proc/sys/kernel/random/boot_id ]; }

# Set _BOXA_BOOT to an ID of this boot.
_boxa::read_boot() {
    _BOXA_BOOT=''
    if _boxa::process_from_proc; then
        read -r _BOXA_BOOT < /proc/sys/kernel/random/boot_id || return 1
    else
        _BOXA_BOOT="$(sysctl -n kern.bootsessionuuid 2>/dev/null)" || return 1
    fi
    [ -n "$_BOXA_BOOT" ] && [[ "$_BOXA_BOOT" != *'|'* ]]
}

# Set _BOXA_PROCESS_STATE, _BOXA_PROCESS_GROUP and _BOXA_PROCESS_START of a PID.
# The start is empty when there is no such process. Returns 1 when unknown.
_boxa::read_process() {
    local line='' rc=0
    local -a fields=()
    _BOXA_PROCESS_STATE='' _BOXA_PROCESS_GROUP='' _BOXA_PROCESS_START=''
    if _boxa::process_from_proc; then
        # `read` answers 1 at the end of the file, its text is there anyway.
        { IFS= read -r -d '' line < "/proc/$1/stat"; } 2>/dev/null || true
        if [ -z "$line" ]; then
            [ ! -e "/proc/$1" ]
            return
        fi
        # The name of the program is in parentheses and can contain anything.
        read -r -a fields <<< "${line##*) }"
        [ "${#fields[@]}" -gt 19 ] || return 1
        _BOXA_PROCESS_STATE="${fields[0]}"
        _BOXA_PROCESS_GROUP="${fields[2]}"
        _BOXA_PROCESS_START="${fields[19]}"
        return 0
    fi
    line="$(LC_ALL=C TZ=UTC0 ps -o pgid= -o stat= -o lstart= -p "$1" 2>/dev/null)" || rc=$?
    if [ -z "$line" ]; then
        # `ps` answers 1 without output for a missing process.
        [ "$rc" -eq 1 ]
        return
    fi
    read -r -a fields <<< "$line"
    [ "${#fields[@]}" -eq 7 ] || return 1
    _BOXA_PROCESS_GROUP="${fields[0]}"
    _BOXA_PROCESS_STATE="${fields[1]}"
    _BOXA_PROCESS_START="${fields[*]:2}"
}

# Is there a process of the group that has not ended? With a parent, only its
# own children count. Returns 0 also when that cannot be read.
# Usage: _boxa::process_group_runs <group> [parent]
_boxa::process_group_runs() {
    local wanted="$1" parent="${2:-}" file line pid ppid group state listing self=''
    local -a fields=()
    if _boxa::process_from_proc; then
        for file in /proc/[0-9]*/stat; do
            line=''
            { IFS= read -r -d '' line < "$file"; } 2>/dev/null || true
            read -r -a fields <<< "${line##*) }"
            [ "${fields[2]:-}" = "$wanted" ] || continue
            case "${fields[0]}" in Z|X) continue ;; esac
            [ -z "$parent" ] || [ "${fields[1]}" = "$parent" ] || continue
            return 0
        done
        return 1
    fi
    # The shell of the substitution and its `ps` can be in the group themselves.
    listing="$(echo "self $BASHPID"; LC_ALL=C ps -A -o pid= -o ppid= -o pgid= -o stat=)" \
        || return 0
    while read -r pid ppid group state; do
        if [ "$pid" = self ]; then self="$ppid"; continue; fi
        [ "$group" = "$wanted" ] || continue
        case "$state" in Z*) continue ;; esac
        [[ "$pid" != "$self" && "$ppid" != "$self" ]] || continue
        [ -z "$parent" ] || [ "$ppid" = "$parent" ] || continue
        return 0
    done <<< "$listing"
    return 1
}

# Does the owner in a record still hold the lock? Returns 1 when it is gone.
# Everything that cannot be verified counts as held.
_boxa::project_lock_owner_holds() {
    local record="$1" version operation pid group boot start extra
    IFS='|' read -r version operation pid group boot start extra <<< "$record"
    _BOXA_PROJECT_LOCK_HOLDER="$operation"
    _BOXA_PROJECT_LOCK_PROCESS="$pid"
    _BOXA_PROJECT_LOCK_REASON=busy
    _BOXA_PROJECT_LOCK_UNKNOWN=''
    if [ "$version" != v1 ] || [[ ! "$pid" =~ ^[1-9][0-9]*$ ]] \
            || [[ ! "$group" =~ ^([1-9][0-9]*)?$ ]] \
            || [ -z "$boot" ] || [ -z "$start" ] || [ -n "$extra" ]; then
        _boxa::project_lock_unsafe "it has an entry that this version of boxa does not know" || true
        _BOXA_PROJECT_LOCK_UNKNOWN=1
        return 0
    fi
    [ "$boot" = "$_BOXA_BOOT" ] || return 1
    if ! _boxa::read_process "$pid"; then
        _boxa::project_lock_unsafe "the state of its owner, process $pid, cannot be read" || true
        return 0
    fi
    # A PID with another start time belongs to somebody else. While a group has
    # members its number is not given to a new process either.
    if [ -n "$_BOXA_PROCESS_START" ]; then
        [ "$_BOXA_PROCESS_START" = "$start" ] || return 1
        case "$_BOXA_PROCESS_STATE" in
            Z*|X*) ;;
            *) return 0 ;;
        esac
    fi
    [ -n "$group" ] && _boxa::process_group_runs "$group" || return 1
    _BOXA_PROJECT_LOCK_REASON=rest
    _BOXA_PROJECT_LOCK_PROCESS="$group"
}

# --- Entries -----------------------------------------------------------------

# Create a directory of the locks for this user only, or refuse it.
_boxa::project_lock_directory() {
    ( umask 077 && mkdir -p -- "$1" ) 2>/dev/null || true
    if [ ! -d "$1" ] || [ -L "$1" ] || [ ! -O "$1" ] \
            || ! chmod 700 -- "$1" 2>/dev/null \
            || [ ! -r "$1" ] || [ ! -w "$1" ] || [ ! -x "$1" ]; then
        _boxa::project_lock_unsafe "$1 is not a writable directory of this user"
    fi
}

# Set _BOXA_PROJECT_LOCK_TOP to the highest number in the directory, or 0.
_boxa::project_lock_top() {
    local entry number
    _BOXA_PROJECT_LOCK_TOP=0
    for entry in "$1"/*; do
        number="${entry##*/}"
        [[ "$number" =~ ^[1-9][0-9]{0,14}$ ]] || continue
        [ "$number" -le "$_BOXA_PROJECT_LOCK_TOP" ] || _BOXA_PROJECT_LOCK_TOP="$number"
    done
}

# Delete an entry when it is still the one with this text.
_boxa::project_lock_delete() {
    [ "$(readlink -- "$1" 2>/dev/null)" != "$2" ] || rm -f -- "$1" 2>/dev/null || true
}

# Usage: _boxa::project_lock_take <operation> <Project name>
_boxa::project_lock_take() {
    local operation="$1" name="$2" root="$_BOXA_PROJECT_LOCK_ROOT"
    local dir entry record owner group='' top number attempt
    _BOXA_PROJECT_LOCK_NAME="$name"
    # An empty name is a Project too: `boxa` starts one for a directory whose
    # name has no usable character. The prefix keeps `.` and `..` out.
    if [[ "$name" == *[!A-Za-z0-9_.-]* ]] || [ "${#name}" -gt 200 ]; then
        _boxa::project_lock_unsafe "the name cannot be the name of a lock"
        return 1
    fi
    dir="$root/p-$name"
    _boxa::project_lock_directory "$root" || return 1
    _boxa::project_lock_directory "$dir" || return 1

    # $BASHPID, not $$: `boxa stop` works in a subshell that outlives a killed
    # main process.
    if ! _boxa::read_boot || ! _boxa::read_process "$BASHPID" \
            || [ -z "$_BOXA_PROCESS_START" ]; then
        _boxa::project_lock_unsafe "the start time of the own process cannot be read"
        return 1
    fi
    [ "$_BOXA_PROCESS_GROUP" != "$BASHPID" ] || group="$BASHPID"
    record="v1|$operation|$BASHPID|$group|$_BOXA_BOOT|$_BOXA_PROCESS_START"

    for ((attempt = 0; attempt < 20; attempt++)); do
        _boxa::project_lock_top "$dir"
        top="$_BOXA_PROJECT_LOCK_TOP"
        if [ "$top" -gt 0 ]; then
            # Gone since the listing: look again.
            owner="$(readlink -- "$dir/$top" 2>/dev/null)" || {
                [ -e "$dir/$top" ] || [ -L "$dir/$top" ] || continue
                _boxa::project_lock_unsafe "$dir/$top is not an entry of boxa"
                return 1
            }
            # Two names of one command can be one directory, for example when the
            # file system ignores upper and lower case.
            [ "$owner" != "$record" ] || return 0
            ! _boxa::project_lock_owner_holds "$owner" || return 1
        fi
        entry="$dir/$((top + 1))"
        if ! ln -s -- "$record" "$entry" 2>/dev/null; then
            [ ! -L "$entry" ] || continue
            _boxa::project_lock_top "$dir"
            [ "$_BOXA_PROJECT_LOCK_TOP" = "$top" ] || continue
            _boxa::project_lock_unsafe "no entry can be created in $dir"
            return 1
        fi
        # The number may be an old one that was free again. Then the entry before
        # it is gone or there are higher ones, and this one never counted.
        if { [ "$top" -eq 0 ] || [ -L "$dir/$top" ]; } && _boxa::project_lock_top "$dir" \
                && [ "$dir/$_BOXA_PROJECT_LOCK_TOP" = "$entry" ]; then
            _BOXA_PROJECT_LOCK_HELD+=("$entry"$'\n'"$record")
            for number in "$dir"/*; do
                number="${number##*/}"
                [[ "$number" =~ ^[1-9][0-9]{0,14}$ ]] || continue
                [ "$number" -ge $((top + 1 - _BOXA_PROJECT_LOCK_KEEP)) ] \
                    || rm -f -- "$dir/$number" 2>/dev/null || true
            done
            # Of a command that ended while it changed the mark.
            rm -f -- "$dir"/generation.* 2>/dev/null || true
            return 0
        fi
        _boxa::project_lock_delete "$entry" "$record"
    done
    _boxa::project_lock_unsafe "other boxa commands took it again and again"
}

# Set _BOXA_PROJECT_LOCK_MARK to the text of the mark, empty when there is none
# yet. Returns 1 when it cannot be read.
_boxa::project_lock_read_mark() {
    local file="$1/generation"
    _BOXA_PROJECT_LOCK_MARK=''
    if [ ! -L "$file" ] && [ ! -e "$file" ]; then return 0; fi
    _BOXA_PROJECT_LOCK_MARK="$(readlink -- "$file" 2>/dev/null)" \
        && [[ "$_BOXA_PROJECT_LOCK_MARK" =~ ^m1\|(open|done)\|[^$'\n']+$ ]]
}

# Give a held lock a new mark, in one step. `open` says that its owner has not
# finished its changes. Usage: _boxa::project_lock_new_mark <held> <open|done>
_boxa::project_lock_new_mark() {
    local dir="${1%%$'\n'*}" new
    dir="${dir%/*}"
    new="$dir/generation.$BASHPID"
    # The text of the entry has the process, its start and the boot.
    _BOXA_PROJECT_LOCK_MARKS=$((_BOXA_PROJECT_LOCK_MARKS + 1))
    _BOXA_PROJECT_LOCK_MARK="m1|$2|$_BOXA_PROJECT_LOCK_MARKS|$RANDOM$RANDOM|${1#*$'\n'}"
    rm -f -- "$new" 2>/dev/null
    ln -s -- "$_BOXA_PROJECT_LOCK_MARK" "$new" 2>/dev/null \
        && mv -f -- "$new" "$dir/generation" 2>/dev/null && return 0
    rm -f -- "$new" 2>/dev/null
    return 1
}

# --- Public ------------------------------------------------------------------

# Take the locks of all given Project names, or none. Sorted, so that two
# commands with the same names take them in the same order.
# Usage: boxa::project_lock_acquire <start|clean|remove|mcp> <Project name>...
boxa::project_lock_acquire() {
    local operation="$1" name sorted held
    shift
    _BOXA_PROJECT_LOCK_REASON='' _BOXA_PROJECT_LOCK_HOLDER=''
    _BOXA_PROJECT_LOCK_PROCESS='' _BOXA_PROJECT_LOCK_DETAIL=''
    _BOXA_PROJECT_LOCK_PREVIOUS=() _BOXA_PROJECT_LOCK_UNCHANGED=''
    # A name with a line break would come back as two.
    for name in "$@"; do
        [[ "$name" != *$'\n'* ]] || {
            _BOXA_PROJECT_LOCK_NAME="${name//$'\n'/ }"
            _boxa::project_lock_unsafe "the name cannot be the name of a lock"
            return 1
        }
    done
    sorted="$(printf '%s\n' "$@" | LC_ALL=C sort -u)" || {
        _boxa::project_lock_unsafe "the names cannot be sorted"
        return 1
    }
    while IFS= read -r name; do
        _boxa::project_lock_take "$operation" "$name" || {
            boxa::project_lock_release
            return 1
        }
    done <<< "$sorted"
    # All locks first, then the marks, so that a refusal changes none.
    for held in "${_BOXA_PROJECT_LOCK_HELD[@]}"; do
        name="${held%%$'\n'*}"
        name="${name%/*}/generation"
        if ! _boxa::project_lock_read_mark "${name%/*}"; then
            _boxa::project_lock_unsafe "$name cannot be read"
        else
            _BOXA_PROJECT_LOCK_PREVIOUS+=("$_BOXA_PROJECT_LOCK_MARK")
            _boxa::project_lock_new_mark "$held" open && continue
            _boxa::project_lock_unsafe "$name cannot be changed"
        fi || {
            boxa::project_lock_release
            return 1
        }
    done
}

# Release every lock this process holds. Fine to call without one.
boxa::project_lock_release() {
    local held
    for held in ${_BOXA_PROJECT_LOCK_HELD[@]+"${_BOXA_PROJECT_LOCK_HELD[@]}"}; do
        # Nothing was changed when not all locks were taken. When this mark cannot
        # be written the `open` one stays, which no look before has seen either.
        if [ "${#_BOXA_PROJECT_LOCK_PREVIOUS[@]}" -gt 0 ] \
                && _boxa::project_lock_new_mark "$held" "done" \
                && [ -n "$_BOXA_PROJECT_LOCK_UNCHANGED" ]; then
            _BOXA_PROJECT_LOCK_SEEN+="$_BOXA_PROJECT_LOCK_MARK"$'\n'
        fi
        _boxa::project_lock_delete "${held%%$'\n'*}" "${held#*$'\n'}"
    done
    _BOXA_PROJECT_LOCK_HELD=()
}

# Is the data of this Project being deleted right now? For a new shell in a running
# Container and for the check of its Memory limit. Reads only: no directory, entry or
# mark is created or changed. Returns 0 also when that cannot be verified, and
# boxa::project_lock_explain says why. An owner that starts the Project is no reason to
# refuse, whatever its state is.
# Usage: ! boxa::project_lock_deleting <Project name> || refuse and end
boxa::project_lock_deleting() {
    local dir="$_BOXA_PROJECT_LOCK_ROOT/p-$1" file top owner attempt
    _BOXA_PROJECT_LOCK_NAME="$1" _BOXA_PROJECT_LOCK_REASON=''
    _BOXA_PROJECT_LOCK_HOLDER='' _BOXA_PROJECT_LOCK_PROCESS='' _BOXA_PROJECT_LOCK_DETAIL=''
    for file in "$_BOXA_PROJECT_LOCK_ROOT" "$dir"; do
        # Nobody has had the lock yet.
        [ -e "$file" ] || [ -L "$file" ] || return 1
        if [ ! -d "$file" ] || [ -L "$file" ] || [ ! -r "$file" ] || [ ! -x "$file" ]; then
            _boxa::project_lock_unsafe "$file is not a readable directory" || true
            return 0
        fi
    done
    _boxa::read_boot || _BOXA_BOOT=''
    for ((attempt = 0; attempt < 20; attempt++)); do
        _boxa::project_lock_top "$dir"
        top="$_BOXA_PROJECT_LOCK_TOP"
        [ "$top" -gt 0 ] || return 1
        # Gone since the listing: look again.
        owner="$(readlink -- "$dir/$top" 2>/dev/null)" || {
            [ -e "$dir/$top" ] || [ -L "$dir/$top" ] || continue
            _boxa::project_lock_unsafe "$dir/$top is not an entry of boxa" || true
            return 0
        }
        if ! _boxa::project_lock_owner_holds "$owner"; then
            # Without the boot every owner looks like one from another boot.
            [ -z "$_BOXA_BOOT" ] || return 1
            _boxa::project_lock_unsafe "the ID of this boot cannot be read" || true
        fi
        [ -z "$_BOXA_PROJECT_LOCK_UNKNOWN" ] || return 0
        case "$_BOXA_PROJECT_LOCK_HOLDER" in start|mcp) return 1 ;; esac
        return 0
    done
    _boxa::project_lock_unsafe "other boxa commands took it again and again" || true
}

# Note the marks of all Projects. Call it before anything is looked up that a
# person or the command decides by. The mark of a Project that somebody changes
# right now is left out, so the decision will not count for it.
boxa::project_lock_look() {
    local marks mark dir owner
    _BOXA_PROJECT_LOCK_SEEN=$'\n'
    # One call for all, most have finished.
    marks="$(readlink -- "$_BOXA_PROJECT_LOCK_ROOT"/p-*/generation 2>/dev/null)" || true
    while IFS= read -r mark; do
        [[ "$mark" != 'm1|done|'* ]] || _BOXA_PROJECT_LOCK_SEEN+="$mark"$'\n'
    done <<< "$marks"
    if [[ "$marks" != *'m1|open|'* ]] || ! _boxa::read_boot; then return 0; fi
    for dir in "$_BOXA_PROJECT_LOCK_ROOT"/p-*; do
        _boxa::project_lock_read_mark "$dir" || continue
        [[ "$_BOXA_PROJECT_LOCK_MARK" == 'm1|open|'* ]] || continue
        # The owner was killed, or it works.
        _boxa::project_lock_top "$dir"
        if [ "$_BOXA_PROJECT_LOCK_TOP" -gt 0 ]; then
            owner="$(readlink -- "$dir/$_BOXA_PROJECT_LOCK_TOP" 2>/dev/null)" || continue
            ! _boxa::project_lock_owner_holds "$owner" || continue
        fi
        _BOXA_PROJECT_LOCK_SEEN+="$_BOXA_PROJECT_LOCK_MARK"$'\n'
    done
}

# With the locks held: has nobody else had them since boxa::project_lock_look? The
# own work since then does not count, so one command can go on with a next name.
boxa::project_lock_unchanged() {
    local mark
    for mark in "${_BOXA_PROJECT_LOCK_PREVIOUS[@]}"; do
        # A mark is never deleted, so without one there was none before either.
        [ -z "$mark" ] || [[ "$_BOXA_PROJECT_LOCK_SEEN" == *$'\n'"$mark"$'\n'* ]] || return 1
    done
    _BOXA_PROJECT_LOCK_UNCHANGED=1
}

# For an EXIT trap: release, but not while a child still works. Its entry then
# holds the lock until the process group is gone.
boxa::project_lock_release_at_exit() {
    if [ "${#_BOXA_PROJECT_LOCK_HELD[@]}" -gt 0 ] && _boxa::read_process "$BASHPID" \
            && ! _boxa::process_group_runs "$_BOXA_PROCESS_GROUP" "$BASHPID"; then
        boxa::project_lock_release
    fi
}

# Say why the lock was refused, what was not done and how to repeat it.
# Usage: boxa::project_lock_explain <what was not done> <command to repeat>...
boxa::project_lock_explain() {
    local outcome="$1" work project="the Project $_BOXA_PROJECT_LOCK_NAME" retry
    shift
    case "$_BOXA_PROJECT_LOCK_HOLDER" in
        start) work="starting $project" ;;
        clean) work="stopping $project and deleting its data" ;;
        remove) work="deleting the data of $project" ;;
        mcp) work="starting the Container of $project for an MCP install" ;;
        *) work="changing $project" ;;
    esac
    retry="$(printf ' %q' "$@")"
    case "$_BOXA_PROJECT_LOCK_REASON" in
        busy)
            echo "ERROR: another boxa command is $work right now (process $_BOXA_PROJECT_LOCK_PROCESS). $outcome"
            echo "  When it has finished, run again:$retry"
            ;;
        rest)
            echo "ERROR: a boxa command that was $work was ended, but a part of it still runs (process group $_BOXA_PROJECT_LOCK_PROCESS). $outcome"
            echo "  Check: ps -A -o pid,pgid,args | grep $_BOXA_PROJECT_LOCK_PROCESS"
            echo "  When it has finished, run again:$retry"
            ;;
        *)
            echo "ERROR: the lock of $project cannot be taken safely: $_BOXA_PROJECT_LOCK_DETAIL. $outcome"
            echo "  Check: ls -la ~/.local/state/boxa/project-locks"
            echo "  Then run again:$retry"
            ;;
    esac >&2
}
