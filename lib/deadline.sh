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
# `boxa ls` has one total. `boxa stop` has none, because a service may have a
# long configured stop grace: only the work before the command has a share, and
# after it every step has its own limit. The deadline still runs, so that a call
# without an answer is told apart from a failed one and the time since CLI entry
# is known. Only `boxa stop <project> --force` starts it again with a total of
# its own. Two more things here serve `boxa stop` only:
#   _boxa::bounded_stream   passes the output on while the command runs
#   _boxa::run_guarded      ends the running clients also when a signal reaches
#                           the main boxa process alone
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
# For `boxa stop` that client still ends at its own limit, and nothing is
# started after it, see _BOXA_BOUNDED_MAIN_PID. Without _boxa::run_guarded a
# signal sent to the main boxa process alone, not to its group as a terminal
# does, leaves the running client to its own limit and grace. A process in
# uninterruptible sleep outlives its SIGKILL. Boxa does not wait for it past
# the grace.
# =============================================================================

# --- Budgets -----------------------------------------------------------------
# Limits of single Docker calls, shared by all bounded commands.
BOXA_DOCKER_QUERY_LIMIT_MS=3000     # ps, inspect, info and the like
BOXA_DOCKER_PROBE_LIMIT_MS=2000     # exec into one Container
BOXA_DOCKER_UPDATE_LIMIT_MS=2000    # update of one Container's limits
BOXA_DOCKER_REMOVE_LIMIT_MS=10000   # rm of one Container or one volume
BOXA_BOUNDED_GRACE_MS=500           # end of the children after a timeout

# `boxa ls`: the whole command, and the part of it that the work before the
# list may use, which is the memory-limit convergence sweep and, once after an
# upgrade, the check for legacy shared-config mounts.
# shellcheck disable=SC2034 # Read by docker-run.sh.
BOXA_LIST_TOTAL_MS=15000
# shellcheck disable=SC2034 # Read by docker-run.sh.
BOXA_LIST_SWEEP_SHARE_MS=7000

# `boxa stop`. The grace above comes on top of every limit. No step is cut
# short to fit a caller.
# shellcheck disable=SC2034 # Read by docker-run.sh.
{
    BOXA_STOP_SWEEP_SHARE_MS=10000      # work before the command, from CLI entry
    BOXA_STOP_TOTAL_MS=9000000000000    # no total, every step has its own limit
    BOXA_STOP_ALLOW_FOR_LIMIT_MS=15000  # Allow-for teardown in the Container
    BOXA_STOP_BROWSER_LIMIT_MS=20000    # Agent-browser closeout script
    BOXA_STOP_READY_LIMIT_MS=10000      # inner Docker check, reads the grace too
    # The inner cleanup gets the larger of the minimum and the largest sum of
    # configured stop grace in one group plus the margin. A group is a Compose
    # project, or all unmanaged Inner containers.
    # A grace that cannot be read in full gets no cleanup, never the minimum.
    BOXA_STOP_CLEANUP_MIN_MS=120000
    BOXA_STOP_CLEANUP_MARGIN_MS=60000
    # The outer `docker stop` gets the stop timeout of the Container plus the
    # margin. Boxa creates its Containers with the default below.
    BOXA_STOP_OUTER_DEFAULT_S=45
    BOXA_STOP_OUTER_MARGIN_MS=15000
    BOXA_STOP_OOM_LIMIT_MS=10000        # OOM sweep script before a removal
    BOXA_STOP_INFRA_LIMIT_MS=25000      # stop of idle Traefik or DNS
    BOXA_STOP_NOTIFY_LIMIT_MS=10000     # notification of `stop --all --reason`
    BOXA_STOP_CALLER_WAIT_MS=480000     # what T3 Lab waits (LIMIT in stopping.py)
    # `boxa stop <project> --force`, the emergency stop. Its total covers all of
    # its Docker calls, that is three queries and one stop with their cleanup
    # grace, and not the time at the prompt. On Docker Desktop in WSL2 the two
    # looks at the mount of the Project path count too, each one as a whole. They
    # still fit, because a query or a look that needs its cleanup grace before
    # the stop ends the command: 2 * (3000 + 400) + 25500 + 3500 = 35800.
    BOXA_STOP_FORCE_GRACE_S=10          # grace that Docker gives the Container
    BOXA_STOP_FORCE_LIMIT_MS=$((BOXA_STOP_FORCE_GRACE_S * 1000 + BOXA_STOP_OUTER_MARGIN_MS))  # the stop call
    BOXA_STOP_FORCE_PROOF_LIMIT_MS=400  # one look, lib/stop-force-proof.sh
    BOXA_STOP_FORCE_TOTAL_MS=36000      # all Docker calls and looks together
    # The recovery of an interactive stop, lib/stop-recovery.sh. The window comes
    # on top of the limits above and starts only after one of them has passed or an
    # inner step has no result. It is not part of any of the other waits.
    BOXA_STOP_RECOVERY_MS=120000        # the visible countdown
    BOXA_STOP_RECOVERY_RECHECK_MS=15000 # until the next look at the Container
    BOXA_STOP_RECOVERY_GAP_MS=5000      # the most that counts between two samples
    BOXA_STOP_RECOVERY_TICK_MS=200      # wait for a key
}

# Exit statuses of a bounded call on top of the command's own.
BOXA_BOUNDED_TIMED_OUT=124
BOXA_BOUNDED_NOT_STARTED=123

# --- Deadline ----------------------------------------------------------------

_BOXA_DEADLINE_END_MS=      # empty = no deadline
_BOXA_DEADLINE_ELAPSED_MS=0
_BOXA_DEADLINE_LAST_MS=
_BOXA_DEADLINE_CLOCK_MS=

# PID of the main boxa process. When set, no bounded call starts any more once
# that process is gone, for example killed by the timeout of its caller.
_BOXA_BOUNDED_MAIN_PID=

# Descriptor of the report of a verified `boxa stop` (docker-run.sh). When set, no
# command that is started here gets it, so only boxa itself can write there.
_BOXA_BOUNDED_REPORT_FD=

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
    [ -z "$_BOXA_BOUNDED_REPORT_FD" ] || exec {_BOXA_BOUNDED_REPORT_FD}>&-
    trap 'stopped=1; _boxa::bounded_end_client' HUP INT TERM
    set -m
    [ -z "$stopped" ] || exit 143
    # `command` skips the docker function of _boxa::bound_docker_calls.
    if [ -n "$live" ]; then
        command "$@" <"${_BOXA_BOUNDED_STDIN:-/dev/null}" >&"$live" {live}>&- \
            2>&9 9>&- &
    else
        command "$@" </dev/null 2>&9 9>&- &
    fi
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
# returns its status, or returns BOXA_BOUNDED_TIMED_OUT when it gave none.
# The body is a subshell to keep its traps away from the caller. Command
# output must not contain NUL.
_boxa::bounded_exec() (
    limit_ms="$1"
    shift
    out='' rc='' status=0 supervisor='' interrupted='' live=''
    # The output of a streamed command goes to the caller, not into the pipe.
    [ -z "${_BOXA_BOUNDED_STREAM:-}" ] || exec {live}>&1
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
        [[ "$rc" =~ ^[0-9]+$ ]] || rc="$BOXA_BOUNDED_TIMED_OUT"
        exit "$rc"
    fi
    # End of file without a status: the supervisor itself was killed. How the
    # command ended is not known, so this is a missing answer and not an error.
    [ "$status" -gt 128 ] || exit "$BOXA_BOUNDED_TIMED_OUT"

    kill -TERM "$supervisor" 2>/dev/null || true
    # End of file means that every process holding the pipe is gone.
    status=0
    IFS= read -r -d '' -t "$grace" -u "$fd" out || status=$?
    [ "$status" -le 128 ] || kill -KILL "$supervisor" 2>/dev/null || true
    exit "$BOXA_BOUNDED_TIMED_OUT"
)

# False once the main process that _BOXA_BOUNDED_MAIN_PID names is gone. A
# killed one stays a zombie until its parent collects it.
_boxa::main_runs() {
    local line=''
    [ -n "$_BOXA_BOUNDED_MAIN_PID" ] || return 0
    kill -0 "$_BOXA_BOUNDED_MAIN_PID" 2>/dev/null || return 1
    { read -r line < "/proc/$_BOXA_BOUNDED_MAIN_PID/stat"; } 2>/dev/null || return 0
    line="${line##*) }"
    case "${line%% *}" in Z|X) return 1 ;; esac
}

# Run a command under its own limit and the active deadline. Returns
# BOXA_BOUNDED_NOT_STARTED, without starting it, when the limit and the grace
# no longer fit. Without a deadline only the call's own limit applies.
# Usage: _boxa::bounded_call <limit_ms> <command> [args...]
_boxa::bounded_call() {
    local limit_ms="$1"
    shift
    _boxa::main_runs || return "$BOXA_BOUNDED_NOT_STARTED"
    _boxa::deadline_sample
    if [ -n "$_BOXA_DEADLINE_END_MS" ] \
        && [ "$((_BOXA_DEADLINE_ELAPSED_MS + limit_ms + BOXA_BOUNDED_GRACE_MS))" \
            -gt "$_BOXA_DEADLINE_END_MS" ]; then
        return "$BOXA_BOUNDED_NOT_STARTED"
    fi
    _boxa::bounded_exec "$limit_ms" "$@"
}

# Like _boxa::bounded_call, but the output of the command goes on as it comes
# and its input is <stdin file>. After a timeout the output so far has been
# seen, only the status is missing.
# Usage: _boxa::bounded_stream <limit_ms> <stdin file> <command> [args...]
_boxa::bounded_stream() {
    local limit_ms="$1" _BOXA_BOUNDED_STDIN="$2" _BOXA_BOUNDED_STREAM=1
    shift 2
    _boxa::bounded_call "$limit_ms" "$@"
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
            rm) limit_ms="$BOXA_DOCKER_REMOVE_LIMIT_MS" ;;
            # A list of the volumes is a query like `ps`.
            volume) [ "${2:-}" = ls ] || limit_ms="$BOXA_DOCKER_REMOVE_LIMIT_MS" ;;
        esac
        _boxa::bounded_call "$limit_ms" docker "$@"
    }
}

# --- Signals to the main process alone ---------------------------------------

# Bash runs a trap only after a foreground child has ended, so a signal that
# reaches the main shell alone would leave its bounded calls running. These two
# therefore do the work in a process group of its own while this shell only
# waits, which a signal does interrupt. That signal then ends the whole group:
# TERM reaches every _boxa::bounded_exec and its supervisor in it, as a signal
# to boxa's own group does for `boxa ls`.

# Runs in the signal traps below. A second signal takes its default action.
_boxa::guard_interrupted() {
    [ -n "$guarded" ] || return 0
    trap - HUP INT TERM
    kill -TERM -- "$guarded" 2>/dev/null || true
    kill "-$caught" "$BASHPID"
}

# Run a function, with its output passed on and without terminal input. Its
# exit status goes into _BOXA_GUARDED_RC and this returns 0, so that the caller
# needs no `||`, which would switch off `set -e` inside the function. The
# function runs in a subshell: variables that it sets are lost.
# Resets the traps for HUP, INT and TERM.
# Usage: _boxa::run_guarded <function> [args...]
_boxa::run_guarded() {
    local guarded='' caught='' signal
    _BOXA_GUARDED_RC=0
    for signal in HUP INT TERM; do
        # shellcheck disable=SC2064 # The value is fixed now.
        trap "caught=$signal; _boxa::guard_interrupted" "$signal"
    done
    set -m
    (
        set +m
        # Outside the terminal's foreground group these would stop the work: a
        # write after `stty tostop`, or a helper that asks for a password.
        trap '' TTOU TTIN
        "$@"
    ) </dev/null &
    guarded="-$!"
    set +m
    [ -z "$caught" ] || _boxa::guard_interrupted
    wait "${guarded#-}" || _BOXA_GUARDED_RC=$?
    trap - HUP INT TERM
}

# The same, with the output in _BOXA_GUARDED_OUT, trailing newlines removed.
_boxa::capture_guarded() {
    local guarded='' caught='' signal fd status part
    _BOXA_GUARDED_OUT=''
    _BOXA_GUARDED_RC=''
    for signal in HUP INT TERM; do
        # shellcheck disable=SC2064 # The value is fixed now.
        trap "caught=$signal; _boxa::guard_interrupted" "$signal"
    done
    exec {fd}< <(_boxa::run_guarded "$@"; printf '\0%s\n' "$_BOXA_GUARDED_RC")
    guarded=$!
    [ -z "$caught" ] || _boxa::guard_interrupted
    # A signal just before `read` blocks does not wake it, so it wakes up by
    # itself. A partial read stays in the variable.
    while :; do
        status=0
        IFS= read -r -d '' -t 1 -u "$fd" part || status=$?
        _BOXA_GUARDED_OUT+="$part"
        [ "$status" -gt 128 ] || break
    done
    read -r -u "$fd" _BOXA_GUARDED_RC || true
    exec {fd}<&-
    trap - HUP INT TERM
    [[ "$_BOXA_GUARDED_RC" =~ ^[0-9]+$ ]] || _BOXA_GUARDED_RC=1
    while [[ "$_BOXA_GUARDED_OUT" == *$'\n' ]]; do
        _BOXA_GUARDED_OUT="${_BOXA_GUARDED_OUT%$'\n'}"
    done
}
