#!/bin/bash
# Deterministic replay of the trial classifier with a virtual clock (issue 07).
# Every tick writes fake cgroup, PSI and uptime files and then runs the same
# trial_tick as loop.sh, under the same shell options. Nothing waits.
# Run it only through run.sh.
set -euo pipefail

TRIAL_DIR=${BASH_SOURCE[0]%/*}
TRIAL_HOOK=${TRIAL_HOOK:-$TRIAL_DIR/hook.sh}
W=$(mktemp -d)
TRIAL_CGROUP_DIR=$W/cg
export BOXA_MEMHOOK_UPTIME_FILE=$W/uptime
export BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE=$W/system
mkdir "$TRIAL_CGROUP_DIR"
# shellcheck source=classify.sh
. "$TRIAL_DIR/classify.sh"

CAP=10737418240
pass=0
fail=0
sum_false=0
sum_missed=0
worst_local=0

check() { # <name> <expected> <actual>
    if [ "$2" = "$3" ]; then
        pass=$(( pass + 1 ))
    else
        fail=$(( fail + 1 ))
        printf 'FAIL %s: expected [%s], got [%s]\n' "$1" "$2" "$3"
    fi
}

psi() { # <file> <total>
    printf 'some avg10=0.00 avg60=0.00 avg300=0.00 total=%s\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=%s\n' \
        "$2" "$2" > "$1"
}

# Writes the state at $now. $lost is none, psi (both PSI files), local or max:
# the files that are missing in this sample.
put() {
    local cs=$(( now / 10000 )) d=${TRIAL_CGROUP_DIR:?}
    printf '%d.%02d 1.00\n' $(( cs / 100 )) $(( cs % 100 )) > "$W/uptime"
    psi "$d/memory.pressure" "$local_us"
    psi "$W/system" "$system_us"
    printf 'low 0\nhigh 0\nmax %s\noom 0\noom_kill 0\n' "$max" \
        > "$d/memory.events.local"
    printf '%s\n' "$cap" > "$d/memory.max"
    if [ "$cap" = max ]; then
        printf '%s\n' "$CAP" > "$d/memory.current"
    else
        printf '%s\n' $(( cap * raw / 100 )) > "$d/memory.current"
    fi
    case $lost in
        psi) mv -f "$d/memory.pressure" "$W/gone"; mv -f "$W/system" "$W/gone" ;;
        local) mv -f "$d/memory.pressure" "$W/gone" ;;
        max) mv -f "$d/memory.events.local" "$W/gone" ;;
    esac
}

begin() { # <name> <stall start in 1/100 s, or -> <tool end in s, or never>
    name=$1
    onset=$2
    tool_end=$3
    now=50000000
    local_us=3000000000
    system_us=4000000000
    max=2985191
    cap=$CAP
    raw=50
    step_us=1000000
    lost=none
    warns=0
    escalations=0
    recoveries=0
    unknowns=0
    detect=-
    escalated=-
    takeover=-
    pending=
    hook_at=never
    kinds=
    trial_reset
    put
    trial_tick 2>/dev/null
    t0=$now
    hook_base=("$MEMHOOK_UP" "$MEMHOOK_LOCAL_FULL" "$MEMHOOK_SYSTEM_FULL"
        "$MEMHOOK_MAX" "$MEMHOOK_MAX_SRC")
}

ms() { # <microseconds>: sets MS to seconds with two decimals
    printf -v MS '%d.%02d' $(( $1 / 1000000 )) $(( $1 % 1000000 / 10000 ))
}

# The hook compares its own two samples with the shipped limits.
hook_returns() {
    trial_hook_limits shipped
    memhook_stall_compare "${hook_base[@]}" "$MEMHOOK_UP" \
        "$MEMHOOK_LOCAL_FULL" "$MEMHOOK_SYSTEM_FULL" "$MEMHOOK_MAX" \
        "$MEMHOOK_MAX_SRC"
    trial_hook_limits trial
    ms $(( now - t0 ))
    hook_at="$MS:$MEMHOOK_STALL_CLASS"
}

# seg <seconds> <raw %> <local ms/s> <system ms/s> <max hits/s>
# One tick per $step_us.
seg() {
    local end=$(( now + $1 * 1000000 ))
    raw=$2
    while [ "$now" -lt "$end" ]; do
        now=$(( now + step_us ))
        local_us=$(( local_us + $3 * step_us / 1000 ))
        system_us=$(( system_us + $4 * step_us / 1000 ))
        max=$(( max + $5 * step_us / 1000000 ))
        put
        tick
        if [ "$tool_end" != never ] && [ "$hook_at" = never ] \
            && [ $(( now - t0 )) -ge $(( tool_end * 1000000 )) ]; then
            hook_returns
        fi
    done
}

# One classifier tick, then the stub receiver. It looks every other second and
# takes only the newest event.
tick() {
    local rel=$(( now - t0 ))
    trial_tick 2>/dev/null || true
    [ "$TRIAL_STATE" = ok ] || unknowns=$(( unknowns + 1 ))
    if [ "${#TRIAL_HITS}" -gt "$TRIAL_WINDOW" ]; then
        check "$name window" bounded no
    fi
    case $TRIAL_EVENT in
        warn*)
            warns=$(( warns + 1 ))
            kinds="$kinds${kinds:+,}${TRIAL_EVENT#* }"
            if [ "$detect" = - ]; then detect=$rel; fi
            pending=1
            ;;
        escalate*)
            escalations=$(( escalations + 1 ))
            if [ "$escalated" = - ]; then escalated=$rel; fi
            ;;
        recovered*) recoveries=$(( recoveries + 1 )) ;;
    esac
    if [ -n "$pending" ] && [ $(( rel / 1000000 % 2 )) -eq 0 ] \
        && [ "$takeover" = - ]; then
        takeover=$rel
    fi
}

# finish <expected warnings> <kinds> <escalations> <recoveries> [gap]
# "gap" marks a known weakness: counted as missed, checked separately.
finish() {
    local late=- shown_detect=- shown_escalated=- shown_takeover=- extra missed
    if [ "$detect" != - ]; then
        ms "$detect"
        shown_detect=$MS
        if [ "$onset" != - ]; then
            late=$(( detect - onset * 10000 ))
            if [ "$2" = local ] && [ "$late" -gt "$worst_local" ]; then
                worst_local=$late
            fi
            ms "$late"
            late=$MS
        fi
    fi
    if [ "$escalated" != - ]; then ms "$escalated"; shown_escalated=$MS; fi
    if [ "$takeover" != - ]; then ms "$takeover"; shown_takeover=$MS; fi
    extra=$(( warns > $1 ? warns - $1 : 0 ))
    missed=$(( warns < $1 ? $1 - warns : 0 ))
    sum_false=$(( sum_false + extra ))
    sum_missed=$(( sum_missed + missed ))
    if [ "$onset" != - ]; then ms $(( onset * 10000 )); else MS=-; fi
    printf '| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |\n' \
        "$name" "$MS" "$shown_detect" "$late" "$shown_escalated" \
        "$shown_takeover" "$hook_at" "${kinds:--}" "$recoveries" "$unknowns" \
        "$extra" "$missed"
    if [ "${5:-}" != gap ]; then
        check "$name" "$1 $2 $3 $4" \
            "$warns ${kinds:--} $escalations $recoveries"
    fi
}

echo '| scenario | stall start | detected | delay | escalated | stub took over | hook returns : says | warnings | recovered | unknown ticks | false | missed |'

# --- quiet cases: no single signal proves a stall ---
begin 'warm cache, raw 99 %, max rises' - 60
seg 60 99 5 8 300
finish 0 - 0 0
begin 'raw 99 % alone' - 60
seg 60 99 0 0 0
finish 0 - 0 0
begin 'max alone, 5000 hits/s' - 60
seg 60 60 0 0 5000
finish 0 - 0 0
begin 'short spike, 2 s at 80 %' 1000 40
seg 10 95 0 0 0; seg 2 99 800 800 50; seg 28 95 0 0 0
finish 0 - 0 0
begin 'spike of 2 s every 10 s' 800 60
for _ in 1 2 3 4 5 6; do seg 8 95 0 0 0; seg 2 99 800 800 50; done
finish 0 - 0 0
begin 'steady 15 % stall, below the threshold by design' 1000 70
seg 10 95 0 0 0; seg 60 99 150 150 50
finish 0 - 0 0

# --- sustained local pressure: the tool never returns, no Job exists ---
for phase in 0 25 50 75 90; do
    begin "local 80 %, starts $phase % into a tick" $(( 2000 + phase )) never
    seg 20 95 0 0 0
    seg 1 99 $(( 8 * (100 - phase) )) $(( 8 * (100 - phase) )) 50
    seg 39 99 800 800 50
    finish 1 local 1 0
done
begin 'local 25 %, just above the threshold' 2000 never
seg 20 95 0 0 0; seg 40 99 250 250 5
finish 1 local 1 0
begin 'local, slow rise by 3 % per second' 2600 never
seg 20 95 0 0 0
for (( i = 1; i <= 25; i++ )); do seg 1 99 $(( i * 30 )) $(( i * 30 )) 5; done
finish 1 local 1 0
begin 'local, stall only in every second tick' 2000 never
seg 20 95 0 0 0
for _ in 1 2 3 4 5 6 7 8 9 10; do seg 1 99 600 600 5; seg 1 99 0 0 0; done
finish 1 local 1 0
clean_worst=$worst_local
begin 'local, PSI totals published only every 2 s' 2000 never
seg 20 95 0 0 0
for _ in 1 2 3 4 5 6 7 8 9 10; do seg 1 99 0 0 5; seg 1 99 1200 1200 5; done
finish 1 local 1 0

# --- other sources ---
begin 'system-wide' 2000 never
seg 20 40 0 0 0; seg 30 40 20 600 0
finish 1 wider 1 0
begin 'mixed: local and strong pressure elsewhere' 2000 never
seg 20 95 0 0 0; seg 30 99 300 800 5
finish 1 mixed 1 0
begin 'severe stall without a max hit' 2000 never
seg 20 95 0 0 0; seg 30 99 600 600 0
finish 1 wider 1 0
begin 'stall and max hits, no finite limit' 2000 never
cap=max
seg 20 95 0 0 0; seg 30 99 600 600 5
finish 1 pressure 1 0
begin 'uncertain: stall, max counter missing' 2000 50
lost=max
seg 20 95 0 0 0; seg 30 99 600 600 5
finish 1 - 0 0 gap
check 'uncertain state' '0 unknown' "$warns $TRIAL_STATE"

# --- lost data, counters, clock ---
begin 'PSI outage of 10 s during a stall' 1000 never
seg 10 95 0 0 0; seg 2 99 800 800 5
lost=psi
seg 10 99 800 800 5
check 'outage state' 'unknown 0' "$TRIAL_STATE $warns"
lost=none
seg 10 99 800 800 5
finish 1 local 0 0
begin 'reader lost for good during a stall' 1000 never
seg 10 95 0 0 0; seg 2 99 800 800 5
lost=local
seg 40 99 800 800 5
finish 1 - 0 0 gap
check 'lost reader state' '0 unknown' "$warns $TRIAL_STATE"
begin 'counter reset while healthy' - 30
seg 10 95 0 0 0; local_us=10; system_us=20; max=0; seg 20 50 0 0 0
finish 0 - 0 0
begin 'counter reset in an incident, new cgroup healthy' 1000 never
seg 10 95 0 0 0; seg 5 99 800 800 5
local_us=10; max=0; seg 20 50 0 0 0
finish 1 local 0 0
check 'reset closes the incident' 0 "$TRIAL_LEVEL"
begin 'sleep/wake 1 h, healthy, PSI total jumps 2 s' - 3620
seg 10 95 0 0 0
now=$(( now + 3600000000 )); local_us=$(( local_us + 2000000 ))
system_us=$(( system_us + 2000000 )); max=$(( max + 500 ))
seg 20 95 0 0 0
finish 0 - 0 0
begin 'sleep/wake between hits' 1000 never
seg 10 95 0 0 0; seg 2 99 800 800 5
now=$(( now + 60000000 ))
seg 1 99 800 800 5
check 'gap state' 'unknown 0' "$TRIAL_STATE $warns"
seg 2 99 800 800 5; seg 20 95 0 0 0
finish 0 - 0 0
begin 'sleep/wake in an open incident, stall goes on' 1000 never
seg 10 95 0 0 0; seg 5 99 800 800 5
now=$(( now + 60000000 ))
seg 5 99 800 800 5
finish 1 local 0 0
begin 'timer read interrupted, reads 10 ms apart' - never
seg 5 95 0 0 0
for _ in 1 2 3 4 5 6 7 8 9 10; do
    now=$(( now + 10000 )); local_us=$(( local_us + 9000 )); max=$(( max + 1 ))
    put
    tick
done
seg 10 95 0 0 0
finish 0 - 0 0

# --- recovery and a second incident ---
begin 'recovery after 15 s, second incident' 1000 never
seg 10 95 0 0 0; seg 15 99 800 800 5; seg 20 80 0 0 0; seg 15 99 800 800 5
finish 2 local,local 2 1
begin 'only 10 healthy seconds between two stalls' 1000 never
seg 10 95 0 0 0; seg 8 99 800 800 5; seg 10 80 0 0 0; seg 8 99 800 800 5
finish 1 local 0 0
begin 'second incident, warm cache raises max between (P0 rearm)' 1000 never
seg 10 95 0 0 0; seg 15 99 800 800 5; seg 60 99 5 5 3; seg 15 99 800 800 5
finish 2 local,local 2 1 gap
check 'P0 rearm rule hides the second incident' 1 "$warns"
TRIAL_REARM_NEEDS_NO_MAX=0
begin 'the same trace, rearm rule of the shipped hook' 1000 never
seg 10 95 0 0 0; seg 15 99 800 800 5; seg 60 99 5 5 3; seg 15 99 800 800 5
finish 2 local,local 2 1
TRIAL_REARM_NEEDS_NO_MAX=1

# --- the stall slows down the sampler too ---
for slow in 1500 2000 2500 3000; do
    begin "local 90 %, sampler runs every $slow ms" 2000 never
    seg 20 95 0 0 0
    step_us=$(( slow * 1000 ))
    seg 40 99 900 900 5
    finish 1 local 1 0
done
begin 'local 90 %, sampler runs every 3500 ms' 2000 62
seg 20 95 0 0 0
step_us=3500000
seg 42 99 900 900 5
finish 1 local 1 0 gap
check 'a sampler slower than the gap limit never warns' '0 unknown' \
    "$warns $TRIAL_STATE"

# --- refuted property: "a short spike stays quiet" ---
# The same 2 s spike (80 % full, raw 99 %, 1.6 s of stall and 100 max hits in
# total) at 100 offsets into a tick. Not part of the table above and not in its
# "false" count. The check records what this prototype does, not what it should
# do. It is no estimate of how often false alarms would happen in real use.
offset_warns=0
offset_runs=
offset_kinds=
run_from=0
run_state=
offset_run_end() { # <last offset in 1/100 s>
    printf '| %s-%s ms | %s | %s |\n' $(( run_from * 10 )) $(( $1 * 10 )) \
        $(( $1 - run_from + 1 )) "$run_state"
    offset_runs="$offset_runs${offset_runs:+ }$(( run_from * 10 ))-$(( $1 * 10 )):$run_state"
}
echo
echo '| 2 s spike starts this far into a tick | offsets | result |'
for (( p = 0; p < 100; p++ )); do
    begin "offset-$p" $(( 1000 + p )) never
    seg 10 99 0 0 0
    seg 1 99 $(( 8 * (100 - p) )) $(( 8 * (100 - p) )) $(( 50 - p / 2 ))
    seg 1 99 800 800 50
    seg 1 99 $(( 8 * p )) $(( 8 * p )) $(( p / 2 ))
    offset_warns=$(( offset_warns + warns ))
    [ -z "$kinds" ] || [[ " $offset_kinds " = *" $kinds "* ]] \
        || offset_kinds="$offset_kinds${offset_kinds:+ }$kinds"
    if [ "$warns" -eq 0 ]; then state=quiet; else state=warns; fi
    if [ "$state" != "$run_state" ]; then
        [ -z "$run_state" ] || offset_run_end $(( p - 1 ))
        run_from=$p
        run_state=$state
    fi
done
offset_run_end 99
printf 'offsets: %s warnings (%s) in 100 offsets, "short spikes stay quiet" is refuted\n' \
    "$offset_warns" "${offset_kinds:--}"
check 'measured spike offsets' \
    '51 local 0-240:quiet 250-750:warns 760-990:quiet' \
    "$offset_warns $offset_kinds $offset_runs"

# --- counterexample: the escalation does not prove 10 s of continuous stall ---
# TRIAL_RUN_US is the age of the incident. It also counts the four healthy
# seconds. The checks record the measured behaviour.
echo
echo '| 3 + 4 + 3, second | window | TRIAL_RUN_US | level | event so far |'
trace_row() { # <expected window, TRIAL_RUN_US, level, warnings, escalations>
    ms $(( now - t0 ))
    printf '| %s | %s | %s | %s | %s |\n' "$MS" "$TRIAL_HITS" "$TRIAL_RUN_US" \
        "$TRIAL_LEVEL" "warn ${kinds:--} at $detect us, escalated at $escalated us"
    check "3 + 4 + 3 at $MS" "$1" \
        "$TRIAL_HITS $TRIAL_RUN_US $TRIAL_LEVEL $warns $escalations"
}
begin '3 + 4 + 3' 1000 never
seg 10 99 0 0 0
seg 3 99 800 800 50
trace_row '..LLL 3000000 1 1 0'
seg 4 99 0 0 0
trace_row 'L.... 7000000 1 1 0'
seg 3 99 800 800 50
trace_row '..LLL 10000000 2 1 1'
check '3 + 4 + 3 times' '13000000 local 20000000' "$detect $kinds $escalated"
echo

# --- malformed input under `set -euo pipefail`: no warning, no exit ---
# shellcheck disable=SC2016 # Literal text: it must never be expanded.
bad_values=('' x -5 08 1e9 99999999999999999999999999 ' ' '$(id)' 'a[$(id)]' 0x10)
bad_warns=0
bad_ticks=0
for target in psi uptime max current; do
    for value in "${bad_values[@]}"; do
        begin malformed - never
        raw=99
        for (( i = 0; i < 6; i++ )); do
            now=$(( now + 1000000 )); local_us=$(( local_us + 800000 ))
            system_us=$(( system_us + 800000 )); max=$(( max + 5 ))
            put
            case $target in
                psi) psi "$TRIAL_CGROUP_DIR/memory.pressure" "$value" ;;
                uptime) printf '%s\n' "$value" > "$W/uptime" ;;
                max)
                    printf 'max %s\n' "$value" \
                        > "$TRIAL_CGROUP_DIR/memory.events.local"
                    ;;
                current)
                    printf '%s\n' "$value" > "$TRIAL_CGROUP_DIR/memory.current"
                    ;;
            esac
            tick
            bad_ticks=$(( bad_ticks + 1 ))
        done
        bad_warns=$(( bad_warns + warns ))
        check "malformed $target [$value] state" unknown "$TRIAL_STATE"
    done
done
check 'malformed input warnings' 0 "$bad_warns"

# --- bounded state ---
state_size() {
    local v value
    SIZE=0
    for v in TRIAL_HITS TRIAL_HEALTHY_US TRIAL_KIND TRIAL_P_LOCAL \
        TRIAL_P_SYSTEM TRIAL_P_MAX TRIAL_P_UP TRIAL_RUN_US; do
        value=${!v}
        SIZE=$(( SIZE + ${#v} + ${#value} ))
    done
    VARS=$(compgen -v | grep -c '^\(TRIAL\|MEMHOOK\)')
}
begin 'long run' - never
seg 20 99 800 800 5
state_size
first_size=$SIZE
first_vars=$VARS
seg 3000 99 800 800 5
state_size
printf 'state: %s bytes in %s variables after 20 ticks, %s in %s after 3020\n' \
    "$first_size" "$first_vars" "$SIZE" "$VARS"
check 'variable count' "$first_vars" "$VARS"
check 'state size' yes "$([ $(( SIZE - first_size )) -le 8 ] && echo yes || echo no)"
check 'one warning in 3020 stalled ticks' '1 1' "$warns $escalations"

# --- elapsed time of one tick on the real files of this container ---
# Real time, 100 ticks 20 ms apart. The only part of this script that waits.
TRIAL_CGROUP_DIR=/sys/fs/cgroup
unset BOXA_MEMHOOK_UPTIME_FILE BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE
TRIAL_MIN_STEP_US=1
trial_reset
exec {pause}< <(exec sleep 5)
tick_sum=0
tick_max=0
for (( i = 0; i < 100; i++ )); do
    IFS= read -r -t 0.02 -u "$pause" _ || true
    from=${EPOCHREALTIME/./}
    trial_tick 2>/dev/null || true
    took=$(( ${EPOCHREALTIME/./} - from ))
    tick_sum=$(( tick_sum + took ))
    [ "$took" -le "$tick_max" ] || tick_max=$took
done
exec {pause}<&-
printf 'one tick on real files: mean %s us, max %s us elapsed, state %s\n' \
    $(( tick_sum / 100 )) "$tick_max" "$TRIAL_STATE"

check 'worst local delay with clean samples is at most 5 s' yes \
    "$([ "$clean_worst" -le 5000000 ] && echo yes || echo no)"
ms "$clean_worst"
printf 'worst local delay with clean samples: %s s' "$MS"
ms "$worst_local"
printf ', with an outage or a slow sampler: %s s\n' "$MS"
printf 'malformed ticks: %s with %s warnings; original scenarios only: false: %s, missed: %s\n' \
    "$bad_ticks" "$bad_warns" "$sum_false" "$sum_missed"
printf 'REPLAY pass=%s fail=%s\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
