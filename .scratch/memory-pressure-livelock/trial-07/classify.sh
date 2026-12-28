# shellcheck shell=bash
# Trial classifier for issue 07. Not shipped, sourced by loop.sh and replay.sh.
#
# It adds a short window on top of the shipped hook: all readers, the interval
# check, the local / wider / mixed / unknown classes and the healthy-time rule
# are the functions of scripts/hooks/boxa-memory-context.sh, used unchanged.
# Only their numeric limits differ, because one interval is about 1 s here.
#
# One tick uses Bash builtins only: no fork, exec, write or network access.

# shellcheck disable=SC2034 # The hook reads this variable when it is sourced.
BOXA_MEMHOOK_NO_MAIN=1
# shellcheck source=../../../scripts/hooks/boxa-memory-context.sh
. "$TRIAL_HOOK"

# P0 trial values.
TRIAL_RAW_PCT=90            # raw usage of a finite cap for a local warning
TRIAL_WINDOW=5              # valid samples kept
TRIAL_NEED=3                # hits in the window for a warning
TRIAL_ESCALATE_US=10000000  # TRIAL_RUN_US for the second level, see trial_tick
TRIAL_GAP_US=3000000        # a longer interval is a clock gap: unknown
TRIAL_MIN_STEP_US=500000    # a shorter interval is not a sample
# 1 = P0 rule: rearm needs healthy time without a new max hit.
# 0 = rule of the shipped hook: max does not matter for rearming.
TRIAL_REARM_NEEDS_NO_MAX=${TRIAL_REARM_NEEDS_NO_MAX:-1}

# trial_hook_limits <trial|shipped>
# Limits read by the hook functions. "shipped" is used only by the replay, to
# ask what the hook itself would say when the tool returns.
# shellcheck disable=SC2034 # Read by the sourced hook.
trial_hook_limits() {
    if [ "$1" = trial ]; then
        MEMHOOK_STALL_MIN_US=1
        MEMHOOK_STALL_MAX_INTERVAL_US=$TRIAL_GAP_US
    else
        MEMHOOK_STALL_MIN_US=3000000
        MEMHOOK_STALL_MAX_INTERVAL_US=7200000000
    fi
}

trial_reset() {
    TRIAL_P_UP=
    TRIAL_P_LOCAL=
    TRIAL_P_SYSTEM=
    TRIAL_P_MAX=
    TRIAL_P_SRC=
    TRIAL_HITS=         # at most TRIAL_WINDOW characters
    TRIAL_RUN_US=0
    TRIAL_HEALTHY_US=0
    TRIAL_LEVEL=0       # 0 no incident, 1 warned, 2 escalated
    TRIAL_KIND=none
    TRIAL_STATE=unknown # ok | unknown
    TRIAL_EVENT=        # set for the tick that has something to say
    TRIAL_TICKS=0
    TRIAL_UNKNOWN_TICKS=0
}

# An unknown tick never counts for a warning or for recovery.
trial_unknown() {
    TRIAL_STATE=unknown
    TRIAL_HITS=
    TRIAL_RUN_US=0
    TRIAL_HEALTHY_US=0
    TRIAL_UNKNOWN_TICKS=$(( TRIAL_UNKNOWN_TICKS + 1 ))
}

trial_advance() {
    TRIAL_P_UP=$MEMHOOK_UP
    TRIAL_P_LOCAL=$MEMHOOK_LOCAL_FULL
    TRIAL_P_SYSTEM=$MEMHOOK_SYSTEM_FULL
    TRIAL_P_MAX=$MEMHOOK_MAX
    TRIAL_P_SRC=$MEMHOOK_MAX_SRC
}

# Sets TRIAL_RAW to yes | no | unknown: raw usage at or above the threshold of
# a finite limit. Read only when the interval already shows a severe stall.
trial_read_raw() {
    local cur='' cap=''
    TRIAL_RAW=unknown
    IFS= read -r cur < "$TRIAL_CGROUP_DIR/memory.current" || cur=
    IFS= read -r cap < "$TRIAL_CGROUP_DIR/memory.max" || cap=
    memhook_is_uint "$cur" || return 0
    if [ "$cap" = max ]; then
        TRIAL_RAW=no
        return 0
    fi
    memhook_pct "$cur" "$cap"
    [ -n "$MEMHOOK_PCT" ] || return 0
    if [ "$MEMHOOK_PCT" -ge "$TRIAL_RAW_PCT" ]; then
        TRIAL_RAW=yes
    else
        TRIAL_RAW=no
    fi
}

# Turns the class of the last interval into one window character:
# . quiet, L local hit, M local hit with extra pressure from elsewhere,
# W pressure from elsewhere, P severe stall without proof that the limit caused
# it, ? unknown.
trial_mark() {
    TRIAL_MARK=.
    case $MEMHOOK_STALL_CLASS in
        none) ;;
        wider) TRIAL_MARK=W ;;
        local | mixed)
            TRIAL_MARK=P
            if [ "${MEMHOOK_STALL_MAX:-0}" -gt 0 ] \
                && memhook_stall_severe "$MEMHOOK_STALL_LOCAL" \
                    "$MEMHOOK_STALL_ELAPSED"; then
                trial_read_raw
                case $TRIAL_RAW in
                    unknown) TRIAL_MARK='?' ;;
                    yes)
                        TRIAL_MARK=L
                        [ "$MEMHOOK_STALL_CLASS" = local ] || TRIAL_MARK=M
                        ;;
                esac
            fi
            ;;
        *) TRIAL_MARK='?' ;;
    esac
}

# trial_tick
# Takes one sample and sets TRIAL_STATE and TRIAL_EVENT ("" or
# "<warn|escalate|recovered> <kind>"). Call it as `trial_tick || true` with
# stderr on /dev/null: a file error must not end the loop or reach the log.
trial_tick() {
    local step limit_hits any wider
    TRIAL_EVENT=
    TRIAL_TICKS=$(( TRIAL_TICKS + 1 ))
    memhook_read_stall_sample "$TRIAL_CGROUP_DIR"
    if [ -z "$MEMHOOK_UP" ] || [ -z "$MEMHOOK_LOCAL_FULL" ]; then
        trial_unknown
        return 0
    fi
    if [ -n "$TRIAL_P_UP" ]; then
        step=$(( MEMHOOK_UP - TRIAL_P_UP ))
        # An interrupted timer read came early: wait for a full interval.
        if [ "$step" -ge 0 ] && [ "$step" -lt "$TRIAL_MIN_STEP_US" ]; then
            return 0
        fi
    else
        step=0
    fi
    memhook_stall_compare \
        "$TRIAL_P_UP" "$TRIAL_P_LOCAL" "$TRIAL_P_SYSTEM" "$TRIAL_P_MAX" \
        "$TRIAL_P_SRC" \
        "$MEMHOOK_UP" "$MEMHOOK_LOCAL_FULL" "$MEMHOOK_SYSTEM_FULL" \
        "$MEMHOOK_MAX" "$MEMHOOK_MAX_SRC"
    trial_advance
    if [ "$MEMHOOK_STALL_INTERVAL" != valid ]; then
        # A counter that went back means a new cgroup, so the old incident is
        # over. After a clock gap the incident stays open: no second warning.
        if [ "$step" -le "$TRIAL_GAP_US" ]; then
            TRIAL_LEVEL=0
            TRIAL_KIND=none
        fi
        trial_unknown
        return 0
    fi
    trial_mark
    if [ "$TRIAL_MARK" = '?' ]; then
        trial_unknown
        return 0
    fi

    TRIAL_STATE=ok
    TRIAL_HITS=$TRIAL_HITS$TRIAL_MARK
    [ "${#TRIAL_HITS}" -le "$TRIAL_WINDOW" ] || TRIAL_HITS=${TRIAL_HITS#?}
    any=${TRIAL_HITS//./}
    limit_hits=${any//[!LM]/}
    # Three different things:
    # - TRIAL_RUN_US is the age of the incident, not stall time. It counts from
    #   the first hit while at least one hit is left in the window, so up to
    #   four fully healthy intervals in a row are added too. "3 + 4 + 3" in
    #   replay.sh escalates after 3 s + 3 s of stall.
    # - Continuous trouble is not measured anywhere in this fixture.
    # - TRIAL_HEALTHY_US below is the healthy interval needed before a new
    #   warning (rearm). It does not depend on TRIAL_RUN_US.
    # Do not reuse this timer, and never derive an end of work from it.
    if [ -n "$any" ]; then
        TRIAL_RUN_US=$(( TRIAL_RUN_US + MEMHOOK_STALL_ELAPSED ))
    else
        TRIAL_RUN_US=0
    fi

    if [ "${#any}" -ge "$TRIAL_NEED" ]; then
        if [ "$TRIAL_LEVEL" -eq 0 ]; then
            if [ "${#limit_hits}" -ge "$TRIAL_NEED" ]; then
                TRIAL_KIND=local
                wider=${limit_hits//L/}
                [ $(( ${#wider} * 2 )) -le "${#limit_hits}" ] || TRIAL_KIND=mixed
            else
                TRIAL_KIND=pressure
                wider=${any//[!W]/}
                [ $(( ${#wider} * 2 )) -le "${#any}" ] || TRIAL_KIND=wider
            fi
            TRIAL_LEVEL=1
            TRIAL_EVENT="warn $TRIAL_KIND"
        elif [ "$TRIAL_LEVEL" -eq 1 ] && [ "$TRIAL_MARK" != . ] \
            && [ "$TRIAL_RUN_US" -ge "$TRIAL_ESCALATE_US" ]; then
            TRIAL_LEVEL=2
            TRIAL_EVENT="escalate $TRIAL_KIND"
        fi
    fi

    [ "$TRIAL_LEVEL" -gt 0 ] || return 0
    if [ "$TRIAL_REARM_NEEDS_NO_MAX" -eq 1 ] \
        && [ "${MEMHOOK_STALL_MAX:-0}" -gt 0 ]; then
        TRIAL_HEALTHY_US=0
        return 0
    fi
    memhook_stall_incident 1 "$TRIAL_HEALTHY_US"
    TRIAL_HEALTHY_US=$MEMHOOK_STALL_HEALTHY
    if [ "$MEMHOOK_STALL_OPEN" -eq 0 ]; then
        TRIAL_EVENT="recovered $TRIAL_KIND"
        TRIAL_LEVEL=0
        TRIAL_KIND=none
        TRIAL_HITS=
        TRIAL_RUN_US=0
    fi
}

trial_hook_limits trial
trial_reset
