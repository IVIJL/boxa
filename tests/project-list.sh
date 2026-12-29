#!/bin/bash
# Plain-bash assertions for the bounded `boxa ls` path: lib/deadline.sh, the
# convergence sweep in front of the list, and the list itself.
# Usage: bash tests/project-list.sh
#
# Runs without Docker. A fake `docker` answers from a records file. The code
# under test sees no other directory in PATH than the one with the fakes, and
# the suite stops before that code when a fake does not work.
# BOXA_TEST_NOEXEC_DIR=<directory mounted noexec> adds the noexec case.
# Stalls use virtual time: the fake states what a call would
# cost and a stand-in for _boxa::bounded_exec moves the clock. Exactly one
# case waits for a real timeout (label "real:"). Labels starting with "cli:"
# run the whole docker-run.sh. Those starting with "interrupt" also send it a
# signal, only to the process group made for that one run. Labels starting with "e2e-jq:" would need jq; the
# `boxa ls` path uses none, so there are none today.

set -u
set -o pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

setup_failed() {
    printf 'SETUP FAILED  %s; the code under test was not started\n' "$1" >&2
    exit 2
}

_TMPROOT="$(mktemp -d)" || setup_failed "mktemp gave no temp dir"
[ -d "$_TMPROOT" ] || setup_failed "mktemp gave no temp dir"
trap 'rm -rf "${_TMPROOT:?}"' EXIT
# Plain absolute path, as the fakes report it.
_TMPROOT="$(cd "$_TMPROOT" && pwd)" || setup_failed "cannot enter the temp dir"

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
    if [[ "$haystack" == *"$needle"* ]]; then
        printf 'PASS  %s\n' "$label"
        record "$label" pass
    else
        printf 'FAIL  %s\n      missing:  %q\n      in:       %q\n' \
            "$label" "$needle" "$haystack"
        record "$label" fail
    fi
}

assert_lacks() {
    local label="$1" needle="$2" haystack="$3"
    if [[ "$haystack" != *"$needle"* ]]; then
        printf 'PASS  %s\n' "$label"
        record "$label" pass
    else
        printf 'FAIL  %s\n      unwanted: %q\n      in:       %q\n' \
            "$label" "$needle" "$haystack"
        record "$label" fail
    fi
}

assert_at_most() {
    local label="$1" limit="$2" actual="$3"
    if [ "$actual" -le "$limit" ]; then
        printf 'PASS  %s (%s <= %s)\n' "$label" "$actual" "$limit"
        record "$label" pass
    else
        printf 'FAIL  %s\n      limit:    %s\n      actual:   %s\n' \
            "$label" "$limit" "$actual"
        record "$label" fail
    fi
}

# --- Fakes -------------------------------------------------------------------

F="$_TMPROOT/fake"
FAKE_BIN="$_TMPROOT/bin"
FAKE_BOXA="$_TMPROOT/boxa"
NO_TIMEOUT_BIN="$_TMPROOT/no-timeout"
OOM_SWEEP="$FAKE_BOXA/scripts/sweep-oom-events.sh"
mkdir -p "$F" "$FAKE_BIN" "$NO_TIMEOUT_BIN" "$FAKE_BOXA/scripts" \
    "$_TMPROOT/home" "$_TMPROOT/oom" || setup_failed "cannot create the test directories"

# Writes stdin to an executable file.
make_script() {
    cat > "$1" || setup_failed "cannot write $1"
    chmod +x "$1" || setup_failed "cannot make $1 executable"
}

# make_fake <path>: a fake with the body from stdin. Only a fake knows the
# handshake, and it answers with its own path.
make_fake() {
    # shellcheck disable=SC2016 # Expanded by the generated fake.
    {
        printf '%s\n' '#!/bin/bash' \
            'if [ "$*" = boxa-fake-handshake ]; then echo "fake $0"; exit 0; fi'
        cat
    } | make_script "$1" || exit "$?"
}

# Records: name|id|state|status|project path|memory|memory+swap|probe|OOMKilled
# A file hook.<command> is sourced before the answer. It may set `cost` (the
# virtual duration in ms), change the records, or call `finish <status>`.
make_fake "$FAKE_BIN/docker" <<'FAKE'
F="$BOXA_FAKE"
cmd="$1"
shift
read -r clock _ < "$F/uptime"
line="$cmd $*"
printf '%s %s\n' "$clock" "${line//$'\n'/ }" >> "$F/calls"
cost=10
all='' fmt='' full='' target='' script=''
filters=() targets=()
case "$cmd" in
    ps)
        while [ "$#" -gt 0 ]; do
            case "$1" in
                -a) all=1 ;;
                --no-trunc) full=1 ;;
                --filter) filters+=("$2"); shift ;;
                --format) fmt="$2"; shift ;;
            esac
            shift
        done
        ;;
    inspect)
        while [ "$#" -gt 0 ]; do
            case "$1" in
                -f|--format) fmt="$2"; shift ;;
                *) targets+=("$1") ;;
            esac
            shift
        done
        target="${targets[0]}"
        ;;
    exec)
        [ "$1" != -u ] || shift 2
        target="$1"
        script="$*"
        ;;
    update) target="${*: -1}" ;;
esac

finish() {
    printf '%s\n' "$cost" > "$F/cost"
    exit "$1"
}

# load <name or full ID>: read that record into the variables.
load() {
    while IFS='|' read -r name id state status path memory swap probe oom; do
        if [ "$name" = "$1" ] || [ "$id" = "$1" ]; then return 0; fi
    done < "$F/records"
    return 1
}

[ ! -f "$F/hook.$cmd" ] || . "$F/hook.$cmd"

case "$cmd" in
    ps)
        while IFS='|' read -r name id state status _; do
            [ -n "$name" ] || continue
            [ -n "$all" ] || [ "$state" = running ] || continue
            for filter in "${filters[@]}"; do
                case "$filter" in
                    status=*) [ "$state" = "${filter#status=}" ] || continue 2 ;;
                    id=*) [ "$id" = "${filter#id=}" ] || continue 2 ;;
                esac
            done
            [ -n "$full" ] || id="${id:0:12}"
            row="$fmt"
            key='{{.Names}}'
            row="${row//"$key"/$name}"
            key='{{.Status}}'
            row="${row//"$key"/$status}"
            key='{{.ID}}'
            row="${row//"$key"/$id}"
            printf '%b\n' "$row"
        done < "$F/records"
        ;;
    inspect)
        if [ "$target" = boxa_traefik ]; then
            [ -f "$F/traefik" ] || finish 1
            cat "$F/traefik"
            finish 0
        fi
        for target in "${targets[@]}"; do
            load "$target" || finish 1
            case "$fmt" in
                *Config.Env*) printf 'BOXA_PROJECT_HOST_PATH=%s\n' "$path" ;;
                *HostConfig.Memory*) printf '%s %s\n' "$memory" "$swap" ;;
                *OOMKilled*) printf '%s\t%s\n' "$id" "$oom" ;;
                *.Mounts*) [ ! -f "$F/mounts.$name" ] || cat "$F/mounts.$name" ;;
            esac
        done
        ;;
    exec)
        if ! load "$target"; then
            printf 'Error response from daemon: No such container: %s\n' "$target" >&2
            finish 1
        fi
        [ "$state" = running ] || finish 1
        if [[ "$script" == *memory.max* ]]; then
            printf '%s\n' "${probe// /$'\n'}"
        else
            printf '%s\ninactive_file 0\n' "${probe%% *}"
        fi
        ;;
    update)
        if ! load "$target"; then
            printf 'Error response from daemon: No such container: %s\n' "$target" >&2
            finish 1
        fi
        printf '%s %s\n' "$id" "$2" >> "$F/updated"
        ;;
esac
finish 0
FAKE

# `setsid` swallows the detached sweeps of the CLI. `timeout` only leaves a
# trace, because the bounded path must not depend on it.
make_fake "$FAKE_BIN/setsid" <<< 'exit 0'
make_fake "$FAKE_BIN/dmesg" <<< 'exit 1'
make_fake "$FAKE_BIN/sysctl" <<< 'echo 34359738368'
make_fake "$FAKE_BIN/timeout" <<'FAKE'
: > "$BOXA_FAKE/../timeout-called"
exit 1
FAKE
make_fake "$OOM_SWEEP" <<'FAKE'
echo "${BOXA_FAKE_OOM_COST:-10}" > "$BOXA_FAKE/cost"
echo sweep >> "$BOXA_FAKE/oom-sweeps"
FAKE
# For the only real wait, on a host without GNU timeout: its PATH has nothing
# but this blocked client and the sleep that it starts.
make_fake "$NO_TIMEOUT_BIN/docker" <<'FAKE'
echo partial
sleep 30 &
printf "%s %s\n" "$$" "$!" > "$BOXA_FAKE/pids"
wait
FAKE
make_fake "$_TMPROOT/seven" <<'FAKE'
printf 'one\ntwo'
exit 7
FAKE

export HOME="$_TMPROOT/home"
export BOXA_FAKE="$F"
export BOXA_RESOURCES_CONF="$_TMPROOT/resources.conf"
export BOXA_MEMINFO_FILE="$_TMPROOT/meminfo"
export BOXA_HTTPS_CONF="$_TMPROOT/https.conf"
export BOXA_DNS_CONF="$_TMPROOT/no-dns.conf"
export BOXA_OOM_ARCHIVE_DIR="$_TMPROOT/oom"
export BOXA_OOM_NOTIFY_CMD=/bin/false
printf 'MemTotal:       8388608 kB\n' > "$BOXA_MEMINFO_FILE" \
    || setup_failed "cannot write $BOXA_MEMINFO_FILE"

# The caller's PATH stays out: with only these tools next to the fakes, a
# broken fake is an error and never a fall-through to a real docker.
ORIGINAL_PATH="$PATH"
real_chmod="$(type -P chmod)"
for tool in awk basename bash cat chmod cp cut date dirname env find grep head \
    id ln mkdir mktemp mv readlink rm sed sleep sort stat tail touch tr uname wc; do
    tool_path="$(type -P "$tool")" || setup_failed "$tool is not in PATH"
    ln -s "$tool_path" "$FAKE_BIN/$tool" || setup_failed "cannot link $tool"
done
ln -s "$(type -P sleep)" "$NO_TIMEOUT_BIN/sleep" || setup_failed "cannot link sleep"

# The one environment for the whole CLI and for the check of its fakes.
cli_env=(env -i PATH="$FAKE_BIN" HOME="$HOME" TMPDIR="$_TMPROOT" BOXA_FAKE="$F"
    BOXA_RESOURCES_CONF="$BOXA_RESOURCES_CONF"
    BOXA_MEMINFO_FILE="$BOXA_MEMINFO_FILE" BOXA_HTTPS_CONF="$BOXA_HTTPS_CONF"
    BOXA_DNS_CONF="$BOXA_DNS_CONF" BOXA_OOM_ARCHIVE_DIR="$BOXA_OOM_ARCHIVE_DIR"
    BOXA_OOM_NOTIFY_CMD="$BOXA_OOM_NOTIFY_CMD")
in_cli_env() { "${cli_env[@]}" "$@" </dev/null; }

# check_fake <name> <path> <answer to the handshake>. Also catches a temp dir
# mounted noexec.
check_fake() {
    if [ ! -x "$2" ] || [ "$3" != "fake $2" ]; then
        setup_failed "$1 is not the working fake (${3:-no answer})"
    fi
}

# From here on this shell and every extracted function use the same PATH.
export PATH="$FAKE_BIN"
hash -r
for fake in docker setsid dmesg sysctl timeout; do
    check_fake "$fake" "$FAKE_BIN/$fake" "$("$fake" boxa-fake-handshake 2>&1)"
    # shellcheck disable=SC2016 # Expanded by the inner bash.
    check_fake "$fake" "$FAKE_BIN/$fake" \
        "$(in_cli_env bash -c '"$1" boxa-fake-handshake' _ "$fake" 2>&1)"
done
check_fake "the blocked docker" "$NO_TIMEOUT_BIN/docker" \
    "$(PATH="$NO_TIMEOUT_BIN"; hash -r; docker boxa-fake-handshake 2>&1)"
for fake in "$OOM_SWEEP" "$_TMPROOT/seven"; do
    check_fake "${fake##*/}" "$fake" "$("$fake" boxa-fake-handshake 2>&1)"
done

# --- Broken setup ------------------------------------------------------------

# This suite runs again with one tool replaced by a broken one and recording
# decoys for every faked command later in PATH. It must stop on its own.
# Reads the broken tool from stdin; tool "none" replaces nothing.
assert_setup_stops() {
    local label="$1" tool="$2" tmp="$3" message="$4" dir out status decoy
    dir="$_TMPROOT/setup-$1"
    mkdir -p "$dir/broken" "$dir/decoy" || setup_failed "cannot create $dir"
    make_script "$dir/broken/$tool"
    for decoy in docker setsid dmesg sysctl timeout; do
        make_script "$dir/decoy/$decoy" <<EOT
#!/bin/bash
printf '%s\\n' "\${0##*/} \$*" >> "$dir/decoy-calls"
EOT
        # Each decoy must record, or zero calls would prove nothing.
        "$dir/decoy/$decoy" control
        [ "$(< "$dir/decoy-calls")" = "$decoy control" ] \
            || setup_failed "the decoy $decoy does not record"
        rm "$dir/decoy-calls"
    done
    : > "$dir/decoy-calls"

    out="$(PROJECT_LIST_BROKEN_SETUP=1 TMPDIR="$tmp" \
        PATH="$dir/broken:$dir/decoy:$ORIGINAL_PATH" \
        bash "$SCRIPT_DIR/project-list.sh" 2>&1 </dev/null)"
    status=$?
    assert_eq "broken setup, $label: exit status" 2 "$status"
    assert_contains "broken setup, $label: message" "SETUP FAILED  $message" "$out"
    assert_lacks "broken setup, $label: no test case ran" "PASS  " "$out"
    assert_eq "broken setup, $label: decoy calls" "" "$(< "$dir/decoy-calls")"
}

# The inner run stops above. The variable only prevents a loop if it does not.
if [ -z "${PROJECT_LIST_BROKEN_SETUP:-}" ]; then
    assert_setup_stops mktemp mktemp "$_TMPROOT" "mktemp gave no temp dir" <<'EOT'
#!/bin/bash
exit 1
EOT
    assert_setup_stops chmod-docker chmod "$_TMPROOT" "cannot make " <<EOT
#!/bin/bash
case "\${*: -1}" in */bin/docker) exit 1 ;; esac
exec "$real_chmod" "\$@"
EOT
    # chmod reports success and changes nothing: only the handshake sees it.
    assert_setup_stops silent-chmod chmod "$_TMPROOT" "docker is not the working fake" <<'EOT'
#!/bin/bash
exit 0
EOT
    assert_setup_stops silent-setsid chmod "$_TMPROOT" "setsid is not the working fake" <<EOT
#!/bin/bash
case "\${*: -1}" in */bin/setsid) exit 0 ;; esac
exec "$real_chmod" "\$@"
EOT
    assert_setup_stops ln ln "$_TMPROOT" "cannot link " <<'EOT'
#!/bin/bash
exit 1
EOT
    if [ -n "${BOXA_TEST_NOEXEC_DIR:-}" ]; then
        assert_setup_stops noexec none "$BOXA_TEST_NOEXEC_DIR" \
            "docker is not the working fake" </dev/null
    else
        printf 'SKIP  broken setup, noexec: BOXA_TEST_NOEXEC_DIR is not set\n'
    fi
fi

# --- Records -----------------------------------------------------------------

GIB=1073741824
HALF_GIB=536870912

container_id() { printf '%012d%052d' "$1" 0; }

# add <number> <name> [state] [status] [memory] [probe] [OOMKilled]
add() {
    local memory="${5:-$GIB}"
    printf '%s|%s|%s|%s|/work/%s|%s|%s|%s|%s\n' "$2" "$(container_id "$1")" \
        "${3:-running}" "${4:-Up 2 hours}" "$2" "$memory" "$memory" \
        "${6:-$HALF_GIB $GIB 0 0}" "${7:-false}" >> "$F/records"
}

hook() { cat > "$F/hook.$1"; }

reset_fakes() {
    rm -f "${F:?}"/* "${BOXA_HTTPS_CONF:?}"
    rm -rf "${HOME:?}/.config"
    : > "$F/records"
    : > "$F/calls"
    : > "$F/bounded"
    printf '1000.00 0.00\n' > "$F/uptime"
    printf 'memory = 1g\n' > "$BOXA_RESOURCES_CONF"
    # A sweep in this shell keeps the config that it read.
    _boxa::reset_resources_cache
}

row() { printf '%-25s %-50s %-20s %s' "$1" "http://<port>.${1#boxa-}.test" "$2" "$3"; }
header="$(printf '%-25s %-50s %-20s %s' NAME URL STATUS MEM)"

# --- Code under test ---------------------------------------------------------

BOXA_DIR="$FAKE_BOXA"
# shellcheck disable=SC2034 # Read by the extracted filter_user_containers.
BOXA_SHARED_CONTAINER_NAMES=(boxa_traefik boxa_dns)
# shellcheck source-path=SCRIPTDIR source=../lib/deadline.sh disable=SC1091
source "$REPO_DIR/lib/deadline.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/resources.sh disable=SC1091
source "$REPO_DIR/lib/resources.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/naming.sh disable=SC1091
source "$REPO_DIR/lib/naming.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/project-lock.sh disable=SC1091
source "$REPO_DIR/lib/project-lock.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/https.sh disable=SC1091
source "$REPO_DIR/lib/https.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/allowlist.sh disable=SC1091
source "$REPO_DIR/lib/allowlist.sh"

# docker-run.sh is not source-safe, so extract the functions of the ls path.
extracted="$_TMPROOT/extracted.sh"
for function_name in filter_user_containers seed_allowed_domains \
    prepare_shared_config _boxa::traefik_has_https \
    _boxa::container_project_path _boxa::container_memory_usage_bytes \
    _boxa::converge_container_resources _boxa::reset_sweep_result \
    _boxa::sweep_running_resource_limits \
    _boxa::cli_override_container _boxa::sweep_invocation_resource_limits \
    _boxa::note_containers _boxa::sweep_limits_before_list \
    _boxa::list_mem_probe _boxa::note_engine_unavailable list_running_containers; do
    awk -v start="${function_name}() {" '
        $0 == start { capture=1 }
        capture { print }
        capture && /^\}$/ { exit }
    ' "$REPO_DIR/docker-run.sh" > "$extracted.one"
    if [ ! -s "$extracted.one" ]; then
        printf 'FAIL  could not extract %s from docker-run.sh\n' "$function_name"
        exit 1
    fi
    cat "$extracted.one" >> "$extracted"
done
# shellcheck source=/dev/null
source "$extracted"
_boxa::reset_sweep_result

# --- Real bounded calls ------------------------------------------------------

# Gone and zombie both mean that a process ended. PID 1 of a test container
# need not reap orphans.
process_ended() {
    local key value
    while read -r key value _; do
        if [ "$key" = State: ]; then
            [ "$value" = Z ] || [ "$value" = X ]
            return
        fi
    done 2>/dev/null < "/proc/$1/status"
    return 0
}

# An independent task of this suite in its own process group. No cleanup of
# the code under test may reach it.
start_side_task() {
    set -m
    sleep 30 &
    side_pid=$!
    set +m
}

# Sets SIDE_TASK to alive or ended, then ends the task.
finish_side_task() {
    SIDE_TASK=ended
    if kill -0 "$side_pid" 2>/dev/null; then SIDE_TASK=alive; fi
    kill "$side_pid" 2>/dev/null
    wait "$side_pid" 2>/dev/null
}

reset_fakes
call_rc=0
call_out="$(_boxa::bounded_call 2000 "$_TMPROOT/seven")" || call_rc=$?
assert_eq "a finished call keeps its output" $'one\ntwo' "$call_out"
assert_eq "a finished call keeps its exit status" 7 "$call_rc"
call_rc=0
_boxa::bounded_call 2000 no-such-command-for-boxa 2>/dev/null || call_rc=$?
assert_eq "a missing command keeps status 127" 127 "$call_rc"

start_side_task
PATH="$NO_TIMEOUT_BIN"
hash -r
timeout_visible=no
if command -v timeout >/dev/null 2>&1; then timeout_visible=yes; fi
real_start="${EPOCHREALTIME/[.,]/}"
call_rc=0
call_out="$(_boxa::bounded_call 1000 docker exec frozen true)" || call_rc=$?
real_ms=$(((${EPOCHREALTIME/[.,]/} - real_start) / 1000))
PATH="$FAKE_BIN"
hash -r
assert_eq "real: GNU timeout is hidden from this case" no "$timeout_visible"
assert_eq "real: a blocked docker exec reports a timeout" 124 "$call_rc"
assert_eq "real: partial output is not passed on" "" "$call_out"
assert_at_most "real: the helper returns within 2 s" 2000 "$real_ms"
client_pid='' helper_pid=''
[ ! -r "$F/pids" ] || read -r client_pid helper_pid < "$F/pids"
children=running
if [ -n "$helper_pid" ] && process_ended "$client_pid" && process_ended "$helper_pid"; then
    children=ended
fi
assert_eq "real: the client and its own child are ended" ended "$children"
finish_side_task
assert_eq "real: a side task in another group survives" alive "$SIDE_TASK"

# --- Deadline arithmetic with a stubbed clock --------------------------------

export BOXA_UPTIME_FILE="$F/uptime"
set_clock() { printf '%d.%02d 0.00\n' "$(($1 / 1000))" "$(($1 % 1000 / 10))" > "$F/uptime"; }
get_clock() {
    local seconds
    read -r seconds _ < "$F/uptime"
    CLOCK_MS=$((10#${seconds%.*} * 1000 + 10#${seconds#*.} * 10))
}

# Stand-in for the real wait: run the command to its end, take the duration
# that the fake states and act as if the limit had passed when it is longer.
# A timeout costs the full grace on top, the worst case of the cleanup.
_boxa::bounded_exec() {
    local limit="$1" out rc=0 cost
    shift
    printf '%s %s\n' "$limit" "$1" >> "$F/bounded"
    printf '10\n' > "$F/cost"
    out="$(command "$@" </dev/null)" || rc=$?
    read -r cost < "$F/cost"
    get_clock
    if [ "$cost" -gt "$limit" ]; then
        set_clock "$((CLOCK_MS + limit + BOXA_BOUNDED_GRACE_MS))"
        return "$BOXA_BOUNDED_TIMED_OUT"
    fi
    set_clock "$((CLOCK_MS + cost))"
    printf '%s' "$out"
    return "$rc"
}

# can_start <limit_ms>: yes when a call with this limit would be started.
can_start() {
    local rc=0
    : > "$F/bounded"
    _boxa::bounded_call "$1" true || rc=$?
    if [ -s "$F/bounded" ]; then echo yes; else echo "no $rc"; fi
}

is_gap() { if _boxa::bounded_gap "$1"; then echo yes; else echo no; fi; }

reset_fakes
assert_eq "without a deadline a call has only its own limit" yes "$(can_start 60000)"
set_clock 5000
_boxa::deadline_start 10000
assert_eq "limit and grace that fit exactly are started" yes "$(can_start 9500)"
set_clock 5010
assert_eq "10 ms less is not started" "no 123" "$(can_start 9500)"
set_clock 8000
_boxa::deadline_sample
assert_eq "elapsed time follows the clock" 3000 "$_BOXA_DEADLINE_ELAPSED_MS"
set_clock 1000
_boxa::deadline_sample
assert_eq "a clock that jumps back gives no time back" 3000 "$_BOXA_DEADLINE_ELAPSED_MS"
set_clock 2000
_boxa::deadline_sample
assert_eq "time after the jump counts again" 4000 "$_BOXA_DEADLINE_ELAPSED_MS"
share_check() {
    local _BOXA_DEADLINE_END_MS=5000
    can_start 1000
}
assert_eq "a smaller share ends before the whole deadline" "no 123" "$(share_check)"
assert_eq "the whole deadline is back after the share" yes "$(can_start 1000)"
assert_eq "124 under a deadline is a missing answer" yes "$(is_gap 124)"
_BOXA_DEADLINE_END_MS=
assert_eq "124 without a deadline is the command's own status" no "$(is_gap 124)"
wall_clock() {
    BOXA_UPTIME_FILE="$_TMPROOT/none"
    _boxa::deadline_read_clock
    if [ "$_BOXA_DEADLINE_CLOCK_MS" -gt 1000000000000 ]; then echo ms; fi
}
assert_eq "without /proc/uptime the wall clock serves in ms" ms "$(wall_clock)"

# --- The list in virtual time ------------------------------------------------

# Run what docker-run.sh does for `boxa ls`. Sets OUT, ERR, RC and ELAPSED.
run_list() {
    set_clock 1000000
    (
        set -e
        _boxa::deadline_start "$BOXA_LIST_TOTAL_MS"
        _boxa::bound_docker_calls
        _boxa::sweep_limits_before_list ls
        prepare_shared_config
        list_running_containers
    ) > "$_TMPROOT/out" 2> "$_TMPROOT/err"
    RC=$?
    OUT="$(< "$_TMPROOT/out")"
    ERR="$(< "$_TMPROOT/err")"
    get_clock
    ELAPSED=$((CLOCK_MS - 1000000))
}

count() { grep -c -- "$1" <<< "$2" || true; }

healthy_records() {
    add 1 boxa-app
    add 2 boxa-web running "Up 5 minutes" "$GIB" "805306368 $GIB 3 268435456"
    add 3 boxa-old exited "Exited (0) 3 days ago"
    add 4 boxa-hot exited "Exited (137) 2 days ago" "$GIB" "" true
}
healthy_output="$header
$(row boxa-app "Up 2 hours" "512m/1g 50%")
$(row boxa-web "Up 5 minutes" "512m/1g 50% !oom×3")

Exited (use 'boxa <name>' to restart):
$(printf '  %-25s %s' boxa-old "Exited (0) 3 days ago")
$(printf '  %-25s %-28s %s' boxa-hot "Exited (137) 2 days ago" \
    "oom seen during run — see 'boxa mem hot'")"

reset_fakes
healthy_records
run_list
assert_eq "healthy: the output is the same as before" "$healthy_output" "$OUT"
assert_eq "healthy: no notes" "" "$ERR"
assert_eq "healthy: exit status" 0 "$RC"
assert_lacks "healthy: matching limits are not updated" " update " "$(< "$F/calls")"

reset_fakes
run_list
assert_eq "empty: a running engine without Projects says so" "No running boxa containers." "$OUT"
assert_eq "empty: exit status" 0 "$RC"

reset_fakes
healthy_records
hook exec <<EOT
[ "\$target" != "$(container_id 1)" ] || cost=600000
EOT
run_list
assert_contains "one stalled: its row keeps name, URL and status" \
    "$(row boxa-app "Up 2 hours" "unknown (no answer)")" "$OUT"
assert_contains "one stalled: the next row is complete" \
    "$(row boxa-web "Up 5 minutes" "512m/1g 50% !oom×3")" "$OUT"
assert_contains "one stalled: the exited section is complete" "boxa-hot" "$OUT"
assert_contains "one stalled: the note names it" \
    "no answer within 2 s, the Container may be frozen by memory pressure: boxa-app" "$ERR"
assert_eq "one stalled: an incomplete value is no failure" 0 "$RC"
assert_at_most "one stalled: it costs one probe limit" 3000 "$ELAPSED"

reset_fakes
for number in {1..30}; do add "$number" "boxa-p$number"; done
hook exec <<< 'cost=600000'
run_list
assert_eq "all stalled: every Project has a row" 30 "$(count '^boxa-p.*Up 2 hours' "$OUT")"
assert_eq "all stalled: every value is unknown" 30 "$(count 'unknown (' "$OUT")"
assert_contains "all stalled: rows after the deadline are marked as not checked" \
    "unknown (not checked)" "$OUT"
assert_lacks "all stalled: no zero values" "0%" "$OUT"
assert_contains "all stalled: the note explains the rest" \
    "the 15 s for the whole list ran out: " "$ERR"
assert_contains "all stalled: the last Project is named" "boxa-p30" "$ERR"
assert_at_most "all stalled: 30 Projects stay in the total budget" "$BOXA_LIST_TOTAL_MS" "$ELAPSED"
assert_eq "all stalled: exit status" 0 "$RC"

reset_fakes
for number in {1..60}; do add "$number" "boxa-p$number"; done
run_list
assert_eq "many healthy: 60 Projects are all measured" 60 "$(count '512m/1g 50%' "$OUT")"
assert_eq "many healthy: no notes" "" "$ERR"
assert_at_most "many healthy: in the total budget" "$BOXA_LIST_TOTAL_MS" "$ELAPSED"

# --- The convergence sweep in front of the list ------------------------------

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
run_list
assert_contains "sweep: a normal update still runs" \
    "update --memory $GIB --memory-swap $GIB $(container_id 1)" "$(< "$F/calls")"
assert_contains "sweep: its notice is printed before the list" \
    "Memory limits updated for boxa-low: memory 512m -> 1g; memory+swap 512m -> 1g.
$header" "$OUT"
assert_eq "sweep: OOM events are archived before the update" sweep "$(cat "$F/oom-sweeps")"
assert_eq "sweep: nothing is reported as deferred" "" "$ERR"

reset_fakes
for number in {1..10}; do add "$number" "boxa-p$number" running "Up 1 hour" "$HALF_GIB"; done
hook inspect <<< 'cost=1500'
run_list
updates="$(count ' update --memory' "$(< "$F/calls")")"
deferred="$(grep -o 'boxa-p[0-9]*' <<< "$ERR" | sort -u | wc -l | tr -d ' ')"
assert_contains "slow sweep: the first Project is updated" "Memory limits updated for boxa-p1:" "$OUT"
assert_contains "slow sweep: the deferral is reported" \
    "Memory limits were not checked or updated in the time for this list" "$ERR"
assert_eq "slow sweep: every Project is updated or named" 10 "$((updates + deferred))"
assert_eq "slow sweep: the list is complete" 10 "$(count '512m/1g 50%' "$OUT")"
list_start="$(awk '/ ps .*Status/ { print int($1 * 1000) - 1000000; exit }' "$F/calls")"
assert_at_most "slow sweep: the list starts within the sweep's share" \
    "$BOXA_LIST_SWEEP_SHARE_MS" "$list_start"
assert_at_most "slow sweep: total budget" "$BOXA_LIST_TOTAL_MS" "$ELAPSED"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
hook update <<< 'cost=600000'
run_list
assert_contains "slow update: the outcome is reported as open" \
    "did not confirm it in time, it may still take effect and the next boxa command checks it: boxa-low" "$ERR"
assert_lacks "slow update: no success is claimed" "Memory limits updated" "$OUT"
assert_contains "slow update: the list follows" "512m/1g 50%" "$OUT"
assert_lacks "slow update: it is not called a failure" "Docker failed to update" "$ERR"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
add 2 boxa-next running "Up 1 hour" "$HALF_GIB"
hook update <<EOT
[ "\$target" != "$(container_id 1)" ] || finish 1
EOT
run_list
assert_eq "failed update: the note names only the target" \
    "Docker failed to update the Memory limits, the next boxa command tries again: boxa-low" "$ERR"
assert_lacks "failed update: no success is claimed" "Memory limits updated for boxa-low" "$OUT"
assert_contains "failed update: the next Project is still updated" \
    "Memory limits updated for boxa-next" "$OUT"
assert_eq "failed update: the list is complete" 2 "$(count '512m/1g 50%' "$OUT")"
assert_eq "failed update: exit status" 0 "$RC"

# 10 + 2 * 1500 + 2900 ms are gone, the update would need 2500 of the 7000.
reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
hook inspect <<< 'cost=1500'
export BOXA_FAKE_OOM_COST=2900
run_list
unset BOXA_FAKE_OOM_COST
assert_lacks "update without time: it is not sent" " update " "$(< "$F/calls")"
assert_eq "update without time: OOM events were archived before it" sweep "$(cat "$F/oom-sweeps")"
assert_eq "update without time: it is reported as deferred" \
    "Memory limits were not checked or updated in the time for this list, the next boxa command tries again: boxa-low" "$ERR"

# Only the first listing, the one of the sweep, fails.
fail_first_ps() {
    hook ps <<'EOT'
if [ ! -e "$F/didonce" ]; then touch "$F/didonce"; finish 1; fi
EOT
}
list_failed_note="Memory limits were not checked, Docker failed to list the running Containers. The next boxa command checks them again."

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
fail_first_ps
run_list
assert_eq "failed sweep listing: the open check is reported" "$list_failed_note" "$ERR"
assert_lacks "failed sweep listing: no update is sent" " update " "$(< "$F/calls")"
assert_eq "failed sweep listing: the list is complete" \
    "$header
$(row boxa-low "Up 1 hour" "512m/1g 50%")" "$OUT"
assert_eq "failed sweep listing: exit status" 0 "$RC"
run_list
assert_contains "failed sweep listing: the next run updates the limit" \
    "Memory limits updated for boxa-low" "$OUT"
assert_eq "failed sweep listing: the next run has no notes" "" "$ERR"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
hook ps <<'EOT'
if [ ! -e "$F/didonce" ]; then touch "$F/didonce"; cost=600000; fi
EOT
run_list
assert_eq "silent sweep listing: it is reported as a missing answer" \
    "Memory limits were not checked, Docker did not answer in time. The next boxa command checks them again." "$ERR"
assert_eq "silent sweep listing: exit status" 0 "$RC"

# 3510 of the 7000 ms are gone, the listing would need 3500.
reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
late_sweep() {
    set_clock 1000000
    _boxa::deadline_start "$BOXA_LIST_TOTAL_MS"
    _boxa::bound_docker_calls
    set_clock 1003510
    _boxa::sweep_limits_before_list ls
}
(late_sweep) > "$_TMPROOT/out" 2> "$_TMPROOT/err"
assert_eq "sweep listing without time: it is reported as not asked" \
    "Memory limits were not checked, no time was left to ask Docker for the running Containers. The next boxa command checks them again." \
    "$(< "$_TMPROOT/err")"
assert_eq "sweep listing without time: nothing is sent" "" "$(< "$F/calls")"

reset_fakes
add 1 boxa-app
hook inspect <<'EOT'
case "$fmt" in *HostConfig.Memory*) finish 1 ;; esac
EOT
run_list
assert_contains "failed check: the note names the target" "Memory limits were not checked, Docker reported an error" "$ERR"
assert_eq "failed check: exit status" 0 "$RC"

reset_fakes
add 1 boxa-frozen running "Up 1 hour" "$((2 * GIB))"
add 2 boxa-low running "Up 1 hour" "$HALF_GIB"
hook exec <<EOT
case "\$target" in boxa-frozen|$(container_id 1)) cost=600000 ;; esac
EOT
run_list
assert_lacks "frozen shrink: the limit is not lowered unseen" \
    "--memory-swap $GIB $(container_id 1)" "$(< "$F/calls")"
assert_contains "frozen shrink: the deferral is reported" \
    "the next boxa command tries again: boxa-frozen" "$ERR"
assert_contains "frozen shrink: the next Project is still updated" \
    "Memory limits updated for boxa-low" "$OUT"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
export BOXA_FAKE_OOM_COST=600000
run_list
unset BOXA_FAKE_OOM_COST
assert_lacks "slow OOM archive: no update runs before it" " update " "$(< "$F/calls")"
assert_contains "slow OOM archive: the deferral is reported" \
    "the next boxa command tries again: boxa-low" "$ERR"

reset_fakes
: > "$BOXA_RESOURCES_CONF"
add 1 boxa-mac running "Up 1 hour" "$GIB"
hook info <<< 'cost=600000'
BOXA_MEMINFO_FILE="$_TMPROOT/no-meminfo" run_list
assert_contains "slow docker info: Docker was asked for its memory" " info " "$(< "$F/calls")"
assert_lacks "slow docker info: the limit is not derived from the whole Mac" \
    " update " "$(< "$F/calls")"
assert_contains "slow docker info: the deferral is reported" \
    "the next boxa command tries again: boxa-mac" "$ERR"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
_boxa::sweep_invocation_resource_limits mem > "$_TMPROOT/out"
assert_contains "other commands: the sweep updates as before" \
    "Memory limits updated for boxa-low" "$(< "$_TMPROOT/out")"
assert_eq "other commands: no call is bounded" "" "$(< "$F/bounded")"

# A replacement takes the name while the limits are checked. Its Project has
# another limit, so an update meant for the old Container would show.
# replace_target: hook code that swaps the record of boxa-test.
replace_target="printf '%s\\n' 'boxa-test|$(container_id 9)|running|Up 1 second|/work/other|$HALF_GIB|$HALF_GIB|$HALF_GIB $GIB 0 0|false' > \"\$F/records\""
replacement_setup() {
    reset_fakes
    printf 'memory = 1g\n[/work/other]\nmemory = 512m\n' > "$BOXA_RESOURCES_CONF"
    add 1 boxa-test running "Up 1 hour" "$1"
}
# replacement_calls <command>: the ones that address it, by ID or by name.
replacement_calls() {
    grep -E "^[0-9.]+ $1 .*($(container_id 9)|boxa-test)" "$F/calls"
}

replacement_setup "$GIB"
hook inspect <<EOT
case "\$fmt" in *HostConfig.Memory*) $replace_target ;; esac
EOT
run_list
assert_eq "replaced after the path: no update at all" "" "$(cat "$F/updated" 2>/dev/null)"
assert_eq "replaced after the path: the replacement is not even inspected" "" \
    "$(replacement_calls 'inspect')"
assert_contains "replaced after the path: the limits were asked for by the old ID" \
    "$(container_id 1)" "$(grep 'HostConfig.Memory' "$F/calls")"
assert_contains "replaced after the path: the open check is reported" \
    "the Container was removed or replaced meanwhile, the next boxa command checks again: boxa-test" "$ERR"
assert_eq "replaced after the path: exit status" 0 "$RC"
rm -f "$F/hook.inspect"
run_list
assert_eq "replaced after the path: the next run checks it by its own Project" "" \
    "$ERR$(cat "$F/updated" 2>/dev/null)"

replacement_setup "$HALF_GIB"
hook update <<< "$replace_target"
run_list
assert_eq "replaced before the update: it gets no change" "" "$(cat "$F/updated" 2>/dev/null)"
assert_eq "replaced before the update: no update names it" "" "$(replacement_calls update)"
assert_contains "replaced before the update: one was tried on the old ID" \
    " update --memory $GIB --memory-swap $GIB $(container_id 1)" "$(< "$F/calls")"
assert_contains "replaced before the update: the failure is reported" \
    "Docker failed to update the Memory limits, the next boxa command tries again: boxa-test" "$ERR"

replacement_setup "$HALF_GIB"
hook update <<< "$replace_target"
_boxa::sweep_invocation_resource_limits mem > "$_TMPROOT/out"
assert_eq "replaced, other commands: it gets no change" "" "$(cat "$F/updated" 2>/dev/null)"

# --- Targets that change during the list -------------------------------------

reset_fakes
healthy_records
hook exec <<EOT
if [ "\$target" = "$(container_id 1)" ]; then
    grep -v '^boxa-app|' "\$F/records" > "\$F/records.new"
    mv "\$F/records.new" "\$F/records"
fi
EOT
run_list
assert_contains "missing: the row says that it is gone" \
    "$(row boxa-app "Up 2 hours" "removed meanwhile")" "$OUT"
assert_contains "missing: other rows are complete" "512m/1g 50% !oom×3" "$OUT"
assert_eq "missing: exit status" 0 "$RC"

reset_fakes
add 1 boxa-app
hook exec <<EOT
printf 'boxa-app|$(container_id 9)|running|Up 1 second|/work/boxa-app|$GIB|$GIB|107374182 $GIB 0 0|false\n' > "\$F/records"
EOT
run_list
assert_contains "replaced: the old row does not get the new value" \
    "$(row boxa-app "Up 2 hours" "removed meanwhile")" "$OUT"
assert_lacks "replaced: the new value is not shown at all" "102.4m" "$OUT"
assert_contains "replaced: the probe names the listed ID" \
    "exec -u root $(container_id 1) " "$(< "$F/calls")"

reset_fakes
add 1 boxa-app
hook exec <<'EOT'
sed 's/|running|Up 2 hours|/|exited|Exited (0) 1 second ago|/' "$F/records" > "$F/records.new"
mv "$F/records.new" "$F/records"
EOT
run_list
assert_contains "stopped: the row says so" "$(row boxa-app "Up 2 hours" "not running now")" "$OUT"
assert_eq "stopped: this is no measurement failure" "" "$ERR"

reset_fakes
healthy_records
hook exec <<EOT
[ "\$target" != "$(container_id 1)" ] || finish 1
EOT
run_list
assert_contains "read failure: the value is unknown" \
    "$(row boxa-app "Up 2 hours" "unknown (read failed)")" "$OUT"
assert_contains "read failure: the note names it" "memory could not be read: boxa-app" "$ERR"
assert_eq "read failure: exit status" 0 "$RC"

reset_fakes
add 1 boxa-app running "Up 2 hours" "$GIB" "garbage"
run_list
assert_contains "malformed probe: the value is unknown" "unknown (read failed)" "$OUT"

# --- Unavailable engine ------------------------------------------------------

engine_error="Cannot connect to the Docker daemon"
reset_fakes
healthy_records
hook ps <<EOT
echo "$engine_error" >&2
finish 1
EOT
run_list
assert_eq "engine down: exit status" 1 "$RC"
assert_eq "engine down: no list and no empty list" "" "$OUT"
assert_contains "engine down: Docker's own error stays visible" "$engine_error" "$ERR"
assert_contains "engine down: the state is called unknown" \
    "Docker is not available. The state of your Projects is unknown." "$ERR"

reset_fakes
healthy_records
hook ps <<< 'cost=600000'
run_list
assert_eq "engine silent: exit status" 1 "$RC"
assert_eq "engine silent: no list and no empty list" "" "$OUT"
assert_contains "engine silent: the reason is the missing answer" \
    "Docker did not answer in time. The state of your Projects is unknown." "$ERR"
assert_contains "engine silent: the skipped sweep is reported" "Memory limits were not checked" "$ERR"

reset_fakes
healthy_records
hook exec <<< 'finish 1'
hook ps <<'EOT'
case "${filters[*]}" in *id=*) finish 1 ;; esac
EOT
run_list
assert_eq "engine lost: exit status" 1 "$RC"
assert_eq "engine lost: known rows stay" 2 "$(count 'unknown (Docker unavailable)' "$OUT")"
assert_eq "engine lost: later rows are not probed" 1 "$(count ' exec -u root' "$(< "$F/calls")")"
assert_contains "engine lost: it is reported" \
    "Docker is not available. It stopped answering during the list" "$ERR"

reset_fakes
healthy_records
hook exec <<< 'finish 1'
hook ps <<'EOT'
case "${filters[*]}" in *id=*) cost=600000 ;; esac
EOT
run_list
assert_eq "engine goes silent: exit status" 1 "$RC"
assert_eq "engine goes silent: known rows stay" 2 "$(count 'unknown (Docker unavailable)' "$OUT")"
assert_contains "engine goes silent: the exited section stays" "  boxa-hot " "$OUT"
assert_eq "engine goes silent: later rows are not probed" 1 "$(count ' exec -u root' "$(< "$F/calls")")"
assert_eq "engine goes silent: the reason is the missing answer" \
    "Docker did not answer in time. It stopped answering during the list, the rows show the last known state." "$ERR"

# Every refused read costs 2000 ms with its follow-up question. The sixth ends
# after 12 s, too late for the question, which could take 3.5 of the 15 s.
reset_fakes
for number in {1..6}; do add "$number" "boxa-p$number"; done
hook exec <<'EOT'
cost=1990
finish 1
EOT
run_list
assert_eq "no time to ask why: every value is unknown" 6 "$(count 'unknown (read failed)' "$OUT")"
assert_eq "no time to ask why: the question is not sent" 5 "$(count ' ps .*id=' "$(< "$F/calls")")"
assert_contains "no time to ask why: the note says so" \
    "memory could not be read and no time was left to ask Docker why: boxa-p6" "$ERR"
assert_lacks "no time to ask why: Docker is not blamed" "stopped answering" "$ERR"
assert_eq "no time to ask why: exit status" 0 "$RC"

reset_fakes
healthy_records
hook ps <<'EOT'
case "${filters[*]}" in *status=exited*) finish 1 ;; esac
EOT
run_list
assert_eq "no exited list: exit status" 1 "$RC"
assert_contains "no exited list: running rows are complete" "512m/1g 50% !oom×3" "$OUT"
assert_contains "no exited list: the gap is reported" "Exited Containers are not listed." "$ERR"

reset_fakes
healthy_records
hook inspect <<'EOT'
case "$fmt" in *OOMKilled*) cost=600000 ;; esac
EOT
run_list
assert_contains "slow OOM flags: exited Containers stay listed" "  boxa-hot " "$OUT"
assert_contains "slow OOM flags: the gap is reported" "not checked for OOM kills" "$ERR"

# --- The check for legacy shared-config mounts (ADR 0036) --------------------

pending="$HOME/.config/boxa/shared-config-check.pending"

# Two running Containers with the old file mounts, before the first run after
# the upgrade.
legacy_setup() {
    reset_fakes
    healthy_records
    mkdir -p "$HOME/.config/boxa"
    echo legacy.example > "$HOME/.config/boxa/allowed-domains.conf"
    printf '%s\n' /workspace /etc/boxa-shared/allowed-domains.conf \
        | tee_mounts boxa-app boxa-web
}
tee_mounts() {
    local mounts name
    mounts="$(cat)"
    for name in "$@"; do printf '%s\n' "$mounts" > "$F/mounts.$name"; done
}
mounts_queries() { count '\.Mounts' "$(< "$F/calls")"; }
moved="WARNING: Shared config moved to ~/.config/boxa/shared/."

legacy_setup
run_list
assert_contains "legacy mounts: the warning names both Containers" "$moved
  These running Containers still hold legacy file mounts:
    - boxa-app
    - boxa-web
" "$OUT"
assert_eq "legacy mounts: a complete check leaves nothing pending" "no " \
    "$([ -e "$pending" ] && echo yes || echo no) $ERR"
: > "$F/calls"
run_list
assert_lacks "legacy mounts: the warning comes once" "$moved" "$OUT"
assert_eq "legacy mounts: the check runs once" 0 "$(mounts_queries)"

legacy_setup
hook inspect <<EOT
case "\$fmt" in *.Mounts*) [ "\$target" != boxa-app ] || cost=600000 ;; esac
EOT
run_list
assert_eq "legacy mounts, no answer: the file has moved" legacy.example \
    "$(< "$HOME/.config/boxa/shared/allowed-domains.conf")"
assert_eq "legacy mounts, no answer: shared/ holds only the manifest" \
    "$(printf '%s\n' "${SHARED_CONFIG_FILES[@]}" | sort)" \
    "$(find "$HOME/.config/boxa/shared" -mindepth 1 | sed 's:.*/::' | sort)"
assert_lacks "legacy mounts, no answer: nothing unknown is called stale" "$moved" "$OUT"
assert_eq "legacy mounts, no answer: the open check and the next step are visible" \
    "Incomplete: shared config moved to ~/.config/boxa/shared/, but Docker did not say whether these Containers still hold the old file mounts: boxa-web, boxa-app
  Run 'boxa ls' to check again. Until then, a Container from before the move may miss allowlist changes." "$ERR"
assert_eq "legacy mounts, no answer: the list is complete" 2 "$(count '512m/1g 50%' "$OUT")"
assert_eq "legacy mounts, no answer: exit status" 0 "$RC"

: > "$F/calls"
prepare_shared_config > "$_TMPROOT/out" 2>&1
assert_eq "legacy mounts, pending: commands without a time limit do not ask" "" \
    "$(< "$F/calls")$(< "$_TMPROOT/out")"
run_list
assert_contains "legacy mounts, pending: one that stays silent does not block the other" "$moved
  These running Containers still hold legacy file mounts:
    - boxa-web
  Run" "$OUT"
assert_contains "legacy mounts, pending: the silent one stays open" "old file mounts: boxa-app
  Run" "$ERR"
: > "$F/calls"
rm -f "$F/hook.inspect"
run_list
assert_contains "legacy mounts, pending: the next list names the open one" "$moved
  These running Containers still hold legacy file mounts:
    - boxa-app
  Run" "$OUT"
assert_eq "legacy mounts, pending: only the open one is asked about" 1 "$(mounts_queries)"
assert_eq "legacy mounts, pending: then it is finished" "no " \
    "$([ -e "$pending" ] && echo yes || echo no) $ERR"

legacy_setup
hook ps <<'EOT'
[ "$fmt" != '{{.Names}}' ] || cost=600000
EOT
run_list
assert_contains "legacy mounts, no list: the open check is visible" \
    "Docker did not list the running Containers that may still hold the old file mounts." "$ERR"
assert_eq "legacy mounts, no list: the Project list is complete" 2 "$(count '512m/1g 50%' "$OUT")"
rm -f "$F/hook.ps"
run_list
assert_eq "legacy mounts, no list: the next list names both" 2 "$(count '^    - boxa-' "$OUT")"

legacy_setup
: > "$F/records"
for number in {1..30}; do add "$number" "boxa-p$number"; done
hook inspect <<'EOT'
case "$fmt" in *.Mounts*) cost=600000 ;; esac
EOT
run_list
assert_eq "legacy mounts, all silent: the list keeps its time" 30 "$(count '512m/1g 50%' "$OUT")"
assert_eq "legacy mounts, all silent: every Container stays due" 30 "$(count '^boxa-p' "$(< "$pending")")"
assert_at_most "legacy mounts, all silent: total budget" "$BOXA_LIST_TOTAL_MS" "$ELAPSED"

# --- URL scheme --------------------------------------------------------------

reset_fakes
printf 'active=true\n' > "$BOXA_HTTPS_CONF"
printf '"--entrypoints.websecure.address=:443"\n' > "$F/traefik"
add 1 boxa-app
run_list
assert_contains "https: a confirmed proxy gives https URLs" " https://<port>.app.test" "$OUT"
rm -f "${F:?}/traefik"
run_list
assert_contains "https: a missing proxy gives http URLs" " http://<port>.app.test" "$OUT"
hook inspect <<'EOT'
[ "$target" != boxa_traefik ] || cost=600000
EOT
run_list
assert_contains "https: without an answer the URL has no scheme" " <port>.app.test" "$OUT"
assert_contains "https: the note explains it" "URLs have no http:// or https://" "$ERR"

# --- The whole CLI with the real bounded calls -------------------------------

run_cli() {
    RC=0
    in_cli_env bash "$REPO_DIR/docker-run.sh" "$@" \
        > "$_TMPROOT/out" 2> "$_TMPROOT/err" || RC=$?
    OUT="$(< "$_TMPROOT/out")"
    ERR="$(< "$_TMPROOT/err")"
}

reset_fakes
healthy_records
run_cli ls
assert_eq "cli: healthy output" "$healthy_output" "$OUT"
assert_eq "cli: healthy without notes" "" "$ERR"
assert_eq "cli: healthy exit status" 0 "$RC"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
run_cli ls
assert_contains "cli: a normal limit update runs before the list" \
    "Memory limits updated for boxa-low: memory 512m -> 1g; memory+swap 512m -> 1g.
$header" "$OUT"

reset_fakes
add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
fail_first_ps
run_cli ls
assert_eq "cli: a failed sweep listing is reported" "$list_failed_note" "$ERR"
assert_eq "cli: a failed sweep listing keeps exit status 0" 0 "$RC"
run_cli ls
assert_contains "cli: the next run updates the limit" "Memory limits updated for boxa-low" "$OUT"
assert_eq "cli: the next run has no notes" "" "$ERR"

reset_fakes
hook ps <<EOT
echo "$engine_error" >&2
finish 1
EOT
run_cli ls
assert_eq "cli: engine down exit status" 1 "$RC"
assert_eq "cli: engine down prints no list" "" "$OUT"
assert_contains "cli: engine down is explained" "The state of your Projects is unknown." "$ERR"

legacy_setup
hook inspect <<'EOT'
case "$fmt" in *.Mounts*) finish 1 ;; esac
EOT
run_cli ls
assert_contains "cli: an open check for legacy mounts is visible" \
    "still hold the old file mounts: boxa-app, boxa-web" "$ERR"
rm -f "$F/hook.inspect"
run_cli ls
assert_eq "cli: the next list finishes it" "2 " "$(count '^    - boxa-' "$OUT") $ERR"

# --- Interrupting the whole CLI ----------------------------------------------

# proc_stat <pid>: sets PROC_STATE ("gone" without the process) and PROC_PGRP.
proc_stat() {
    local line=''
    PROC_STATE=gone PROC_PGRP=''
    { read -r line < "/proc/$1/stat"; } 2>/dev/null || return 0
    # The command name before the last parenthesis may hold anything.
    read -r PROC_STATE _ PROC_PGRP _ <<< "${line##*) }"
}

# Sets GROUP_LIVE to the processes of a group, zombies aside.
live_in_group() {
    local entry pid
    GROUP_LIVE=''
    for entry in /proc/[0-9]*; do
        pid="${entry#/proc/}"
        proc_stat "$pid"
        case "$PROC_STATE" in gone|Z|X) continue ;; esac
        [ "$PROC_PGRP" != "$1" ] || GROUP_LIVE+=" $pid"
    done
}

# A call of <command> writes its PID and the one of its helper, then waits.
stall_hook() {
    hook "$1" <<'EOT'
sleep 6 &
printf '%s %s\n' "$$" "$!" > "$F/pids.new"
mv "$F/pids.new" "$F/pids"
wait
EOT
}

# assert_interrupted <label> <signal> <status> <how the shell names that end>
# Waits with `read` only: a foreground child would make this shell forget how
# the CLI ended before `jobs` can tell a signal from an exit status.
assert_interrupted() {
    local label="$1" signal="$2" own cli client='' helper='' groups='' calls
    local start ms=0 left='' client_state helper_state job ended=unknown status=0
    start_side_task
    set -m
    "${cli_env[@]}" bash "$REPO_DIR/docker-run.sh" ls \
        </dev/null > "$_TMPROOT/out" 2> "$_TMPROOT/err" &
    cli=$!
    set +m
    start="${EPOCHREALTIME/[.,]/}"
    while [ ! -e "$F/pids" ] && [ "$ms" -lt 5000 ]; do
        read -r -t 0.02 -u "$never" _
        ms=$(((${EPOCHREALTIME/[.,]/} - start) / 1000))
    done
    [ ! -e "$F/pids" ] || read -r client helper < "$F/pids"
    proc_stat "$BASHPID"
    own="$PROC_PGRP"
    proc_stat "$cli"
    [ "$PROC_PGRP" != "$cli" ] || [ "$cli" = "$own" ] || groups="cli"
    if [ -n "$client" ] && [ "$client" != "$cli" ] && [ "$client" != "$own" ]; then
        proc_stat "$client"
        [ "$PROC_PGRP" != "$client" ] || groups+=" client"
        proc_stat "$helper"
        [ "$PROC_PGRP" != "$client" ] || groups+=" helper"
    fi
    assert_eq "$label: the CLI and its client run in groups of their own" \
        "cli client helper" "$groups"
    if [ "$groups" != "cli client helper" ]; then
        # Nothing here may be signaled as a group.
        kill -KILL "$cli" 2>/dev/null
        wait "$cli" 2>/dev/null
        finish_side_task
        return
    fi
    calls="$(< "$F/calls")"

    start="${EPOCHREALTIME/[.,]/}"
    kill "-$signal" -- "-$cli"
    while :; do
        live_in_group "$cli"
        left="$GROUP_LIVE"
        live_in_group "$client"
        left+="$GROUP_LIVE"
        ms=$(((${EPOCHREALTIME/[.,]/} - start) / 1000))
        if [ -z "$left" ] || [ "$ms" -ge 1000 ]; then break; fi
        read -r -t 0.02 -u "$never" _
    done
    jobs -l > "$_TMPROOT/jobs"
    proc_stat "$client"
    client_state="$PROC_STATE"
    proc_stat "$helper"
    helper_state="$PROC_STATE"
    proc_stat "$side_pid"
    printf 'NOTE  %s: after %s ms client %s, helper %s, side task %s\n' \
        "$label" "$ms" "$client_state" "$helper_state" "$PROC_STATE"
    assert_eq "$label: nothing of the CLI and its client is left" "" "$left"
    assert_at_most "$label: ... within half a second" 500 "$ms"
    while read -r _ job ended _; do
        [ "$job" != "$cli" ] || break
        ended=unknown
    done < "$_TMPROOT/jobs"
    # A failed cleanup above leaves processes that end by themselves in 6 s.
    [ -z "$left" ] || kill -KILL "$client" "$helper" "$cli" 2>/dev/null
    wait "$cli" 2>/dev/null || status=$?
    assert_eq "$label: the CLI ended by the signal" "$4 $3" "$ended $status"
    assert_eq "$label: no Docker call followed" "$calls" "$(< "$F/calls")"
    assert_lacks "$label: no list followed" "NAME" "$(< "$_TMPROOT/out")"
    finish_side_task
    assert_eq "$label: a side task in another group survives" alive "$SIDE_TASK"
}

if [ -r /proc/self/stat ]; then
    # Both ends of one pipe: a read from it only ever times out.
    exec {never}<> <(:)
    for interruption in "INT 130 Interrupt" "HUP 129 Hangup" "TERM 143 Terminated"; do
        read -r signal status ended <<< "$interruption"
        reset_fakes
        add 1 boxa-app
        stall_hook ps
        assert_interrupted "interrupt $signal, first listing" "$signal" "$status" "$ended"
    done
    # The update runs in the main shell, not in a command substitution.
    reset_fakes
    add 1 boxa-low running "Up 1 hour" "$HALF_GIB"
    stall_hook update
    assert_interrupted "interrupt INT, limit update" INT 130 Interrupt
    exec {never}<&-
else
    printf 'SKIP  interrupt: this host has no /proc\n'
fi

timeout_called=no
[ ! -e "$_TMPROOT/timeout-called" ] || timeout_called=yes
assert_eq "GNU timeout is not used when it is installed" no "$timeout_called"

printf '\njq-free: %d passed, %d failed. jq-dependent: %d passed, %d failed.\n' \
    "$free_pass" "$free_fail" "$jq_pass" "$jq_fail"
if [ "$fail_count" -gt 0 ]; then
    printf '%d test(s) failed.\n' "$fail_count" >&2
    exit 1
fi
printf 'All tests passed.\n'
