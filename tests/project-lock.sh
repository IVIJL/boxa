#!/bin/bash
# Assertions for the lock of a Project in lib/project-lock.sh.
# Usage: bash tests/project-lock.sh
# The commands that take it are covered by tests/test_project_lock.py.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT
export HOME="$_TMPROOT/home"
mkdir -p "$HOME"
LIB="$SCRIPT_DIR/../lib/project-lock.sh"
export LIB
# shellcheck source=../lib/project-lock.sh disable=SC1091
source "$LIB"
LOCKS="$HOME/.local/state/boxa/project-locks"

fail_count=0
assert_eq() {
    if [ "$2" = "$3" ]; then
        printf 'PASS  %s\n' "$1"
    else
        printf 'FAIL  %s\n      expected: %q\n      actual:   %q\n' "$1" "$2" "$3"
        fail_count=$((fail_count + 1))
    fi
}

# Take the lock in this shell and print the result: held, or why not.
# Usage: try <operation> <name>...
try() {
    if boxa::project_lock_acquire "$@"; then
        echo held
    else
        echo "$_BOXA_PROJECT_LOCK_REASON:$_BOXA_PROJECT_LOCK_HOLDER"
    fi
}
entries() { find "$LOCKS/p-$1" -mindepth 1 ! -name generation 2>/dev/null | wc -l | tr -d ' '; }
# Write entry <N> of <name> with the owner in the rest of the arguments.
plant() {
    mkdir -p "$LOCKS/p-$1" && chmod 700 "$LOCKS" "$LOCKS/p-$1" && ln -s "$3" "$LOCKS/p-$1/$2"
}

# A process of its own that takes a lock, says so and holds it until its input
# ends. Sets holder_pid. Usage: hold <operation> <name>...
hold() {
    mkfifo "$_TMPROOT/said" "$_TMPROOT/go"
    # shellcheck disable=SC2016 # Expanded by the process.
    setsid bash -c 'source "$LIB"; boxa::project_lock_acquire "$@" || exit 1
        echo "$BASHPID" > "$0/said"; read -r _ < "$0/go"' "$_TMPROOT" "$@" &
    read -r holder_pid < "$_TMPROOT/said"
}
end_hold() {
    kill -KILL "$holder_pid" 2>/dev/null
    wait 2>/dev/null
    rm -f "$_TMPROOT/said" "$_TMPROOT/go"
}

# Look before a shell and print the result: free, or why not. Usage: look <name>
look() {
    if boxa::project_lock_deleting "$1"; then
        echo "$_BOXA_PROJECT_LOCK_REASON:$_BOXA_PROJECT_LOCK_HOLDER"
    else
        echo free
    fi
}
# All entries of <name> with their texts, also the mark.
texts() {
    local file
    for file in "$LOCKS/p-$1"/*; do echo "$file $(readlink "$file")"; done
}

# --- Take and release ---------------------------------------------------------

assert_eq "a free lock is taken" held "$(try start app)"
boxa::project_lock_acquire start one two one
assert_eq "one entry for each name" "1 1" "$(entries one) $(entries two)"
assert_eq "the directory is private" "700 700" \
    "$(stat -c %a "$LOCKS" 2>/dev/null || stat -f %Lp "$LOCKS") $(stat -c %a "$LOCKS/p-one" 2>/dev/null || stat -f %Lp "$LOCKS/p-one")"
boxa::project_lock_release
assert_eq "the release leaves nothing" "0 0" "$(entries one) $(entries two)"

hold start app
assert_eq "a living owner: refused at once" "busy:start $holder_pid" \
    "$(try clean app; :) $(boxa::project_lock_acquire clean app; echo "$_BOXA_PROJECT_LOCK_PROCESS")"
assert_eq "another name is free" held "$(try clean app2)"
assert_eq "a refused name gives the others back" "busy:start 0" "$(try remove aaa app) $(entries aaa)"
message="$(boxa::project_lock_acquire clean app; boxa::project_lock_explain "Nothing was deleted." boxa stop app --clean 2>&1)"
assert_eq "the message" "ERROR: another boxa command is starting the Project app right now (process $holder_pid). Nothing was deleted.
  When it has finished, run again: boxa stop app --clean" "$message"
end_hold
assert_eq "a killed owner does not block" held "$(try clean app)"

# --- Owners -------------------------------------------------------------------

if _boxa::process_from_proc; then
    _boxa::read_boot
    _boxa::read_process "$$"
    own="$$||$_BOXA_BOOT|$_BOXA_PROCESS_START"
    plant living 1 "v1|remove|$own"
    assert_eq "an entry of a living process" busy:remove "$(try start living)"
    plant reused 1 "v1|remove|$$||$_BOXA_BOOT|1"
    assert_eq "its PID belongs to another process now" held "$(try start reused)"
    plant booted 1 "v1|remove|$$||another-boot|$_BOXA_PROCESS_START"
    assert_eq "an entry from another boot" held "$(try start booted)"
    plant newer 1 "v2|remove|$own"
    assert_eq "an entry of an unknown version" unsafe:remove "$(try start newer)"
    plant broken 1 "x"
    assert_eq "an entry without an owner" unsafe: "$(try start broken)"
    mkdir -p "$LOCKS/p-file" && : > "$LOCKS/p-file/1"
    assert_eq "an entry that is no link" unsafe: "$(try start file)"

    for number in 1 2 3 4 5 6 7 8 9 10 11 12; do
        plant old "$number" "v1|start|$$||$_BOXA_BOOT|1"
    done
    boxa::project_lock_acquire start old
    assert_eq "old entries are cleaned up, some stay" "9 yes no" \
        "$(entries old) $([ -L "$LOCKS/p-old/13" ] && echo yes) $([ -L "$LOCKS/p-old/4" ] || echo no)"
    boxa::project_lock_release
fi

# The owner is killed, a child in its process group goes on.
mkfifo "$_TMPROOT/said" "$_TMPROOT/go"
# shellcheck disable=SC2016 # Expanded by the process.
setsid bash -c 'source "$LIB"; boxa::project_lock_acquire start group || exit 1
    (read -r _ < "$0/go"; :) &
    echo "$BASHPID $!" > "$0/said"; wait' "$_TMPROOT" &
read -r holder_pid child_pid < "$_TMPROOT/said"
kill -KILL "$holder_pid"
wait "$!" 2>/dev/null
assert_eq "the rest of a killed command still holds the lock" rest:start "$(try clean group)"
entry="$(readlink "$LOCKS/p-group/1")"
plant group-clean 1 "${entry/|start|/|clean|}"
assert_eq "a look: the rest of a start, the rest of a deletion" "free rest:clean" "$(look group) $(look group-clean)"
assert_eq "and the message names its group" "$holder_pid" \
    "$(boxa::project_lock_acquire clean group; echo "$_BOXA_PROJECT_LOCK_PROCESS")"
echo > "$_TMPROOT/go"
# Nobody may collect it here, so a zombie counts as ended.
while [[ "$(ps -o stat= -p "$child_pid")" == [!Z]* ]]; do :; done
assert_eq "it is free when the rest has ended" held "$(try clean group)"
rm -f "$_TMPROOT/said" "$_TMPROOT/go"

# The EXIT trap of a start.
# shellcheck disable=SC2016 # Expanded by the process.
bash -c 'source "$LIB"; trap boxa::project_lock_release_at_exit EXIT
    boxa::project_lock_acquire start trap; exit 3'
assert_eq "an ordinary exit releases, its status stays" "3 0" "$? $(entries trap)"
# shellcheck disable=SC2016 # Expanded by the process.
child_pid="$(setsid bash -c 'source "$LIB"; trap boxa::project_lock_release_at_exit EXIT
    boxa::project_lock_acquire start trap; sleep 60 > /dev/null 2>&1 & echo "$!"; exit 3')"
assert_eq "an exit while a child works keeps the lock" "1 rest:start" "$(entries trap) $(try clean trap)"
kill -KILL "$child_pid"

# --- The look before a shell in a running Container ------------------------------------

assert_eq "a look: never locked, nothing is created" "free no" \
    "$(look look) $([ -e "$LOCKS/p-look" ] || echo no)"
for operation in start mcp clean remove; do
    hold "$operation" look
    before="$(texts look)"
    case "$operation" in start|mcp) expected=free ;; *) expected="busy:$operation" ;; esac
    assert_eq "a look: a living owner, $operation" "$expected" "$(look look)"
    assert_eq "and it changes nothing" "$before" "$(texts look)"
    [ "$operation" != remove ] || assert_eq "the message of a look" \
        "ERROR: another boxa command is deleting the data of the Project look right now (process $holder_pid). Nothing was opened.
  When it has finished, run again: boxa look" \
        "$(boxa::project_lock_deleting look; boxa::project_lock_explain "Nothing was opened." boxa look 2>&1)"
    end_hold
    assert_eq "a look: a killed owner, $operation" free "$(look look)"
done
assert_eq "a look: a free lock with a mark" "free generation" \
    "$(boxa::project_lock_acquire clean look3; boxa::project_lock_release; look look3) $(ls "$LOCKS/p-look3")"

if _boxa::process_from_proc; then
    plant look-newer 1 "v2|start|$own"
    assert_eq "a look: records that are not understood" "unsafe:remove unsafe:start unsafe: unsafe:" \
        "$(look newer) $(look look-newer) $(look broken) $(look file)"
    plant look-start 1 "v1|start|$own"
    plant look-clean 1 "v1|clean|$own"
    assert_eq "a look: the state of the owner cannot be read" "free unsafe:clean" "$(
        # shellcheck disable=SC2317 # Called by the lock.
        _boxa::read_process() { return 1; }
        echo "$(look look-start) $(look look-clean)")"
    assert_eq "a look: the boot cannot be read" "free unsafe:clean free" "$(
        # shellcheck disable=SC2317 # Called by the lock.
        _boxa::read_boot() { return 1; }
        echo "$(look look-start) $(look look-clean) $(look look3)")"
    plant look-gone 1 "v1|clean|$own"
    plant look-gone 2 "v1|start|$own"
    assert_eq "a look: an entry that is gone after the listing" busy:clean "$(
        # shellcheck disable=SC2317 # Called by the lock.
        readlink() { rm -f "$LOCKS/p-look-gone/2"; command readlink "$@"; }
        look look-gone)"
fi

# --- The mark of a deletion that was chosen before ---------------------------------

mark() { readlink "$LOCKS/p-$1/generation"; }
# Take the lock and say whether nobody else had it since the look.
chosen() {
    boxa::project_lock_acquire remove "$@" || { echo refused; return; }
    if boxa::project_lock_unchanged; then echo same; else echo changed; fi
    boxa::project_lock_release
}
other() { ( boxa::project_lock_acquire start "$1" && boxa::project_lock_release ); }

assert_eq "a first lock after the look, and the own work" $'same\nsame' \
    "$(boxa::project_lock_look; chosen mark; chosen mark mark2)"
boxa::project_lock_acquire start mark
marks="$(mark mark)"
boxa::project_lock_release
marks+=$'\n'"$(mark mark)"
other mark
marks+=$'\n'"$(mark mark)"
assert_eq "every lock and release has a new mark" "3 open done done" \
    "$(sort -u <<< "$marks" | wc -l | tr -d ' ') $(cut -d '|' -f 2 <<< "$marks" | tr '\n' ' ' | sed 's/ $//')"
assert_eq "another command between the look and the lock" $'changed\nsame' \
    "$(boxa::project_lock_look; other mark; chosen mark; chosen mark2)"
assert_eq "one of two names changed" changed "$(boxa::project_lock_look; other mark; chosen mark2 mark)"
hold start zzz
boxa::project_lock_look
assert_eq "a refused command does not change the mark" $'busy:start\nsame' "$(try clean mark zzz; chosen mark)"
end_hold
hold start mark
boxa::project_lock_look
end_hold
assert_eq "a look while another command worked" changed "$(chosen mark)"
hold start mark
end_hold
assert_eq "a look after a killed command" same "$(boxa::project_lock_look; chosen mark)"

other unread
rm "$LOCKS/p-unread/generation" && : > "$LOCKS/p-unread/generation"
assert_eq "a mark that cannot be read is refused" "unsafe: 0" "$(try start unread) $(entries unread)"
assert_eq "and said" "$LOCKS/p-unread/generation cannot be read" \
    "$(boxa::project_lock_acquire start unread; echo "$_BOXA_PROJECT_LOCK_DETAIL")"
assert_eq "a mark that cannot be changed is refused" "unsafe: 0" "$(
    # shellcheck disable=SC2317 # Called by the lock.
    mv() { return 1; }
    try start mark2) $(entries mark2)"

# --- Many at once -------------------------------------------------------------

# All see the same dead owner and start together. Every winner keeps the lock
# until all have tried.
contest() {
    local number
    mkfifo "$_TMPROOT/ready" "$_TMPROOT/go" "$_TMPROOT/result" "$_TMPROOT/end"
    for number in {1..20}; do
        # shellcheck disable=SC2016 # Expanded by the process.
        bash -c 'source "$LIB"; exec 8<"$0/go" 9<"$0/end"
            echo > "$0/ready"; read -r -u 8 _
            if boxa::project_lock_acquire start contest; then result=held; else result="$_BOXA_PROJECT_LOCK_REASON"; fi
            echo "$result" > "$0/result"; read -r -u 9 _' "$_TMPROOT" &
    done
    exec 5<>"$_TMPROOT/ready" 6<>"$_TMPROOT/go" 7<>"$_TMPROOT/result" 4<>"$_TMPROOT/end"
    for number in {1..20}; do read -r -u 5 _; done
    printf '\n%.0s' {1..20} >&6
    results=()
    for number in {1..20}; do read -r -u 7 line; results+=("$line"); done
    printf '\n%.0s' {1..20} >&4
    wait
    exec 4>&- 5>&- 6>&- 7>&-
    rm -f "$_TMPROOT/ready" "$_TMPROOT/go" "$_TMPROOT/result" "$_TMPROOT/end"
    printf '%s\n' "${results[@]}" | sort | uniq -c | tr -s ' ' | tr '\n' ';'
}
assert_eq "20 at once, a new lock" " 19 busy; 1 held;" "$(contest)"
assert_eq "20 at once, a dead owner" " 19 busy; 1 held;" "$(contest)"

# A command that stopped for long between its look and its entry.
(
    # shellcheck disable=SC2317 # Called by the lock.
    _boxa::project_lock_owner_holds() {
        unset -f _boxa::project_lock_owner_holds
        # Meanwhile others came, and the lock is held far above.
        rm -f "$LOCKS/p-late/1"
        ln -s "v1|clean|$own" "$LOCKS/p-late/9"
        # shellcheck source=../lib/project-lock.sh disable=SC1091
        source "$LIB"
        return 1
    }
    plant late 1 "v1|start|$$||$_BOXA_BOOT|1"
    boxa::project_lock_acquire start late && echo held || echo "$_BOXA_PROJECT_LOCK_REASON:$_BOXA_PROJECT_LOCK_HOLDER"
) > "$_TMPROOT/late"
assert_eq "a late entry with an old number does not count" "busy:clean" "$(< "$_TMPROOT/late")"
assert_eq "and is taken back" 9 "$(ls "$LOCKS/p-late")"

# --- Names and directories ----------------------------------------------------

for name in "a/b" "a b" $'a\nb' "é" "$(printf 'x%.0s' {1..201})"; do
    assert_eq "refused as a key: $(printf %q "${name:0:8}")" unsafe: "$(try start "$name")"
done
assert_eq "dots stay inside" "held held held" "$(try start .) $(try start ..) $(try start "")"
assert_eq "nothing was created outside" "boxa" "$(ls -A "$HOME/.local/state")"
assert_eq "nothing was created next to the locks" "project-locks" "$(ls -A "$HOME/.local/state/boxa")"

mkdir "$_TMPROOT/elsewhere"
ln -s "$_TMPROOT/elsewhere" "$LOCKS/p-link"
assert_eq "a linked directory is refused" unsafe: "$(try start link)"
: > "$LOCKS/p-plain"
assert_eq "a file instead of the directory is refused" unsafe: "$(try start plain)"
assert_eq "a look: a linked directory and a file" "unsafe: unsafe:" "$(look link) $(look plain)"
if [ "$(id -u)" -ne 0 ]; then
    mkdir "$LOCKS/p-closed" && chmod 000 "$LOCKS/p-closed"
    assert_eq "a look: a directory that cannot be read" unsafe: "$(look closed)"
    chmod 700 "$LOCKS/p-closed"
fi
message="$(boxa::project_lock_acquire start plain; boxa::project_lock_explain "Nothing was started." boxa "my dir" 2>&1)"
assert_eq "the message says where" "ERROR: the lock of the Project plain cannot be taken safely: $LOCKS/p-plain is not a writable directory of this user. Nothing was started.
  Check: ls -la ~/.local/state/boxa/project-locks
  Then run again: boxa my\\ dir" "$message"
(
    # shellcheck disable=SC2317 # Called by the lock.
    ln() { return 1; }
    try start full
) > "$_TMPROOT/full"
assert_eq "an entry that cannot be created is refused" unsafe: "$(< "$_TMPROOT/full")"
(
    # shellcheck disable=SC2317 # Called by the lock.
    _boxa::read_boot() { return 1; }
    try start boot
) > "$_TMPROOT/boot"
assert_eq "an unknown boot is refused" unsafe: "$(< "$_TMPROOT/boot")"

# --- Without /proc, as on macOS -------------------------------------------------

# The real `ps` of this host answers, only the boot is a stand-in.
if command -v ps >/dev/null 2>&1; then
    (
        # shellcheck disable=SC2317 # Called by the lock.
        _boxa::process_from_proc() { return 1; }
        # shellcheck disable=SC2317 # Called by the lock.
        sysctl() { echo a-boot; }
        try start ps
        plant ps-living 1 "v1|clean|$$||a-boot|$(LC_ALL=C TZ=UTC0 ps -o lstart= -p "$$" | tr -s ' ' | sed 's/ $//')"
        try start ps-living
        plant ps-other 1 "v1|clean|$$||a-boot|Mon Jan 1 00:00:00 2001"
        try start ps-other
        sleep 60 & child=$!
        _boxa::read_process "$child"
        group="$_BOXA_PROCESS_GROUP"
        _boxa::process_group_runs "$group" "$BASHPID" && echo child
        kill -KILL "$child"; wait "$child" 2>/dev/null
        _boxa::process_group_runs "$group" "$BASHPID" || echo none
    ) > "$_TMPROOT/ps"
    assert_eq "the branch with ps" "held busy:clean held child none" "$(tr '\n' ' ' < "$_TMPROOT/ps" | sed 's/ $//')"
else
    echo "SKIP  the branch with ps: no ps here"
fi

if [ "$fail_count" -gt 0 ]; then
    echo "$fail_count assertion(s) failed" >&2
    exit 1
fi
echo "All assertions passed"
