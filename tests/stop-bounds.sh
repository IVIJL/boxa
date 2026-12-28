#!/bin/bash
# Plain-bash assertions for the time limits and uncertain outcomes of
# `boxa stop`. tests/stop-all.sh covers the paths where Docker always answers.
# Usage: bash tests/stop-bounds.sh
#
# Runs without Docker, always the whole docker-run.sh in a copy of the repo. A
# fake `docker` keeps its Containers as files and records every call. The code
# under test sees no other directory in PATH than the one with the fakes, and
# the suite stops before that code when a fake does not work.
#
# Stalls use virtual time: the fake states what a call would cost and a
# stand-in for _boxa::bounded_exec in the copy moves the clock. The cases that
# send signals use a second copy with the real bounded calls and shorter
# limits. They signal only the CLI that they started, in its own process group.
#
# shellcheck disable=SC2016 # The hook bodies are expanded by the fake.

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
_TMPROOT="$(cd "$_TMPROOT" && pwd)" || setup_failed "cannot enter the temp dir"

pass_count=0
fail_count=0

passed() { printf 'PASS  %s\n' "$1"; pass_count=$((pass_count + 1)); }
failed() {
    printf 'FAIL  %s\n      %s: %q\n      %s: %q\n' "$@"
    fail_count=$((fail_count + 1))
}
assert_eq() {
    if [ "$2" = "$3" ]; then passed "$1"; else failed "$1" expected "$2" actual "$3"; fi
}
assert_contains() {
    if [[ "$3" == *"$2"* ]]; then passed "$1"; else failed "$1" missing "$2" in "$3"; fi
}
assert_lacks() {
    if [[ "$3" != *"$2"* ]]; then passed "$1"; else failed "$1" unwanted "$2" in "$3"; fi
}
assert_at_most() {
    if [ "$3" -le "$2" ]; then passed "$1 ($3 <= $2)"; else failed "$1" limit "$2" actual "$3"; fi
}

# --- Fakes -------------------------------------------------------------------

F="$_TMPROOT/fake"
FAKE_BIN="$_TMPROOT/bin"
VIRTUAL="$_TMPROOT/virtual"
REAL="$_TMPROOT/real"
mkdir -p "$F" "$FAKE_BIN" "$_TMPROOT/home" "$_TMPROOT/oom" \
    || setup_failed "cannot create the test directories"

make_fake() {
    {
        printf '%s\n' '#!/bin/bash' \
            'if [ "$*" = boxa-fake-handshake ]; then echo "fake $0"; exit 0; fi'
        cat
    } > "$1" || setup_failed "cannot write $1"
    chmod +x "$1" || setup_failed "cannot make $1 executable"
}

# A Container is the file box/<name> with: id|start time|state|stop timeout.
# A file hook.<command> is sourced before the answer. It may set `cost` (the
# virtual duration in ms), change a Container with `box`, or call `finish`.
# `nth` counts the identity checks of the target by `inspect`.
make_fake "$FAKE_BIN/docker" <<'FAKE'
F="$BOXA_FAKE"
cmd="$1"
line="$*"
printf '%s\n' "${line//$'\n'/ }" >> "$F/calls"
shift
cost=10 nth=0
all='' fmt='' target='' script=''
filters=()

finish() {
    [ -z "${BOXA_FAKE_COST_FILE:-}" ] || printf '%s\n' "$cost" > "$BOXA_FAKE_COST_FILE"
    exit "$1"
}
# box <name> <id> <start time> <state> [stop timeout]
box() {
    printf '%s|%s|%s|%s\n' "$2" "$3" "$4" "${5:-45}" > "$F/box.$1.$$"
    mv "$F/box.$1.$$" "$F/box/$1"
}
# load <name or full ID>
load() {
    local file
    for file in "$F"/box/*; do
        [ -f "$file" ] || continue
        IFS='|' read -r id started state timeout < "$file" || continue
        name="${file##*/}"
        if [ "$name" = "$1" ] || [ "$id" = "$1" ]; then return 0; fi
    done 2>/dev/null
    name='' id='' state=''
    return 1
}
no_such() { echo "Error response from daemon: No such container: $1" >&2; finish 1; }

case "$cmd" in
    ps)
        while [ "$#" -gt 0 ]; do
            case "$1" in
                -a) all=1 ;;
                --filter) filters+=("$2"); shift ;;
                --format) fmt="$2"; shift ;;
            esac
            shift
        done
        ;;
    inspect)
        while [ "$#" -gt 1 ]; do
            case "$1" in -f|--format) fmt="$2"; shift ;; esac
            shift
        done
        target="$1"
        ;;
    exec)
        while [[ "$1" == -* ]]; do
            [ "$1" != -u ] || shift
            shift
        done
        target="$1"
        shift
        script="$*"
        ;;
    volume) target="$2" ;;
    *) target="${*: -1}" ;;
esac
load "$target"
if [ "$cmd" = inspect ] && [[ "$fmt" == *StartedAt* ]]; then
    read -r nth < "$F/nth.$target" 2>/dev/null
    nth=$((nth + 1))
    echo "$nth" > "$F/nth.$target"
fi

[ ! -f "$F/hook.$cmd" ] || . "$F/hook.$cmd"
[ "$cmd" = ps ] || [ "$cmd" = volume ] || load "$target"

case "$cmd" in
    ps)
        for file in "$F"/box/* "$F"/infra/*; do
            [ -f "$file" ] || continue
            name="${file##*/}"
            id="$name" state=running
            [[ "$file" != "$F"/box/* ]] || IFS='|' read -r id _ state _ < "$file"
            case "$state" in running|paused|restarting) ;; *) [ -n "$all" ] || continue ;; esac
            for filter in "${filters[@]}"; do
                case "$filter" in
                    name=*) [[ "$name" =~ ${filter#name=} ]] || continue 2 ;;
                    id=*) [ "$id" = "${filter#id=}" ] || continue 2 ;;
                esac
            done
            row="$fmt" key='{{.Names}}'
            row="${row//"$key"/$name}" key='{{.ID}}'
            printf '%b\n' "${row//"$key"/$id}"
        done
        ;;
    inspect)
        [ -n "$id" ] || no_such "$target"
        case "$fmt" in
            *StartedAt*) echo "$id /$name $started $state $timeout" ;;
            *State.Status*) echo "$state" ;;
            *Config.Env*) echo "BOXA_PROJECT_HOST_PATH=/work/$name" ;;
            *HostConfig.Memory*) cat "$F/memory" ;;
            *.Mounts*) cat "$F/mounts" 2>/dev/null ;;
        esac
        ;;
    exec)
        [ -n "$id" ] || no_such "$target"
        case "$state" in
            running) ;;
            paused) echo "Error response from daemon: Container $id is paused" >&2; finish 1 ;;
            *) echo "Error response from daemon: container $id is not running" >&2; finish 1 ;;
        esac
        case "$script" in
            'test -f '*) [ -f "$F/allow" ] || finish 1 ;;
            *teardown-allow-for-window*) echo "Allow-for window closed" ;;
            *'docker info'*) echo "boxa-stop-grace $(cat "$F/grace" 2>/dev/null || echo 0)" ;;
            'test -x '*) [ ! -f "$F/old" ] || finish 1 ;;
            'bash -s') echo "streamed $(sed -n 2p)" >> "$F/calls"; echo "Stopping Compose project: old" ;;
            */boxa-shutdown-inner) echo "Stopping Compose project: demo" ;;
        esac
        ;;
    stop|rm)
        if [ -f "$F/infra/$target" ]; then
            [ "$cmd" = stop ] || rm "$F/infra/$target"
            finish 0
        fi
        [ -n "$id" ] || no_such "$target"
        if [ "$cmd" = stop ]; then
            box "$name" "$id" "$started" exited "$timeout"
        elif [ "$state" = running ]; then
            echo "Error response from daemon: container is running" >&2
            finish 1
        else
            rm "$F/box/$name"
        fi
        echo "$target"
        ;;
esac
finish 0
FAKE

# A ticket is the file `ticket`. Without one `sudo -v` reads the password from
# the terminal, which only the foreground process group can do.
make_fake "$FAKE_BIN/sudo" <<'FAKE'
echo "sudo $*" >> "$BOXA_FAKE/calls"
[ ! -f "$BOXA_FAKE/ticket" ] || exit 0
[ "$*" = -v ] || exit 1
read -r password < /dev/tty || exit 1
[ "$password" = secret ] || { echo "sudo: 1 incorrect password attempt" >&2; exit 1; }
: > "$BOXA_FAKE/ticket"
FAKE

# `setsid` swallows the detached sweeps of the CLI.
make_fake "$FAKE_BIN/setsid" <<< 'exit 0'
make_fake "$FAKE_BIN/dmesg" <<< 'exit 1'
make_fake "$FAKE_BIN/timeout" <<'FAKE'
echo "timeout $*" >> "$BOXA_FAKE/calls"
exit 1
FAKE

for copy in "$VIRTUAL" "$REAL"; do
    mkdir -p "$copy/scripts" || setup_failed "cannot create $copy"
    cp -R "$REPO_DIR/docker-run.sh" "$REPO_DIR/lib" "$REPO_DIR/config" "$copy/" \
        || setup_failed "cannot copy the code under test"
    cp "$REPO_DIR/scripts/shutdown-inner-containers.sh" "$copy/scripts/" \
        || setup_failed "cannot copy the shutdown helper"
    for script in sweep-oom-events closeout-agent-browser-on-stop deliver-allow-for-notification; do
        make_fake "$copy/scripts/$script.sh" <<FAKE
echo "$script \$*" >> "\$BOXA_FAKE/calls"
[ -z "\${BOXA_FAKE_COST_FILE:-}" ] \\
    || cat "\$BOXA_FAKE/cost.$script" > "\$BOXA_FAKE_COST_FILE" 2>/dev/null \\
    || echo 10 > "\$BOXA_FAKE_COST_FILE"
[ ! -f "\$BOXA_FAKE/hook.$script" ] || . "\$BOXA_FAKE/hook.$script"
FAKE
    done
done

# The stand-in: run the command to its end, take the duration that the fake
# states and act as if the limit had passed when it is longer. Workers share
# the clock, so for parallel ones it adds up.
cat >> "$VIRTUAL/lib/deadline.sh" <<'STUB'

_boxa::bounded_exec() {
    local limit="$1" out='' rc=0 cost=10 cost_file="$BOXA_FAKE/cost.$BASHPID" line clock
    shift
    line="$*"
    printf '%s %s\n' "$limit" "${line//$'\n'/ }" >> "$BOXA_FAKE/bounded"
    if [ -n "${_BOXA_BOUNDED_STREAM:-}" ]; then
        BOXA_FAKE_COST_FILE="$cost_file" command "$@" <"${_BOXA_BOUNDED_STDIN:-/dev/null}" || rc=$?
    else
        out="$(BOXA_FAKE_COST_FILE="$cost_file" command "$@" </dev/null)" || rc=$?
    fi
    read -r cost < "$cost_file"
    rm -f "$cost_file"
    _boxa::deadline_read_clock
    clock="$_BOXA_DEADLINE_CLOCK_MS"
    if [ "$cost" -gt "$limit" ]; then
        clock=$((clock + limit + BOXA_BOUNDED_GRACE_MS)) rc="$BOXA_BOUNDED_TIMED_OUT" out=''
    else
        clock=$((clock + cost))
    fi
    printf '%d.%02d 0.00\n' "$((clock / 1000))" "$((clock % 1000 / 10))" \
        > "$BOXA_FAKE/uptime.$BASHPID"
    mv "$BOXA_FAKE/uptime.$BASHPID" "$BOXA_FAKE/uptime"
    [ -z "$out" ] || printf '%s\n' "$out"
    return "$rc"
}
STUB

# Short limits for the copy that waits for real.
sed -e 's/^\( *BOXA_STOP_CLEANUP_MIN_MS\)=.*/\1=1500/' \
    -e 's/^\( *BOXA_STOP_CLEANUP_MARGIN_MS\)=.*/\1=1000/' \
    "$REPO_DIR/lib/deadline.sh" > "$REAL/lib/deadline.sh"
[ "$(grep -c '^ *BOXA_STOP_CLEANUP_M.*=1[05]00$' "$REAL/lib/deadline.sh")" = 2 ] \
    || setup_failed "cannot shorten the limits of the copy"

printf 'MemTotal:       8388608 kB\n' > "$_TMPROOT/meminfo" \
    || setup_failed "cannot write the memory size"
printf 'memory = 1g\n' > "$_TMPROOT/resources.conf" || setup_failed "cannot write the limits"

ORIGINAL_PATH="$PATH"
REAL_CHMOD="$(type -P chmod)"
SCRIPT_BIN="$(type -P script || true)"
PERL_BIN="$(type -P perl || true)"
SETSID_BIN="$(type -P setsid || true)"
for tool in awk basename bash cat chmod cksum cp cut date dirname env find grep head \
    id ln mkdir mktemp mv readlink realpath rm sed sleep sort stat tail touch tr uname wc; do
    tool_path="$(type -P "$tool")" || setup_failed "$tool is not in PATH"
    ln -s "$tool_path" "$FAKE_BIN/$tool" || setup_failed "cannot link $tool"
done

HOME="$_TMPROOT/home"
cli_env=(env -i PATH="$FAKE_BIN" HOME="$HOME" TMPDIR="$_TMPROOT" BOXA_FAKE="$F"
    SHELL="$FAKE_BIN/bash" TERM=dumb BOXA_PICKER_FZF=0
    BOXA_RESOURCES_CONF="$_TMPROOT/resources.conf"
    BOXA_MEMINFO_FILE="$_TMPROOT/meminfo" BOXA_HTTPS_CONF="$_TMPROOT/https.conf"
    BOXA_DNS_CONF="$_TMPROOT/no-dns.conf" BOXA_OOM_ARCHIVE_DIR="$_TMPROOT/oom"
    BOXA_OOM_NOTIFY_CMD=/bin/false)
virtual_env=("${cli_env[@]}" BOXA_UPTIME_FILE="$F/uptime")

# check_fake <name> <path> <answer to the handshake>
check_fake() {
    if [ ! -x "$2" ] || [ "$3" != "fake $2" ]; then
        setup_failed "$1 is not the working fake (${3:-no answer})"
    fi
}
export PATH="$FAKE_BIN"
hash -r
for fake in docker sudo setsid dmesg timeout; do
    check_fake "$fake" "$FAKE_BIN/$fake" \
        "$("${cli_env[@]}" bash -c '"$1" boxa-fake-handshake' _ "$fake" 2>&1 </dev/null)"
done
for fake in "$VIRTUAL"/scripts/*-*.sh "$REAL"/scripts/*-*.sh; do
    [ "${fake##*/}" != shutdown-inner-containers.sh ] || continue
    check_fake "${fake##*/}" "$fake" "$("$fake" boxa-fake-handshake 2>&1)"
done

# --- Broken setup ------------------------------------------------------------

# This suite runs again with one tool broken and a recording decoy `docker`
# later in PATH. It must stop before the code under test.
assert_setup_stops() {
    local tool="$1" message="$2" dir="$_TMPROOT/setup-$1" out status=0
    mkdir -p "$dir/broken" "$dir/decoy" || setup_failed "cannot create $dir"
    cat > "$dir/broken/$tool"
    printf '#!/bin/bash\necho "$*" >> "%s"\n' "$dir/calls" > "$dir/decoy/docker"
    "$REAL_CHMOD" +x "$dir/broken/$tool" "$dir/decoy/docker"
    "$dir/decoy/docker" control
    assert_eq "broken $tool: the decoy records" control "$(cat "$dir/calls" 2>&1)"
    out="$(STOP_BOUNDS_BROKEN_SETUP=1 PATH="$dir/broken:$dir/decoy:$ORIGINAL_PATH" \
        bash "$SCRIPT_DIR/stop-bounds.sh" 2>&1 </dev/null)" || status=$?
    assert_eq "broken $tool: exit status" 2 "$status"
    assert_contains "broken $tool: message" "SETUP FAILED  $message" "$out"
    assert_lacks "broken $tool: no test case ran" "PASS  " "$out"
    assert_eq "broken $tool: no call reached a docker" control "$(< "$dir/calls")"
}
if [ -z "${STOP_BOUNDS_BROKEN_SETUP:-}" ]; then
    # chmod reports success and changes nothing: only the handshake sees it.
    assert_setup_stops chmod "docker is not the working fake" <<< '#!/bin/bash'
    assert_setup_stops ln "cannot link " <<< $'#!/bin/bash\nexit 1'
fi

# --- Running a case ----------------------------------------------------------

STARTED=2026-12-28T10:00:00.1Z
LATER=2026-12-28T11:11:11.1Z
container_id() { printf '%012d%052d' "$1" 0; }
# shellcheck disable=SC2034 # Used in hooks.
ID1="$(container_id 1)" ID2="$(container_id 2)" ID3="$(container_id 3)" ID9="$(container_id 9)"

# add <number> <name> [state] [stop timeout]
add() {
    printf '%s|%s|%s|%s\n' "$(container_id "$1")" "$STARTED" "${3:-running}" "${4:-45}" \
        > "$F/box/$2"
}
hook() { cat > "$F/hook.$1"; }

# reset_case [infra]: one running boxa-app, and Traefik and DNS on request.
reset_case() {
    rm -rf "${F:?}" "${HOME:?}/.config" "${HOME:?}/.local/state/boxa/agent-browser"
    mkdir -p "$F/box" "$F/infra" "$HOME/.config/boxa/traefik/dynamic" "$HOME/.config/boxa/certs"
    printf '1000.00 0.00\n' > "$F/uptime"
    printf '1073741824 1073741824\n' > "$F/memory"
    : > "$F/calls"
    : > "$F/bounded"
    ROUTE="$HOME/.config/boxa/traefik/dynamic/boxa-app-3000.yml"
    CERT="$HOME/.config/boxa/certs/app.pem"
    : > "$ROUTE"
    : > "$CERT"
    if [ "${1:-}" = infra ]; then touch "$F/infra/boxa_traefik" "$F/infra/boxa_dns"; fi
    add 1 boxa-app
}

# Sets OUT, ERR, RC, CALLS and ELAPSED (virtual ms).
run_stop() {
    local seconds
    RC=0
    "${virtual_env[@]}" bash "$VIRTUAL/docker-run.sh" stop "$@" \
        > "$_TMPROOT/out" 2> "$_TMPROOT/err" </dev/null || RC=$?
    OUT="$(< "$_TMPROOT/out")"
    ERR="$(< "$_TMPROOT/err")"
    CALLS="$(< "$F/calls")"
    read -r seconds _ < "$F/uptime"
    ELAPSED=$((10#${seconds%.*} * 1000 + 10#${seconds#*.} * 10 - 1000000))
}

# The calls that change something, short: helper, stop, rm, volume and update.
# Every sudo call is listed too.
# A full ID becomes #<number>, so a call by name stays visible.
actions() {
    sed -n -e '/ test -x /d' -e 's/^exec .* \([^ ]*\) .*\/boxa-shutdown-inner$/helper \1/' \
        -e 's/^exec -i .* \([^ ]*\) bash -s$/streamed-helper \1/' \
        -e 's/^volume rm /volume /' \
        -e 's/0*\([1-9]\)0\{52\}/#\1/' \
        -e '/^\(helper\|streamed-helper\|stop\|rm\|volume\|update\|sudo\) /p' <<< "$CALLS" \
        | tr '\n' ';' | sed 's/;$//;s/;/; /g'
}
data_state() {
    local state=''
    [ -f "$ROUTE" ] && state+=route
    [ -f "$CERT" ] && state+=cert
    echo "${state:-deleted}"
}
# limit_of <pattern>: the limits that the matching bounded calls got.
limit_of() { grep -e "$1" "$F/bounded" | cut -d' ' -f1 | sort -u | tr '\n' ' ' | sed 's/ $//'; }
cleanup_call=' -u node [0-9]* /usr/local/bin/boxa-shutdown-inner$'
count() { grep -c -e "$1" <<< "$2" || true; }

check_command() { printf "docker inspect -f '{{.State.Status}}' %s" "$1"; }

# assert_unknown <label> <reason> <actions> [--clean]
# Every unknown outcome: exit 1, no success line, the reason, a check by full
# ID, the rerun and, with --clean, that no data is deleted.
assert_unknown() {
    assert_eq "$1: exit status" 1 "$RC"
    assert_contains "$1: the reason" "UNKNOWN: $2" "$ERR"
    assert_contains "$1: a check by the full ID" "  Check: $(check_command "$ID1")" "$ERR"
    assert_contains "$1: the rerun" "  Then run again: boxa stop app" "$ERR"
    assert_lacks "$1: no success is claimed" "Stopped" "$OUT"
    assert_eq "$1: what Docker was told to do" "$3" "$(actions)"
    if [ "${4:-}" = --clean ]; then
        assert_contains "$1: kept data is named" "No data of the Project app was deleted." "$ERR"
        assert_eq "$1: files of the Project stay" routecert "$(data_state)"
    fi
}

# --- Cases -------------------------------------------------------------------

volumes="volume boxa-app-history; volume boxa-app-docker; volume boxa-app-gh; volume boxa-app-glab; volume boxa-app-jobs; volume boxa-app-t3"
healthy_out="Stopping Compose project: demo
Stopping container boxa-app...
Stopped:boxa-app"

reset_case infra
run_stop app
assert_eq "healthy: output as before" "$healthy_out
Stopped: boxa_traefik (no remaining containers)
Stopped: boxa_dns (no remaining containers)" "$OUT"
assert_eq "healthy: no notes" "" "$ERR"
assert_eq "healthy: exit status" 0 "$RC"
assert_eq "healthy: every action takes the full ID" \
    "helper #1; stop #1; rm #1; stop boxa_traefik; rm boxa_traefik; stop boxa_dns; rm boxa_dns" "$(actions)"
assert_eq "healthy: only the first listing and the identity checks ask by name" "" \
    "$(grep boxa-app <<< "$CALLS" | grep -v '^ps -a .*name=^boxa-app\$\|^inspect --type container .* boxa-app$\|^closeout-agent-browser' || true)"
assert_eq "limits: ps" 3000 "$(limit_of ' docker ps ')"
assert_eq "limits: inspect" 3000 "$(limit_of ' docker inspect ')"
assert_eq "limits: short probes" 2000 "$(limit_of ' test -[fx] ')"
assert_eq "limits: inner Docker check" 10000 "$(limit_of 'docker info')"
assert_eq "limits: Agent-browser closeout" 20000 "$(limit_of closeout-agent-browser)"
assert_eq "limits: inner cleanup" 120000 "$(limit_of "$cleanup_call")"
assert_eq "limits: outer stop is the stop timeout and 15 s" 60000 "$(limit_of "docker stop $ID1")"
assert_eq "limits: OOM sweep" 10000 "$(limit_of sweep-oom)"
assert_eq "limits: removal" 10000 "$(limit_of 'docker rm ')"
assert_eq "limits: idle Traefik and DNS" 25000 "$(limit_of 'docker stop boxa_')"
assert_eq "limits: no Docker call escapes them" "$(count '^\(ps\|inspect\|exec\|stop\|rm\) ' "$CALLS")" \
    "$(count ' docker ' "$(< "$F/bounded")")"

reset_case
add 1 boxa-app running '<nil>'
run_stop app
assert_eq "limits: a Container without a stop timeout has Docker's 10 s" 25000 \
    "$(limit_of "docker stop $ID1")"

reset_case
run_stop --clean app
assert_eq "clean: exit status" 0 "$RC"
assert_eq "clean: actions" "helper #1; stop #1; rm #1; $volumes" "$(actions)"
assert_contains "clean: success is reported" "Stopped + data removed:boxa-app" "$OUT"
assert_eq "clean: files are deleted" deleted "$(data_state)"
assert_eq "limits: volumes" 10000 "$(limit_of 'docker volume rm')"

reset_case
touch "$F/old"
run_stop app
assert_eq "older Container: the helper of the checkout is streamed" \
    "streamed-helper #1; stop #1; rm #1" "$(actions)"
assert_contains "older Container: over stdin" \
    "streamed $(sed -n 2p "$REPO_DIR/scripts/shutdown-inner-containers.sh")" "$CALLS"
assert_eq "older Container: output" "Using current shutdown helper for older Container: boxa-app
Stopping Compose project: old
Stopping container boxa-app...
Stopped:boxa-app" "$OUT"

for state in exited created dead; do
    reset_case
    add 1 boxa-app "$state"
    run_stop app
    assert_eq "$state at the start: removed without an inner cleanup" \
        "0 stop #1; rm #1" "$RC $(actions)"
    assert_eq "$state at the start: no error" "" "$ERR"
done

reset_case
hook exec <<'EOT'
if [[ "$script" == */boxa-shutdown-inner && "$script" != test* ]]; then
    echo "ERROR: inner Docker containers remain after shutdown: abc" >&2
    finish 1
fi
EOT
run_stop --clean app
assert_eq "failed inner cleanup: stop, removal and deletion go on" \
    "1 helper #1; stop #1; rm #1; $volumes" "$RC $(actions)"
assert_eq "failed inner cleanup: messages as before" \
    "ERROR: inner Docker containers remain after shutdown: abc
ERROR: inner Docker cleanup failed for boxa-app; continuing with outer Container shutdown.
ERROR: boxa-app had shutdown or inner cleanup errors." "$ERR"

reset_case
add 1 boxa-app paused
run_stop app
assert_eq "paused: stopped and removed with an error" "1 stop #1; rm #1" "$RC $(actions)"
assert_contains "paused: it is named" \
    "boxa-app is paused: its Inner containers are frozen and could not be shut down cleanly." "$ERR"
assert_contains "paused: the error stays" "inner Docker cleanup failed for boxa-app;" "$ERR"

reset_case
run_stop nosuch
assert_eq "missing at the start: exit status and no action" "1 " "$RC $(actions)"
assert_contains "missing at the start: message" "ERROR: There is no Container boxa-nosuch. Nothing was stopped." "$ERR"
run_stop nosuch --clean
assert_eq "missing at the start, clean: exit status and no action" "1 " "$RC $(actions)"
assert_contains "missing at the start, clean: the others are listed" "Existing Containers:
  boxa-app" "$ERR"

# --- Gone, replaced and started again ----------------------------------------

gone="rm -f \"\$F/box/boxa-app\""
reset_case
hook exec <<EOT
if [[ "\$script" == *'docker info'* ]]; then $gone; fi
EOT
run_stop app
assert_eq "gone before the inner cleanup: nothing more is done" "0 " "$RC $(actions)"
assert_eq "gone before the inner cleanup: only the note" \
    "Note: Container boxa-app is already gone, nothing more was done for it." "$ERR"
assert_lacks "gone before the inner cleanup: no success line" "Stopped" "$OUT"

reset_case
hook exec <<EOT
if [[ "\$script" == */boxa-shutdown-inner && "\$script" != test* ]]; then $gone; finish 137; fi
EOT
run_stop app --clean
assert_eq "gone during the cleanup, clean: no data is deleted" "1 helper #1" "$RC $(actions)"
assert_contains "gone during the cleanup, clean: the way to delete it" \
    "No data of the Project app was deleted. To delete it: boxa remove app" "$ERR"
assert_eq "gone during the cleanup, clean: files stay" routecert "$(data_state)"

reset_case
hook inspect <<EOT
if [ "\$nth" -eq 1 ]; then $gone; fi
EOT
run_stop app
assert_eq "gone between listing and inspect: note and no action" "0 " "$RC $(actions)"

# change_at <replaced|restarted> <stage>: hook code for each recheck.
change_at() {
    local change="box boxa-app $ID9 $STARTED running"
    [ "$1" = replaced ] || change="box boxa-app $ID1 $LATER running"
    case "$2" in
        cleanup) hook exec <<< "[[ \"\$script\" != 'test -x '* ]] || $change" ;;
        stop) hook exec <<< "if [[ \"\$script\" == */boxa-shutdown-inner && \"\$script\" != test* ]]; then $change; finish 0; fi" ;;
        removal) hook stop <<< "if [ \"\$target\" = $ID1 ]; then $change; finish 0; fi" ;;
        data) hook rm <<< "if [ \"\$target\" = $ID1 ]; then $change; finish 0; fi" ;;
    esac
}
for change in replaced restarted; do
    message="ERROR: boxa-app was replaced by another Container meanwhile. The other Container was left alone."
    [ "$change" = replaced ] || message="ERROR: boxa-app was started again meanwhile. It was left alone."
    while read -r stage done_before; do
        reset_case
        change_at "$change" "$stage"
        run_stop --clean app
        assert_eq "$change before the $stage: exit status" 1 "$RC"
        assert_eq "$change before the $stage: nothing after it" "$done_before" "$(actions)"
        assert_contains "$change before the $stage: own error" "$message" "$ERR"
        assert_contains "$change before the $stage: kept data is named" \
            "No data of the Project app was deleted." "$ERR"
        assert_eq "$change before the $stage: files stay" routecert "$(data_state)"
        assert_lacks "$change before the $stage: no success line" "Stopped" "$OUT"
    done <<'EOT'
cleanup
stop helper #1
removal helper #1; stop #1
data helper #1; stop #1; rm #1
EOT
done

# --- No answer in time -------------------------------------------------------

reset_case
hook exec <<< 'cost=900000'
run_stop --clean app
assert_unknown "frozen Container" "boxa-app did not answer within 10 s about its inner Docker." "" --clean
assert_contains "frozen Container: what was not done" \
    "The inner cleanup was not started. The Container was not stopped or removed." "$ERR"
assert_contains "frozen Container: the Allow-for check is named" "open Allow-for window" "$ERR"

reset_case
hook exec <<< "[[ \"\$script\" != 'test -x '* ]] || cost=900000"
run_stop app
assert_unknown "helper check without an answer" \
    "boxa-app did not answer within 2 s about its shutdown helper." ""

for mode in "" --clean; do
    reset_case infra
    hook exec <<< '[[ "$script" == test* || "$script" != */boxa-shutdown-inner ]] || cost=900000'
    # shellcheck disable=SC2086 # An empty mode is no argument.
    run_stop app $mode
    assert_unknown "inner cleanup without an end${mode:+, clean}" \
        "The inner cleanup of boxa-app did not finish within 120 s. It may still run inside the Container." \
        "helper #1" "$mode"
    assert_contains "inner cleanup without an end${mode:+, clean}: progress stays visible" \
        "Stopping Compose project: demo" "$OUT"
    assert_lacks "inner cleanup without an end${mode:+, clean}: it is not called failed" "failed" "$ERR"
done
assert_contains "inner cleanup without an end, clean: the rerun deletes too" "boxa stop app --clean" "$ERR"

reset_case
touch "$F/old"
hook exec <<< '[ "$script" != "bash -s" ] || cost=900000'
run_stop app
assert_unknown "streamed cleanup without an end" "The inner cleanup of boxa-app did not finish" "streamed-helper #1"

reset_case
hook stop <<< 'cost=900000'
run_stop app
assert_eq "outer stop without an answer but ended: removal goes on" \
    "0 helper #1; stop #1; rm #1" "$RC $(actions)"
assert_eq "outer stop without an answer but ended: one question by ID" 1 \
    "$(count "^inspect .* $ID1$" "$(grep StartedAt <<< "$CALLS")")"
assert_eq "outer stop without an answer but ended: output" "$healthy_out" "$OUT"

still_running='cost=900000; finish 0'
reset_case
hook stop <<< "$still_running"
run_stop app --clean
assert_unknown "outer stop without an answer" \
    "Docker did not confirm within 60 s that boxa-app stopped. Its state is still running. It may still stop later." \
    "helper #1; stop #1" --clean

reset_case
hook stop <<< "$still_running"
hook inspect <<< '[ "$target" != "$id" ] || [[ "$fmt" != *StartedAt* ]] || cost=900000'
run_stop app
assert_unknown "outer stop and its check without an answer" \
    "Docker did not confirm within 60 s that boxa-app stopped. It may still stop later." "helper #1; stop #1"

reset_case
hook stop <<< "box boxa-app $ID1 $LATER running; cost=900000; finish 0"
run_stop app
assert_eq "outer stop without an answer and started again: left alone" \
    "1 helper #1; stop #1" "$RC $(actions)"
assert_contains "outer stop without an answer and started again: own error" "was started again meanwhile" "$ERR"

reset_case
hook rm <<< 'cost=900000; finish 0'
run_stop --clean app
assert_unknown "removal without an answer" \
    "Docker did not confirm the removal of boxa-app within 10 s. It may still be removed later." \
    "helper #1; stop #1; rm #1" --clean

reset_case
echo 900000 > "$F/cost.sweep-oom-events"
# The sweep in front of a limit update is another one, no update is due here.
run_stop --clean app
assert_unknown "OOM sweep without an end" \
    "The archiving of OOM events before the removal of boxa-app did not finish within 10 s." \
    "helper #1; stop #1" --clean

# The identity checks: 2 before the cleanup, 3 the stop, 4 the removal, 5 the data.
while read -r nth reason done_before; do
    reset_case
    hook inspect <<< "[ \"\$nth\" != $nth ] || cost=900000"
    run_stop --clean app
    assert_unknown "identity check before the $reason without an answer" \
        "Docker did not answer in time whether" "$done_before" --clean
    # An answer with an error does not block.
    reset_case
    hook inspect <<< "[ \"\$nth\" != $nth ] || finish 1"
    run_stop --clean app
    assert_eq "identity check before the $reason with an error: as before" \
        "0 helper #1; stop #1; rm #1; $volumes" "$RC $(actions)"
done <<'EOT'
2 cleanup
3 stop helper #1
4 removal helper #1; stop #1
5 deletion helper #1; stop #1; rm #1
EOT

reset_case
hook volume <<< '[[ "$line" != *-gh ]] || cost=900000'
run_stop --clean app
assert_eq "volume without an answer: the others are still deleted" \
    "1 helper #1; stop #1; rm #1; $volumes" "$RC $(actions)"
assert_contains "volume without an answer: it is named" "they may still be deleted later: boxa-app-gh" \
    "${ERR/They/they}"
assert_contains "volume without an answer: the check" "docker volume ls --filter name=boxa-app-" "$ERR"
assert_lacks "volume without an answer: no success is claimed" "data removed" "$OUT"

reset_case
touch "$F/allow"
echo 900000 > "$F/cost.closeout-agent-browser-on-stop"
hook exec <<< '[[ "$script" != *teardown-allow-for* ]] || cost=900000'
run_stop app
assert_eq "best-effort closeouts without an end do not decide" "0 helper #1; stop #1; rm #1" "$RC $(actions)"
assert_contains "Allow-for teardown without an end is named" \
    "closing the Allow-for window of boxa-app did not finish within 15 s" "$ERR"
assert_contains "Agent-browser closeout without an end is named" \
    "closing the Agent-browser session of boxa-app did not finish within 20 s" "$ERR"

# --- The engine gives no answer ----------------------------------------------

while IFS='|' read -r label args text; do
    reset_case
    # The first listing here is the one of the Memory limit sweep.
    hook ps <<< '[ -z "$all" ] || cost=900000'
    # shellcheck disable=SC2086 # Several arguments or none.
    run_stop $args
    assert_eq "silent engine, $label: exit status and no action" "1 " "$RC $(actions)"
    assert_eq "silent engine, $label: the only message" "Docker did not answer in time. $text" "$ERR"
    assert_eq "silent engine, $label: no output" "" "$OUT"
done <<'EOT'
named|app|Nothing was stopped.
named clean|app --clean|Nothing was stopped or deleted.
all|--all|Nothing was stopped.
picker|  |Nothing was stopped.
EOT

reset_case
hook inspect <<< '[ "$nth" != 1 ] || cost=900000'
run_stop app --clean
assert_eq "silent first inspect: exit status and no action" "1 " "$RC $(actions)"
assert_eq "silent first inspect: message" \
    "Docker did not answer in time about boxa-app. Nothing of it was stopped or deleted." "$ERR"

# Docker answers with an error: as before there is no identity to compare.
reset_case
hook inspect <<< 'finish 1'
run_stop app
assert_eq "inspect fails: the stop goes on by name as before" \
    "0 helper boxa-app; stop boxa-app; rm boxa-app" "$RC $(actions)"

reset_case infra
hook ps <<< '[ -n "$all" ] || [ ! -s "$F/box.gone" ] || cost=900000'
hook rm <<< 'echo 1 > "$F/box.gone"'
run_stop app
assert_eq "idle check without an answer: Traefik and DNS stay" "helper #1; stop #1; rm #1" "$(actions)"
assert_contains "idle check without an answer: Traefik is named" \
    "Docker did not answer in time which Containers still run. boxa_traefik was left as it is." "$ERR"
assert_contains "idle check without an answer: DNS is named" "boxa_dns was left as it is." "$ERR"
assert_contains "idle check without an answer: the Project is stopped" "Stopped:boxa-app" "$OUT"
assert_eq "idle check without an answer: exit status" 1 "$RC"

reset_case infra
hook ps <<< '[ -n "$all" ] || [ ! -s "$F/box.gone" ] || finish 1'
hook rm <<< 'echo 1 > "$F/box.gone"'
run_stop app
assert_eq "idle check with an error: Traefik and DNS stay" "1 helper #1; stop #1; rm #1" "$RC $(actions)"

reset_case infra
hook stop <<< '[ "$target" != boxa_traefik ] || { cost=900000; finish 0; }'
run_stop app
assert_eq "Traefik without an answer: it is not removed, DNS has its turn" \
    "1 helper #1; stop #1; rm #1; stop boxa_traefik; stop boxa_dns; rm boxa_dns" "$RC $(actions)"
assert_contains "Traefik without an answer: it is named" \
    "Docker did not confirm within 25 s that boxa_traefik stopped." "$ERR"

# --- Several Containers ------------------------------------------------------

three() {
    reset_case infra
    add 2 boxa-beta
    add 3 boxa-gamma
}
sorted_actions() { actions | sed 's/; /\n/g' | sort | tr '\n' ';' | sed 's/;$//;s/;/; /g'; }

three
run_stop --all
assert_eq "all: exit status and no notes" "0 " "$RC $ERR"
assert_eq "all: the end of the output as before" \
    "Stopping containers (using configured stop timeout)...
Stopped:boxa-app
Stopped:boxa-beta
Stopped:boxa-gamma
Stopped: boxa_traefik (no remaining containers)
Stopped: boxa_dns (no remaining containers)" "$(grep -v Compose <<< "$OUT")"
order="$(actions | sed 's/#[1-3]//g')"
assert_eq "all: every cleanup before the first stop, every stop before the first removal" \
    "helper ; helper ; helper ; stop ; stop ; stop ; rm ; rm ; rm ; stop boxa_traefik; rm boxa_traefik; stop boxa_dns; rm boxa_dns" "$order"

while IFS='~' read -r label hook_name code expected reason; do
    three
    hook "$hook_name" <<< "$code"
    run_stop --all --reason presleep
    assert_eq "one of three, $label: exit status" 1 "$RC"
    assert_eq "one of three, $label: actions" "$expected" "$(sorted_actions)"
    assert_contains "one of three, $label: it is named" "$reason" "$ERR"
    assert_eq "one of three, $label: the others are reported" "Stopped:boxa-app
Stopped:boxa-gamma" "$(grep '^Stopped:' <<< "$OUT")"
    assert_contains "one of three, $label: the notification does not claim success" \
        "Boxes app, beta, gamma processed; shutdown or inner cleanup was incomplete" "$CALLS"
done <<EOT
frozen~exec~[ "\$name" != boxa-beta ] || cost=900000~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~boxa-beta did not answer within 10 s
silent inspect~inspect~[ "\$name:\$nth" != boxa-beta:1 ] || cost=900000~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~Docker did not answer in time about boxa-beta. Nothing of it was stopped.
silent stop~stop~[ "\$name" != boxa-beta ] || { $still_running; }~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #2; stop #3~Docker did not confirm within 60 s that boxa-beta stopped.
replaced~stop~[ "\$name" != boxa-beta ] || box boxa-beta $ID9 $STARTED running~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #2; stop #3~boxa-beta was replaced by another Container meanwhile.
EOT

three
hook rm <<< '[ "$name" != boxa-app ] || { cost=900000; finish 0; }'
run_stop --all
assert_eq "one of three, silent removal: the later ones are removed" "1 2" \
    "$RC $(count '^Stopped:boxa-' "$OUT")"

three
hook exec <<< '[ "$name" != boxa-beta ] || rm -f "$F/box/boxa-beta"'
run_stop --all
assert_eq "one of three gone: a note and no failure" \
    "0 Note: Container boxa-beta is already gone, nothing more was done for it." "$RC $ERR"

three
echo 900000 > "$F/cost.deliver-allow-for-notification"
run_stop --all --reason presleep
assert_eq "notification without an end: named, no failure" \
    "0 NOTE: the Closeout notification was not confirmed in time." "$RC $ERR"

# --- Configured grace and the wait of T3 Lab ---------------------------------

lab_wait_s="$(sed -n '/^def stop_box/,/^def /s/.*timeout=\([0-9]*\)).*/\1/p' "$REPO_DIR/scripts/t3-host-lab/controls.py")"
assert_eq "the known caller still waits 480 s" 480 "$lab_wait_s"

reset_case
echo 500 > "$F/grace"
run_stop app
assert_eq "long grace: the cleanup has the grace and 60 s" 560000 \
    "$(limit_of "$cleanup_call")"
note="$(grep '^NOTE: stopping' <<< "$ERR")"
worst=0
[[ ! "$note" =~ up\ to\ ([0-9]+)\ s ]] || worst="${BASH_REMATCH[1]}"
assert_contains "long grace: the wait of T3 Lab is named" "T3 Lab waits 480 s for boxa stop. Nothing is cut short." "$note"
assert_contains "long grace: the grace is named" "alone is 500 s" "$note"
# 560 s for the cleanup, 60 s for the stop, 10 s each for the OOM sweep and the
# removal, 70 s for Traefik and DNS, 36 s for twelve queries, 4 s of graces for
# eight calls, 6 s for those of the queries and the start.
assert_eq "long grace: the worst case adds up every later limit" 757 "$worst"
assert_eq "long grace: the stop goes on" "0 helper #1; stop #1; rm #1" "$RC $(actions)"

reset_case
echo 500 > "$F/grace"
hook exec <<< '[[ "$script" == test* || "$script" != */boxa-shutdown-inner ]] || { cat "$F/../err" > "$F/err-at-cleanup"; cost=500000; }'
run_stop app
assert_contains "long grace: the note comes before the cleanup" "T3 Lab waits" "$(< "$F/err-at-cleanup")"
assert_eq "long grace: a cleanup that takes 500 s is not cut" "0 helper #1; stop #1; rm #1" "$RC $(actions)"

reset_case
echo 90 > "$F/grace"
run_stop app
assert_eq "short grace: grace and 60 s without a note" "150000 " \
    "$(limit_of "$cleanup_call") $ERR"

# The real check, as the CLI sends it, against an inner fake docker.
if [ -n "$PERL_BIN" ]; then
    reset_case
    mkdir -p "$F/inner/run" || setup_failed "cannot create the inner directory"
    "$PERL_BIN" -MSocket -e 'socket(S, PF_UNIX, SOCK_STREAM, 0) && bind(S, sockaddr_un($ARGV[0])) or die' \
        "$F/inner/run/docker.sock" || setup_failed "cannot create a socket"
    ln -s "$(type -P bash)" "$F/inner/bash"
    cat > "$F/inner/docker" <<'EOT'
#!/bin/bash
case "$1" in
    info) exit 0 ;;
    ps) echo a; echo b; echo c; echo d; echo e; echo f ;;
    inspect) [ "${*: -6}" = "a b c d e f" ] || exit 1
        printf '%s\n' '100|web' '70|web' '<nil>|db' '90|' '<no value>|<no value>' '75|' ;;
esac
EOT
    chmod +x "$F/inner/docker"
    hook exec <<'EOT'
if [[ "$script" == *'docker info'* ]]; then
    PATH="$F/inner" XDG_RUNTIME_DIR="$F/inner/run" "$@"
    finish "$?"
fi
EOT
    run_stop app
    # web 170, db 10, unmanaged 90 + 10 + 75 = 175.
    assert_eq "configured grace: the largest sum of one group and 60 s" 235000 \
        "$(limit_of "$cleanup_call")"
    assert_eq "configured grace: the check prints nothing" "$healthy_out" "$OUT"
else
    printf 'SKIP  configured grace: this host has no perl\n'
fi

# --- Work before the command -------------------------------------------------

reset_case
printf '536870912 536870912\n' > "$F/memory"
run_stop app
assert_contains "limits before the stop: a normal update still runs" \
    "update --memory 1073741824 --memory-swap 1073741824 $ID1" "$CALLS"
assert_eq "limits before the stop: its notice comes first" \
    "Memory limits updated for boxa-app: memory 512m -> 1g; memory+swap 512m -> 1g." "${OUT%%$'\n'*}"

reset_case
for number in 2 3 4 5 6 7 8; do add "$number" "boxa-p$number"; done
hook inspect <<< '[[ "$fmt" != *Config.Env* ]] || cost=2000'
run_stop app
assert_contains "limits before the stop: what did not fit is named" \
    "Memory limits were not checked or updated in the 10 s before the stop, the next boxa command tries again: " "$ERR"
assert_eq "limits before the stop: this does not change the exit status" 0 "$RC"
assert_at_most "limits before the stop: they keep their share" 11000 "$ELAPSED"

reset_case
hook ps <<< '[ -n "$all" ] || cost=900000'
run_stop app
assert_contains "limits before the stop: a silent listing is named" \
    "Memory limits were not checked, Docker did not answer in time." "$ERR"
assert_contains "limits before the stop: the stop goes on" "Stopped:boxa-app" "$OUT"

reset_case
hook inspect <<< '[[ "$fmt" != *HostConfig.Memory* ]] || finish 1'
run_stop app
assert_eq "limits before the stop: a failed check stays silent as before" "0 " "$RC $ERR"

reset_case
echo legacy.example > "$HOME/.config/boxa/allowed-domains.conf"
echo /etc/boxa-shared/allowed-domains.conf > "$F/mounts"
run_stop app
assert_contains "shared config: the one-time check still runs" "    - boxa-app" "$OUT"
reset_case
echo '*' > "$HOME/.config/boxa/shared-config-check.pending"
run_stop app
assert_eq "shared config: an old open check is left to boxa ls as before" "0 0" \
    "$RC $(count '\.Mounts' "$CALLS")"
reset_case
echo legacy.example > "$HOME/.config/boxa/allowed-domains.conf"
hook inspect <<< '[[ "$fmt" != *.Mounts* ]] || cost=900000'
run_stop app
assert_contains "shared config: a check without an answer is named" "old file mounts: boxa-app" "$ERR"
assert_eq "shared config: ... and does not change the exit status" 0 "$RC"

# --- The picker on a real terminal -------------------------------------------

# run_on_terminal <keys> [args...]: like run_stop, on a pty of its own.
run_on_terminal() {
    local keys="$1" command
    shift
    printf -v command '%q ' bash "$VIRTUAL/docker-run.sh" stop "$@"
    rm -f "$_TMPROOT/rc"
    # script(1) does not pass on every exit status. The writer stays until the
    # end, because the end of its output would be typed too.
    "${virtual_env[@]}" "$SCRIPT_BIN" -qc "$command; echo \$? > $_TMPROOT/rc" /dev/null \
        < <(
            printf '%b' "$keys"
            for _ in {1..200}; do
                [ ! -s "$_TMPROOT/rc" ] || break
                sleep 0.1
            done
        ) > "$_TMPROOT/out" 2>&1
    RC="$(cat "$_TMPROOT/rc" 2>&1)"
    OUT="$(tr -d '\r' < "$_TMPROOT/out")"
    CALLS="$(< "$F/calls")"
}
if [ -n "$SCRIPT_BIN" ]; then
    reset_case
    add 2 boxa-beta
    run_on_terminal '2\n'
    assert_eq "picker: only the chosen one is stopped" "0 helper #2; stop #2; rm #2" "$RC $(actions)"
    assert_contains "picker: it was asked" "a) * Stop all" "$OUT"
    assert_contains "picker: result" "Stopped: boxa-beta" "$OUT"

    reset_case
    add 2 boxa-beta
    run_on_terminal 'a\n'
    assert_eq "picker, all: both are stopped" "0 helper #1; helper #2; rm #1; rm #2; stop #1; stop #2" \
        "$RC $(sorted_actions)"

    reset_case
    add 2 boxa-beta
    hook exec <<< '[ "$name" != boxa-app ] || cost=900000'
    run_on_terminal 'a\n'
    assert_eq "picker, all with a frozen one: the other is stopped" "1 helper #2; rm #2; stop #2" \
        "$RC $(sorted_actions)"
    assert_contains "picker, all with a frozen one: it is named" "UNKNOWN: boxa-app did not answer" "$OUT"
    assert_lacks "picker, all with a frozen one: no success for it" "Stopped:boxa-app" "$OUT"

    reset_case
    run_on_terminal '1\napp\n' --clean
    assert_eq "picker, clean: the typed name deletes" "0 helper #1; stop #1; rm #1; $volumes" "$RC $(actions)"

    reset_case
    hook rm <<< 'cost=900000; finish 0'
    run_on_terminal '1\napp\n' --clean
    assert_eq "picker, clean with a silent removal: no data is deleted" "1 helper #1; stop #1; rm #1" "$RC $(actions)"
    assert_contains "picker, clean with a silent removal: it says so" "No data of the Project app was deleted." "$OUT"

    reset_case
    run_on_terminal 'q\n' nosuch
    assert_eq "picker: a cancel stops nothing" "1 " "$RC $(actions)"

    reset_case
    hook ps <<< '[ -z "$all" ] || cost=900000'
    run_on_terminal '1\n'
    assert_eq "picker with a silent engine: no action" "1 " "$RC $(actions)"
    assert_lacks "picker with a silent engine: it does not open" "q) Cancel" "$OUT"
    run_on_terminal '1\n' app
    assert_eq "named on a terminal with a silent engine: no picker" "1 0" "$RC $(count 'q) Cancel' "$OUT")"

    # --- The sudo password for the Agent-browser closeout ---

    # session <container>: state of a live Agent-browser session.
    session() {
        mkdir -p "$HOME/.local/state/boxa/agent-browser/sessions"
        echo '{}' > "$HOME/.local/state/boxa/agent-browser/sessions/$1.json"
    }
    sudo_line="Closing the Agent-browser session needs sudo, you may be asked for your password."
    stopped="helper #1; stop #1; rm #1"
    asked="sudo -n true; sudo -v"

    reset_case
    session boxa-app
    run_on_terminal 'secret\n' app
    assert_eq "sudo: asked once, before the first action" "0 $asked; $stopped" "$RC $(actions)"
    assert_eq "sudo: one line says why" 1 "$(count "^$sudo_line\$" "$OUT")"
    assert_eq "sudo: the password was read, the closeout has a ticket" yes \
        "$([ ! -f "$F/ticket" ] || echo yes)"
    assert_eq "sudo: asked before the closeout" "sudo -v
closeout-agent-browser-on-stop boxa-app" "$(grep '^sudo -v\|^closeout-agent' <<< "$CALLS")"

    reset_case
    session boxa-app
    run_on_terminal 'wrong\n' app
    assert_eq "sudo refused: the stop goes on" "0 $asked; $stopped" "$RC $(actions)"
    assert_contains "sudo refused: the closeout is still tried" "closeout-agent-browser-on-stop boxa-app" "$CALLS"

    reset_case
    session boxa-app
    : > "$F/ticket"
    run_on_terminal '' app
    assert_eq "sudo with a ticket: not asked" "0 sudo -n true; $stopped" "$RC $(actions)"
    assert_lacks "sudo with a ticket: no line" "$sudo_line" "$OUT"

    reset_case
    run_on_terminal '' app
    assert_eq "sudo without a session: not called" "0 $stopped" "$RC $(actions)"

    reset_case
    session boxa-beta
    run_on_terminal '' app
    assert_eq "sudo with a session of another Container: not called" "0 $stopped" "$RC $(actions)"

    reset_case
    session boxa-app
    mv "$FAKE_BIN/sudo" "$_TMPROOT/sudo.off"
    run_on_terminal '' app
    mv "$_TMPROOT/sudo.off" "$FAKE_BIN/sudo"
    assert_eq "host without sudo: the stop goes on, no line" "0 $stopped 0" \
        "$RC $(actions) $(count "$sudo_line" "$OUT")"

    reset_case
    session boxa-app
    mv "$FAKE_BIN/uname" "$_TMPROOT/uname.off"
    make_fake "$FAKE_BIN/uname" <<< 'echo Darwin'
    run_on_terminal '' app
    mv "$_TMPROOT/uname.off" "$FAKE_BIN/uname"
    assert_eq "sudo on macOS: not called" "0 $stopped" "$RC $(actions)"

    # Any session counts when everything is stopped.
    for args in --all ""; do
        reset_case
        add 2 boxa-beta
        session boxa-beta
        keys='secret\n'
        [ -n "$args" ] || keys="a\\n$keys"
        # shellcheck disable=SC2086 # An empty mode is no argument.
        run_on_terminal "$keys" $args
        assert_eq "sudo, ${args:-picker, all}: asked once, first" "0 $asked; helper ; helper " \
            "$RC $(actions | sed 's/#[1-3]//g;s/; stop.*//')"
    done

    reset_case
    add 2 boxa-beta
    session boxa-beta
    run_on_terminal '2\nsecret\n'
    assert_eq "sudo, picker: asked for the chosen one" "0 $asked; helper #2; stop #2; rm #2" "$RC $(actions)"
    reset_case
    add 2 boxa-beta
    session boxa-beta
    run_on_terminal '1\n'
    assert_eq "sudo, picker: not called for a chosen one without a session" "0 $stopped" "$RC $(actions)"

    # A session of its own has no controlling terminal, also when a person runs
    # this suite on one.
    if [ -n "$SETSID_BIN" ]; then
        reset_case
        session boxa-app
        with_terminal=("${virtual_env[@]}")
        virtual_env=("$SETSID_BIN" -w "${virtual_env[@]}")
        run_stop app
        virtual_env=("${with_terminal[@]}")
        assert_eq "sudo without a terminal: not called" "0 $stopped" "$RC $(actions)"
        assert_eq "sudo without a terminal: no line" "" "$ERR"
    else
        printf 'SKIP  sudo without a terminal: this host has no setsid(1)\n'
    fi
else
    printf 'SKIP  picker and sudo: this host has no script(1)\n'
fi

# --- The real bounded calls ---------------------------------------------------

reset_case
touch "$F/old"
hook exec <<'EOT'
if [ "$script" = 'bash -s' ]; then
    echo "streamed $(cksum)" >> "$F/calls"
    printf 'first\nsecond without a line end'
    echo "WARNING: odd" >&2
    finish 0
fi
EOT
RC=0
"${cli_env[@]}" bash "$REAL/docker-run.sh" stop app > "$_TMPROOT/out" 2> "$_TMPROOT/err" </dev/null || RC=$?
CALLS="$(< "$F/calls")"
assert_eq "real calls: exit status and actions" "0 streamed-helper #1; stop #1; rm #1" "$RC $(actions)"
assert_contains "real calls: the helper gets the whole file on stdin" \
    "streamed $(cksum < "$REPO_DIR/scripts/shutdown-inner-containers.sh")" "$CALLS"
assert_eq "real calls: its output passes unchanged" "Using current shutdown helper for older Container: boxa-app
first
second without a line endStopping container boxa-app...
Stopped:boxa-app" "$(< "$_TMPROOT/out")"
assert_eq "real calls: its warnings are shown" "WARNING: odd" "$(< "$_TMPROOT/err")"

# --- Signals, with the real bounded calls ------------------------------------

# proc_stat <pid>: sets PROC_STATE ("gone" without the process) and PROC_PGRP.
proc_stat() {
    local line=''
    PROC_STATE=gone PROC_PGRP=''
    { read -r line < "/proc/$1/stat"; } 2>/dev/null || return 0
    read -r PROC_STATE _ PROC_PGRP _ <<< "${line##*) }"
}
is_live() {
    proc_stat "$1"
    case "$PROC_STATE" in gone|Z|X) return 1 ;; esac
}
# Sets LEFT to the live processes of the CLI under test and its stalled clients.
find_left() {
    local entry pid argv
    LEFT=''
    for entry in /proc/[0-9]*; do
        argv=()
        { mapfile -d '' -t argv < "$entry/cmdline"; } 2>/dev/null || continue
        [ "${argv[1]:-}" = "$REAL/docker-run.sh" ] || continue
        ! is_live "${entry#/proc/}" || LEFT+=" cli:${entry#/proc/}"
    done
    for pid in $CLIENTS; do ! is_live "$pid" || LEFT+=" client:$pid"; done
}
now_ms() { NOW=$((${EPOCHREALTIME/[.,]/} / 1000)); }

# stall_hook <command> <condition>: a matching call writes its PID and that of
# its helper, then waits.
stall_hook() {
    hook "$1" <<EOT
if $2; then
    sleep 6 &
    echo "\$\$ \$!" > "\$F/pids.new.\$\$"
    mv "\$F/pids.new.\$\$" "\$F/stalled.\$\$"
    wait
fi
EOT
}
# start_cli <number of clients to wait for> [args...]: sets CLI and CLIENTS.
# Waits with `read` only, so that `jobs` can still tell how the CLI ended.
start_cli() {
    local expected="$1" start file files
    shift
    CLIENTS=''
    set -m
    "${cli_env[@]}" bash "$REAL/docker-run.sh" stop "$@" </dev/null >"$CLI_OUT" 2>&1 &
    CLI=$!
    set +m
    now_ms
    start="$NOW"
    while [ "$((NOW - start))" -lt 5000 ]; do
        files=("$F"/stalled.*)
        if [ -e "${files[0]}" ] && [ "${#files[@]}" -ge "$expected" ]; then break; fi
        read -r -t 0.02 -u "$never" _
        now_ms
    done
    for file in "$F"/stalled.*; do
        [ ! -e "$file" ] || CLIENTS+=" $(< "$file")"
    done
    CALLS="$(< "$F/calls")"
}
# wait_until_left_nothing <ms>: sets WAITED.
wait_until_left_nothing() {
    local start
    now_ms
    start="$NOW"
    while :; do
        find_left
        now_ms
        WAITED=$((NOW - start))
        if [ -z "$LEFT" ] || [ "$WAITED" -ge "$1" ]; then break; fi
        read -r -t 0.02 -u "$never" _
    done
}
end_leftovers() {
    local entry
    for entry in $LEFT; do kill -KILL "${entry#*:}" 2>/dev/null; done
}

# assert_signal <label> <main|group> <signal> <status> <clients> [args...]
assert_signal() {
    local label="$1" whom="$2" signal="$3" expected="$4" clients="$5" status=0
    shift 5
    start_cli "$clients" "$@"
    # shellcheck disable=SC2086 # One word per process.
    set -- $CLIENTS
    assert_eq "$label: the clients run" "$((2 * clients))" "$#"
    proc_stat "$CLI"
    if [ "$PROC_PGRP" != "$CLI" ]; then
        assert_eq "$label: the CLI has its own group" "$CLI" "$PROC_PGRP"
        kill -KILL "$CLI" 2>/dev/null
        wait "$CLI" 2>/dev/null
        return
    fi
    if [ "$whom" = group ]; then kill "-$signal" -- "-$CLI"; else kill "-$signal" "$CLI"; fi
    wait_until_left_nothing 1500
    assert_eq "$label: nothing of the CLI and its clients is left" "" "$LEFT"
    assert_at_most "$label: ... within half a second" 500 "$WAITED"
    end_leftovers
    wait "$CLI" 2>/dev/null || status=$?
    assert_eq "$label: the CLI ended by the signal" "$expected" "$status"
    assert_eq "$label: no call followed" "$CALLS" "$(< "$F/calls")"
}

in_cleanup='[[ "$script" == */boxa-shutdown-inner && "$script" != test* ]]'
CLI_OUT="$_TMPROOT/out"
if [ -r /proc/self/stat ]; then
    exec {never}<> <(:)
    for interruption in "TERM 143" "INT 130" "HUP 129"; do
        read -r signal status <<< "$interruption"
        reset_case infra
        stall_hook exec "$in_cleanup"
        assert_signal "$signal to the main process alone, inner cleanup" main "$signal" "$status" 1 app --clean
        reset_case
        stall_hook ps '[ -n "$all" ]'
        assert_signal "$signal to the main process alone, listing for the picker" main "$signal" "$status" 1
    done
    reset_case
    stall_hook ps '[ -z "$all" ]'
    assert_signal "TERM to the main process alone, Memory limit check" main TERM 143 1 app
    reset_case
    add 2 boxa-beta
    stall_hook exec "$in_cleanup"
    assert_signal "TERM to the main process alone, two workers" main TERM 143 2 --all
    for interruption in "INT 130" "TERM 143"; do
        read -r signal status <<< "$interruption"
        reset_case
        add 2 boxa-beta
        stall_hook exec "$in_cleanup"
        assert_signal "$signal to the group, two workers" group "$signal" "$status" 2 --all
        reset_case
        stall_hook exec "$in_cleanup"
        assert_signal "$signal to the group, inner cleanup" group "$signal" "$status" 1 app
    done

    # What subprocess.run(timeout=...) of T3 Lab does: no terminal and no output
    # to anyone, then SIGKILL for the main process. The cleanup limit is 1.5 s
    # in this copy.
    CLI_OUT=/dev/null
    for args in "app --clean" --all; do
        reset_case infra
        stall_hook exec "$in_cleanup"
        # shellcheck disable=SC2086 # Several arguments.
        start_cli 1 $args
        kill -KILL "$CLI"
        wait "$CLI" 2>/dev/null
        find_left
        assert_contains "T3 Lab timeout, $args: the client is left to its own limit" "client:" "$LEFT"
        wait_until_left_nothing 4000
        assert_eq "T3 Lab timeout, $args: then nothing is left" "" "$LEFT"
        assert_at_most "T3 Lab timeout, $args: within the limit, the grace and a margin" 3000 "$WAITED"
        end_leftovers
        assert_eq "T3 Lab timeout, $args: no call followed" "$CALLS" "$(< "$F/calls")"
        assert_eq "T3 Lab timeout, $args: no stop, no removal and no deletion" "helper #1" "$(actions)"
        assert_eq "T3 Lab timeout, $args: files of the Project stay" routecert "$(data_state)"
    done
    CLI_OUT="$_TMPROOT/out"

    # The real limit ends the client and the helper that it started.
    reset_case
    stall_hook exec "$in_cleanup"
    start_cli 1 app
    status=0
    wait "$CLI" || status=$?
    OUT='' RC="$status" ERR="$(< "$CLI_OUT")" CALLS="$(< "$F/calls")"
    find_left
    assert_eq "real limit: the client and its helper are ended" "" "$LEFT"
    end_leftovers
    assert_unknown "real limit" "The inner cleanup of boxa-app did not finish within 1 s." "helper #1"
    exec {never}<&-
else
    printf 'SKIP  signals: this host has no /proc\n'
fi

printf '\n%d passed, %d failed.\n' "$pass_count" "$fail_count"
[ "$fail_count" -eq 0 ] || exit 1
printf 'All tests passed.\n'
