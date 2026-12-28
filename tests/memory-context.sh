#!/bin/bash
# Plain-bash assertions for scripts/hooks/boxa-memory-context.sh.
# Runs without Docker: unit tests source the script's functions
# (BOXA_MEMHOOK_NO_MAIN=1), end-to-end cases execute it with the env
# seams pointing at fixture cgroup files. Usage: bash tests/memory-context.sh
# Labels starting with "e2e-jq:" need jq, which wraps the final JSON; every
# other case runs without it and still sees the composed message text.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
HOOK="$SCRIPT_DIR/../scripts/hooks/boxa-memory-context.sh"

# shellcheck disable=SC2034  # Consumed by the dynamically sourced hook below.
BOXA_MEMHOOK_NO_MAIN=1
# shellcheck source-path=SCRIPTDIR source=../scripts/hooks/boxa-memory-context.sh disable=SC1091
source "$HOOK"
unset BOXA_MEMHOOK_NO_MAIN

_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT

fail_count=0
free_pass=0
free_fail=0
jq_pass=0
jq_fail=0

# record <label> <pass|fail>: counts jq-dependent cases apart from the rest.
record() {
    case "$1:$2" in
        e2e-jq:*:pass) jq_pass=$((jq_pass + 1)) ;;
        e2e-jq:*:fail) jq_fail=$((jq_fail + 1)) ;;
        *:pass) free_pass=$((free_pass + 1)) ;;
        *) free_fail=$((free_fail + 1)) ;;
    esac
    if [ "$2" = fail ]; then fail_count=$((fail_count + 1)); fi
}

assert_eq() {
    local label="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        printf 'PASS  %s\n' "$label"
        record "$label" pass
    else
        printf 'FAIL  %s\n      expected: %q\n      actual:   %q\n' \
            "$label" "$expected" "$actual"
        record "$label" fail
    fi
}

assert_contains() {
    local label="$1" needle="$2" haystack="$3"
    case "$haystack" in
        *"$needle"*)
            printf 'PASS  %s\n' "$label"
            record "$label" pass
            ;;
        *)
            printf 'FAIL  %s\n      missing:  %q\n      in:       %q\n' \
                "$label" "$needle" "$haystack"
            record "$label" fail
            ;;
    esac
}

# ---------------------------------------------------------------------------
# Unit: band transitions (the hysteresis table)
# ---------------------------------------------------------------------------

band_case() {
    local label="$1" old="$2" pct="$3" want_new="$4" want_warn="$5"
    memhook_band_transition "$old" "$pct"
    assert_eq "band: $label -> new" "$want_new" "$MEMHOOK_NEW_BAND"
    assert_eq "band: $label -> warn" "$want_warn" "$MEMHOOK_WARN_BAND"
}

band_case "idle at 50%"                 0  50  0  0
band_case "just below 80% stays quiet"  0  79  0  0
band_case "enter 80% band"              0  80 80 80
band_case "hover inside 80% band"      80  85 80  0
band_case "dip to 79% keeps band"      80  79 80  0
band_case "dip to 75% keeps band"      80  75 80  0
band_case "re-arm below 75%"           80  74  0  0
band_case "escalate 80 -> 90"          80  92 90 90
band_case "hover inside 90% band"      90  95 90  0
band_case "90 dips to 85, no repeat"   90  85 90  0
band_case "90 dips to 76, no repeat"   90  76 90  0
band_case "90 re-arms below 75%"       90  74  0  0
band_case "jump straight to 95%"        0  95 90 90
band_case "re-armed re-entry warns"     0  85 80 80
band_case "already 90 stays 90"        90  99 90  0

# ---------------------------------------------------------------------------
# Unit: oom counter dedup
# ---------------------------------------------------------------------------

memhook_oom_action 0 0
assert_eq "oom: no kills -> none" "none" "$MEMHOOK_OOM_ACTION"
memhook_oom_action 3 3
assert_eq "oom: unchanged counter -> none" "none" "$MEMHOOK_OOM_ACTION"
memhook_oom_action 0 2
assert_eq "oom: 0->2 -> report" "report" "$MEMHOOK_OOM_ACTION"
assert_eq "oom: 0->2 delta" "2" "$MEMHOOK_OOM_DELTA"
memhook_oom_action 4 5
assert_eq "oom: 4->5 -> report" "report" "$MEMHOOK_OOM_ACTION"
assert_eq "oom: 4->5 delta" "1" "$MEMHOOK_OOM_DELTA"
memhook_oom_action 5 1
assert_eq "oom: counter regression -> seed" "seed" "$MEMHOOK_OOM_ACTION"
memhook_oom_action 2 ""
assert_eq "oom: missing reading -> unknown" "unknown" "$MEMHOOK_OOM_ACTION"
memhook_oom_action "" 2
assert_eq "oom: no valid baseline -> unknown" "unknown:0" \
    "$MEMHOOK_OOM_ACTION:$MEMHOOK_OOM_DELTA"

# ---------------------------------------------------------------------------
# Unit: percentage / limit parsing
# ---------------------------------------------------------------------------

memhook_pct 800 1000
assert_eq "pct: 800/1000 = 80" "80" "$MEMHOOK_PCT"
memhook_pct 899 1000
assert_eq "pct: truncates down" "89" "$MEMHOOK_PCT"
memhook_pct 500 max
assert_eq "pct: unlimited -> empty" "" "$MEMHOOK_PCT"
memhook_pct "" 1000
assert_eq "pct: empty usage -> empty" "" "$MEMHOOK_PCT"
memhook_pct 500 0
assert_eq "pct: zero limit -> empty" "" "$MEMHOOK_PCT"
memhook_pct 858993459200 1073741824000
assert_eq "pct: 800GiB/1000GiB no overflow" "80" "$MEMHOOK_PCT"

# ---------------------------------------------------------------------------
# Unit: effective usage reader (memory.current minus reclaimable cache)
# ---------------------------------------------------------------------------

usage_dir="$_TMPROOT/usage"
mkdir -p "$usage_dir"
printf '1000000\n' > "$usage_dir/memory.current"
printf 'anon 350000\ninactive_file 300000\nactive_file 200000\nslab_reclaimable 100000\nslab_unreclaimable 50000\n' \
    > "$usage_dir/memory.stat"
memhook_read_usage "$usage_dir"
assert_eq "usage: subtracts reclaimable cache and slab" "400000" "$MEMHOOK_USAGE"
printf 'inactive_file 900000\nactive_file 200000\n' > "$usage_dir/memory.stat"
memhook_read_usage "$usage_dir"
assert_eq "usage: clamps at zero" "0" "$MEMHOOK_USAGE"
printf 'inactive_file evil\nactive_file 200000\n' > "$usage_dir/memory.stat"
memhook_read_usage "$usage_dir"
assert_eq "usage: malformed stat value is ignored" "800000" "$MEMHOOK_USAGE"
rm -f "$usage_dir/memory.stat"
memhook_read_usage "$usage_dir"
assert_eq "usage: missing memory.stat degrades to raw current" "1000000" \
    "$MEMHOOK_USAGE"
printf 'garbage\n' > "$usage_dir/memory.current"
memhook_read_usage "$usage_dir"
assert_eq "usage: non-numeric memory.current stays empty" "" "$MEMHOOK_USAGE"

# ---------------------------------------------------------------------------
# Unit: memory.events reader
# ---------------------------------------------------------------------------

events="$_TMPROOT/memory.events"
printf 'low 0\nhigh 0\nmax 4\noom 2\noom_kill 7\noom_group_kill 0\n' > "$events"
memhook_read_oom_kill "$events"
assert_eq "events: reads oom_kill, not oom/max" "7" "$MEMHOOK_OOM_KILL"
memhook_read_oom_kill "$_TMPROOT/no-such-file"
assert_eq "events: missing file is not measured" "" "$MEMHOOK_OOM_KILL"
printf 'low 0\noom 2\n' > "$events"
memhook_read_oom_kill "$events"
assert_eq "events: absent key is not measured" "" "$MEMHOOK_OOM_KILL"
printf 'oom_kill 0\n' > "$events"
memhook_read_oom_kill "$events"
assert_eq "events: a real zero is a reading" "0" "$MEMHOOK_OOM_KILL"

# ---------------------------------------------------------------------------
# Unit: kernel kill-record parsing (real dmesg format)
# ---------------------------------------------------------------------------

kill_line='[ 8123.456789] Memory cgroup out of memory: Killed process 74157 (ugrep) total-vm:9273016kB, anon-rss:8123456kB, file-rss:1024kB, shmem-rss:0kB, UID:1000 pgtables:16108kB oom_score_adj:0'
memhook_parse_kill_line "$kill_line"
assert_eq "kill line: rc" "0" "$?"
assert_eq "kill line: pid" "74157" "$MEMHOOK_VICTIM_PID"
assert_eq "kill line: name" "ugrep" "$MEMHOOK_VICTIM_NAME"
assert_eq "kill line: anon-rss kB" "8123456" "$MEMHOOK_VICTIM_RSS_KB"
assert_eq "kill line: timestamp seconds" "8123" "$MEMHOOK_VICTIM_TS"

memhook_parse_kill_line "[ 12.3] systemd[1]: Started something." \
    && parse_rc=0 || parse_rc=$?
assert_eq "non-kill line rejected" "1" "$parse_rc"

# ---------------------------------------------------------------------------
# Unit: state round-trip and validation
# ---------------------------------------------------------------------------

state="$_TMPROOT/state"
memhook_save_state "$state" 5 80
memhook_load_state "$state"
assert_eq "state: round-trip rc" "0" "$?"
assert_eq "state: oom_kill" "5" "$MEMHOOK_STATE_OOM"
assert_eq "state: band" "80" "$MEMHOOK_STATE_BAND"

assert_eq "state: no gap by default" "0" "$MEMHOOK_STATE_OOM_GAP"
memhook_save_state "$state" 5 80 1
memhook_load_state "$state" && load_rc=0 || load_rc=$?
assert_eq "state: last valid counter with a gap" "0:5:1" \
    "$load_rc:$MEMHOOK_STATE_OOM:$MEMHOOK_STATE_OOM_GAP"
memhook_save_state "$state" "" 80
memhook_load_state "$state" && load_rc=0 || load_rc=$?
assert_eq "state: no valid counter yet still loads" "0::80" \
    "$load_rc:$MEMHOOK_STATE_OOM:$MEMHOOK_STATE_BAND"

memhook_load_state "$_TMPROOT/absent" && load_rc=0 || load_rc=$?
assert_eq "state: missing file rejected" "1" "$load_rc"
printf 'oom_kill=evil\nband=80\n' > "$state"
memhook_load_state "$state" && load_rc=0 || load_rc=$?
assert_eq "state: non-numeric counter rejected" "1" "$load_rc"
printf 'oom_kill=1\nband=55\n' > "$state"
memhook_load_state "$state" && load_rc=0 || load_rc=$?
assert_eq "state: invalid band rejected" "1" "$load_rc"

# ---------------------------------------------------------------------------
# End-to-end: execute the hook against fixture cgroup files
# ---------------------------------------------------------------------------

E2E="$_TMPROOT/e2e"
mkdir -p "$E2E/cgroup"
printf '{"project": "demo", "projectKey": "/home/user/proj/demo"}\n' \
    > "$E2E/identity.json"
printf 'low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
printf '104857600\n' > "$E2E/cgroup/memory.current"   # 100 MiB
printf '1073741824\n' > "$E2E/cgroup/memory.max"      # 1 GiB
printf '9000.00 12345.00\n' > "$E2E/uptime"
: > "$E2E/dmesg"

# A hook that fails to deliver its message (no jq) must not pass for a silent
# one: its exit code goes to stdout.
undelivered() {
    printf 'hook-rc=%s' "$1"
    return "$1"
}

run_hook() {
    local event=${1:-PostToolUse} session_id=${2:-session-default} input hook_arg=${1:-}
    if [ "$event" = "SessionStart" ]; then
        hook_arg=session-start
        input=$(printf '{"hook_event_name":"SessionStart","session_id":"%s"}\n' \
            "$session_id")
    else
        input=$(printf '{"hook_event_name":"PostToolUse","session_id":"%s"}\n' \
            "$session_id")
    fi
    BOXA_MEMHOOK_IDENTITY_FILE="$E2E/identity.json" \
    BOXA_MEMHOOK_CGROUP_DIR="$E2E/cgroup" \
    BOXA_MEMHOOK_STATE_DIR="$E2E" \
    BOXA_MEMHOOK_DMESG_FILE="$E2E/dmesg" \
    BOXA_MEMHOOK_UPTIME_FILE="$E2E/uptime" \
    BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE="$E2E/no-pressure" \
    USER=tester sh "$HOOK" "$hook_arg" <<< "$input" || undelivered "$?"
}

run_hook_without_session_id() {
    BOXA_MEMHOOK_IDENTITY_FILE="$E2E/identity.json" \
    BOXA_MEMHOOK_CGROUP_DIR="$E2E/cgroup" \
    BOXA_MEMHOOK_STATE_DIR="$E2E" \
    BOXA_MEMHOOK_DMESG_FILE="$E2E/dmesg" \
    BOXA_MEMHOOK_UPTIME_FILE="$E2E/uptime" \
    BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE="$E2E/no-pressure" \
    USER=fallback sh "$HOOK" "$1" <<< "{\"hook_event_name\":\"$2\"}" \
        || undelivered "$?"
}

context_of() {
    printf '%s' "$1" | jq -r '.hookSpecificOutput.additionalContext'
}

out=$(run_hook); rc=$?
assert_eq "e2e: first run seeds silently" "" "$out"
assert_eq "e2e: first run rc 0" "0" "$rc"
out=$(run_hook)
assert_eq "e2e: quiet steady state stays silent" "" "$out"

# Each agent session owns its baseline and warning-band transitions. Starting
# B must not overwrite A, and A reporting a crossing must not silence B.
printf 'low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
printf '104857600\n' > "$E2E/cgroup/memory.current"
out=$(run_hook SessionStart 'session/A'); rc=$?
assert_eq "e2e: session A starts silently" "" "$out"
printf 'low 0\nhigh 0\nmax 1\noom 1\noom_kill 1\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
out=$(run_hook SessionStart 'session B'); rc=$?
assert_eq "e2e: session B starts silently" "" "$out"
assert_eq "e2e: session A id is sanitized in state path" "yes" \
    "$([ -f "$E2E/boxa-memory-hook.tester.session_A.state" ] && printf yes)"
assert_eq "e2e: session B has a separate state file" "yes" \
    "$([ -f "$E2E/boxa-memory-hook.tester.session_B.state" ] && printf yes)"
out=$(run_hook PostToolUse 'session/A')
assert_contains "e2e-jq: SessionStart B does not reset A baseline" "OOM-killed" \
    "$(context_of "$out")"
printf '891289600\n' > "$E2E/cgroup/memory.current"
out=$(run_hook PostToolUse 'session/A')
assert_contains "e2e-jq: session A reports 80% crossing" \
    "83% of its Memory limit" "$(context_of "$out")"
out=$(run_hook PostToolUse 'session B')
assert_contains "e2e-jq: session B independently reports 80% crossing" \
    "83% of its Memory limit" "$(context_of "$out")"

old_state="$E2E/boxa-memory-hook.tester.expired.state"
: > "$old_state"
touch -d '9 days ago' "$old_state"
run_hook SessionStart cleanup-session > /dev/null
assert_eq "e2e: SessionStart prunes expired session state" "no" \
    "$([ -e "$old_state" ] && printf yes || printf no)"

# Defensive fallback: inputs without session_id remain stable across events
# from the same parent process, rather than using the per-user shared state.
printf '104857600\n' > "$E2E/cgroup/memory.current"
out=$(run_hook_without_session_id session-start SessionStart); rc=$?
assert_eq "e2e: missing session_id fallback starts silently" "" "$out"
fallback_state=
for candidate in "$E2E"/boxa-memory-hook.fallback.ppid-*.state; do
    if [ -f "$candidate" ]; then fallback_state=$candidate; fi
done
assert_contains "e2e: missing session_id uses PPID-scoped path" \
    "boxa-memory-hook.fallback.ppid-" "$fallback_state"
printf 'low 0\nhigh 0\nmax 2\noom 2\noom_kill 2\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
out=$(run_hook_without_session_id '' PostToolUse)
assert_contains "e2e-jq: missing session_id fallback keeps baseline" "OOM-killed" \
    "$(context_of "$out")"

# SessionStart establishes the baseline before any tool call. An already
# positive counter is historical at session start and stays silent afterward.
rm -f "$E2E"/boxa-memory-hook.tester.*.state
printf 'low 0\nhigh 0\nmax 4\noom 4\noom_kill 4\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
out=$(run_hook session-start); rc=$?
assert_eq "e2e: SessionStart seeds positive baseline silently" "" "$out"
assert_eq "e2e: SessionStart seed exits 0" "0" "$rc"
out=$(run_hook)
assert_eq "e2e: seeded historical kills stay silent" "" "$out"

# Without a SessionStart state, a positive counter on the first PostToolUse
# means that the first tool call may have been killed: report once, then seed.
rm -f "$E2E"/boxa-memory-hook.tester.*.state
printf 'low 0\nhigh 0\nmax 1\noom 1\noom_kill 1\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
printf '%s\n' "$kill_line" > "$E2E/dmesg"
out=$(run_hook)
assert_contains "e2e-jq: first-call kill without baseline warns" "OOM-killed" \
    "$(context_of "$out")"
out=$(run_hook)
assert_eq "e2e: first-call kill is reported exactly once" "" "$out"

# Restore a clean baseline for the existing band/dedup scenarios.
printf 'low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
run_hook session-start > /dev/null

printf '891289600\n' > "$E2E/cgroup/memory.current"   # 83%
out=$(run_hook)
ctx=$(context_of "$out")
assert_contains "e2e-jq: entering 80% band warns" "83% of its Memory limit" "$ctx"
assert_contains "e2e-jq: 80% warning names usage/limit" "850 MiB of 1.0 GiB" "$ctx"
# shellcheck disable=SC2088 # literal-text needle: the message intentionally shows an unexpanded ~ path
assert_contains "e2e-jq: warning carries raise guidance" \
    "~/.config/boxa/resources.conf" "$ctx"
assert_contains "e2e-jq: guidance keyed by host path" "[/home/user/proj/demo]" "$ctx"
assert_eq "e2e-jq: hookEventName is PostToolUse" "PostToolUse" \
    "$(printf '%s' "$out" | jq -r '.hookSpecificOutput.hookEventName')"

out=$(run_hook)
assert_eq "e2e: hovering at 83% does not repeat" "" "$out"

printf '996147200\n' > "$E2E/cgroup/memory.current"   # 95%
out=$(run_hook)
assert_contains "e2e-jq: entering 90% band warns" "OOM kill is imminent" \
    "$(context_of "$out")"
out=$(run_hook)
assert_eq "e2e: hovering at 95% does not repeat" "" "$out"

printf '838860800\n' > "$E2E/cgroup/memory.current"   # 78% — inside hysteresis
out=$(run_hook)
assert_eq "e2e: dropping to 78% stays silent (no re-arm yet)" "" "$out"
printf '996147200\n' > "$E2E/cgroup/memory.current"   # back to 95%
out=$(run_hook)
assert_eq "e2e: bouncing back to 95% does not re-warn" "" "$out"

printf '536870912\n' > "$E2E/cgroup/memory.current"   # 50% — re-arms
out=$(run_hook)
assert_eq "e2e: re-arm below 75% is silent" "" "$out"
printf '891289600\n' > "$E2E/cgroup/memory.current"   # 83% again
out=$(run_hook)
assert_contains "e2e-jq: re-entry after re-arm warns again" \
    "83% of its Memory limit" "$(context_of "$out")"

# --- OOM kill reporting ---
printf '536870912\n' > "$E2E/cgroup/memory.current"
run_hook > /dev/null                                   # settle band state
printf 'low 0\nhigh 0\nmax 9\noom 1\noom_kill 1\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
printf '%s\n' "$kill_line" > "$E2E/dmesg"
out=$(run_hook)
ctx=$(context_of "$out")
assert_contains "e2e-jq: oom reports victim name" "'ugrep'" "$ctx"
assert_contains "e2e-jq: oom reports victim RSS" "7.7 GiB" "$ctx"
assert_contains "e2e-jq: oom reports the limit" "Memory limit: 1.0 GiB" "$ctx"
assert_contains "e2e-jq: oom reports when" "~14 min ago" "$ctx"
# shellcheck disable=SC2088 # literal-text needle: the message intentionally shows an unexpanded ~ path
assert_contains "e2e-jq: oom carries raise guidance" \
    "~/.config/boxa/resources.conf" "$ctx"
assert_contains "e2e-jq: wording keeps victim a heuristic" \
    "NOT necessarily the command you just ran" "$ctx"
assert_contains "e2e-jq: advises against blind retry" \
    "Do not retry the killed work as-is" "$ctx"
out=$(run_hook)
assert_eq "e2e: same kill is reported exactly once" "" "$out"

printf 'low 0\nhigh 0\nmax 9\noom 3\noom_kill 3\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
out=$(run_hook)
assert_contains "e2e-jq: batched kills report the count" \
    "2 processes in this project were OOM-killed" "$(context_of "$out")"

# --- counter regression (cgroup recreated) reseeds silently ---
printf 'low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
out=$(run_hook)
assert_eq "e2e: counter regression reseeds silently" "" "$out"

# --- a warm page cache never trips the bands (effective usage) ---
printf '996147200\n' > "$E2E/cgroup/memory.current"    # 95% raw
printf 'inactive_file 400000000\nactive_file 200000000\nslab_reclaimable 25000000\n' \
    > "$E2E/cgroup/memory.stat"                        # effective ~35%
out=$(run_hook)
assert_eq "e2e: cache-heavy 95% raw usage stays silent" "" "$out"
printf 'inactive_file 1000000\n' > "$E2E/cgroup/memory.stat"
out=$(run_hook)                                        # effective ~92%
ctx=$(context_of "$out")
assert_contains "e2e-jq: real demand past 90% still warns" \
    "OOM kill is imminent" "$ctx"
assert_contains "e2e-jq: band warning says cache is excluded" \
    "reclaimable file cache excluded" "$ctx"
rm -f "$E2E/cgroup/memory.stat"
printf '536870912\n' > "$E2E/cgroup/memory.current"    # 50% — re-arm
run_hook > /dev/null

# --- unlimited (memory.max = max) disables bands, keeps oom path ---
rm -f "$E2E"/boxa-memory-hook.tester.*.state
printf 'max\n' > "$E2E/cgroup/memory.max"
printf '996147200\n' > "$E2E/cgroup/memory.current"
run_hook > /dev/null                                   # seed
out=$(run_hook)
assert_eq "e2e: no limit -> no band warnings" "" "$out"
printf 'low 0\nhigh 0\nmax 0\noom 0\noom_kill 1\noom_group_kill 0\n' \
    > "$E2E/cgroup/memory.events"
out=$(run_hook)
assert_contains "e2e-jq: no limit -> oom still reported" "OOM-killed" \
    "$(context_of "$out")"

# --- host no-op branch ---
out=$(BOXA_MEMHOOK_IDENTITY_FILE="$E2E/no-identity" \
    BOXA_MEMHOOK_CGROUP_DIR="$E2E/cgroup" \
    BOXA_MEMHOOK_STATE="$E2E/state" \
    sh "$HOOK" < /dev/null); rc=$?
assert_eq "e2e: no identity file -> silent" "" "$out"
assert_eq "e2e: no identity file -> exit 0" "0" "$rc"

# ---------------------------------------------------------------------------
# Unit: memory stall comparison (pure; synthetic samples, fake clock)
# Totals start from the healthy WSL baseline of 2026-12-28: an hour of old
# stall and 2,985,191 limit hits that must never count by themselves.
# ---------------------------------------------------------------------------

BASE_UP=1000000000
BASE_LOCAL=3687055687
BASE_SYSTEM=3795848649
BASE_MAX=2985191

# after <base> <delta> <unit>: the later counter value; "-" is missing data.
after() {
    if [ "$2" != - ]; then printf '%s' "$(( $1 + $2 * $3 ))"; fi
}

# stall_case <label> <elapsed ms> <local ms> <system ms> <max delta>
#            <"interval class">
stall_case() {
    memhook_stall_compare \
        "$BASE_UP" "$BASE_LOCAL" "$BASE_SYSTEM" "$BASE_MAX" l \
        "$(after "$BASE_UP" "$2" 1000)" "$(after "$BASE_LOCAL" "$3" 1000)" \
        "$(after "$BASE_SYSTEM" "$4" 1000)" "$(after "$BASE_MAX" "$5" 1)" l
    assert_eq "stall: $1" "$6" \
        "$MEMHOOK_STALL_INTERVAL $MEMHOOK_STALL_CLASS"
}

#          label                                  elapsed  local system    max
stall_case "large flat counters are healthy"        60000      0      0      0 "valid none"
stall_case "rising max alone is healthy"            60000      0      0 785939 "valid none"
stall_case "brief spike below 3 s is healthy"       10000   2999   2999      9 "valid none"
stall_case "3 s at exactly 20% reports"             15000   3000   3000      9 "valid local"
stall_case "3 s just below 20% is healthy"          15010   3000   3000      9 "valid none"
stall_case "29.9 s in a 2 h tool is healthy"      7200000  29999  29999      9 "valid none"
stall_case "30 s in a 2 h tool reports"           7200000  30000  30000      9 "valid local"
stall_case "December incident is local"            600000 540000 545000  30000 "valid local"
stall_case "local without system data"             600000 540000      - 785939 "valid local"
stall_case "system-only stall is wider"             60000      0  40000      0 "valid wider"
stall_case "small local share, max rising: wider"   60000   1000  40000     12 "valid wider"
stall_case "both stalled, flat max: wider"          60000  40000  41000      0 "valid wider"
stall_case "system far above local: mixed"         120000  40000  90000    500 "valid mixed"
stall_case "local stall, flat max, calm system"     60000  30000      0      0 "valid mixed"
stall_case "system barely above local: mixed"       60000  11000  13000      5 "valid mixed"
stall_case "local stall without max: unknown"       60000  40000  41000      - "valid unknown"
stall_case "system stall without local: unknown"    60000      -  40000      5 "valid unknown"
stall_case "flat max without system: unknown"       60000  40000      -      0 "valid unknown"
stall_case "no PSI delta at all is no stall"        60000      -      -      5 "valid none"
stall_case "local total regressed: reset"           60000     -1  40000      5 "reset none"
stall_case "system total regressed: reset"          60000  40000     -1      5 "reset none"
stall_case "max regressed: reset"                   60000  40000  40000     -1 "reset none"
stall_case "zero elapsed time holds the sample"         0  40000  40000      5 "hold none"
stall_case "negative elapsed time: reset"           -5000  40000  40000      5 "reset none"
stall_case "missing clock: reset"                       -  40000  40000      5 "reset none"
stall_case "interval over 2 h: reset"             7200010 600000 600000      5 "reset none"
stall_case "PSI lag within 3 s is tolerated"        10000  12000  12000      5 "valid local"
assert_eq "stall: PSI lag is cut to the interval" "10000000 10000000" \
    "$MEMHOOK_STALL_LOCAL $MEMHOOK_STALL_ELAPSED"
stall_case "stall longer than its interval: reset"  10000  13001      0      5 "reset none"

memhook_stall_compare "$BASE_UP" 0 0 5 l "$(( BASE_UP + 60000000 ))" \
    40000000 41000000 900 h
assert_eq "stall: a changed max source gives no max delta" "unknown:" \
    "$MEMHOOK_STALL_CLASS:$MEMHOOK_STALL_MAX"

for value in 0 7 999999999999999999; do
    memhook_is_uint "$value" && rc=0 || rc=$?
    assert_eq "uint: accepts $value" "0" "$rc"
done
for value in '' 08 -1 1.5 evil 1000000000000000000; do
    memhook_is_uint "$value" && rc=0 || rc=$?
    assert_eq "uint: rejects '$value'" "1" "$rc"
done

printf '109902.08 543913.47\n' > "$_TMPROOT/clock"
memhook_read_uptime "$_TMPROOT/clock"
assert_eq "uptime: parsed to microseconds" "109902080000" "$MEMHOOK_UP"
for value in '' 'evil' '12' '-5.00 1.00' '12.x5 1.00'; do
    printf '%s\n' "$value" > "$_TMPROOT/clock"
    memhook_read_uptime "$_TMPROOT/clock"
    assert_eq "uptime: '$value' is unusable" "" "$MEMHOOK_UP"
done

# ---------------------------------------------------------------------------
# Stall reports through the whole observation, short of the jq envelope.
# Runs under sh like the installed hook, prints the text the agent would get.
# ---------------------------------------------------------------------------

STALL="$_TMPROOT/stall"
mkdir -p "$STALL/cgroup"
printf '10902528000\n' > "$STALL/cgroup/memory.max"
: > "$STALL/dmesg"
# A busy CPU is no memory stall; the hook has no use for these files.
printf 'some avg10=99.00 avg60=99.00 avg300=99.00 total=9999999999\n' \
    > "$STALL/cgroup/cpu.pressure"

psi_file() {
    printf 'some avg10=0.00 avg60=0.00 avg300=0.00 total=%s\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=%s\n' \
        "$2" "$2" > "$1"
}

# signals <uptime s> <local ms> <system ms> <max delta> [oom_kill]
# All counters are totals since the healthy baseline. oom_kill is written as
# given; "-" leaves its line out.
signals() {
    printf '%s.00 1.00\n' "$1" > "$STALL/uptime"
    psi_file "$STALL/cgroup/memory.pressure" "$(after "$BASE_LOCAL" "$2" 1000)"
    psi_file "$STALL/pressure" "$(after "$BASE_SYSTEM" "$3" 1000)"
    {
        printf 'low 0\nhigh 0\nmax %s\noom 0\n' "$(( BASE_MAX + $4 ))"
        if [ "${5-0}" != - ]; then printf 'oom_kill %s\n' "${5-0}"; fi
        printf 'oom_group_kill 0\n'
    } > "$STALL/cgroup/memory.events"
    cp "$STALL/cgroup/memory.events" "$STALL/cgroup/memory.events.local"
}

# usage <raw % of the limit> <reclaimable cache %>
usage() {
    printf '%s\n' "$(( $1 * 109025280 ))" > "$STALL/cgroup/memory.current"
    printf 'inactive_file %s\nactive_file 0\nslab_reclaimable 0\n' \
        "$(( $2 * 109025280 ))" > "$STALL/cgroup/memory.stat"
}

# meminfo <available kB> <swap total kB> <swap free kB>
meminfo() {
    printf 'MemTotal: 16379904 kB\nMemFree: 1 kB\nMemAvailable: %s kB\nSwapTotal: %s kB\nSwapFree: %s kB\n' \
        "$1" "$2" "$3" > "$STALL/meminfo"
}

# with_stall_fixtures <session> <command...>
with_stall_fixtures() {
    printf '{"hook_event_name":"PostToolUse","session_id":"%s"}\n' "$1" \
        > "$STALL/input"
    shift
    BOXA_MEMHOOK_IDENTITY_FILE="$E2E/identity.json" \
    BOXA_MEMHOOK_CGROUP_DIR="$STALL/cgroup" \
    BOXA_MEMHOOK_STATE_DIR="$STALL" \
    BOXA_MEMHOOK_DMESG_FILE="$STALL/dmesg" \
    BOXA_MEMHOOK_UPTIME_FILE="$STALL/uptime" \
    BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE="$STALL/pressure" \
    BOXA_MEMHOOK_MEMINFO_FILE="$STALL/meminfo" \
    USER=tester "$@" < "$STALL/input"
}

# observe <session> [session-start]
observe() {
    # shellcheck disable=SC2016 # expanded by the inner sh, not here
    with_stall_fixtures "$1" sh -c '
        BOXA_MEMHOOK_NO_MAIN=1
        . "$1"
        memhook_observe "$2"
        printf "%s" "$MEMHOOK_CONTEXT"' sh "$HOOK" "${2:-}"
}

state_of() { printf '%s' "$STALL/boxa-memory-hook.tester.$1.state"; }

usage 99 30                                            # 69% effective
meminfo 9437184 4194304 4194304

# --- the December shape: a severe interval, no OOM, usage already fallen ---
signals 1000 0 0 0
assert_eq "report: SessionStart is a silent baseline" "" \
    "$(observe dec session-start)"
usage 20 1
meminfo 1048576 4194304 2097152
signals 1600 540000 545000 785939
out=$(observe dec)
assert_contains "report: names the memory stall" "[boxa memory] Memory stall:" "$out"
assert_contains "report: gives the interval" "in the 10 min 0 s since" "$out"
assert_contains "report: gives the local stalled time" \
    "9 min 0 s (90%) in this project" "$out"
assert_contains "report: gives the system stalled time" \
    "9 min 5 s (90%) system-wide" "$out"
assert_contains "report: gives the limit hits" "Memory limit: 785939." "$out"
assert_contains "report: probable local contention" "Probable local contention" "$out"
assert_contains "report: says nothing was killed" "No process in this project was OOM-killed" "$out"
assert_contains "report: usage has already recovered" "10.1 GiB (19%)" "$out"
assert_contains "report: compares available RAM" \
    "RAM available now: 1.0 GiB (9.0 GiB at the session baseline)" "$out"
assert_contains "report: compares free swap" \
    "swap free now: 2.0 GiB (4.0 GiB at the session baseline)" "$out"
assert_contains "report: claims no continuous stall" "one stall or several" "$out"
assert_contains "report: gives a safe next step" "one heavy step at a time" "$out"

# --- one report per incident, a second incident reports again ---
signals 1660 594000 599000 800000
assert_eq "dedup: the continuing incident stays silent" "" "$(observe dec)"
signals 1670 594100 599100 800000
assert_eq "dedup: 10 healthy seconds are silent" "" "$(observe dec)"
signals 1690 604100 609100 810000
assert_eq "dedup: a relapse before 15 healthy seconds stays silent" "" \
    "$(observe dec)"
signals 1698 604100 609100 820000
observe dec > /dev/null
signals 1706 604100 609100 830000
assert_eq "dedup: recovery is silent, even with max rising" "" "$(observe dec)"
signals 1766 644100 649100 840000
assert_contains "dedup: a second incident reports again" \
    "40 s (66%) in this project" "$(observe dec)"

# --- stalls below the 80% band and above the 90% band ---
usage 99 30
signals 1000 0 0 0; observe low session-start
signals 1060 54000 54000 10000
out=$(observe low)
assert_contains "report: a stall at 69% effective usage" "(69%)" "$out"
usage 99 6
signals 1000 0 0 0; observe high session-start
signals 1060 54000 54000 10000
out=$(observe high)
assert_contains "report: a stall inside the 90% band" "Memory stall:" "$out"
case $out in *"Memory warning"*) found=yes ;; *) found=no ;; esac
assert_eq "report: the known 90% band is not repeated" "no" "$found"

# --- quiet fixtures: warm cache, lifetime totals, busy CPU, suspension ---
usage 99 30
signals 1000 0 0 0; observe quiet session-start
signals 1060 0 0 500000
assert_eq "quiet: warm cache at 99% raw with max rising" "" "$(observe quiet)"
assert_eq "quiet: a second hook at the same instant" "" "$(observe quiet)"
signals 40000 600000 600000 600000
assert_eq "quiet: a gap over 2 h only sets a new baseline" "" "$(observe quiet)"
signals 40060 640000 640000 610000
assert_contains "quiet: a stall after the gap still reports" \
    "Memory stall: in the 60 s" "$(observe quiet)"
signals 50 0 0 0
assert_eq "quiet: counters and clock reset" "" "$(observe quiet)"
signals 110 40000 40000 10
assert_contains "quiet: a stall after the reset still reports" "Memory stall:" \
    "$(observe quiet)"
assert_eq "quiet: the first call without a baseline ignores old totals" "" \
    "$(observe never-seen)"

# --- other classifications reach the text ---
signals 1000 0 0 0; observe wide session-start
signals 1060 0 40000 0
out=$(observe wide)
assert_contains "class: wider pressure" "Wider pressure:" "$out"
assert_contains "class: wider pressure reports the calm project" \
    "0.0 s (0%) in this project" "$out"
signals 1000 0 0 0; observe mix session-start
signals 1120 40000 90000 500
assert_contains "class: mixed evidence" "Mixed evidence:" "$(observe mix)"
signals 1000 0 0 0; observe blind session-start
signals 1060 40000 41000 500
rm -f "$STALL/cgroup/memory.pressure"
out=$(observe blind)
assert_contains "class: unknown cause without local PSI" "Cause unknown:" "$out"
assert_contains "class: missing data is labelled" \
    "not measurable in this project" "$out"

# --- hierarchical fallback and no swap ---
meminfo 9437184 0 0
signals 1000 0 0 0; rm -f "$STALL/cgroup/memory.events.local"
observe hier session-start
signals 1060 40000 41000 500; rm -f "$STALL/cgroup/memory.events.local"
out=$(observe hier)
assert_contains "report: labels the hierarchical max fallback" \
    "500 (hierarchical count" "$out"
assert_contains "report: works without swap" "No system swap." "$out"
signals 1000 0 0 0; observe nomem session-start
signals 1060 40000 41000 500
rm -f "$STALL/meminfo"
assert_contains "report: works without meminfo" "Probable local" "$(observe nomem)"
meminfo 9437184 0 0

# --- state: old format, malformed, missing fields, bounded, private ---
usage 89 6                                             # 83% effective
signals 1000 300000 300000 9
printf 'oom_kill=0\nband=80\n' > "$(state_of old)"
assert_eq "state: an old file is a silent new baseline" "" "$(observe old)"
signals 1060 340000 340000 99
assert_contains "state: an upgraded file reports the next stall" "Memory stall:" \
    "$(observe old)"
memhook_load_state "$(state_of old)"
assert_eq "state: the band survives the upgrade" "80" "$MEMHOOK_STATE_BAND"
assert_eq "state: private to the user" "600" "$(stat -c %a "$(state_of old)")"
assert_eq "state: fixed size" "321" "$(stat -c %s "$(state_of old)")"

for broken in 'up=evil' 'local_full=-4' 'max=0099' 'stall=7' 'healthy=' \
    'system_full=99999999999999999999' 'sample_oom=evil'; do
    signals 1000 0 0 0; observe broken session-start
    printf '%s\n' "$broken" >> "$(state_of broken)"
    signals 1060 40000 41000 500
    assert_eq "state: malformed '$broken' is a silent new baseline" "" \
        "$(observe broken)"
done
signals 1000 0 0 0; observe cut session-start
grep -v '^stall=' "$(state_of cut)" > "$STALL/cut"
cp "$STALL/cut" "$(state_of cut)"
signals 1060 40000 41000 500
assert_eq "state: a cut-off sample is a silent new baseline" "" "$(observe cut)"

MEMHOOK_STATE_UP=999999999999999999
MEMHOOK_STATE_LOCAL_FULL=$MEMHOOK_STATE_UP
MEMHOOK_STATE_SYSTEM_FULL=$MEMHOOK_STATE_UP
MEMHOOK_STATE_MAX=$MEMHOOK_STATE_UP
MEMHOOK_STATE_MAX_SRC=l
MEMHOOK_STATE_SAMPLE_OOM=$MEMHOOK_STATE_UP
MEMHOOK_STATE_MEM_AVAIL=$MEMHOOK_STATE_UP
MEMHOOK_STATE_SWAP_FREE=$MEMHOOK_STATE_UP
MEMHOOK_STATE_HEALTHY=$MEMHOOK_STATE_UP
MEMHOOK_STATE_STALL=1
memhook_save_state "$STALL/widest" "$MEMHOOK_STATE_UP" 90 1
assert_eq "state: the widest record still fits the fixed size" "321" \
    "$(stat -c %s "$STALL/widest")"
memhook_clear_sample

# --- concurrent sessions keep their own baseline and incident ---
usage 99 30
signals 1000 0 0 0; observe one session-start
signals 1030 0 0 0; observe two session-start
signals 1060 27000 27000 500
assert_contains "sessions: the first has its own interval" "in the 60 s since" \
    "$(observe one)"
assert_contains "sessions: the second still reports, on its own interval" \
    "in the 30 s since" "$(observe two)"

# --- no PSI: bands and OOM as before, nothing about stalls ---
signals 1000 0 0 0
rm -f "$STALL/cgroup/memory.pressure" "$STALL/pressure"
observe nopsi session-start
usage 89 6
out=$(observe nopsi)
assert_contains "no PSI: the 80% band still warns" "83% of its Memory limit" "$out"
assert_eq "no PSI: the band does not repeat" "" "$(observe nopsi)"
usage 99 6
assert_contains "no PSI: the 90% band still warns" "OOM kill is imminent" \
    "$(observe nopsi)"
usage 50 6
assert_eq "no PSI: re-arm below 75% is silent" "" "$(observe nopsi)"
usage 89 6
assert_contains "no PSI: the 80% band warns again after re-arm" \
    "83% of its Memory limit" "$(observe nopsi)"
printf 'max 1\noom_kill 1\n' > "$STALL/cgroup/memory.events"
assert_contains "no PSI: an OOM kill still reports" "OOM-killed" "$(observe nopsi)"
assert_eq "no PSI: an OOM kill reports once" "" "$(observe nopsi)"

# --- malformed PSI is missing data ---
signals 1000 0 0 0; observe badpsi session-start
signals 1060 40000 40000 500
printf 'full avg10=x total=evil\n' > "$STALL/cgroup/memory.pressure"
printf 'garbage\n' > "$STALL/pressure"
assert_eq "no PSI: malformed pressure files stay silent" "" "$(observe badpsi)"

# --- a stall that ends in an OOM kill gives both messages, once ---
usage 50 6
signals 1000 0 0 0; observe both session-start
signals 1060 40000 40000 500 1
out=$(observe both)
assert_contains "both: the OOM kill reports" "was OOM-killed by the kernel" "$out"
assert_contains "both: the stall reports" "Memory stall:" "$out"
case $out in *"No process in this project"*) found=yes ;; *) found=no ;; esac
assert_eq "both: the stall report does not deny the kill" "no" "$found"
assert_eq "both: neither repeats" "" "$(observe both)"

# --- an oom_kill counter that was not measured is missing data, not zero ---
usage 50 6
denies_kills() {
    case $1 in
        *"No process in this project"*) printf yes ;;
        *) printf no ;;
    esac
}
once="A process in this project was OOM-killed by the kernel since the last tool call"
for value in - '' evil -1 08 1000000000000000000; do
    signals 1000 0 0 0 2; observe gap session-start
    signals 1010 0 0 0 "$value"
    assert_eq "oom gap: counter '$value' is silent" "" "$(observe gap)"
    signals 1020 0 0 0 2
    assert_eq "oom gap: 2 -> '$value' -> 2 repeats nothing" "" "$(observe gap)"
done
signals 1000 0 0 0 2; observe gap session-start
signals 1010 0 0 0 2; rm -f "$STALL/cgroup/memory.events"
assert_eq "oom gap: a missing file is silent" "" "$(observe gap)"
assert_eq "oom gap: the state stays bounded" "321" "$(stat -c %s "$(state_of gap)")"
signals 1020 0 0 0 -
assert_eq "oom gap: a longer gap is silent" "" "$(observe gap)"
signals 1030 0 0 0 4
assert_contains "oom gap: a real increase reports the right count and period" \
    "2 processes in this project were OOM-killed by the kernel since the kill counter was last readable" \
    "$(observe gap)"
signals 1040 0 0 0 4
assert_eq "oom gap: the increase reports once" "" "$(observe gap)"
signals 1050 0 0 0 5
assert_contains "oom gap: the next kill has the normal wording" "$once" \
    "$(observe gap)"

signals 1060 0 0 0 1
assert_eq "oom reset: a lower counter is silent" "" "$(observe gap)"
signals 1070 0 0 0 2
assert_contains "oom reset: the next kill reports one" "$once" "$(observe gap)"
signals 1080 0 0 0 -; observe gap
signals 1090 0 0 0 1
assert_eq "oom reset: a lower counter after a gap is silent" "" "$(observe gap)"
signals 1100 0 0 0 2
assert_contains "oom reset: the next kill after that reports one" "$once" \
    "$(observe gap)"

signals 1000 0 0 0 -; observe nobase session-start
signals 1010 0 0 0 2
assert_eq "oom gap: the first valid reading is a silent baseline" "" \
    "$(observe nobase)"
signals 1020 0 0 0 3
assert_contains "oom gap: a kill after that baseline reports one" "$once" \
    "$(observe nobase)"
signals 1000 0 0 0 -
assert_eq "oom gap: a first call without state or counter is silent" "" \
    "$(observe nostate)"
signals 1010 0 0 0 2
assert_eq "oom gap: old kills after that call are silent" "" "$(observe nostate)"

printf 'oom_kill=2\nband=0\n' > "$(state_of oldgap)"
signals 1000 0 0 0 -; observe oldgap
signals 1010 0 0 0 2
assert_eq "oom gap: an old state file keeps its counter" "" "$(observe oldgap)"

signals 1000 0 0 0 2
rm -f "$STALL/cgroup/memory.pressure" "$STALL/pressure"
observe gapnopsi session-start
printf 'max 1\n' > "$STALL/cgroup/memory.events"; observe gapnopsi
printf 'max 1\noom_kill 3\n' > "$STALL/cgroup/memory.events"
assert_contains "oom gap: works without PSI" "since the kill counter was last readable" \
    "$(observe gapnopsi)"
assert_eq "oom gap: reports once without PSI" "" "$(observe gapnopsi)"

# stall_gap <label> <oom_kill at start> <oom_kill at end>
stall_gap() {
    signals 1000 0 0 0 "$2"; observe stallgap session-start
    signals 1060 40000 41000 500 "$3"
    out=$(observe stallgap)
    assert_contains "oom gap: stall report, $1: not measurable" \
        "OOM kills in this project in that time: not measurable." "$out"
    assert_eq "oom gap: stall report, $1: denies no kill" "no" \
        "$(denies_kills "$out")"
}
stall_gap "missing at both ends" - -
stall_gap "missing at the end" 2 -
stall_gap "missing at the start" - 2
stall_gap "malformed at the end" 2 evil
signals 1000 0 0 0 2; observe stallgap session-start
signals 1010 0 0 0 -; observe stallgap
signals 1070 40000 41000 500 2
assert_eq "oom gap: an unchanged counter after a gap proves no kill" "yes" \
    "$(denies_kills "$(observe stallgap)")"

# --- the kill statement covers the same interval as the stalled time ---
# A run without a usable PSI or clock keeps the start of the interval while the
# stored counter moves on, so the two baselines come apart.
# break_signal <psi|uptime>
break_signal() {
    case $1 in
        psi)
            printf 'garbage\n' > "$STALL/cgroup/memory.pressure"
            printf 'garbage\n' > "$STALL/pressure"
            ;;
        uptime) printf 'garbage\n' > "$STALL/uptime" ;;
    esac
}

# verdict <text>: what a stall report over 60 s says about kills in that time,
# after "kill+" if the same text also reports a kill.
verdict() {
    case $1 in *"OOM-killed by the kernel"*) printf 'kill+' ;; esac
    case $1 in
        *"Memory stall: in the 60 s"*) ;;
        *) printf 'no stall report'; return ;;
    esac
    case $1 in
        *"No process in this project"*"not measurable"*) printf 'contradiction' ;;
        *"No process in this project"*) printf 'denied' ;;
        *"in that time: not measurable"*) printf 'not measurable' ;;
        *) printf 'left out' ;;
    esac
}

# split_start <session> <psi|uptime> <oom_kill at start> <oom_kill at the
# broken run>; prints what the broken run says
split_start() {
    signals 1000 0 0 0 "$3"; observe "$1" session-start
    signals 1030 0 0 0 "$4"; break_signal "$2"
    observe "$1"
}

# recovery <label> <session>: after a report at 1060 with counter 3, a healthy
# stretch and a second incident over a clean interval may deny kills again
recovery() {
    signals 1080 40000 41000 500 3
    assert_eq "$1: a healthy stretch is silent" "" "$(observe "$2")"
    signals 1140 80000 82000 900 3
    assert_eq "$1: a later clean interval denies kills again" "denied" \
        "$(verdict "$(observe "$2")")"
}

for kind in psi uptime; do
    label="span: broken $kind"
    assert_contains "$label: the kill reports at once" "$once" \
        "$(split_start split "$kind" 2 3)"
    signals 1060 40000 41000 500 3
    assert_eq "$label: the stall neither denies nor repeats the kill" "left out" \
        "$(verdict "$(observe split)")"
    recovery "$label" split

    split_start split "$kind" 2 3 > /dev/null
    signals 1060 40000 41000 500 4
    out=$(observe split)
    assert_eq "$label: a second kill comes with the stall" "kill+left out" \
        "$(verdict "$out")"
    assert_contains "$label: only the second kill is counted" "$once" "$out"

    assert_eq "$label: a first counter reading is silent" "" \
        "$(split_start split "$kind" - 3)"
    signals 1060 40000 41000 500 3
    assert_eq "$label: no counter at the start" "not measurable" \
        "$(verdict "$(observe split)")"
    recovery "$label, no first counter" split

    split_start split "$kind" - 3
    signals 1060 40000 41000 500 4
    assert_eq "$label: no counter at the start, then a kill" "kill+left out" \
        "$(verdict "$(observe split)")"

    split_start split "$kind" 2 2
    signals 1060 40000 41000 500 2
    assert_eq "$label: an unchanged counter still denies kills" "denied" \
        "$(verdict "$(observe split)")"

    # A new cgroup that climbs back to the old count is not an unchanged one.
    assert_eq "$label: a counter reset is silent" "" \
        "$(split_start split "$kind" 2 0)"
    signals 1040 0 0 0 2; break_signal "$kind"
    assert_contains "$label: kills after the reset report" "2 processes" \
        "$(observe split)"
    signals 1060 40000 41000 500 2
    assert_eq "$label: a reset inside the interval" "not measurable" \
        "$(verdict "$(observe split)")"
done

# State from the hook before sample_oom: 256 bytes and a newline, no such field.
# old_sample <session>
old_sample() {
    printf '%-256s\n' "oom_kill=3
band=0
up=1000000000
local_full=$BASE_LOCAL
system_full=$BASE_SYSTEM
max=$BASE_MAX
max_src=l
mem_avail=9437184
swap_free=0
healthy=0
stall=0
" > "$(state_of "$1")"
}
old_sample oldspan
signals 1060 40000 41000 500 3
assert_eq "span: old state keeps the stall report, kills not measurable" \
    "not measurable" "$(verdict "$(observe oldspan)")"
assert_eq "span: old state grows to the fixed size" "321" \
    "$(stat -c %s "$(state_of oldspan)")"
recovery "span: old state" oldspan
old_sample oldspan
signals 1010 0 0 0 3
assert_eq "span: old state is silent without news" "" "$(observe oldspan)"
assert_eq "span: old state rewritten in place has the fixed size" "321" \
    "$(stat -c %s "$(state_of oldspan)")"
signals 1070 40000 41000 500 3
assert_eq "span: a rewritten old state denies kills again" "denied" \
    "$(verdict "$(observe oldspan)")"
old_sample oldspan
signals 1060 40000 41000 500 4
assert_eq "span: old state still reports a new kill" "kill+left out" \
    "$(verdict "$(observe oldspan)")"

# --- the silent path forks nothing: forks are made impossible for it ---
# no_forks <command...>
no_forks() {
    (
        ulimit -u 1
        exec "$@"
    )
}
# shellcheck disable=SC2016 # expanded by the inner sh, not here
out=$(no_forks sh -c 'x=$(printf forked); printf "%s" "$x"' 2>/dev/null)
assert_eq "no fork: the restriction works" "" "$out"
signals 1000 0 0 0; observe nofork session-start
signals 1060 100 200 500
out=$(with_stall_fixtures nofork no_forks sh "$HOOK" 2>&1); rc=$?
assert_eq "no fork: the silent hook succeeds without output" "0:" "$rc:$out"
memhook_load_state "$(state_of nofork)"
assert_eq "no fork: the silent hook still moved the baseline" "1060000000" \
    "$MEMHOOK_STATE_UP"
signals 1070 100 200 500 -
out=$(with_stall_fixtures nofork no_forks sh "$HOOK" 2>&1); rc=$?
assert_eq "no fork: a missing oom_kill counter is silent too" "0:" "$rc:$out"
memhook_load_state "$(state_of nofork)"
assert_eq "no fork: the gap is stored" "1070000000:0:1" \
    "$MEMHOOK_STATE_UP:$MEMHOOK_STATE_OOM:$MEMHOOK_STATE_OOM_GAP"
signals 1080 100 200 500 0
out=$(with_stall_fixtures nofork no_forks sh "$HOOK" 2>&1); rc=$?
assert_eq "no fork: the end of a gap is silent too" "0:" "$rc:$out"
for kind in psi uptime; do
    signals 1000 0 0 0 -; observe nofork session-start
    signals 1030 0 0 0 3; break_signal "$kind"
    out=$(with_stall_fixtures nofork no_forks sh "$HOOK" 2>&1); rc=$?
    assert_eq "no fork: a broken $kind is silent too" "0:" "$rc:$out"
    memhook_load_state "$(state_of nofork)"
    assert_eq "no fork: a broken $kind moves the counter, not the sample" \
        "1000000000::3" \
        "$MEMHOOK_STATE_UP:$MEMHOOK_STATE_SAMPLE_OOM:$MEMHOOK_STATE_OOM"
done
memhook_clear_sample

# --- both consumers as wired: Claude executes the file, Codex runs sh on it ---
cp "$HOOK" "$STALL/boxa-memory-context.sh"
chmod 755 "$STALL/boxa-memory-context.sh"
consumer() {
    local agent="$1"
    shift
    signals 1000 0 0 0
    out=$(with_stall_fixtures "$agent" "$@" session-start 2>&1); rc=$?
    assert_eq "e2e: $agent SessionStart is silent" "0:" "$rc:$out"
    signals 1010 0 0 0
    out=$(with_stall_fixtures "$agent" "$@" 2>&1); rc=$?
    assert_eq "e2e: $agent quiet PostToolUse is silent" "0:" "$rc:$out"
    signals 1070 40000 41000 500
    out=$(with_stall_fixtures "$agent" "$@")
    assert_eq "e2e-jq: $agent stall report names the event" "PostToolUse" \
        "$(printf '%s' "$out" | jq -r '.hookSpecificOutput.hookEventName')"
    assert_contains "e2e-jq: $agent receives the stall report" \
        "Memory stall: in the 60 s" "$(context_of "$out")"

    local kind
    for kind in psi uptime; do
        signals 1000 0 0 0 2
        with_stall_fixtures "$agent" "$@" session-start
        signals 1030 0 0 0 3; break_signal "$kind"
        out=$(with_stall_fixtures "$agent" "$@")
        assert_contains "e2e-jq: $agent, broken $kind: the kill reports at once" \
            "$once" "$(context_of "$out")"
        signals 1060 40000 41000 500 3
        out=$(with_stall_fixtures "$agent" "$@")
        assert_eq "e2e-jq: $agent, broken $kind: the stall denies no kill" \
            "left out" "$(verdict "$(context_of "$out")")"

        signals 1000 0 0 0 -
        with_stall_fixtures "$agent" "$@" session-start
        signals 1030 0 0 0 3; break_signal "$kind"
        out=$(with_stall_fixtures "$agent" "$@" 2>&1); rc=$?
        assert_eq "e2e: $agent, broken $kind, no first counter: silent" "0:" \
            "$rc:$out"
        signals 1060 40000 41000 500 3
        out=$(with_stall_fixtures "$agent" "$@")
        assert_eq "e2e-jq: $agent, broken $kind, no first counter" \
            "not measurable" "$(verdict "$(context_of "$out")")"
    done
}
consumer claude "$STALL/boxa-memory-context.sh"
consumer codex sh "$STALL/boxa-memory-context.sh"

# ---------------------------------------------------------------------------

printf '\njq-free: %d passed, %d failed; jq-dependent (e2e-jq): %d passed, %d failed\n' \
    "$free_pass" "$free_fail" "$jq_pass" "$jq_fail"
if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) FAILED\n' "$fail_count"
    exit 1
fi
printf '\nAll tests passed\n'
