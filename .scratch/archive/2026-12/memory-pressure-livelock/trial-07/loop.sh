#!/bin/bash
# Disposable copy of the node-phase loop of scripts/boxa-entrypoint.sh
# (issue 07 trial). Not shipped. Run it only through run.sh.
#
# usage: loop.sh idle|sample|job
#   idle    the original loop
#   sample  one sample per tick on the pipe of the one existing sleeper
#   job     the same, but only while a Job worker keeps a heartbeat fresh
set -euo pipefail

TRIAL_DIR=${BASH_SOURCE[0]%/*}
TRIAL_VARIANT=${1:-idle}
TRIAL_HOOK=${TRIAL_HOOK:-$TRIAL_DIR/hook.sh}
TRIAL_CGROUP_DIR=${TRIAL_CGROUP_DIR:-/sys/fs/cgroup}
TRIAL_NOTICE=${TRIAL_NOTICE:-/tmp/setup-claude.notice}
TRIAL_JOBS_ROOT=${TRIAL_JOBS_ROOT:-/tmp/jobs}
TRIAL_SLEEP_S=${TRIAL_SLEEP_S:-60}
TRIAL_TICK_S=${TRIAL_TICK_S:-1}
TRIAL_GATE_S=${TRIAL_GATE_S:-5}        # Job check while sampling is off
TRIAL_GATE_HOLD=${TRIAL_GATE_HOLD:-30} # ticks to go on after the last fresh one
TRIAL_JOB_FRESH_S=10                   # five heartbeat intervals
TRIAL_TIMER_CMD=${TRIAL_TIMER_CMD:-sleep}
TRIAL_INNER_STOPS=${TRIAL_INNER_STOPS:-0}
TRIAL_ROUTE=${TRIAL_ROUTE:-none}       # none | stdout | fifo | child | slot
TRIAL_SINK_PATH=${TRIAL_SINK_PATH:-}

timer_failures=0
early_timers=0
sampling=0
gate_left=0
event_seq=0
child_pid=
sink_fd=

# Same shape as the original; the nested `docker stop` calls are sleeps.
shutdown_handler() {
    local stop_pids=() stop_pid i
    echo "boxa: SIGTERM received, stopping inner containers... $EPOCHREALTIME"
    for (( i = 0; i < TRIAL_INNER_STOPS; i++ )); do
        sleep 0.5 >/dev/null 2>&1 &
        stop_pids+=("$!")
    done
    for stop_pid in "${stop_pids[@]}"; do
        wait "$stop_pid" || true
    done
    echo "boxa: Inner containers stopped."
    if [ "$TRIAL_VARIANT" != idle ]; then
        # Read by the harness; the loop itself reports nothing per tick.
        echo "trial: ticks=$TRIAL_TICKS unknown=$TRIAL_UNKNOWN_TICKS" \
            "state=$TRIAL_STATE level=$TRIAL_LEVEL window=${#TRIAL_HITS}" \
            "early=$early_timers sampling=$sampling events=$event_seq"
    fi
    exit 0
}

trap shutdown_handler SIGTERM SIGINT
# Test seam only: a trapped signal that interrupts the timer read.
if [ -n "${TRIAL_EXTRA_TRAP:-}" ]; then trap ':' "$TRIAL_EXTRA_TRAP"; fi

# Unchanged copy.
relay_setup_notice() {
    local notice="$1" line
    [ -f "$notice" ] && mv -fT -- "$notice" "$notice.read" 2>/dev/null || return 0
    head -c 8192 -- "$notice.read" | LC_ALL=C tr -cd '\012\040-\176' \
        | while IFS= read -r line || [ -n "$line" ]; do
            printf 'boxa: ERROR: Claude setup: %s\n' "$line" >&2
        done || true
    rm -f -- "$notice.read"
}

plain_wait() {
    sleep "$1" &
    wait $! || true
}

# --- everything below exists only in the sampling variants ---

# A Job counts as live while its worker writes a heartbeat (first line: Unix
# time). The key index cannot tell: a finished Job keeps its reservation.
job_live() {
    local hb sec age
    for hb in "$TRIAL_JOBS_ROOT"/*/*/heartbeat; do
        [ -f "$hb" ] || continue
        sec=
        IFS=. read -r sec _ < "$hb" || true
        memhook_is_uint "$sec" || continue
        age=$(( EPOCHSECONDS - sec ))
        if [ "$age" -le "$TRIAL_JOB_FRESH_S" ] \
            && [ "$age" -ge "-$TRIAL_JOB_FRESH_S" ]; then
            return 0
        fi
    done
    return 1
}

# Opens the route once, before any incident.
open_sink() {
    case $TRIAL_ROUTE in
        fifo) exec {sink_fd}<>"$TRIAL_SINK_PATH" ;;
        slot)
            if [ -L "$TRIAL_SINK_PATH" ]; then return 1; fi
            if [ -e "$TRIAL_SINK_PATH" ] && [ ! -f "$TRIAL_SINK_PATH" ]; then
                return 1
            fi
            exec {sink_fd}<>"$TRIAL_SINK_PATH"
            printf '%-63s\n' 'v1 0 0 none 0' >&"$sink_fd"
            ;;
    esac
}

# One record of fixed format and 64 bytes, only when an event happens.
deliver() {
    local what=${TRIAL_EVENT%% *} kind=${TRIAL_EVENT#* } level=0 record
    event_seq=$(( event_seq + 1 ))
    case $what in warn) level=1 ;; escalate) level=2 ;; esac
    record="v1 $event_seq $level $kind $(( MEMHOOK_UP / 1000000 ))"
    case $TRIAL_ROUTE in
        stdout) printf '%-63s\n' "$record" ;;
        fifo) printf '%-63s\n' "$record" >&"$sink_fd" ;;
        child)
            # At most one helper at a time.
            if [ -z "$child_pid" ] || ! kill -0 "$child_pid" 2>/dev/null; then
                printf '%-63s\n' "$record" > "$TRIAL_SINK_PATH" &
                child_pid=$!
            fi
            ;;
        slot)
            # Opens the file held since the start again at offset 0, so a
            # path replaced by a FIFO or a link has no effect.
            [ -n "$sink_fd" ] || return 0
            printf '%-63s\n' "$record" 1<> "/proc/self/fd/$sink_fd"
            ;;
    esac
}

# Same length as `plain_wait`, with samples in between. The read ends at each
# tick; it sees EOF when the one sleeper of this cycle ends.
sampled_wait() {
    local timer='' sleeper rc line step start left=$TRIAL_SLEEP_S gate_due=0
    memhook_read_uptime /proc/uptime
    start=$MEMHOOK_UP
    if { exec {timer}< <(exec "$TRIAL_TIMER_CMD" "$TRIAL_SLEEP_S"); } 2>/dev/null; then
        sleeper=$!
        while :; do
            if [ "$TRIAL_VARIANT" = job ] && [ "$gate_left" -eq 0 ]; then
                step=$TRIAL_GATE_S
            else
                step=$TRIAL_TICK_S
            fi
            rc=0
            IFS= read -r -t "$step" -u "$timer" line 2>/dev/null || rc=$?
            [ "$rc" -gt 128 ] || break
            if [ "$TRIAL_VARIANT" = job ]; then
                gate_due=$(( gate_due - 1 ))
                if [ "$gate_left" -eq 0 ] || [ "$gate_due" -le 0 ]; then
                    gate_due=$TRIAL_GATE_S
                    if job_live 2>/dev/null; then gate_left=$TRIAL_GATE_HOLD; fi
                fi
                [ "$gate_left" -gt 0 ] || continue
                gate_left=$(( gate_left - 1 ))
            fi
            trial_tick 2>/dev/null || true
            if [ -n "$TRIAL_EVENT" ]; then deliver 2>/dev/null || true; fi
        done
        exec {timer}<&-
        wait "$sleeper" || true
        memhook_read_uptime /proc/uptime
        if [ -n "$start" ] && [ -n "$MEMHOOK_UP" ]; then
            left=$(( TRIAL_SLEEP_S - (MEMHOOK_UP - start + 500000) / 1000000 ))
        fi
    fi
    if [ $(( left * 10 )) -le "$TRIAL_SLEEP_S" ]; then
        timer_failures=0
        return 0
    fi
    # The timer ended early: wait the rest the ordinary way, which cannot spin.
    # After three failures in a row stay with the ordinary loop for good.
    early_timers=$(( early_timers + 1 ))
    timer_failures=$(( timer_failures + 1 ))
    [ "$timer_failures" -lt 3 ] || sampling=0
    [ "$left" -le "$TRIAL_SLEEP_S" ] || left=$TRIAL_SLEEP_S
    plain_wait "$left"
}

if [ "$TRIAL_VARIANT" != idle ]; then
    # shellcheck source=classify.sh
    . "$TRIAL_DIR/classify.sh"
    sampling=1
    open_sink 2>/dev/null || TRIAL_ROUTE=none
fi

while true; do
    relay_setup_notice "$TRIAL_NOTICE" || true
    if [ "$sampling" -eq 1 ]; then
        sampled_wait
    else
        plain_wait "$TRIAL_SLEEP_S"
    fi
done
