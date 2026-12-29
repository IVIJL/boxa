#!/bin/bash
# Plain-bash assertions for the time limits and uncertain outcomes of
# `boxa stop`. tests/stop-all.sh covers the paths where Docker always answers.
# Usage: bash tests/stop-bounds.sh [heading of one section to run alone]
# A section that uses helpers of an earlier one cannot run alone.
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

# One section: this file up to the cases, that section and the summary.
if [ "$#" -gt 0 ]; then
    one_section="$(awk -v want="# --- $1 -" '
        BEGIN { keep = 1 }
        /^# --- Cases -/ { cases = 1 }
        /^# --- / { keep = !cases }
        index($0, want) == 1 { keep = found = 1 }
        /^printf .* passed, .* failed/ { keep = 1 }
        keep { print }
        END { exit !found }' "$0")" || { echo "no section: $1" >&2; exit 2; }
    exec bash -c "$one_section" "$0"
fi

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
# `afterwards` is code that runs right after the answer, `after <pattern>` tells
# whether a matching call was made before, and `nth` counts the identity checks
# of the target by `inspect`: 1 right after the listing, 2 at the start of the
# work, 3 before the Agent-browser closeout, 4 before the inner cleanup, 5 before
# the outer stop and 6 before the removal. The volumes are files in volumes/.
#
# The steps of the inner cleanup come as `bash -c <script> boxa-stop <nonce>
# <step> [command]`. $step names one, and $script and the log have the short form
# `docker info`, `test -x <helper>` or the command. `answer <result>` ends it with
# its acknowledgement, `finish` without one, as a client that got lost.
make_fake "$FAKE_BIN/docker" <<'FAKE'
F="$BOXA_FAKE"
cmd="$1"
line="$*"
shift
cost=10 nth=0 nonce='' step=''
all='' fmt='' target='' script='' afterwards='' whole_id=''
filters=()

finish() {
    [ -z "$afterwards" ] || eval "$afterwards"
    [ -z "${BOXA_FAKE_COST_FILE:-}" ] || printf '%s\n' "$cost" > "$BOXA_FAKE_COST_FILE"
    exit "$1"
}
# box <name> <id> <start time> <state> [stop timeout]
box() {
    printf '%s|%s|%s|%s\n' "$2" "$3" "$4" "${5:-45}" > "$F/box.$1.$$"
    mv "$F/box.$1.$$" "$F/box/$1"
}
after() { grep -q -e "$1" "$F/calls"; }
answer() {
    printf '\nboxa-stop-ack %s %s %s end\n' "$nonce" "$step" "$1" >&2
    finish 0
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
                --no-trunc) whole_id=1 ;;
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
        if [ "${4:-}" = boxa-stop ]; then
            nonce="$5" step="$6"
            case "$step" in
                probe) script="docker info" ;;
                helper) script="test -x $7" ;;
                cleanup) script="${*:7}" ;;
            esac
            line="${line%% bash -c *} $script"
        fi
        ;;
    volume) target="$2" ;;
    *) target="${*: -1}" ;;
esac
printf '%s\n' "${line//$'\n'/ }" >> "$F/calls"
load "$target"
if [ "$cmd" = inspect ] && [[ "$fmt" == *StartedAt* ]]; then
    { read -r nth < "$F/nth.${name:-$target}"; } 2>/dev/null
    nth=$((nth + 1))
    echo "$nth" > "$F/nth.${name:-$target}"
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
            [ -n "$whole_id" ] || id="${id:0:12}"
            row="${row//"$key"/$name}" key='{{.ID}}'
            printf '%b\n' "${row//"$key"/$id}"
        done
        ;;
    inspect)
        [ -n "$id" ] || no_such "$target"
        case "$fmt" in
            # The marks of a Boxa, see `marks` below. Without them it is a foreign one.
            '{{println "id" .Id}}'*)
                printf 'id %s\nname /%s\nstarted %s\nstate %s\n' "$id" "$name" "$started" "$state"
                cat "$F/marks/$name" 2>/dev/null \
                    || printf '%s\n' 'hostname "0123456789ab"' 'auto false' end
                ;;
            *StartedAt*'{{json (index .Config "StopTimeout")}}'*)
                echo "$id /$name $started $state $timeout" ;;
            # Docker 29.10.2 answers so when no stop timeout is set.
            *.Config.StopTimeout*)
                [ "$timeout" != null ] || { echo 'map has no entry for key "StopTimeout"' >&2; finish 1; }
                echo "$id /$name $started $state $timeout"
                ;;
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
            'docker info') answer "grace-$(cat "$F/grace" 2>/dev/null || echo 0)" ;;
            'test -x '*) if [ -f "$F/old" ]; then answer absent; else answer present; fi ;;
            'bash -s')
                echo "streamed $(sed -n 2p)" >> "$F/calls"
                echo "Stopping Compose project: old"
                answer 0
                ;;
            */boxa-shutdown-inner) echo "Stopping Compose project: demo"; answer 0 ;;
        esac
        ;;
    volume)
        if [ "$1" = ls ]; then
            # Like the real one, the name filter matches a part of a name too.
            for file in "$F"/volumes/*"${3#name=}"*; do
                [ ! -f "$file" ] || echo "${file##*/}"
            done
        elif ! rm "$F/volumes/$target" 2>/dev/null; then
            echo "Error response from daemon: get $target: no such volume" >&2
            finish 1
        fi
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

# `boxa stop` itself never calls sudo. What its Agent-browser closeout does with
# it is in tests/test_noninteractive_cleanup.py.
make_fake "$FAKE_BIN/sudo" <<'FAKE'
echo "sudo $*" >> "$BOXA_FAKE/calls"
exit 1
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
[ -z "\${BOXA_AGENT_BROWSER_CONTAINER_ID:-}" ] \\
    || echo "browser-target \$BOXA_AGENT_BROWSER_CONTAINER_ID" >> "\$BOXA_FAKE/calls"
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

# The look at a translated Project path, which tests/test_stop_force_pty.py proves.
# Here only its answer matters, from the file `proof`.
cat > "$VIRTUAL/lib/stop-force-proof.sh" <<'FAKE'
echo "stop-force-proof $*" >> "$BOXA_FAKE/calls"
echo 10 > "$BOXA_FAKE_COST_FILE"
cat "$BOXA_FAKE/proof" 2>/dev/null || echo "no platform"
FAKE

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

# marks <name>: give the Container all marks of a Boxa with exactly this name.
marks() {
    local project="${1#boxa-}"
    mkdir -p "$F/marks"
    cat > "$F/marks/$1" <<EOT
hostname "$project"
env "BOXA_PROJECT_NAME=$project"
env "BOXA_PROJECT_HOST_PATH=/work/$project"
bind "boxa-$project-history:/home/node/.local/share/atuin"
bind "boxa-$project-docker:/home/node/.local/share/docker"
bind "/work/$project:/work/$project"
auto false
end
EOT
}

# reset_case [infra]: one running boxa-app, and Traefik and DNS on request.
reset_case() {
    rm -rf "${F:?}" "${HOME:?}/.config" "${HOME:?}/.local/state/boxa/agent-browser"
    mkdir -p "$F/box" "$F/infra" "$F/volumes" "$HOME/.config/boxa/traefik/dynamic" "$HOME/.config/boxa/certs"
    touch "$F"/volumes/boxa-app-{history,docker,gh,glab,jobs,t3}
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
    sed -n -e '/ test -x /d' -e '/^volume ls /d' -e 's/^exec .* \([^ ]*\) .*\/boxa-shutdown-inner$/helper \1/' \
        -e 's/^exec -i .* \([^ ]*\) bash -s$/streamed-helper \1/' \
        -e 's/^volume rm /volume /' \
        -e 's/0*\([1-9]\)0\{52\}/#\1/' \
        -e '/^\(helper\|streamed-helper\|stop\|rm\|volume\|update\|sudo\) /p' <<< "$CALLS" \
        | tr '\n' ';' | sed 's/;$//;s/;/; /g'
}
sorted_actions() { actions | sed 's/; /\n/g' | sort | tr '\n' ';' | sed 's/;$//;s/;/; /g'; }
data_state() {
    local state=''
    [ -f "$ROUTE" ] && state+=route
    [ -f "$CERT" ] && state+=cert
    echo "${state:-deleted}"
}
# limit_of <pattern>: the limits that the matching bounded calls got.
limit_of() { grep -e "$1" "$F/bounded" | cut -d' ' -f1 | sort -u | tr '\n' ' ' | sed 's/ $//'; }
cleanup_call=' boxa-stop [0-9]* cleanup /usr/local/bin/boxa-shutdown-inner$'
count() { grep -c -e "$1" <<< "$2" || true; }

check_command() { printf "docker inspect -f '{{.State.Status}}' %s" "$1"; }

# state_of <name>: `#<number> <state>` of the Container that has the name now.
state_of() {
    local id state
    [ -f "$F/box/$1" ] || { echo none; return; }
    IFS='|' read -r id _ state _ < "$F/box/$1"
    echo "#$((10#${id:0:12})) $state"
}

# assert_unknown <label> <reason> <actions> [--clean]
# Every unknown outcome: exit 1, no success line, the reason, a check by full
# ID, the rerun and, with --clean, that no data is deleted.
assert_unknown() { assert_open UNKNOWN "$@"; }
# The same for an answer that verifies nothing.
unverified="Docker answered with an error or with unusable data, so boxa-app could not be verified."
assert_unverified() { assert_open UNVERIFIED "$@"; }
assert_open() {
    local outcome="$1"
    shift
    assert_eq "$1: exit status" 1 "$RC"
    assert_contains "$1: the reason" "$outcome: $2" "$ERR"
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
add 1 boxa-app running null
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
assert_eq "limits: the list of the volumes" 3000 "$(limit_of 'docker volume ls')"
assert_eq "clean: the name is checked before every volume and before the files" 8 \
    "$(sed -n '/^rm /,$p' <<< "$CALLS" | grep -c '^ps -a .*name=^boxa-app\$')"

reset_case
rm "$F/volumes/boxa-app-gh" "$F/volumes/boxa-app-jobs"
touch "$F/volumes/boxa-app-gh-other" "$F/volumes/my-boxa-app-jobs"
run_stop --clean app
assert_eq "clean without some volumes: they are skipped, similar names are not touched" \
    "0 helper #1; stop #1; rm #1; volume boxa-app-history; volume boxa-app-docker; volume boxa-app-glab; volume boxa-app-t3" \
    "$RC $(actions)"
assert_eq "clean without some volumes: no note, the files are deleted" " deleted" "$ERR $(data_state)"
assert_contains "clean without some volumes: success is reported" "Stopped + data removed:boxa-app" "$OUT"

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
    answer 1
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
        stop) hook exec <<< "if [[ \"\$script\" == */boxa-shutdown-inner && \"\$script\" != test* ]]; then $change; answer 0; fi" ;;
        removal) hook stop <<< "if [ \"\$target\" = $ID1 ]; then $change; finish 0; fi" ;;
        data) hook rm <<< "if [ \"\$target\" = $ID1 ]; then $change; finish 0; fi" ;;
    esac
}
for change in replaced restarted; do
    message="ERROR: boxa-app was replaced by another Container meanwhile. The other Container was left alone."
    [ "$change" = replaced ] || message="ERROR: boxa-app was started again meanwhile. It was left alone."
    while read -r stage done_before; do
        reset_case
        # The same ID after a removal that Docker confirmed proves nothing.
        [ "$change:$stage" != restarted:data ] \
            || message="UNVERIFIED: Docker did not confirm that boxa-app is removed and its name is free."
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
assert_eq "outer stop without an answer but ended: one question by ID after the first" 2 \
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
hook inspect <<< '! after "^stop " || cost=900000'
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

# Every identity check, see `nth` in the fake: without a valid answer nothing
# after it is done, neither by the ID nor by the name.
while read -r nth place done_before; do
    while IFS='|' read -r answer code; do
        reset_case
        hook inspect <<< "[ \"\$nth\" != $nth ] || { $code; }"
        run_stop --clean app
        label="identity check $place, $answer"
        if [ "$answer" = "no answer" ]; then
            assert_unknown "$label" "Docker did not answer in time whether" "$done_before" --clean
        else
            assert_unverified "$label" "$unverified" "$done_before" --clean
        fi
        closed=0
        [ "$nth" -lt 4 ] || closed=1
        assert_eq "$label: the Agent-browser session is closed only after a valid one" "$closed" \
            "$(count '^closeout-agent-browser' "$CALLS")"
    done <<'EOT'
no answer|cost=900000
an error|finish 1
an empty answer|finish 0
half an answer|echo "$id /$name"; finish 0
EOT
done <<'EOT'
2 at-the-start
3 before-the-browser-closeout
4 before-the-cleanup
5 before-the-stop helper #1
6 before-the-removal helper #1; stop #1
EOT

# A new run of the same Container, seen by nobody because of the error.
reset_case
hook inspect <<< "[ \"\$nth\" != 5 ] || { box boxa-app $ID1 $LATER running; finish 1; }"
run_stop app
assert_unverified "started again and an error before the stop" "$unverified" "helper #1"
assert_eq "started again and an error before the stop: the new run lives" "#1 running" "$(state_of boxa-app)"
assert_lacks "started again and an error before the stop: it is not said to be verified" "left alone" "$ERR"

# The list that would prove the absence gives no answer or an error itself.
for answer in "UNKNOWN cost=900000" "UNVERIFIED finish 1"; do
    reset_case
    hook inspect <<< "[ \"\$nth\" != 5 ] || { rm \"\$F/box/boxa-app\"; finish 1; }"
    hook ps <<< "[ -z \"\$all\" ] || ! after shutdown-inner$ || { ${answer#* }; }"
    run_stop --clean app
    assert_open "${answer%% *}" "absence without a proof, ${answer%% *}" "Docker " "helper #1" --clean
    assert_lacks "absence without a proof, ${answer%% *}: it is not called gone" "already gone" "$ERR"
done

# --- The Agent-browser closeout stays with the verified Container ------------

reset_case
run_stop app
assert_eq "browser closeout: it gets the verified full ID" "browser-target $ID1" \
    "$(grep '^browser-target' <<< "$CALLS")"

for allow in "" allow; do
    reset_case
    [ -z "$allow" ] || touch "$F/allow"
    hook exec <<< "[[ \"\$script\" != 'test -f '* ]] || afterwards='box boxa-app $ID9 $STARTED running'"
    run_stop app
    label="replaced during the Allow-for check${allow:+, open window}"
    assert_eq "$label: nothing is done" "1  #9 running" "$RC $(actions) $(state_of boxa-app)"
    assert_eq "$label: no teardown and no browser closeout" 0 \
        "$(count 'teardown-allow-for\|^closeout-agent-browser' "$CALLS")"
    assert_contains "$label: own error" "ERROR: boxa-app was replaced by another Container meanwhile." "$ERR"
done

# --- A stop or a removal that Docker refuses ---------------------------------

for mode in "" --clean; do
    reset_case
    hook stop <<< 'echo "Error response from daemon: no" >&2; finish 1'
    # shellcheck disable=SC2086 # An empty mode is no argument.
    run_stop app $mode
    label="refused stop${mode:+, clean}"
    assert_open ERROR "$label" \
        "Docker answered the stop of boxa-app with an error. Its state is still running." \
        "helper #1; stop #1" "$mode"
    assert_eq "$label: it still runs" "#1 running" "$(state_of boxa-app)"

    reset_case
    hook rm <<< 'echo "Error response from daemon: no" >&2; finish 1'
    # shellcheck disable=SC2086 # An empty mode is no argument.
    run_stop app $mode
    label="refused removal${mode:+, clean}"
    # "Stopping container" is on stdout, "Stopped:" must not be.
    assert_open ERROR "$label" \
        "Docker answered the removal of outer Container boxa-app with an error, so the removal is not confirmed." \
        "helper #1; stop #1; rm #1" "$mode"
    assert_contains "$label: what is not known" \
        "The Container has ended. It is not known whether it still exists." "$ERR"
    assert_eq "$label: it is still there" "#1 exited" "$(state_of boxa-app)"
done

reset_case
hook stop <<< "box boxa-app $ID1 $STARTED exited; finish 1"
run_stop --clean app
assert_eq "failed stop of a Container that has ended: removal and deletion go on" \
    "1 helper #1; stop #1; rm #1; $volumes" "$RC $(actions)"
assert_contains "failed stop of a Container that has ended: success line and error" \
    "Stopped + data removed:boxa-app" "$OUT"
assert_eq "failed stop of a Container that has ended: the error" \
    "ERROR: boxa-app had shutdown or inner cleanup errors." "$ERR"

reset_case
hook stop <<< 'finish 1'
hook inspect <<< '! after "^stop " || finish 1'
run_stop --clean app
assert_unverified "refused stop and an error after it" \
    "Docker answered the stop of boxa-app with an error and did not say whether it has ended." \
    "helper #1; stop #1" --clean

reset_case
hook stop <<< 'finish 0'
run_stop --clean app
assert_open ERROR "confirmed stop that did not end it" \
    "boxa-app has not ended after its stop, its state is running." "helper #1; stop #1" --clean

reset_case
hook exec <<< '[ "$step" != cleanup ] || { kill -KILL "$PPID"; finish 0; }'
run_stop --clean app
assert_unknown "lost result of the inner cleanup" \
    "The result of the inner cleanup of boxa-app was lost. It may still run inside the Container." \
    "helper #1" --clean

# --- A client that got lost during an inner step -----------------------------

# Label, condition for the fake, what was done before, name in the note, number
# of the last identity check, what the note says was not done.
lost_steps() {
    cat <<'EOT'
check of the inner Docker|"$step" = probe||check of the inner Docker|4|The inner cleanup was not started. The Container was not stopped or removed.
check for the helper|"$step" = helper||check for the shutdown helper|4|The inner cleanup was not started. The Container was not stopped or removed.
installed helper|"$step" = cleanup|helper #1|inner cleanup|5|The Container was not stopped or removed.
streamed helper|"$step" = cleanup|streamed-helper #1|inner cleanup|5|The Container was not stopped or removed.
EOT
}
# assert_lost <label> <note name> <undone> <done before> [--clean]
assert_lost() {
    assert_unknown "$1" "The result of the $2 of boxa-app was lost. It may still run inside the Container.
  $3" "$4" "${5:-}"
    assert_eq "$1: the Container still runs, all volumes stay" "#1 running 6" \
        "$(state_of boxa-app) $(find "$F/volumes" -name 'boxa-app-*' | grep -c .)"
    assert_lacks "$1: it is not called failed" "failed" "$ERR"
    assert_lacks "$1: no marker" "boxa-stop-ack" "$OUT$ERR"
}
while IFS='|' read -r label condition done_before name checks undone; do
    # Every status of the client without an acknowledgement, also 0, and an
    # acknowledgement that is not complete or not the expected one.
    while IFS='|' read -r how code; do
        case "$label:$how" in "installed helper:"*|*:"exit 1"|*:half*) ;; *) continue ;; esac
        reset_case
        [ "$label" != "streamed helper" ] || touch "$F/old"
        hook exec <<< "[ ! $condition ] || { $code; }"
        run_stop app
        assert_lost "lost client, $label, $how" "$name" "$undone" "$done_before"
        assert_eq "lost client, $label, $how: one more look at the Container" "$checks" \
            "$(< "$F/nth.boxa-app")"
    done <<'EOT'
exit 1|finish 1
exit 0|finish 0
exit 137|finish 137
half an acknowledgement|printf '\nboxa-stop-ack %s %s 0' "$nonce" "$step" >&2; finish 0
the start of one|printf 'boxa-sto' >&2; finish 0
another nonce|printf 'boxa-stop-ack 1%s %s 0 end\n' "$nonce" "$step" >&2; finish 0
another step|printf 'boxa-stop-ack %s other 0 end\n' "$nonce" >&2; finish 0
an unknown result|printf 'boxa-stop-ack %s %s odd end\n' "$nonce" "$step" >&2; finish 0
EOT
done < <(lost_steps)

# What the client said is shown, without the rest of an acknowledgement.
reset_case
hook exec <<< '[ "$step" != cleanup ] || { printf "unexpected EOF\n\nboxa-stop-ack %s clea" "$nonce" >&2; finish 1; }'
run_stop app
assert_eq "lost client: its error is shown" "unexpected EOF" "${ERR%%$'\n'*}"
assert_lacks "lost client: the rest of an acknowledgement is not" "boxa-stop-ack" "$ERR"

# The acknowledgement counts, not the status of the client.
for code in 1 137; do
    reset_case
    hook exec <<< "[ \"\$step\" != cleanup ] || { (answer 0); finish $code; }"
    run_stop app
    assert_eq "acknowledged success and a client that ends with $code: the stop goes on" \
        "0 helper #1; stop #1; rm #1 " "$RC $(actions) $ERR"
done

# Lost, and the one look at the Container says more.
for step_name in probe helper cleanup; do
    before=''
    [ "$step_name" != cleanup ] || before="helper #1; "
    for state in exited paused; do
        reset_case
        hook exec <<< "[ \"\$step\" != $step_name ] || { box boxa-app $ID1 $STARTED $state; finish 137; }"
        run_stop app
        expected=0 text=''
        [ "$state" = exited ] || expected=1 text="boxa-app is paused: its Inner containers are frozen and could not be shut down cleanly.
ERROR: inner Docker cleanup failed for boxa-app; continuing with outer Container shutdown.
ERROR: boxa-app had shutdown or inner cleanup errors."
        assert_eq "lost client and $state, $step_name: as for every $state one" \
            "$expected ${before}stop #1; rm #1 $text" "$RC $(actions) $ERR"
    done
done
while IFS='|' read -r label change status text; do
    reset_case
    hook exec <<< "[ \"\$step\" != cleanup ] || { $change; finish 1; }"
    run_stop app --clean
    assert_eq "lost client and $label: nothing more is done" "$status helper #1 routecert" \
        "$RC $(actions) $(data_state)"
    assert_contains "lost client and $label: message" "$text" "$ERR"
done <<EOT
gone|rm "\$F/box/boxa-app"|1|Container boxa-app is already gone
replaced|box boxa-app $ID9 $STARTED running|1|was replaced by another Container meanwhile
started again|box boxa-app $ID1 $LATER running|1|was started again meanwhile
EOT
reset_case
hook exec <<< '[ "$step" != cleanup ] || finish 1'
hook inspect <<< '[ "$nth" != 5 ] || finish 1'
run_stop app --clean
assert_unverified "lost client and no valid answer about the Container" "$unverified" "helper #1" --clean

# The scripts that the CLI sends, run for real: the helper really fails, or
# succeeds, and acknowledges it.
checkout_helper="$VIRTUAL/scripts/shutdown-inner-containers.sh"
cp "$checkout_helper" "$_TMPROOT/checkout-helper"
for kind in installed streamed; do
    for status in 0 1 124 137; do
        reset_case
        printf 'echo "out of the helper"\nprintf "HELPER: no line end" >&2\nexit %s\n' "$status" > "$F/helper"
        chmod +x "$F/helper"
        cp "$F/helper" "$checkout_helper"
        [ "$kind" = streamed ] || printf '#!/bin/bash\n%s\n' "$(< "$F/helper")" > "$F/helper"
        hook exec <<EOT
case "\$step:$kind" in
    helper:installed) "\${@:1:6}" "\$F/helper"; finish 0 ;;
    helper:streamed) "\${@:1:6}" "\$F/no-helper"; finish 0 ;;
    cleanup:installed) "\${@:1:6}" "\$F/helper"; finish 0 ;;
    cleanup:streamed) "\$@"; finish 0 ;;
esac
EOT
        run_stop app
        helper_call=helper
        [ "$kind" = installed ] || helper_call=streamed-helper
        expected_err="HELPER: no line end"
        [ "$status" = 0 ] || expected_err+="
ERROR: inner Docker cleanup failed for boxa-app; continuing with outer Container shutdown.
ERROR: boxa-app had shutdown or inner cleanup errors."
        assert_eq "real wrapper, $kind helper ends with $status: the outer stop goes on" \
            "$((status > 0)) $helper_call #1; stop #1; rm #1" "$RC $(actions)"
        assert_eq "real wrapper, $kind helper ends with $status: errors without a marker" "$expected_err" "$ERR"
        assert_contains "real wrapper, $kind helper ends with $status: its output" "out of the helper" "$OUT"
        assert_lacks "real wrapper, $kind helper ends with $status: no marker in the output" "boxa-stop-ack" "$OUT"
    done
done
cp "$_TMPROOT/checkout-helper" "$checkout_helper"

# --- One valid acknowledgement -----------------------------------------------

# Anything else than one complete valid line is a missing result.
while IFS='~' read -r step_name label code; do
    reset_case
    hook exec <<< "[ \"\$step\" != $step_name ] || { $code; }"
    run_stop app --clean
    case "$step_name" in
        cleanup) assert_lost "acknowledgement, $label" "inner cleanup" \
            "The Container was not stopped or removed." "helper #1" --clean ;;
        probe) assert_lost "acknowledgement, $label" "check of the inner Docker" \
            "The inner cleanup was not started. The Container was not stopped or removed." "" --clean ;;
        helper) assert_lost "acknowledgement, $label" "check for the shutdown helper" \
            "The inner cleanup was not started. The Container was not stopped or removed." "" --clean ;;
    esac
done <<'EOT'
cleanup~999~answer 999
cleanup~256~answer 256
cleanup~00~answer 00
cleanup~007~answer 007
cleanup~a negative number~answer -1
cleanup~no number~answer ''
cleanup~0 and then 1~(answer 0); answer 1
cleanup~1 and then 0~(answer 1); answer 0
cleanup~0 twice~(answer 0); answer 0
cleanup~0 and then 999~(answer 0); answer 999
cleanup~0 and then half of one~(answer 0); printf '\nboxa-stop-ack %s clea' "$nonce" >&2; finish 0
cleanup~0 and then the start of one~(answer 0); printf 'boxa-sto' >&2; finish 0
cleanup~0 and one of another stop~(answer 0); nonce=1; answer 0
cleanup~0 and one inside a line~(answer 0); printf 'text boxa-stop-ack %s cleanup 1 end\n' "$nonce" >&2; finish 0
cleanup~0 and errors that are cut short~(answer 0); printf '\0' >&2; answer 1
probe~two results of the check of the inner Docker~(answer grace-0); answer grace-5
helper~two results of the check for the helper~(answer present); answer absent
EOT

for result in 1 9 10 99 100 199 200 249 250 255; do
    reset_case
    hook exec <<< "[ \"\$step\" != cleanup ] || answer $result"
    run_stop app
    assert_eq "acknowledgement, a failure with $result: the outer stop goes on" \
        "1 helper #1; stop #1; rm #1 1" "$RC $(actions) $(count 'inner Docker cleanup failed for boxa-app;' "$ERR")"
done

# What is no mark stays, in its order.
reset_case
hook exec <<'EOT'
[ "$step" != cleanup ] || { printf 'WARNING: one\n\nWARNING: two' >&2; (answer 0); echo "WARNING: three" >&2; finish 0; }
EOT
run_stop app
assert_eq "acknowledgement, warnings around it are shown without it" "0 WARNING: one

WARNING: two
WARNING: three" "$RC $ERR"
reset_case
hook exec <<'EOT'
[ "$step" != cleanup ] || { echo "ERROR: one" >&2; (answer 0); echo "ERROR: two" >&2; answer 1; }
EOT
run_stop app
assert_eq "acknowledgement, errors around two of them are shown" "ERROR: one
ERROR: two" "$(grep '^ERROR' <<< "$ERR")"
assert_lacks "acknowledgement, errors around two of them: no marker" "boxa-stop-ack" "$OUT$ERR"

# The exception: these two statuses of the client mean "no answer" to the
# bounded calls, so the result stays unknown also after a complete success.
for code in 123 124; do
    reset_case
    hook exec <<< "[ \"\$step\" != cleanup ] || { (answer 0); finish $code; }"
    run_stop app --clean
    assert_unknown "acknowledged success and the reserved status $code" \
        "The inner cleanup of boxa-app did not finish within 120 s." "helper #1" --clean
    assert_lacks "acknowledged success and the reserved status $code: no marker" "boxa-stop-ack" "$OUT$ERR"
done

# --- No helper ran -----------------------------------------------------------

# assert_no_helper <label> <reason> <check> <done before> [--clean]
assert_no_helper() {
    assert_eq "$1: nothing after it, the Container runs" "1 $4 #1 running" "$RC $(actions) $(state_of boxa-app)"
    assert_eq "$1: all data stays" "routecert 6" \
        "$(data_state) $(find "$F/volumes" -name 'boxa-app-*' | grep -c .)"
    assert_contains "$1: the reason" "ERROR: $2" "$ERR"
    assert_contains "$1: what was not done" "The Container was not stopped or removed." "$ERR"
    assert_contains "$1: a check and the rerun" "  Check: $3
  Then run again: boxa stop app${5:+ --clean}" "$ERR"
    assert_lacks "$1: no cleanup is called failed" "failed" "$ERR"
    assert_lacks "$1: no success is claimed" "Stopped" "$OUT"
    [ -z "${5:-}" ] || assert_contains "$1: kept data is named" "No data of the Project app was deleted." "$ERR"
}
no_checkout="boxa-app has no shutdown helper of its own and this Boxa checkout has no readable one, so its Inner containers were not shut down."

for kind in missing directory empty unreadable; do
    [ "$kind" != unreadable ] || [ "$(id -u)" -ne 0 ] || continue
    for mode in "" --clean; do
        [ "$kind" = missing ] || [ -n "$mode" ] || continue
        reset_case
        touch "$F/old"
        rm -rf "$checkout_helper"
        case "$kind" in
            directory) mkdir "$checkout_helper" ;;
            empty) : > "$checkout_helper" ;;
            unreadable) cp "$_TMPROOT/checkout-helper" "$checkout_helper"; chmod 0000 "$checkout_helper" ;;
        esac
        # shellcheck disable=SC2086 # An empty mode is no argument.
        run_stop app $mode
        assert_no_helper "no helper, $kind in the checkout${mode:+, clean}" "$no_checkout" \
            "ls -l $checkout_helper" "" "$mode"
    done
done
rm -rf "$checkout_helper"
reset_case
add 2 boxa-beta
hook exec <<< '[ "$name:$step" != boxa-app:helper ] || answer absent'
run_stop --all
assert_eq "no helper, one of two: the healthy one is finished" "1 helper #2; rm #2; stop #2 #1 running" \
    "$RC $(actions | sed 's/; /\n/g' | sort | tr '\n' ';' | sed 's/;$//;s/;/; /g') $(state_of boxa-app)"
assert_eq "no helper, one of two: only the healthy one is reported" "Stopped:boxa-beta" \
    "$(grep '^Stopped' <<< "$OUT")"
assert_contains "no helper, one of two: the other is named" "ERROR: $no_checkout" "$ERR"
cp "$_TMPROOT/checkout-helper" "$checkout_helper"

# The check for the helper that the CLI sends, run for real. Only the path is
# another one, in a private directory, and the cleanup runs what is there.
real_helper_check() {
    reset_case
    mkdir -p "$F/private/bin" || setup_failed "cannot create the private directory"
    PRIVATE="$F/private/bin/helper"
    hook exec <<'EOT'
case "$step:$script" in
    helper:*|cleanup:*/boxa-shutdown-inner) "${@:1:6}" "$F/private/bin/helper"; finish "$?" ;;
esac
EOT
}
helper_check="docker exec -u node $ID1 ls -ld /usr/local/bin /usr/local/bin/boxa-shutdown-inner"
unusable="The shutdown helper of boxa-app cannot be used, so its Inner containers were not shut down."
good_helper=$'#!/bin/bash\necho "the private helper"'

real_helper_check
run_stop app
assert_eq "real check, no file: the helper of the checkout is streamed" \
    "0 streamed-helper #1; stop #1; rm #1 " "$RC $(actions) $ERR"
for kind in file link; do
    real_helper_check
    printf '%s\n' "$good_helper" > "$F/private/real"
    chmod +x "$F/private/real"
    if [ "$kind" = file ]; then mv "$F/private/real" "$PRIVATE"; else ln -s ../real "$PRIVATE"; fi
    run_stop app
    assert_eq "real check, usable $kind: it is the helper that runs" "0 helper #1; stop #1; rm #1 1" \
        "$RC $(actions) $(count '^the private helper$' "$OUT")"
done
while IFS='|' read -r label privileges code; do
    if [ "$privileges" = user ] && [ "$(id -u)" -eq 0 ]; then
        printf 'SKIP  real check, %s: this is root\n' "$label"
        continue
    fi
    for mode in "" --clean; do
        [ "$label" = "mode 0644" ] || [ "$label" = "an empty file" ] || [ -n "$mode" ] || continue
        real_helper_check
        printf '%s\n' "$good_helper" > "$PRIVATE"
        chmod 0755 "$PRIVATE"
        eval "$code"
        if [ "$label" = "an empty file" ]; then
            assert_eq "real check, $label${mode:+, clean}: only its content is missing" "yes" \
                "$([ -f "$PRIVATE" ] && [ -r "$PRIVATE" ] && [ -x "$PRIVATE" ] && [ ! -s "$PRIVATE" ] && echo yes)"
        fi
        # shellcheck disable=SC2086 # An empty mode is no argument.
        run_stop app $mode
        chmod 0755 "$F/private" "$F/private/bin" 2>/dev/null
        assert_no_helper "real check, $label${mode:+, clean}" "$unusable" "$helper_check" "" "$mode"
        assert_lacks "real check, $label${mode:+, clean}: no substitute" "bash -s" "$CALLS"
    done
done <<'EOT'
mode 0644|any|chmod 0644 "$PRIVATE"
an empty file|any|: > "$PRIVATE"
not readable|user|chmod 0311 "$PRIVATE"
a directory|any|rm "$PRIVATE"; mkdir "$PRIVATE"
a dangling link|any|rm "$PRIVATE"; ln -s nothing "$PRIVATE"
a directory that cannot be searched|user|chmod 0644 "$F/private/bin"
a directory above that cannot be searched|user|chmod 0644 "$F/private"
no directory|any|rm -r "$F/private/bin"
EOT
# It looks fine and still cannot start, so no cleanup ran that could fail.
real_helper_check
printf '#!/nowhere/bash\n' > "$PRIVATE"
chmod 0755 "$PRIVATE"
run_stop app --clean
assert_no_helper "real check, no interpreter" "The shutdown helper of boxa-app could not be started (status 12" \
    "$helper_check" "helper #1" --clean

# --- The data after the removal ----------------------------------------------

while IFS='|' read -r label outcome reason code; do
    reset_case
    hook ps <<< "[ -z \"\$all\" ] || ! after '^rm ' || { $code; }"
    run_stop --clean app
    assert_open "$outcome" "proof of the removal, $label" "$reason" "helper #1; stop #1; rm #1" --clean
done <<'EOT'
no answer|UNKNOWN|Docker did not answer in time whether boxa-app is removed and its name is free.|cost=900000
an error|UNVERIFIED|Docker did not confirm that boxa-app is removed and its name is free.|finish 1
a broken row|UNVERIFIED|Docker did not confirm that boxa-app is removed and its name is free.|echo boxa-app; finish 0
EOT

# assert_partial <label> <reason> <volumes, short> <lines about them>
# The Container is removed, some of its data stays and nothing hides that.
assert_partial() {
    local expected="helper #1; stop #1; rm #1" volume
    for volume in $3; do expected+="; volume boxa-app-$volume"; done
    assert_eq "$1: nothing after the first uncertainty" "1 $expected" "$RC $(actions)"
    assert_contains "$1: the reason" \
        "INCOMPLETE: not all data of the Project app was deleted. $2" "$ERR"
    assert_contains "$1: what was and was not deleted" "$4
  Its routes and HTTPS files stay.
  Check: docker volume ls --filter name=boxa-app-
  An option for the rest, without a Container: boxa remove app (deletes its forge and SSH settings too, so check first)" "$ERR"
    assert_eq "$1: the files stay" routecert "$(data_state)"
    assert_contains "$1: the Container is reported" "Stopped:boxa-app" "$OUT"
    assert_lacks "$1: no deleted data is claimed" "data removed" "$OUT"
}

reset_case
hook volume <<< '[[ "$line" != *-gh ]] || cost=900000'
run_stop --clean app
assert_partial "volume without an answer" \
    "Docker did not confirm in time that boxa-app-gh was deleted. It may still be deleted later." \
    "history docker gh" "  Deleted: boxa-app-history, boxa-app-docker
  Not confirmed: boxa-app-gh
  Not touched: boxa-app-glab, boxa-app-jobs, boxa-app-t3"

reset_case
hook volume <<< '[ "$1" = ls ] || { echo "Error response from daemon: volume is in use" >&2; finish 1; }'
run_stop --clean app
assert_partial "volume with an error" \
    "Docker answered the deletion of boxa-app-history with an error, so it is not confirmed whether it was deleted: volume is in use" \
    "history" "  Deleted: nothing
  Not confirmed: boxa-app-history
  Not touched: boxa-app-docker, boxa-app-gh, boxa-app-glab, boxa-app-jobs, boxa-app-t3"

while IFS='|' read -r label reason code; do
    reset_case
    hook volume <<< "$code"
    run_stop --clean app
    assert_partial "list of the volumes, $label" "$reason" "" "  Deleted: nothing
  Not touched: all volumes of the Project"
done <<'EOT'
no answer|Docker did not answer in time which volumes the Project has.|cost=900000
an error|Docker answered with an error when asked which volumes the Project has.|finish 1
EOT

reset_case
hook volume <<< "[ \"\$1\" = ls ] || afterwards='box boxa-app $ID9 $STARTED running'"
run_stop --clean app
assert_partial "replaced after the first volume" \
    "Another Container has the name boxa-app now, it was left alone." "history" \
    "  Deleted: boxa-app-history
  Not touched: boxa-app-docker, boxa-app-gh, boxa-app-glab, boxa-app-jobs, boxa-app-t3"
assert_eq "replaced after the first volume: the other one lives" "#9 running" "$(state_of boxa-app)"

reset_case
hook volume <<< "[[ \"\$line\" != *-t3 ]] || afterwards='box boxa-app $ID9 $STARTED running'"
run_stop --clean app
assert_partial "replaced after the last volume" \
    "Another Container has the name boxa-app now, it was left alone." "history docker gh glab jobs t3" \
    "boxa-app-jobs, boxa-app-t3"

while IFS='|' read -r label reason code; do
    reset_case
    hook ps <<< "[ -z \"\$all\" ] || ! after '^volume rm .*-docker' || { $code; }"
    run_stop --clean app
    assert_partial "name check between volumes, $label" "$reason" "history docker" \
        "  Deleted: boxa-app-history, boxa-app-docker
  Not touched: boxa-app-gh, boxa-app-glab, boxa-app-jobs, boxa-app-t3"
done <<'EOT'
no answer|Docker did not answer in time whether the name boxa-app is still free.|cost=900000
an error|Docker answered with an error when asked whether the name boxa-app is still free.|finish 1
EOT

# --- The routes and the HTTPS files ------------------------------------------

# assert_files_left <label> <deleted files> <not deleted> <not touched>
assert_files_left() {
    local reported
    assert_eq "$1: exit status, all volumes are deleted" "1 helper #1; stop #1; rm #1; $volumes" "$RC $(actions)"
    assert_contains "$1: it is told apart from volumes that stay" \
        "INCOMPLETE: the volumes of the Project app are deleted, but not all of its routes and HTTPS files. A file could not be deleted: " "$ERR"
    reported="$(sed -n 's/^  Deleted: .*boxa-app-t3\(, \)\{0,1\}//p;/^  Not /p' <<< "$ERR")"
    assert_eq "$1: what was and was not deleted" "$2
  Not deleted: $3
  Not touched: $4" "$reported"
    assert_contains "$1: a check of the paths" "  Check: ls -ld ${3%/*} $3" "$ERR"
    assert_contains "$1: boxa remove is an option with its price" \
        "  Then remove the cause and delete these files yourself.
  boxa remove app is another option, but it deletes the forge and SSH settings of the Project too and does not say when a file stays." "$ERR"
    assert_contains "$1: the Container is reported" "Stopped:boxa-app" "$OUT"
    assert_lacks "$1: no deleted data is claimed" "data removed" "$OUT"
}
config="$HOME/.config/boxa"

reset_case
rm "$ROUTE" "$CERT"
rm -r "$HOME/.config/boxa/certs" "$HOME/.config/boxa/traefik/dynamic"
run_stop --clean app
assert_eq "no routes and no HTTPS files: success" "0  Stopped + data removed:boxa-app" "$RC $ERR $(tail -n 1 <<< "$OUT")"

reset_case
touch "$ROUTE.pre-https-backup" "$config/certs/app."{key,meta} "$config/traefik/dynamic/app-tls.yml" \
    "$config/traefik/dynamic/boxa-app-other-3000.yml" "$config/traefik/dynamic/boxa-app-notes.yml"
run_stop --clean app
assert_eq "all routes and HTTPS files are deleted, similar names stay" "0  traefik/dynamic/boxa-app-notes.yml traefik/dynamic/boxa-app-other-3000.yml certs/* " \
    "$RC $ERR $(cd "$config" && printf '%s ' traefik/dynamic/* certs/*)"

# The first route: directories without write permission, as the reviewer had.
if [ "$(id -u)" -ne 0 ]; then
    reset_case
    chmod 0555 "$config/traefik/dynamic" "$config/certs"
    run_stop --clean app
    chmod 0755 "$config/traefik/dynamic" "$config/certs"
    assert_files_left "read-only directories" "" "$ROUTE" "$CERT"
    assert_eq "read-only directories: both files stay" routecert "$(data_state)"
    assert_contains "read-only directories: the reason" "Permission denied" "$ERR"

    reset_case
    chmod 0333 "$config/traefik/dynamic"
    run_stop --clean app
    chmod 0755 "$config/traefik/dynamic"
    assert_eq "unreadable directory of the routes: nothing is taken for missing" "1 routecert" "$RC $(data_state)"
    assert_contains "unreadable directory of the routes: message" \
        "The directory of the routes cannot be read." "$ERR"
else
    printf 'SKIP  directories without permissions: this is root\n'
fi

# A later HTTPS file: a directory in the place of the key.
reset_case
mkdir "$config/certs/app.key"
touch "$config/certs/app.meta"
run_stop --clean app
assert_files_left "an HTTPS file that stays" "$ROUTE, $CERT" "$config/certs/app.key" "$config/certs/app.meta"
assert_eq "an HTTPS file that stays: the earlier ones are gone, the later one is not touched" "deleted yes" \
    "$(data_state) $([ ! -f "$config/certs/app.meta" ] || echo yes)"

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

# --- What an identity may look like ------------------------------------------

# The fake answers with the given fields. An unusable one stops nothing.
while IFS='|' read -r label started state timeout; do
    for args in "app --clean" --all; do
        [ "$args" != --all ] || [ "$label" = "time with a tail" ] || continue
        reset_case
        printf '%s|%s|%s|%s\n' "$ID1" "$started" "$state" "$timeout" > "$F/box/boxa-app"
        # shellcheck disable=SC2086 # Several arguments.
        run_stop $args
        assert_eq "unusable identity, $label, $args: nothing is done" "1  routecert" "$RC $(actions) $(data_state)"
        assert_contains "unusable identity, $label, $args: message" "UNVERIFIED: $unverified" "$ERR"
    done
done <<'EOT'
time with a tail|2026-01-01Toops|running|45
time with garbage at the end|2026-01-01T10:00:00Zoops|running|45
time without a zone|2026-01-01T10:00:00|running|45
hour 24|2026-01-01T24:00:00Z|running|45
month 13|2026-13-01T10:00:00Z|running|45
30 February|2028-02-30T10:00:00Z|running|45
29 February of no leap year|2026-02-29T10:00:00Z|running|45
day 0|2026-01-00T10:00:00Z|running|45
unknown state|2026-01-01T10:00:00Z|stopped|45
timeout that is a word|2026-01-01T10:00:00Z|running|bad
timeout with a tail|2026-01-01T10:00:00Z|running|-1foo
timeout of the old template|2026-01-01T10:00:00Z|running|<nil>
timeout that is too long|2026-01-01T10:00:00Z|running|12345678901
EOT
while IFS='|' read -r started state timeout limit; do
    reset_case
    printf '%s|%s|%s|%s\n' "$ID1" "$started" "$state" "$timeout" > "$F/box/boxa-app"
    run_stop app
    assert_eq "usable identity, $started $state $timeout: it is stopped" "0  $limit" \
        "$RC $ERR $(limit_of "docker stop $ID1")"
done <<'EOT'
0001-01-01T00:00:00Z|created|null|25000
2026-01-01T10:00:00.123456789Z|running|0|15000
2028-02-29T10:00:00.1+05:30|running|45|60000
2026-01-01T10:00:00-08:00|dead|7|22000
EOT

for args in app "app --clean" --all; do
    reset_case
    add 1 boxa-app running -1
    # shellcheck disable=SC2086 # Several arguments.
    run_stop $args
    assert_eq "unlimited stop timeout, $args: nothing is done" "1  0 routecert" \
        "$RC $(actions) $(count '^exec\|^closeout' "$CALLS") $(data_state)"
    assert_contains "unlimited stop timeout, $args: its own note" \
        "ERROR: boxa-app has an unlimited stop timeout, so no finite time limit is known for its stop. Only after it has ended can boxa stop remove it.
  Nothing of it was stopped." "$ERR"
    assert_lacks "unlimited stop timeout, $args: no advice to stop it past the inner cleanup" "docker stop" "$ERR"
done

# One that has ended needs no limit and no stop, only the checks and the removal.
for state in exited created dead; do
    for args in app "app --clean" --all; do
        [ "$state" = exited ] || [ "$args" = app ] || continue
        reset_case
        add 1 boxa-app "$state" -1
        # shellcheck disable=SC2086 # Several arguments.
        run_stop $args
        expected="0 rm #1" text="Stopped:boxa-app"
        [ "$args" != "app --clean" ] || expected+="; $volumes" text="Stopped + data removed:boxa-app"
        assert_eq "unlimited stop timeout, $state, $args: only removed" "$expected " "$RC $(actions) $ERR"
        assert_contains "unlimited stop timeout, $state, $args: it is reported" "$text" "$OUT"
        assert_eq "unlimited stop timeout, $state, $args: every identity check stays" 6 "$(< "$F/nth.boxa-app")"
    done
done
while IFS='|' read -r label nth change text; do
    reset_case
    add 1 boxa-app exited -1
    hook inspect <<< "[ \"\$nth\" != $nth ] || $change"
    run_stop app --clean
    assert_eq "unlimited stop timeout, $label: nothing is done" "1  routecert" "$RC $(actions) $(data_state)"
    assert_contains "unlimited stop timeout, $label: message" "$text" "$ERR"
done <<EOT
alive at the stop|5|box boxa-app $ID1 $STARTED running -1|ERROR: boxa-app has an unlimited stop timeout and its state is running
alive at the removal|6|box boxa-app $ID1 $STARTED running -1|ERROR: boxa-app has not ended after its stop, its state is running.
started again|5|box boxa-app $ID1 $LATER running -1|ERROR: boxa-app was started again meanwhile.
replaced|6|box boxa-app $ID9 $STARTED exited -1|ERROR: boxa-app was replaced by another Container meanwhile.
EOT

# --- The engine gives no answer ----------------------------------------------

while IFS='|' read -r label args text; do
    reset_case
    # The first listing here is the one of the Memory limit sweep.
    hook ps <<< '[ -z "$all" ] || cost=900000'
    # shellcheck disable=SC2086 # Several arguments or none.
    run_stop $args
    assert_eq "silent engine, $label: exit status and no action" "1 " "$RC $(actions)"
    assert_eq "silent engine, $label: the only message, with a check" "Docker did not answer in time. $text
  Check: docker ps -a --filter 'name=^boxa-$([ "${args%% *}" != app ] || echo 'app$')'" "$ERR"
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
    "Docker did not answer in time about boxa-app. Nothing of it was stopped or deleted.
  Check: $(check_command "$ID1")" "$ERR"

# The same with an error, also when somebody replaces the Container just then.
for code in "finish 1" "box boxa-app $ID9 $STARTED running; finish 1"; do
    for mode in "" --clean; do
        reset_case
        hook inspect <<< "[ \"\$nth\" != 1 ] || { $code; }"
        # shellcheck disable=SC2086 # An empty mode is no argument.
        run_stop app $mode
        if [ "$code" = "finish 1" ]; then
            assert_unverified "first inspect with an error${mode:+, clean}" "$unverified" "" "$mode"
            assert_contains "first inspect with an error${mode:+, clean}: what was not done" \
                "  Nothing of it was stopped." "$ERR"
        else
            assert_eq "first inspect with an error and a replacement${mode:+, clean}: nothing is done" \
                "1  #9 running routecert" "$RC $(actions) $(state_of boxa-app) $(data_state)"
        fi
    done
done

# Another Container takes over the name right after the listing.
for args in app "app --clean" --all; do
    reset_case
    hook ps <<< "[ -z \"\$all\" ] || afterwards='box boxa-app $ID9 $STARTED running'"
    # shellcheck disable=SC2086 # Several arguments.
    run_stop $args
    assert_eq "replaced after the listing, $args: nothing is done" \
        "1  #9 running routecert" "$RC $(actions) $(state_of boxa-app) $(data_state)"
    assert_contains "replaced after the listing, $args: own error" \
        "ERROR: boxa-app was replaced by another Container meanwhile. The other Container was left alone." "$ERR"
    assert_lacks "replaced after the listing, $args: no success line" "Stopped" "$OUT"
done

# A listing that fails or makes no sense does not say that there is nothing.
while IFS='|' read -r label args text code; do
    reset_case
    add 2 boxa-beta
    hook ps <<< "row() { printf '%s\t%012d%052d\n' \"\$1\" \"\$2\" 0; }; [ -z \"\$all\" ] || { $code; }"
    # shellcheck disable=SC2086 # Several arguments or none.
    run_stop $args
    assert_eq "$label: exit status and no action" "1 " "$RC $(actions)"
    assert_eq "$label: the only message" \
        "Docker answered with an error or with unusable data, so it is not known which Containers there are. $text" "$ERR"
    assert_eq "$label: no output" "" "$OUT"
done <<'EOT'
listing with an error, named|app|Nothing was stopped.|finish 1
listing with an error, unknown name|nosuch|Nothing was stopped.|finish 1
listing with an error, named clean|app --clean|Nothing was stopped or deleted.|finish 1
listing with an error, all|--all|Nothing was stopped.|finish 1
listing with an error, picker|  |Nothing was stopped.|finish 1
listing with a broken row, all|--all|Nothing was stopped.|echo boxa-app; finish 0
listing with another name, named|app|Nothing was stopped.|row boxa-beta 2; finish 0
listing with another name, named clean|app --clean|Nothing was stopped or deleted.|row boxa-beta 2; finish 0
listing with another name after the right one, named|app|Nothing was stopped.|row boxa-app 1; row boxa-beta 2; finish 0
listing with the name twice, named|app|Nothing was stopped.|row boxa-app 1; row boxa-app 2; finish 0
listing with another name, unknown name|nosuch|Nothing was stopped.|row boxa-beta 2; finish 0
listing with a name twice, all|--all|Nothing was stopped.|row boxa-app 1; row boxa-beta 2; row boxa-app 3; finish 0
listing with an ID twice, all|--all|Nothing was stopped.|row boxa-app 1; row boxa-beta 1; finish 0
listing with a foreign name, all|--all|Nothing was stopped.|row boxa-app 1; row other 2; finish 0
listing with a name that Docker cannot give, all|--all|Nothing was stopped.|row boxa-app 1; row boxa-foo,bar 2; finish 0
listing with a legacy name twice, all|--all|Nothing was stopped.|row boxa-app 1; row boxa-foo.bar 2; row boxa-foo.bar 3; finish 0
listing with one ID for two similar names, all|--all|Nothing was stopped.|row boxa-foo-bar 1; row boxa-foo.bar 1; finish 0
listing with one ID for two similar names, picker|  |Nothing was stopped.|row boxa-foo-bar 1; row boxa-foo.bar 1; finish 0
EOT

# --- Names in the listing of all ---------------------------------------------

# A name that Boxa does not give to a Project concerns only its own row. The
# others are stopped, and that Container only when all marks prove a Boxa of
# exactly that name.
foreign="Boxa does not give such a name to a Project, and nothing proves that it is a Boxa"

# left_alone <name> <number> <reason> [Project of the converted name]
left_alone() {
    printf '%s\n' "LEFT ALONE: $1, its state is running. Nothing of it was stopped: $foreign$3." \
        "  Check: docker inspect $(container_id "$2")" \
        "  If you know that it can go, stop it yourself: docker stop $(container_id "$2")"
    [ -z "${4:-}" ] || echo "  Do not use its name: for boxa stop, ${1#boxa-} means the Project $4, which is another Container."
}
while IFS='|' read -r name other; do
    reset_case infra
    add 2 boxa-foo-bar
    add 3 "$name"
    run_stop --all
    assert_eq "name $name among valid ones, all: they are stopped, it is not, Traefik and DNS stay" \
        "1 helper #1; helper #2; rm #1; rm #2; stop #1; stop #2 #3 running" \
        "$RC $(sorted_actions) $(state_of "$name")"
    reason=", because its hostname is not ${name#boxa-}"
    [ "$name" != boxa- ] || reason=''
    assert_eq "name $name among valid ones, all: it is named with all that is known" \
        "$(left_alone "$name" 3 "$reason" "$other")
INCOMPLETE: left alone and not stopped, see above: $name" "$ERR"
done <<'EOT'
boxa-foo.bar|foo-bar
boxa-foo_bar|foo-bar
boxa--app|app
boxa-app-|app
boxa-foo--bar|foo-bar
boxa-|
EOT

reset_case infra
add 2 boxa-foo.bar exited
run_stop --all --reason presleep
assert_eq "ended legacy name, all: a success, and it stays" \
    "0 helper #1; rm #1; rm boxa_dns; rm boxa_traefik; stop #1; stop boxa_dns; stop boxa_traefik #2 exited" \
    "$RC $(sorted_actions) $(state_of boxa-foo.bar)"
assert_eq "ended legacy name, all: a note" \
    "NOTE: boxa-foo.bar has already ended, its state is exited. It was left alone: $foreign, because its hostname is not foo.bar.
  Check: docker inspect $ID2
  If you know that it can go, remove it yourself: docker rm $ID2
  Do not use its name: for boxa stop, foo.bar means the Project foo-bar, which is another Container." "$ERR"
assert_contains "ended legacy name, all: the notification does not claim it" \
    " Boxes app stopped before shutdown /var/log/boxa" "$CALLS"

for args in "--all --reason presleep" ""; do
    reset_case
    rm "$F/box/boxa-app"
    add 2 boxa-foo.bar
    # shellcheck disable=SC2086 # Several arguments or none.
    run_stop $args
    assert_eq "legacy name alone, ${args:-picker}: exit status and no action" "1 " "$RC $(actions)"
    last="INCOMPLETE: left alone and not stopped, see above: boxa-foo.bar"
    [ -n "$args" ] || last="There is no other Container to choose. Nothing was stopped."
    assert_eq "legacy name alone, ${args:-picker}: it is named, so no claim that there is none" \
        "$(left_alone boxa-foo.bar 2 ", because its hostname is not foo.bar" foo-bar)
$last" "$ERR"
    [ -z "$args" ] || assert_contains "legacy name alone: the notification says so" \
        " No Box was stopped; left alone: boxa-foo.bar /var/log/boxa" "$CALLS"
done

# Similar names of real Boxas: each one is its own target.
similar() {
    reset_case infra
    add 2 boxa-a-b
    add 3 boxa-a_b
    add 4 boxa-foo.bar
    marks boxa-a_b
    marks boxa-foo.bar
}
similar
run_stop --all
assert_eq "proven legacy names, all: the ordinary stop by the full ID, then Traefik and DNS" \
    "0  helper #1; helper #2; helper #3; helper #4; rm #1; rm #2; rm #3; rm #4; rm boxa_dns; rm boxa_traefik; stop #1; stop #2; stop #3; stop #4; stop boxa_dns; stop boxa_traefik" \
    "$RC $ERR $(sorted_actions)"
assert_eq "proven legacy names, all: the exact names are reported" \
    "Stopped:boxa-a-b Stopped:boxa-a_b Stopped:boxa-app Stopped:boxa-foo.bar" \
    "$(grep '^Stopped:boxa-' <<< "$OUT" | LC_ALL=C sort | tr '\n' ' ' | sed 's/ $//')"
assert_eq "proven legacy names, all: the browser closeout gets the exact names" 1,1 \
    "$(count '^closeout-agent-browser-on-stop boxa-a_b$' "$CALLS"),$(count '^closeout-agent-browser-on-stop boxa-a-b$' "$CALLS")"

similar
hook exec <<< '[ "$name" != boxa-a_b ] || cost=900000'
run_stop --all
assert_eq "frozen proven legacy name: only this one stays" \
    "1 helper #1; helper #2; helper #4; rm #1; rm #2; rm #4; stop #1; stop #2; stop #4 #3 running" \
    "$RC $(sorted_actions) $(state_of boxa-a_b)"
assert_contains "frozen proven legacy name: the advice does not convert it" \
    "  Then run again: boxa stop, and choose boxa-a_b" "$ERR"

# Another Container takes over the name after the proof.
similar
hook inspect <<< "[[ \"\$name \$fmt\" != 'boxa-a_b {{println'* ]] || afterwards='box boxa-a_b $ID9 $STARTED running'"
run_stop --all
assert_eq "proven legacy name, replaced after the proof: the other one is left alone" \
    "1 helper #1; helper #2; helper #4; rm #1; rm #2; rm #4; stop #1; stop #2; stop #4 #9 running" \
    "$RC $(sorted_actions) $(state_of boxa-a_b)"
assert_contains "proven legacy name, replaced after the proof: message" \
    "ERROR: boxa-a_b was replaced by another Container meanwhile. The other Container was left alone.
  To stop what runs there now: boxa stop, and choose boxa-a_b" "$ERR"

# A translated Project path, as Docker Desktop in WSL2 gives it, needs the look too.
translated="docker-desktop-bind-mounts/Ubuntu/$ID9"
for proof in "same 8:16 42" "no other" ""; do
    similar
    sed -i -e "s,\"/work/a_b:,\"/run/desktop/mnt/host/wsl/$translated:," "$F/marks/boxa-a_b"
    [ -z "$proof" ] || echo "$proof" > "$F/proof"
    run_stop --all
    if [ "$proof" = "same 8:16 42" ]; then
        assert_eq "legacy name, translated path with a proof: it is stopped" "0  1 none" \
            "$RC $ERR $(count "^stop $ID3\$" "$CALLS") $(state_of boxa-a_b)"
    else
        assert_eq "legacy name, translated path without a proof (${proof:-no WSL2}): only this one stays" \
            "1 INCOMPLETE: left alone and not stopped, see above: boxa-a_b 0 #3 running" \
            "$RC $(tail -n 1 <<< "$ERR") $(count "$ID3\$" "$(grep '^\(stop\|rm\) ' <<< "$CALLS")") $(state_of boxa-a_b)"
        assert_contains "legacy name, translated path without a proof (${proof:-no WSL2}): reason" \
            ", because $([ -n "$proof" ] && echo "the translated source of its Project path is a mount of something else" \
                || echo "Docker gave a translated source for its Project path, and that can be verified only in WSL2")." "$ERR"
    fi
    assert_eq "legacy name, translated path (${proof:-no WSL2}): the look is about its own path" \
        "stop-force-proof /mnt/wsl/$translated /work/a_b" "$(grep ^stop-force-proof <<< "$CALLS")"
done

# One missing or contradicting mark is no proof.
while IFS='~' read -r label edit code reason; do
    reset_case
    rm "$F/box/boxa-app"
    add 2 boxa-a-b
    add 3 boxa-a_b
    marks boxa-a_b
    [ -z "$edit" ] || sed -i -e "$edit" "$F/marks/boxa-a_b"
    [ -z "$code" ] || hook inspect <<< "[[ \"\$fmt\" != '{{println'* ]] || { $code; }"
    run_stop --all
    assert_eq "legacy name, $label: it is left alone and its neighbour is stopped" \
        "1 helper #2; stop #2; rm #2 #3 running" "$RC $(actions) $(state_of boxa-a_b)"
    assert_eq "legacy name, $label: the reason" "$(left_alone boxa-a_b 3 ", because $reason" a-b)
INCOMPLETE: left alone and not stopped, see above: boxa-a_b" "$ERR"
done <<EOT
hostname of the neighbour~s/^hostname .*/hostname "a-b"/~~its hostname is not a_b
name of the neighbour~s/NAME=a_b/NAME=a-b/~~it does not have exactly one BOXA_PROJECT_NAME=a_b
two Project names~/NAME=/p~~it does not have exactly one BOXA_PROJECT_NAME=a_b
directory of the neighbour~s,/work/a_b,/work/a-b,g~~its Project path does not belong to the Project a_b
Project path not mounted~/^bind "\/work/d~~the Project path is not mounted at the same path
volume of the neighbour~s/boxa-a_b-docker/boxa-a-b-docker/~~the volume boxa-a_b-docker is not mounted for its inner Docker
cut answer~\$d~~the answer of Docker is incomplete or has an unexpected form
marks with an error~~finish 1~Docker answered with an error about its marks
marks without an answer~~cost=900000~Docker did not answer in time about its marks
started again before the marks~~box boxa-a_b $ID3 $LATER running~it was started again meanwhile
EOT

reset_case
add 2 boxa-foo.bar
add 3 boxa-foo_bar
add 4 boxa-foo-bar
run_stop nosuch --clean
assert_eq "legacy names, unknown name with --clean: nothing is done" "1 " "$RC $(actions)"
no_clean="(not a name of a Project, --clean cannot be used for it)"
assert_contains "legacy names, unknown name with --clean: the list has the exact names" \
    "Existing Containers:
  boxa-app
  boxa-foo-bar
  boxa-foo.bar $no_clean
  boxa-foo_bar $no_clean
For a Project" "$ERR"

reset_case infra
add 2 boxa-foo-bar
add 3 boxa-A1-b2-C3
add 4 boxa-7
run_stop --all
assert_eq "valid names, all: all are stopped, Traefik and DNS are no odd names" \
    "0  4 stop boxa_traefik; rm boxa_traefik; stop boxa_dns; rm boxa_dns" \
    "$RC $ERR $(count '^Stopped:boxa-' "$OUT") $(actions | sed 's/.*#[1-4]; //')"

# --- A name that fits two Containers ----------------------------------------

# The Project a-b with data, and a Container with exactly the typed name.
two_names() {
    reset_case
    add 2 boxa-a-b
    add 3 "boxa-$1" "${2:-running}"
    touch "$F/volumes/boxa-a-b-history"
}
left_of_a_b() { [ ! -f "$F/volumes/boxa-a-b-history" ] || echo data; }
listings() { grep '^ps -a ' <<< "$CALLS" | sed 's/.*--filter \([^ ]*\) .*/\1/'; }

while IFS='|' read -r typed state; do
    for mode in "" --clean; do
        two_names "$typed" "$state"
        run_stop "$typed" ${mode:+"$mode"}
        label="both names, $typed $state${mode:+, clean}"
        assert_eq "$label: exit 1, nothing is done, the data stays" "1  #2 running #3 $state data" \
            "$RC $(actions) $(state_of boxa-a-b) $(state_of "boxa-$typed") $(left_of_a_b)"
        if [ -z "$mode" ]; then
            done_text="Nothing was stopped." again="boxa stop a-b" odd="not a name of a Project"
        else
            done_text="Nothing was stopped or deleted."
            again="boxa stop a-b --clean (deletes its data too)"
            odd="not a name of a Project, --clean cannot be used for it"
        fi
        assert_eq "$label: both are named, with the way to go on" \
            "ERROR: The name $typed fits two Containers, boxa-$typed and boxa-a-b. $done_text
  For boxa-a-b, the Project a-b: $again
  For boxa-$typed, $odd: boxa stop, and choose boxa-$typed
  The list offers a name that is not one of a Project only when all marks prove that it is a Boxa." "$ERR"
        assert_eq "$label: no output" "" "$OUT"
        assert_eq "$label: one question about both" "name=^(boxa-a-b|boxa-${typed//./\\.})\$" "$(listings)"
    done
done <<'EOT'
a_b|running
a.b|running
a_b|exited
EOT

two_names a_b
hook inspect <<< '[ "$name" != boxa-a_b ] || cost=900000'
run_stop a_b
assert_eq "both names, no details about the exact one: nothing is done" "1 " "$RC $(actions)"
assert_contains "both names, no details about the exact one: message" "ERROR: The name a_b fits two" "$ERR"

# Without an answer the converted name is not known to be the only one.
while IFS='|' read -r label mode code text; do
    two_names a_b
    rm "$F/box/boxa-a_b"
    hook ps <<< "[ -z \"\$all\" ] || $code"
    run_stop a_b ${mode:+"$mode"}
    assert_eq "converted name, $label: exit 1, nothing is done, the data stays" "1  #2 running data" \
        "$RC $(actions) $(state_of boxa-a-b) $(left_of_a_b)"
    assert_eq "converted name, $label: message" "$text" "$(head -n 1 <<< "$ERR")"
done <<'EOT'
silent listing||cost=900000|Docker did not answer in time. Nothing was stopped.
silent listing, clean|--clean|cost=900000|Docker did not answer in time. Nothing was stopped or deleted.
listing with an error||finish 1|Docker answered with an error or with unusable data, so it is not known which Containers there are. Nothing was stopped.
listing with an error, clean|--clean|finish 1|Docker answered with an error or with unusable data, so it is not known which Containers there are. Nothing was stopped or deleted.
EOT

two_names a_b
run_stop a-b
assert_eq "both names, the Project by its exact name: only its Container is stopped" \
    "0  helper #2; stop #2; rm #2 #3 running data" \
    "$RC $ERR $(actions) $(state_of boxa-a_b) $(left_of_a_b)"
assert_eq "both names, the Project by its exact name: the first question is the one of before" \
    "name=^boxa-a-b\$" "$(listings | head -n 1)"
assert_lacks "both names, the Project by its exact name: no question about the other" a_b "$CALLS"

for mode in "" --clean; do
    two_names a_b
    rm "$F/box/boxa-a_b"
    run_stop a_b ${mode:+"$mode"}
    if [ -z "$mode" ]; then
        expected="helper #2; stop #2; rm #2 data" result="Stopped:boxa-a-b"
    else
        expected="helper #2; stop #2; rm #2; volume boxa-a-b-history " result="Stopped + data removed:boxa-a-b"
    fi
    assert_eq "converted name alone${mode:+, clean}: its Container is stopped" "0  $expected" \
        "$RC $ERR $(actions) $(left_of_a_b)"
    assert_eq "converted name alone${mode:+, clean}: output" "Stopping Compose project: demo
Stopping container boxa-a-b...
$result" "$OUT"
done

# Similar names of which none is the typed one do not matter.
reset_case
add 2 boxa-foo.bar
add 3 boxa-foo_bar
add 4 boxa-foo-bar
run_stop foo_bar
assert_eq "a folder name with its own Container: that of the Project is not stopped either" \
    "1  #2 running #3 running #4 running" \
    "$RC $(actions) $(state_of boxa-foo.bar) $(state_of boxa-foo_bar) $(state_of boxa-foo-bar)"
assert_lacks "a folder name with its own Container: a third similar one is no choice" boxa-foo.bar "$ERR"
rm "$F/box/boxa-foo-bar"
: > "$F/calls"
run_stop foo.bar
assert_eq "a folder name without its Container: none of the similar ones is taken" \
    "1  #2 running #3 running" "$RC $(actions) $(state_of boxa-foo.bar) $(state_of boxa-foo_bar)"
assert_eq "a folder name without its Container: message" \
    "ERROR: There is no Container boxa-foo-bar. Nothing was stopped.
List the Containers: boxa ls (running), docker ps -a --filter name=boxa- (all)" "$ERR"
run_stop foo.bar --clean
assert_eq "a folder name without its Container, clean: nothing is done" "1 " "$RC $(actions)"
assert_eq "a folder name without its Container, clean: message" \
    "ERROR: There is no Container boxa-foo-bar. Nothing was stopped or deleted.
Existing Containers:
  boxa-app
  boxa-foo.bar (not a name of a Project, --clean cannot be used for it)
  boxa-foo_bar (not a name of a Project, --clean cannot be used for it)
For a Project without a Container: boxa remove foo-bar
(deletes its data, and its forge and SSH settings too)" "$ERR"

# A Container cannot have such a name, and it must not get into the filter.
reset_case
add 2 boxa-foo-bar
run_stop 'foo|.*bar'
assert_eq "a name that no Container can have: the Project is stopped as before" \
    "0  helper #2; stop #2; rm #2 name=^boxa-foo-bar\$" \
    "$RC $ERR $(actions) $(listings | head -n 1)"

# --- Idle Traefik and DNS ----------------------------------------------------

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
    # Traefik and DNS stop too when nothing runs any more, which is not the point.
    assert_eq "one of three, $label: actions" "$expected" \
        "$(sorted_actions | sed 's/; [sr][a-z]* boxa_[a-z]*//g')"
    assert_contains "one of three, $label: it is named" "$reason" "$ERR"
    assert_eq "one of three, $label: the others are reported" "Stopped:boxa-app
Stopped:boxa-gamma" "$(grep '^Stopped:boxa-' <<< "$OUT")"
    assert_contains "one of three, $label: the notification does not claim success" \
        "Boxes app, beta, gamma processed; shutdown or inner cleanup was incomplete" "$CALLS"
done <<EOT
frozen~exec~[ "\$name" != boxa-beta ] || cost=900000~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~boxa-beta did not answer within 10 s
silent inspect~inspect~[ "\$name:\$nth" != boxa-beta:1 ] || cost=900000~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~Docker did not answer in time about boxa-beta. Nothing of it was stopped.
inspect error at the start~inspect~[ "\$name:\$nth" != boxa-beta:1 ] || finish 1~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~boxa-beta could not be verified.
inspect error before its stop~inspect~[ "\$name:\$nth" != boxa-beta:5 ] || finish 1~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #3~boxa-beta could not be verified.
inspect error before its removal~inspect~[ "\$name:\$nth" != boxa-beta:6 ] || finish 1~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #2; stop #3~boxa-beta could not be verified.
refused stop~stop~[ "\$name" != boxa-beta ] || finish 1~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #2; stop #3~ERROR: Docker answered the stop of boxa-beta with an error. Its state is still running.
refused removal~rm~[ "\$name" != boxa-beta ] || finish 1~helper #1; helper #2; helper #3; rm #1; rm #2; rm #3; stop #1; stop #2; stop #3~ERROR: Docker answered the removal of outer Container boxa-beta with an error, so the removal is not confirmed.
killed worker~closeout-agent-browser-on-stop~[ "\$1" != boxa-beta ] || kill -KILL "\$PPID"~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~UNKNOWN: A step of the stop of boxa-beta ended without a result.
silent stop~stop~[ "\$name" != boxa-beta ] || { $still_running; }~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #2; stop #3~Docker did not confirm within 60 s that boxa-beta stopped.
lost client of the helper~exec~[ "\$name:\$step" != boxa-beta:cleanup ] || finish 137~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #3~UNKNOWN: The result of the inner cleanup of boxa-beta was lost. It may still run inside the Container.
unlimited stop timeout~inspect~[ "\$name" != boxa-beta ] || box boxa-beta $ID2 $STARTED running -1~helper #1; helper #3; rm #1; rm #3; stop #1; stop #3~ERROR: boxa-beta has an unlimited stop timeout
replaced~stop~[ "\$name" != boxa-beta ] || box boxa-beta $ID9 $STARTED running~helper #1; helper #2; helper #3; rm #1; rm #3; stop #1; stop #2; stop #3~boxa-beta was replaced by another Container meanwhile.
EOT

three
hook ps <<< "[ -z \"\$all\" ] || afterwards='box boxa-late $ID9 $STARTED running; box boxa-beta $(container_id 8) $STARTED running'"
run_stop --all
assert_eq "all: a Container that comes after the listing is not a target" \
    "1 helper #1; helper #3; rm #1; rm #3; stop #1; stop #3 #9 running" \
    "$RC $(sorted_actions) $(state_of boxa-late)"
assert_contains "all: one that took over a name after the listing is named" \
    "ERROR: boxa-beta was replaced by another Container meanwhile." "$ERR"

three
hook exec <<'EOT'
[[ "$name:$script" != boxa-beta:*/boxa-shutdown-inner || "$script" == test* ]] || answer 1
EOT
run_stop --all
assert_eq "one of three, failed inner cleanup: all are stopped and removed, exit 1" \
    "1 helper #1; helper #2; helper #3; rm #1; rm #2; rm #3; stop #1; stop #2; stop #3; 3" \
    "$RC $(sorted_actions | sed 's/; [sr][a-z]* boxa_[a-z]*//g'); $(count '^Stopped:boxa-' "$OUT")"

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

lab_wait_s="$(sed -n 's/^LIMIT = \([0-9]*\) .*/\1/p' "$REPO_DIR/scripts/t3-host-lab/stopping.py")"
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
run_stop --clean app
# 60 s more for six volumes, 30 s for ten lists and 8 s of graces for both.
assert_contains "long grace, clean: the deletion counts too" "stopping boxa-app can take up to 855 s." "$ERR"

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
    # inner_case <what `ps -aq` does> <what `inspect` does>
    # $inner_info is what `docker info` does, $inner_break runs before the check.
    inner_info='' inner_break=''
    inner_case() {
        reset_case
        mkdir -p "$F/inner/run" || setup_failed "cannot create the inner directory"
        "$PERL_BIN" -MSocket -e 'socket(S, PF_UNIX, SOCK_STREAM, 0) && bind(S, sockaddr_un($ARGV[0])) or die' \
            "$F/inner/run/docker.sock" || setup_failed "cannot create a socket"
        ln -s "$(type -P bash)" "$F/inner/bash"
        printf '#!/bin/bash\ncase "$1" in\ninfo) %s ;;\nps) %s ;;\ninspect) shift 5; %s ;;\nesac\n' \
            "$inner_info" "$1" "$2" > "$F/inner/docker"
        chmod +x "$F/inner/docker"
        hook exec <<EOT
if [ "\$step" = probe ]; then
    $inner_break
EOT
        cat >> "$F/hook.exec" <<'EOT'
    PATH="$F/inner" XDG_RUNTIME_DIR="$F/inner/run" INNER="$F/inner" "$@"
    finish "$?"
fi
EOT
        run_stop app
    }

    # web 170, db 10, unmanaged 90 + 10 + 75 = 175.
    inner_case 'printf "%s\n" a b c d e f' \
        '[ "$*" = "a b c d e f" ] || exit 1; printf "%s\n" "100|web" "70|web" "<nil>|db" "90|" "<no value>|<no value>" "75|"'
    assert_eq "configured grace: the largest sum of one group and 60 s" 235000 \
        "$(limit_of "$cleanup_call")"
    assert_eq "configured grace: the check prints nothing" "$healthy_out" "$OUT$ERR"

    inner_case 'printf "%s\n" a b' 'printf "%s\n" "20|web" "500|web"'
    assert_eq "configured grace of 520 s: the limit is 580 s" "0 580000" "$RC $(limit_of "$cleanup_call")"
    assert_contains "configured grace of 520 s: the note" "alone is 520 s. T3 Lab waits 480 s" "$ERR"

    inner_case : 'exit 1'
    assert_eq "no Inner containers: a valid grace of 0" "0 120000 " "$RC $(limit_of "$cleanup_call") $ERR"

    # One of two ended between the list and the inspect.
    inner_case 'echo a; [ -e "$INNER/again" ] || echo b' \
        'echo "500|web"; [ -e "$INNER/again" ] || { : > "$INNER/again"; exit 1; }'
    assert_eq "configured grace: one that ended meanwhile is read again" "0 560000" \
        "$RC $(limit_of "$cleanup_call")"

    inner_case 'printf "%s\n" a b' 'printf "%s\n" "20|web" "-1|web"'
    assert_eq "unlimited grace of an Inner container: nothing is done" "1  #1 running" \
        "$RC $(actions) $(state_of boxa-app)"
    assert_contains "unlimited grace of an Inner container: its own note" \
        "ERROR: An Inner container of boxa-app has an unlimited stop timeout, so no finite time limit is known for the cleanup. Stop and remove that Inner container yourself first.
  The inner cleanup was not started. The Container was not stopped or removed.
  Check: docker exec -u node $ID1 docker ps -a" "$ERR"

    # The proven failures inside keep the way of ADR 0035.
    for failure in socket daemon; do
        inner_info='' inner_break=''
        if [ "$failure" = daemon ]; then inner_info='exit 1'; else inner_break='rm "$F/inner/run/docker.sock"'; fi
        inner_case : :
        assert_eq "inner $failure: failure inside, outer stop and removal go on" \
            "1 stop #1; rm #1" "$RC $(actions)"
        assert_contains "inner $failure: its error" "ERROR: inner Docker $failure is un" "$ERR"
        assert_contains "inner $failure: the cleanup is called failed" "inner Docker cleanup failed for boxa-app;" "$ERR"
        assert_lacks "inner $failure: no marker" "boxa-stop-ack" "$ERR"
    done
    inner_info='' inner_break=''

    while IFS='~' read -r label list inspect; do
        inner_case "$list" "$inspect"
        assert_eq "unreadable grace, $label: nothing is done" "1  #1 running" "$RC $(actions) $(state_of boxa-app)"
        assert_contains "unreadable grace, $label: message" \
            "UNKNOWN: The configured stop grace of the Inner containers of boxa-app could not be read in full, so a safe time limit for their cleanup is not known.
  The inner cleanup was not started. The Container was not stopped or removed.
  Check: docker exec -u node $ID1 docker ps -a
  Then run again: boxa stop app" "$ERR"
        assert_lacks "unreadable grace, $label: no success is claimed" "Stopped" "$OUT"
    done <<'EOT'
ps fails~exit 1~printf "%s\n" "20|web" "500|web"
inspect fails~printf "%s\n" a b~exit 1
one row and an error~printf "%s\n" a b~echo "20|web"; exit 1
one row of two~printf "%s\n" a b~echo "20|web"
a row without a number~printf "%s\n" a b~printf "%s\n" "20|web" "x|web"
a negative number with a tail~printf "%s\n" a b~printf "%s\n" "20|web" "-1foo|web"
EOT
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

# run_on_terminal <keys> [args...]: like run_stop, on a pty of its own. With
# $prompt_text the keys come only after this text, and right before them the
# code in $at_prompt runs.
prompt_text='' at_prompt=''
run_on_terminal() {
    local keys="$1" command
    shift
    printf -v command '%q ' bash "$VIRTUAL/docker-run.sh" stop "$@"
    rm -f "$_TMPROOT/rc" "$_TMPROOT/out"
    # script(1) does not pass on every exit status. The writer stays until the
    # end, because the end of its output would be typed too. It reads what the
    # terminal has shown so far.
    # shellcheck disable=SC2094
    "${virtual_env[@]}" "$SCRIPT_BIN" -qc "$command; echo \$? > $_TMPROOT/rc" /dev/null \
        < <(
            if [ -n "$prompt_text" ]; then
                for _ in {1..100}; do
                    ! grep -qF -- "$prompt_text" "$_TMPROOT/out" 2>/dev/null || break
                    sleep 0.05
                done
                eval "$at_prompt"
            fi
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

    # Somebody replaces the Container while the picker waits for a person.
    replace_app="printf '%s\n' '$ID9|$STARTED|running|45' > \"\$F/box/boxa-app\""
    for args in "" --clean; do
        reset_case
        prompt_text="/q): " at_prompt="$replace_app"
        # shellcheck disable=SC2086 # An empty mode is no argument.
        run_on_terminal '1\napp\n' $args
        prompt_text=''
        assert_eq "replaced while the picker waits${args:+, clean}: it is left alone" \
            "1  #9 running routecert" "$RC $(actions) $(state_of boxa-app) $(data_state)"
        assert_contains "replaced while the picker waits${args:+, clean}: own error" \
            "ERROR: boxa-app was replaced by another Container meanwhile." "$OUT"
    done

    reset_case
    add 2 boxa-beta
    prompt_text="/q): " at_prompt="$replace_app"
    run_on_terminal 'a\n'
    prompt_text=''
    assert_eq "replaced while the picker waits, all: only the other one is stopped" \
        "1 helper #2; rm #2; stop #2 #9 running" "$RC $(sorted_actions) $(state_of boxa-app)"

    reset_case
    hook ps <<< '[ -z "$all" ] || finish 1'
    run_on_terminal '1\n'
    assert_eq "picker with an engine that answers with an error: no action, no picker" "1  0 0" \
        "$RC $(actions) $(count 'q) Cancel' "$OUT") $(count 'No boxa containers' "$OUT")"

    reset_case
    add 2 boxa-foo.bar
    run_on_terminal '1\n'
    assert_eq "picker with an odd name in the list: the chosen one is stopped by its own ID, the other one stays" \
        "0 helper #1; stop #1; rm #1 none #2 running" \
        "$RC $(actions) $(state_of boxa-app) $(state_of boxa-foo.bar)"
    assert_lacks "picker with an odd name in the list: it is only inspected" "$ID2" \
        "$(grep -v '^inspect ' <<< "$CALLS")"
    assert_eq "picker with an odd name in the list: the picker opens once" 1 "$(count 'q) Cancel' "$OUT")"
    assert_contains "picker with an odd name in the list: it is named above the list with its state" \
        "LEFT ALONE: boxa-foo.bar, its state is running. Nothing of it was stopped:" "${OUT%%"  1) "*}"
    assert_lacks "picker with an odd name in the list: it is not offered" ") boxa-foo.bar" "$OUT"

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
else
    printf 'SKIP  picker: this host has no script(1)\n'
fi

# --- The real bounded calls ---------------------------------------------------

reset_case
touch "$F/old"
hook exec <<'EOT'
if [ "$script" = 'bash -s' ]; then
    echo "streamed $(cksum)" >> "$F/calls"
    printf 'first\nsecond without a line end'
    echo "WARNING: odd" >&2
    answer 0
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

# The process that waits for the client is killed: its status is lost, and a
# lost status is not a failed cleanup.
reset_case
hook exec <<< '[[ "$script" != */boxa-shutdown-inner || "$script" == test* ]] || kill -KILL "$PPID"'
RC=0
"${cli_env[@]}" bash "$REAL/docker-run.sh" stop app > "$_TMPROOT/out" 2> "$_TMPROOT/err" </dev/null || RC=$?
OUT="$(< "$_TMPROOT/out")" ERR="$(< "$_TMPROOT/err")" CALLS="$(< "$F/calls")"
assert_unknown "real calls, lost status" "The inner cleanup of boxa-app did not finish" "helper #1"

# The client itself is lost, not its parent, which reports 137. Nothing after
# that, and all data stays.
run_real() {
    RC=0
    "${cli_env[@]}" bash "$REAL/docker-run.sh" stop "$@" \
        > "$_TMPROOT/out" 2> "$_TMPROOT/err" </dev/null || RC=$?
    OUT="$(< "$_TMPROOT/out")" ERR="$(< "$_TMPROOT/err")" CALLS="$(< "$F/calls")"
}
while IFS='|' read -r label condition done_before name checks undone; do
    reset_case
    [ "$label" != "streamed helper" ] || touch "$F/old"
    hook exec <<< "[ ! $condition ] || kill -KILL \$\$"
    run_real app --clean
    assert_lost "real calls, killed client, $label" "$name" "$undone" "$done_before" --clean
done < <(lost_steps)

reset_case
add 2 boxa-beta
hook exec <<< '[ "$name:$step" != boxa-app:cleanup ] || kill -KILL $$'
run_real --all
assert_eq "real calls, killed client, all: only the other one is stopped" \
    "1 helper #1; helper #2; rm #2; stop #2 #1 running" "$RC $(sorted_actions) $(state_of boxa-app)"
assert_eq "real calls, killed client, all: only the other one is reported" "Stopped:boxa-beta" \
    "$(grep '^Stopped' <<< "$OUT")"
assert_contains "real calls, killed client, all: note" \
    "UNKNOWN: The result of the inner cleanup of boxa-app was lost." "$ERR"

reset_case
hook exec <<< '[ "$step" != cleanup ] || { echo "ERROR: helper" >&2; answer 1; }'
run_real app --clean
assert_eq "real calls, the helper fails inside: ADR 0035 goes on" \
    "1 helper #1; stop #1; rm #1; $volumes deleted" "$RC $(actions) $(data_state)"
assert_eq "real calls, the helper fails inside: errors" "ERROR: helper
ERROR: inner Docker cleanup failed for boxa-app; continuing with outer Container shutdown.
ERROR: boxa-app had shutdown or inner cleanup errors." "$ERR"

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

    # The main process is killed during the last question before the local files,
    # and the answer to it still comes.
    reset_case
    hook ps <<'EOT'
if [ -n "$all" ] && after '^volume rm boxa-app-t3$'; then
    echo "$$" > "$F/stalled.new"
    mv "$F/stalled.new" "$F/stalled.$$"
    until [ -e "$F/go-on" ]; do sleep 0.02; done
fi
EOT
    start_cli 1 app --clean
    assert_eq "killed before the files: all volumes are deleted, both files are there" \
        "helper #1; stop #1; rm #1; $volumes routecert" "$(actions) $(data_state)"
    kill -KILL "$CLI"
    status=0
    wait "$CLI" 2>/dev/null || status=$?
    : > "$F/go-on"
    wait_until_left_nothing 4000
    end_leftovers
    assert_eq "killed before the files: the main process is gone, nothing is left" "137 " "$status $LEFT"
    assert_eq "killed before the files: both stay, no call followed" "routecert $(count . "$CALLS")" \
        "$(data_state) $(count . "$(< "$F/calls")")"
    assert_lacks "killed before the files: no success is claimed" "Stopped" "$(< "$CLI_OUT")"
    assert_contains "killed before the files: what stays is said" \
        "The boxa process was ended meanwhile." "$(< "$CLI_OUT")"

    # The main process is killed during the last deletion. It cannot be taken
    # back, but nothing is reported as done and nothing new starts after it.
    reset_case infra
    touch "$config/traefik/dynamic/app-tls.yml"
    real_rm="$(readlink "$FAKE_BIN/rm")"
    mv "$FAKE_BIN/rm" "$_TMPROOT/rm.off"
    make_fake "$FAKE_BIN/rm" <<EOT
if [[ "\$*" == *app-tls.yml ]]; then
    echo "\$\$" > "$F/stalled.new"
    mv "$F/stalled.new" "$F/stalled.\$\$"
    until [ -e "$F/go-on" ]; do sleep 0.02; done
fi
exec "$real_rm" "\$@"
EOT
    start_cli 1 app --clean
    kill -KILL "$CLI"
    status=0
    wait "$CLI" 2>/dev/null || status=$?
    before="$(actions) $(find "$config/traefik/dynamic" -name app-tls.yml | grep -c .)"
    : > "$F/go-on"
    wait_until_left_nothing 4000
    end_leftovers
    "$real_rm" "$FAKE_BIN/rm"
    mv "$_TMPROOT/rm.off" "$FAKE_BIN/rm"
    assert_eq "killed during the last file: it waited there" "137 helper #1; stop #1; rm #1; $volumes 1 " \
        "$status $before $LEFT"
    assert_eq "killed during the last file: that deletion finished, no call followed" "0 $(count . "$CALLS")" \
        "$(find "$config/traefik/dynamic" -name app-tls.yml | grep -c .) $(count . "$(< "$F/calls")")"
    assert_lacks "killed during the last file: no success is claimed" "Stopped" "$(< "$CLI_OUT")"
    assert_lacks "killed during the last file: nothing about Traefik and DNS" "boxa_" "$(< "$CLI_OUT")"
    assert_contains "killed during the last file: it says so" \
        "The boxa process was ended meanwhile. The work on boxa-app ends here without a final result." "$(< "$CLI_OUT")"

    # The same during a removal of a batch.
    reset_case infra
    add 2 boxa-beta
    hook rm <<'EOT'
echo "$$" > "$F/stalled.new"
mv "$F/stalled.new" "$F/stalled.$$"
until [ -e "$F/go-on" ]; do sleep 0.02; done
EOT
    start_cli 1 --all
    kill -KILL "$CLI"
    wait "$CLI" 2>/dev/null
    : > "$F/go-on"
    wait_until_left_nothing 4000
    end_leftovers
    assert_eq "killed during a removal, all: it finished, the next one was not started" "none #2 exited " \
        "$(state_of boxa-app) $(state_of boxa-beta) $LEFT"
    assert_eq "killed during a removal, all: no call followed" "$CALLS" "$(< "$F/calls")"
    assert_lacks "killed during a removal, all: no success is claimed" "Stopped" "$(< "$CLI_OUT")"
    assert_lacks "killed during a removal, all: nothing about Traefik and DNS" "boxa_" "$(< "$CLI_OUT")"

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
