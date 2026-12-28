# shellcheck shell=bash
# =============================================================================
# Boxa deadlines for host commands that wait on Docker
# =============================================================================
# `docker exec` into a Container frozen by a memory stall never returns. A
# command that must stay useful then starts one deadline at CLI entry and runs
# each Docker call through _boxa::bounded_call:
#
#   _boxa::deadline_start "$BOXA_LIST_TOTAL_MS"
#   _boxa::bound_docker_calls        # every later `docker` is bounded
#
# Without _boxa::deadline_start nothing here changes a command.
#
# A call runs only when its whole limit plus the cleanup grace still fits
# before the deadline. A timed-out call therefore always had its full limit,
# and the sum of all calls and their cleanup never passes the deadline,
# however many Projects there are.
#
# A timeout ends the Docker CLIENT only. The daemon may still finish the work,
# so the outcome of a timed-out `docker update` or `docker stop` is unknown,
# never "did not happen". The same holds for a call that was interrupted.
#
# An interruption (HUP, INT, TERM) of boxa ends the running client with it.
# The client sits in its own process group, which a Ctrl-C does not reach, so
# its supervisor takes the signal and kills exactly that one group at once.
# Boxa itself still ends by the signal and starts nothing after it.
#
# Portability: the wait is bash's own `read -t` and the cleanup is bash's own
# `kill`, so behavior is the same with and without GNU `timeout` (macOS has
# none). `timeout` is not used, and no call is unbounded on a host without it.
# What stays outside: SIGKILL of boxa itself leaves a waiting client behind.
# A signal sent to the main boxa process alone, not to its group as a terminal
# does, leaves the running client to its own limit and grace. A process in
# uninterruptible sleep outlives its SIGKILL. Boxa does not wait for it past
# the grace.
# =============================================================================

# --- Budgets -----------------------------------------------------------------
# Limits of single Docker calls, shared by all bounded commands.
BOXA_DOCKER_QUERY_LIMIT_MS=3000     # ps, inspect, info and the like
BOXA_DOCKER_PROBE_LIMIT_MS=2000     # exec into one Container
BOXA_DOCKER_UPDATE_LIMIT_MS=2000    # update of one Container's limits
BOXA_BOUNDED_GRACE_MS=500           # end of the children after a timeout

# `boxa ls`: the whole command, and the part of it that the work before the
# list may use, which is the memory-limit convergence sweep and, once after an
# upgrade, the check for legacy shared-config mounts.
# shellcheck disable=SC2034 # Read by docker-run.sh.
BOXA_LIST_TOTAL_MS=15000
# shellcheck disable=SC2034 # Read by docker-run.sh.
BOXA_LIST_SWEEP_SHARE_MS=7000

# Exit statuses of a bounded call on top of the command's own.
BOXA_BOUNDED_TIMED_OUT=124
BOXA_BOUNDED_NOT_STARTED=123

# --- Deadline ----------------------------------------------------------------

_BOXA_DEADLINE_END_MS=      # empty = no deadline
_BOXA_DEADLINE_ELAPSED_MS=0
_BOXA_DEADLINE_LAST_MS=
_BOXA_DEADLINE_CLOCK_MS=

# Read a millisecond clock without a fork. Linux and WSL have a monotonic one
# in /proc/uptime (BOXA_UPTIME_FILE is the test seam). macOS offers none to
# the shell, so wall time serves there. See _boxa::deadline_sample.
_boxa::deadline_read_clock() {
    local uptime="${BOXA_UPTIME_FILE:-/proc/uptime}" raw=''
    if [ -r "$uptime" ] && read -r raw _ < "$uptime" \
        && [[ "$raw" =~ ^([0-9]+)\.([0-9][0-9])$ ]]; then
        _BOXA_DEADLINE_CLOCK_MS=$((10#${BASH_REMATCH[1]} * 1000 + 10#${BASH_REMATCH[2]} * 10))
    elif [ -n "${EPOCHREALTIME:-}" ]; then
        raw="${EPOCHREALTIME/[.,]/}"
        _BOXA_DEADLINE_CLOCK_MS=$((raw / 1000))
    else
        _BOXA_DEADLINE_CLOCK_MS=$((SECONDS * 1000))
    fi
}

# Add the time since the last sample. A clock that went backwards adds
# nothing instead of extending the deadline, so a wall-clock jump costs at
# most the one call it hit, which keeps its own `read -t` limit. A jump
# forwards ends the command early. Loops over Projects must sample in the main
# shell, because a sample taken in a command substitution is lost with it.
_boxa::deadline_sample() {
    [ -n "$_BOXA_DEADLINE_END_MS" ] || return 0
    _boxa::deadline_read_clock
    if [ "$_BOXA_DEADLINE_CLOCK_MS" -gt "$_BOXA_DEADLINE_LAST_MS" ]; then
        _BOXA_DEADLINE_ELAPSED_MS=$((_BOXA_DEADLINE_ELAPSED_MS + _BOXA_DEADLINE_CLOCK_MS - _BOXA_DEADLINE_LAST_MS))
    fi
    _BOXA_DEADLINE_LAST_MS="$_BOXA_DEADLINE_CLOCK_MS"
}

# Start the deadline of this process. A phase with a smaller share of it sets
# a function-local _BOXA_DEADLINE_END_MS, also counted from this start.
_boxa::deadline_start() {
    _boxa::deadline_read_clock
    _BOXA_DEADLINE_LAST_MS="$_BOXA_DEADLINE_CLOCK_MS"
    _BOXA_DEADLINE_ELAPSED_MS=0
    _BOXA_DEADLINE_END_MS="$1"
}

# --- Bounded calls -----------------------------------------------------------

# True when <status> means that a call under the active deadline gave no
# answer: it timed out or was not started. Always false without a deadline,
# where these numbers are a command's own exit statuses.
_boxa::bounded_gap() {
    [ -n "$_BOXA_DEADLINE_END_MS" ] || return 1
    [ "$1" -eq "$BOXA_BOUNDED_TIMED_OUT" ] || [ "$1" -eq "$BOXA_BOUNDED_NOT_STARTED" ]
}

# Kill the process group of the command, which _boxa::bounded_supervise made
# for it, and end the supervisor. Without a running command only the caller's
# `stopped` remains.
_boxa::bounded_end_client() {
    [ -n "$child" ] || return 0
    kill -KILL -- "-$child"
    exit 143
}

# Run in the process substitution of _boxa::bounded_exec. The command gets its
# own process group, so the cleanup reaches the helpers it started as well.
# Its exit status follows its output, separated by a NUL.
#
# TERM comes from _boxa::bounded_exec. HUP and INT arrive with boxa's own
# group. Untrapped, they would end this shell in its `wait`, before that TERM,
# and nothing would be left to end the client.
_boxa::bounded_supervise() {
    local child='' stopped='' rc=0
    set +e
    exec 9>&2 2>/dev/null
    trap 'stopped=1; _boxa::bounded_end_client' HUP INT TERM
    set -m
    [ -z "$stopped" ] || exit 143
    # `command` skips the docker function of _boxa::bound_docker_calls.
    command "$@" </dev/null 2>&9 9>&- &
    child=$!
    set +m
    # The signal may have come between the start and the assignment.
    [ -z "$stopped" ] || _boxa::bounded_end_client
    wait "$child"
    rc=$?
    # The group is not ours to signal any more.
    child=''
    printf '\0%s\n' "$rc"
}

# Runs in the signal traps of _boxa::bounded_exec: end the supervisor, which
# ends the client, and then this shell by the same signal, so that every shell
# above sees an interruption and not a failed command.
_boxa::bounded_interrupted() {
    [ -n "$supervisor" ] || return 0
    kill -TERM "$supervisor" 2>/dev/null || true
    trap - "$interrupted"
    kill "-$interrupted" "$BASHPID"
}

# Run a command for at most <limit_ms> plus the grace. Prints its output and
# returns its status, or prints nothing and returns BOXA_BOUNDED_TIMED_OUT.
# The body is a subshell to keep its traps away from the caller. Command
# output must not contain NUL.
_boxa::bounded_exec() (
    limit_ms="$1"
    shift
    out='' rc='' status=0 supervisor='' interrupted=''
    printf -v limit '%d.%03d' "$((limit_ms / 1000))" "$((limit_ms % 1000))"
    printf -v grace '%d.%03d' "$((BOXA_BOUNDED_GRACE_MS / 1000))" \
        "$((BOXA_BOUNDED_GRACE_MS % 1000))"

    # Before the start, so that no signal can end this shell alone.
    for signal in HUP INT TERM; do
        # shellcheck disable=SC2064 # The value is fixed now.
        trap "interrupted=$signal; _boxa::bounded_interrupted" "$signal"
    done
    exec {fd}< <(_boxa::bounded_supervise "$@")
    supervisor=$!
    [ -z "$interrupted" ] || _boxa::bounded_interrupted

    IFS= read -r -d '' -t "$limit" -u "$fd" out || status=$?
    if [ "$status" -eq 0 ]; then
        IFS= read -r -t "$grace" -u "$fd" rc || true
        # The supervisor is done, its PID must not be signaled any more.
        trap - HUP INT TERM
        printf '%s' "$out"
        [[ "$rc" =~ ^[0-9]+$ ]] || rc=1
        exit "$rc"
    fi
    # End of file without a status: the supervisor itself was killed.
    [ "$status" -gt 128 ] || exit 1

    kill -TERM "$supervisor" 2>/dev/null || true
    # End of file means that every process holding the pipe is gone.
    status=0
    IFS= read -r -d '' -t "$grace" -u "$fd" out || status=$?
    [ "$status" -le 128 ] || kill -KILL "$supervisor" 2>/dev/null || true
    exit "$BOXA_BOUNDED_TIMED_OUT"
)

# Run a command under its own limit and the active deadline. Returns
# BOXA_BOUNDED_NOT_STARTED, without starting it, when the limit and the grace
# no longer fit. Without a deadline only the call's own limit applies.
# Usage: _boxa::bounded_call <limit_ms> <command> [args...]
_boxa::bounded_call() {
    local limit_ms="$1"
    shift
    _boxa::deadline_sample
    if [ -n "$_BOXA_DEADLINE_END_MS" ] \
        && [ "$((_BOXA_DEADLINE_ELAPSED_MS + limit_ms + BOXA_BOUNDED_GRACE_MS))" \
            -gt "$_BOXA_DEADLINE_END_MS" ]; then
        return "$BOXA_BOUNDED_NOT_STARTED"
    fi
    _boxa::bounded_exec "$limit_ms" "$@"
}

# Bound every `docker` call that this process makes from now on, including the
# ones inside helpers shared with other commands. Those helpers stay as they
# are, and a call added to them later cannot escape the deadline. Scripts
# started as separate processes are not covered: run them through
# _boxa::bounded_call as a whole.
_boxa::bound_docker_calls() {
    # shellcheck disable=SC2317 # Called as `docker` by the sourcing script.
    docker() {
        local limit_ms="$BOXA_DOCKER_QUERY_LIMIT_MS"
        case "${1:-}" in
            exec) limit_ms="$BOXA_DOCKER_PROBE_LIMIT_MS" ;;
            update) limit_ms="$BOXA_DOCKER_UPDATE_LIMIT_MS" ;;
        esac
        _boxa::bounded_call "$limit_ms" docker "$@"
    }
}
