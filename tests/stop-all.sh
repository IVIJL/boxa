#!/bin/bash
# Plain-bash tests for `boxa stop --all` and for `boxa stop` without a terminal.
# Usage: bash tests/stop-all.sh

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT

TEST_BOXA_DIR="$_TMPROOT/boxa"
mkdir -p "$TEST_BOXA_DIR/scripts" "$_TMPROOT/bin" "$_TMPROOT/home"
cp "$SCRIPT_DIR/../docker-run.sh" "$TEST_BOXA_DIR/docker-run.sh"
cp -R "$SCRIPT_DIR/../lib" "$TEST_BOXA_DIR/lib"
cp -R "$SCRIPT_DIR/../config" "$TEST_BOXA_DIR/config"
cp -R "$SCRIPT_DIR/../scripts/mcp" "$TEST_BOXA_DIR/scripts/mcp"
mkdir -p "$TEST_BOXA_DIR/scripts/hooks"
cp "$SCRIPT_DIR/../scripts/hooks/boxa-identity-context.sh" "$TEST_BOXA_DIR/scripts/hooks/"
cp "$SCRIPT_DIR/../scripts/shutdown-inner-containers.sh" "$TEST_BOXA_DIR/scripts/"

# The Docker fixture below starts with no Traefik. Match its empty network
# even on a developer host already running Boxa on loopback ports 80/443.
printf '#!/bin/sh\nexit 0\n' > "$_TMPROOT/bin/ss"
chmod +x "$_TMPROOT/bin/ss"

# The two Containers have full IDs. A file state/<name> holds `running` or
# `exited` and is gone after the removal.
ID_ALPHA="$(printf 'a%063d' 1)"
ID_BETA="$(printf 'b%063d' 2)"
export ID_ALPHA ID_BETA

cat > "$_TMPROOT/bin/docker" <<'STUB'
#!/bin/bash
printf '%s\n' "$*" >> "$BOXA_STOP_TEST_DOCKER_LOG"

# Set name, id and state of the Container with this name or full ID.
load() {
    case "$1" in
        "$ID_ALPHA"|boxa-alpha) name=boxa-alpha id="$ID_ALPHA" ;;
        "$ID_BETA"|boxa-beta) name=boxa-beta id="$ID_BETA" ;;
        *) name='' id='' ;;
    esac
    state="$(cat "$BOXA_STOP_TEST_STATE/${name:-none}" 2>/dev/null)"
}

case "${1:-}" in
    ps)
        # bash writes line by line, and `grep -q` leaves after the first match.
        # The real docker writes once, so a broken pipe must not end this one.
        trap '' PIPE
        exec 2>/dev/null
        if [ "${BOXA_STOP_TEST_RUNNING_ATTACH:-}" = true ]; then
            if [[ " $* " == *" name=^boxa-up-project$ "* ]]; then
                printf '%s\n' running-id
            fi
            exit 0
        fi
        if [ "${BOXA_STOP_TEST_UP:-}" = true ]; then
            exit 0
        fi
        if [[ " $* " == *" -a "* ]]; then
            if [ "${BOXA_STOP_TEST_FAIL_LIST:-}" = true ]; then
                exit 1
            fi
            [ "${BOXA_STOP_TEST_EMPTY:-}" != true ] || exit 0
            filter=.
            for arg in "$@"; do
                case "$arg" in name=*|id=*) filter="${arg#*=}" ;; esac
            done
            for container in boxa-alpha boxa-beta boxa_traefik boxa_dns; do
                load "$container"
                [ -n "$state" ] || [[ "$container" == boxa_* ]] || continue
                [ -n "$id" ] || id="$(printf 'c%063d' 3)"
                [[ "$container" =~ $filter || "$id" = "$filter" ]] || continue
                printf '%s\t%s\n' "$container" "$id"
            done
        elif [[ " $* " == *" name=^boxa- "* ]]; then
            if [ ! -f "$BOXA_STOP_TEST_STOPPED" ]; then
                printf '%s\n' boxa-alpha boxa-beta
            elif [ "${BOXA_STOP_TEST_REMAINING:-}" = true ]; then
                printf '%s\n' boxa-beta
            fi
        else
            printf '%s\n' boxa_traefik boxa_dns
        fi
        exit 0
        ;;
    exec)
        if [ "${BOXA_STOP_TEST_RUNNING_ATTACH:-}" = true ]; then
            exit 0
        fi
        if [ "${BOXA_STOP_TEST_UP:-}" = true ] && [[ " $* " == *" stat -c %U /proc/1 "* ]]; then
            printf '%s\n' node
            exit 0
        fi
        if [ "${2:-}" = -u ] && [ "${3:-}" = root ] \
            && [ "${5:-}" = test ] && [ "${6:-}" = -f ]; then
            exit 1
        fi
        # The steps of the inner cleanup: `bash -c <script> boxa-stop <nonce>
        # <step> [command]`. Each one acknowledges its own end.
        while [ "$#" -gt 0 ] && [ "$1" != boxa-stop ]; do
            case "$1" in "$ID_ALPHA") project=alpha ;; "$ID_BETA") project=beta ;; esac
            shift
        done
        nonce="${2:-}" step="${3:-}" result=''
        case "$step" in
            probe) result=grace-0 ;;
            helper)
                result=present
                [ "${BOXA_STOP_TEST_HELPER_MISSING:-}" != true ] || result=absent
                ;;
            cleanup)
                result=0
                if [ "${BOXA_STOP_TEST_INNER_FAIL_PROJECT:-none}" = "$project" ]; then
                    result=1
                elif [ "${BOXA_STOP_TEST_HELPER_MISSING:-}" = true ] && [ "$4" != bash ]; then
                    result=127
                fi
                ;;
        esac
        [ -z "$result" ] || printf '\nboxa-stop-ack %s %s %s end\n' "$nonce" "$step" "$result" >&2
        ;;
    inspect)
        if [ "${BOXA_STOP_TEST_UP:-}" = true ] && [[ "$*" == *".State.Status"* ]]; then
            printf '%s\n' running
            exit 0
        fi
        # A start asks for the Project path before it attaches.
        if [ "${BOXA_STOP_TEST_RUNNING_ATTACH:-}" = true ] && [[ "$*" == *'.Config.Env'*'.HostConfig.Binds'* ]]; then
            printf '%s\n' running-id "env BOXA_PROJECT_HOST_PATH=$BOXA_STOP_TEST_RUNNING_PATH"
            exit 0
        fi
        load "${*: -1}"
        if [ -n "$state" ] && [[ "$*" == *'.State.StartedAt'*'{{json (index .Config "StopTimeout")}}'* ]]; then
            printf '%s /%s 2026-12-28T10:00:00.123456789Z %s 45\n' "$id" "$name" "$state"
            exit 0
        fi
        exit 1
        ;;
    volume)
        if [ "${2:-}" = ls ]; then
            printf 'boxa-alpha-%s\n' history docker gh glab jobs t3 other-gh
        fi
        ;;
    stop)
        load "$2"
        if [ "$name" = boxa-alpha ] && [ "${BOXA_STOP_TEST_FAIL_BATCH:-}" = true ]; then
            exit 1
        fi
        [ -z "$name" ] || echo exited > "$BOXA_STOP_TEST_STATE/$name"
        if [ "$name" = boxa-alpha ]; then
            : > "$BOXA_STOP_TEST_STOPPED"
            # Partial failure: the batch stopped, but one Container vanished
            # mid-run, so docker itself still exits non-zero.
            if [ "${BOXA_STOP_TEST_FAIL_PARTIAL:-}" = true ]; then
                exit 1
            fi
        fi
        ;;
    rm)
        load "$2"
        if [ -n "${BOXA_STOP_TEST_FAIL_RM_PROJECT:-}" ] \
            && [ "$name" = "boxa-${BOXA_STOP_TEST_FAIL_RM_PROJECT}" ]; then
            exit 1
        fi
        [ -z "$name" ] || rm -f "$BOXA_STOP_TEST_STATE/$name"
        ;;
esac
STUB

cat > "$_TMPROOT/bin/curl" <<'STUB'
#!/bin/bash
[ "${BOXA_STOP_TEST_DAEMON_REACHABLE:-true}" = true ] || exit 7
case "${*: -1}" in
    */v1/status)
        printf '%s\n' '{"activeHolders":[],"isInhibited":false}'
        ;;
esac
STUB

cat > "$TEST_BOXA_DIR/scripts/closeout-agent-browser-on-stop.sh" <<'STUB'
#!/bin/bash
if [ "${BOXA_STOP_TEST_PREP_BARRIER:-}" = true ]; then
    printf 'begin:%s\n' "$1" >> "$BOXA_STOP_TEST_PREP_LOG"
    : > "$BOXA_STOP_TEST_PREP_DIR/$1"
    while [ "$(find "$BOXA_STOP_TEST_PREP_DIR" -type f | wc -l)" -lt 2 ]; do
        sleep 0.01
    done
    printf 'end:%s\n' "$1" >> "$BOXA_STOP_TEST_PREP_LOG"
fi
printf '%s\n' "$1" >> "$BOXA_STOP_TEST_CLOSEOUT_LOG"
STUB

cat > "$TEST_BOXA_DIR/scripts/deliver-allow-for-notification.sh" <<'STUB'
#!/bin/bash
printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" \
    >> "$BOXA_STOP_TEST_NOTIFICATION_LOG"
STUB

printf '%s\n' '#!/bin/sh' 'exit 0' > "$_TMPROOT/bin/setsid"
chmod +x "$TEST_BOXA_DIR/docker-run.sh" "$_TMPROOT/bin/docker" "$_TMPROOT/bin/curl" \
    "$_TMPROOT/bin/setsid" \
    "$TEST_BOXA_DIR/scripts/closeout-agent-browser-on-stop.sh" \
    "$TEST_BOXA_DIR/scripts/deliver-allow-for-notification.sh"

export BOXA_STOP_TEST_DOCKER_LOG="$_TMPROOT/docker.log"
export BOXA_STOP_TEST_STOPPED="$_TMPROOT/stopped"
export BOXA_STOP_TEST_STATE="$_TMPROOT/state"
export BOXA_STOP_TEST_CLOSEOUT_LOG="$_TMPROOT/closeout.log"
export BOXA_STOP_TEST_NOTIFICATION_LOG="$_TMPROOT/notification.log"
export BOXA_STOP_TEST_PREP_DIR="$_TMPROOT/prep"
export BOXA_STOP_TEST_PREP_LOG="$_TMPROOT/prep.log"

fail_count=0

run_boxa() {
    HOME="$_TMPROOT/home" PATH="$_TMPROOT/bin:$PATH" \
        bash "$TEST_BOXA_DIR/docker-run.sh" "$@"
}

reset_case() {
    rm -f "$BOXA_STOP_TEST_DOCKER_LOG" "$BOXA_STOP_TEST_STOPPED" \
        "$BOXA_STOP_TEST_CLOSEOUT_LOG" "$BOXA_STOP_TEST_NOTIFICATION_LOG" \
        "$BOXA_STOP_TEST_PREP_LOG"
    rm -rf "$BOXA_STOP_TEST_PREP_DIR"
    mkdir -p "$BOXA_STOP_TEST_PREP_DIR" "$BOXA_STOP_TEST_STATE"
    echo running > "$BOXA_STOP_TEST_STATE/boxa-alpha"
    echo running > "$BOXA_STOP_TEST_STATE/boxa-beta"
    unset BOXA_STOP_TEST_EMPTY BOXA_STOP_TEST_FAIL_BATCH BOXA_STOP_TEST_FAIL_LIST \
        BOXA_STOP_TEST_FAIL_PARTIAL BOXA_STOP_TEST_PREP_BARRIER \
        BOXA_STOP_TEST_REMAINING BOXA_STOP_TEST_UP BOXA_STOP_TEST_DAEMON_REACHABLE \
        BOXA_STOP_TEST_RUNNING_ATTACH BOXA_STOP_TEST_RUNNING_PATH BOXA_STOP_TEST_INNER_FAIL_PROJECT \
        BOXA_STOP_TEST_FAIL_RM_PROJECT BOXA_STOP_TEST_HELPER_MISSING
}

line_count() {
    local pattern="$1" file="$2"
    [ -f "$file" ] || { printf '0'; return; }
    grep -c -- "$pattern" "$file" || true
}

installed_helper_count() {
    line_count '^exec -u node [ab][0-9]\{63\} .* cleanup /usr/local/bin/boxa-shutdown-inner$' \
        "$BOXA_STOP_TEST_DOCKER_LOG"
}

assert_eq() {
    local label="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        printf 'PASS  %s\n' "$label"
    else
        printf 'FAIL  %s\n      expected: %q\n      actual:   %q\n' \
            "$label" "$expected" "$actual"
        fail_count=$((fail_count + 1))
    fi
}

assert_contains() {
    local label="$1" needle="$2" haystack="$3"
    if [[ "$haystack" == *"$needle"* ]]; then
        printf 'PASS  %s\n' "$label"
    else
        printf 'FAIL  %s\n      missing: %q\n      actual:  %q\n' \
            "$label" "$needle" "$haystack"
        fail_count=$((fail_count + 1))
    fi
}

reset_case
export BOXA_STOP_TEST_UP=true
up_project="$_TMPROOT/up-project"
mkdir -p "$up_project"
up_output="$(run_boxa "$up_project" 2>&1)"
up_rc=$?
assert_eq "fresh Container start exits successfully" "0" "$up_rc"
assert_contains "legacy image gets a read-only SessionStart reader" \
    "$TEST_BOXA_DIR/scripts/hooks/boxa-identity-context.sh:/usr/local/bin/boxa-identity-context.sh:ro" \
    "$(cat "$BOXA_STOP_TEST_DOCKER_LOG")"
if [ "$up_rc" -ne 0 ]; then
    printf '%s\n' "$up_output"
fi

reader="$TEST_BOXA_DIR/scripts/hooks/boxa-identity-context.sh"
mv "$reader" "$reader.bak"
fallback_output="$(run_boxa "$up_project" 2>&1)"
assert_eq "missing reader keeps image defaults" 0 "$?"
assert_contains "legacy fallback is visible" "SessionStart reader missing" "$fallback_output"
ln -s "$reader.bak" "$reader"
redirect_output="$(run_boxa "$up_project" 2>&1)"
assert_eq "redirected reader fails closed" 1 "$?"
assert_contains "redirected reader rejected" "Cannot verify" "$redirect_output"
unlink "$reader"
mv "$reader.bak" "$reader"

reset_case
export BOXA_STOP_TEST_RUNNING_ATTACH=true
running_project="$_TMPROOT/up-project"
export BOXA_STOP_TEST_RUNNING_PATH="$running_project"
mkdir -p "$running_project"
running_output="$(run_boxa "$running_project" 2>&1)"
running_rc=$?
assert_eq "attach to a running Container exits successfully" "0" "$running_rc"
if [ "$running_rc" -ne 0 ]; then
    printf '%s\n' "$running_output"
fi

reset_case
export BOXA_STOP_TEST_UP=true
export BOXA_STOP_TEST_DAEMON_REACHABLE=false
unreachable_up_project="$_TMPROOT/unreachable-up-project"
unreachable_up_errors="$_TMPROOT/unreachable-up-errors"
mkdir -p "$unreachable_up_project"
run_boxa "$unreachable_up_project" >/dev/null 2>"$unreachable_up_errors"
unreachable_up_rc=$?
assert_eq "unreachable daemon does not fail Container start" "0" "$unreachable_up_rc"
assert_eq "unreachable daemon is silent during Container start" "" \
    "$(cat "$unreachable_up_errors")"

reset_case
export BOXA_STOP_TEST_PREP_BARRIER=true
run_boxa stop --all >/dev/null 2>&1
parallel_rc=$?
assert_eq "parallel Container prep completes" "0" "$parallel_rc"
assert_eq "both Container preparations start before either finishes" "2" \
    "$(sed -n '/^end:/q; /^begin:/p' "$BOXA_STOP_TEST_PREP_LOG" | wc -l)"
assert_eq "explicit stop-all invokes the inner shutdown helper" "2" \
    "$(installed_helper_count)"

reset_case
export BOXA_STOP_TEST_PREP_BARRIER=true
export BOXA_PICKER_FZF=0
export BOXA_PICKER_TEST_CHOICE=a
run_boxa stop >/dev/null 2>&1
interactive_parallel_rc=$?
assert_eq "interactive Stop all completes" "0" "$interactive_parallel_rc"
assert_eq "interactive Stop all preparations run concurrently" "2" \
    "$(sed -n '/^end:/q; /^begin:/p' "$BOXA_STOP_TEST_PREP_LOG" | wc -l)"
assert_eq "interactive Stop all stops each Container in its own invocation" "2" \
    "$(line_count '^stop [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "interactive Stop all invokes the inner shutdown helper" "2" \
    "$(installed_helper_count)"
unset BOXA_PICKER_FZF BOXA_PICKER_TEST_CHOICE

reset_case
mkdir -p "$_TMPROOT/home/.config/boxa/traefik/dynamic" \
    "$_TMPROOT/home/.config/boxa/certs"
route_artifact="$_TMPROOT/home/.config/boxa/traefik/dynamic/boxa-alpha-3000.yml"
tls_artifact="$_TMPROOT/home/.config/boxa/traefik/dynamic/alpha-tls.yml"
cert_artifact="$_TMPROOT/home/.config/boxa/certs/alpha.pem"
: > "$route_artifact"
: > "$tls_artifact"
: > "$cert_artifact"
plain_output="$(run_boxa stop --all 2>&1)"
plain_rc=$?
assert_eq "--all exits successfully" "0" "$plain_rc"
assert_eq "each outer Container stops in its own docker invocation" "2" \
    "$(line_count '^stop [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "outer stops do not override the configured timeout" "0" \
    "$(line_count '^stop -t ' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "each Container runs its pre-stop closeout" "2" \
    "$(line_count '^boxa-' "$BOXA_STOP_TEST_CLOSEOUT_LOG")"
assert_contains "--all reports the first stopped Container" \
    "Stopped:boxa-alpha" "$plain_output"
assert_contains "--all reports the second stopped Container" \
    "Stopped:boxa-beta" "$plain_output"
assert_eq "--all stops idle Traefik" "1" \
    "$(line_count '^stop boxa_traefik$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "--all stops idle DNS" "1" \
    "$(line_count '^stop boxa_dns$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "--all does not remove volumes" "0" \
    "$(line_count '^volume rm ' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "--all preserves route YAMLs" "present" \
    "$([ -f "$route_artifact" ] && printf present || printf missing)"
assert_eq "--all preserves HTTPS route artifacts" "present" \
    "$([ -f "$tls_artifact" ] && printf present || printf missing)"
assert_eq "--all preserves HTTPS certificates" "present" \
    "$([ -f "$cert_artifact" ] && printf present || printf missing)"
assert_eq "--all without reason sends no notification" "0" \
    "$(line_count '.' "$BOXA_STOP_TEST_NOTIFICATION_LOG")"

reset_case
export BOXA_STOP_TEST_REMAINING=true
run_boxa stop alpha >/dev/null 2>&1
remaining_rc=$?
assert_eq "single stop with a remaining Container succeeds" "0" "$remaining_rc"
assert_eq "named stop invokes the inner shutdown helper" "1" \
    "$(installed_helper_count)"
assert_eq "named outer stop uses its configured timeout" "1" \
    "$(line_count "^stop $ID_ALPHA\$" "$BOXA_STOP_TEST_DOCKER_LOG")"

reset_case
export BOXA_STOP_TEST_HELPER_MISSING=true
mixed_version_output="$(run_boxa stop alpha 2>&1)"
mixed_version_rc=$?
assert_eq "named stop supports a pre-feature running Container" "0" \
    "$mixed_version_rc"
assert_eq "missing installed helper falls back to the current checkout helper" "1" \
    "$(line_count "^exec -i -u node $ID_ALPHA .* cleanup bash -s\$" "$BOXA_STOP_TEST_DOCKER_LOG")"
if [ "$mixed_version_rc" -ne 0 ]; then
    printf '%s\n' "$mixed_version_output"
fi

reset_case
export BOXA_STOP_TEST_DAEMON_REACHABLE=false
unreachable_errors="$_TMPROOT/unreachable-errors"
run_boxa stop --all >/dev/null 2>"$unreachable_errors"
unreachable_rc=$?
assert_eq "unreachable daemon does not fail stop" "0" "$unreachable_rc"
assert_eq "unreachable daemon is silent" "" "$(cat "$unreachable_errors")"

reset_case
reason_output="$(run_boxa stop --reason presleep --all 2>&1)"
reason_rc=$?
assert_eq "--reason parses before --all" "0" "$reason_rc"
assert_contains "reasoned stop still completes" "Stopped:boxa-beta" "$reason_output"
expected_notification=$'--notification\tBoxa closeout: presleep\tBoxes alpha, beta stopped before shutdown\t/var/log/boxa'
actual_notification="$(sed -n '1p' "$BOXA_STOP_TEST_NOTIFICATION_LOG")"
assert_eq "--reason triggers the Closeout notification" \
    "$expected_notification" "$actual_notification"

reset_case
project_output="$(run_boxa stop --all alpha 2>&1)"
project_rc=$?
assert_eq "--all with a project exits non-zero" "1" "$project_rc"
assert_contains "--all with a project has a clear error" \
    "boxa stop --all does not accept a project name." "$project_output"
assert_eq "rejected --all does not stop a Container" "0" \
    "$(line_count '^stop ' "$BOXA_STOP_TEST_DOCKER_LOG")"

reset_case
clean_output="$(run_boxa stop --clean --all 2>&1)"
clean_rc=$?
assert_eq "--all rejects cleanup semantics" "1" "$clean_rc"
assert_contains "--all cleanup rejection is clear" \
    "boxa stop --all does not support --clean." "$clean_output"

reset_case
mkdir -p "$_TMPROOT/home/.config/boxa/traefik/dynamic" \
    "$_TMPROOT/home/.config/boxa/certs"
named_route="$_TMPROOT/home/.config/boxa/traefik/dynamic/boxa-alpha-3000.yml"
named_tls="$_TMPROOT/home/.config/boxa/traefik/dynamic/alpha-tls.yml"
named_cert="$_TMPROOT/home/.config/boxa/certs/alpha.pem"
: > "$named_route"
: > "$named_tls"
: > "$named_cert"
# Without a terminal the picker's test hook must not lead to deleted data.
export BOXA_PICKER_FZF=0
export BOXA_PICKER_TEST_CHOICE=a
unnamed_clean_output="$(run_boxa stop --clean 2>&1)"
unnamed_clean_rc=$?
unset BOXA_PICKER_FZF BOXA_PICKER_TEST_CHOICE
assert_eq "clean without a name and a terminal exits non-zero" "1" "$unnamed_clean_rc"
assert_contains "clean without a name and a terminal has a clear error" \
    "boxa stop --clean needs the name of the Project without a terminal." \
    "$unnamed_clean_output"
assert_eq "clean without a name and a terminal touches no Container and no volume" "0" \
    "$(line_count '^\(stop\|rm\|volume rm\) ' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "clean without a name and a terminal keeps route YAMLs" present \
    "$([ -f "$named_route" ] && printf present || printf missing)"

named_clean_output="$(run_boxa stop --clean alpha 2>&1)"
named_clean_rc=$?
assert_eq "named clean exits successfully" "0" "$named_clean_rc"
assert_contains "named clean reports removed data" \
    "Stopped + data removed:boxa-alpha" "$named_clean_output"
assert_eq "named clean removes the six project volumes" "6" \
    "$(line_count '^volume rm boxa-alpha-' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "named clean removes no volume of another Project" "6" \
    "$(line_count '^volume rm ' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "named clean removes the Project T3 volume" "1" \
    "$(line_count '^volume rm boxa-alpha-t3$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "named clean removes route YAMLs" missing \
    "$([ -f "$named_route" ] && printf present || printf missing)"
assert_eq "named clean removes HTTPS route artifacts" missing \
    "$([ -f "$named_tls" ] && printf present || printf missing)"
assert_eq "named clean removes HTTPS certificates" missing \
    "$([ -f "$named_cert" ] && printf present || printf missing)"

reset_case
export BOXA_STOP_TEST_FAIL_BATCH=true
run_boxa stop --all >/dev/null 2>&1
failure_rc=$?
assert_eq "docker stop failure exits non-zero" "1" "$failure_rc"
assert_eq "failed stop does not send a completion notification" "0" \
    "$(line_count '.' "$BOXA_STOP_TEST_NOTIFICATION_LOG")"

reset_case
mkdir -p "$_TMPROOT/home/.config/boxa/traefik/dynamic" \
    "$_TMPROOT/home/.config/boxa/certs"
partial_route="$_TMPROOT/home/.config/boxa/traefik/dynamic/boxa-alpha-3000.yml"
partial_cert="$_TMPROOT/home/.config/boxa/certs/alpha.pem"
: > "$partial_route"
: > "$partial_cert"
export BOXA_STOP_TEST_FAIL_PARTIAL=true
partial_output="$(run_boxa stop --clean alpha 2>&1)"
partial_rc=$?
assert_eq "named clean returns non-zero after a failed docker stop" "1" "$partial_rc"
assert_contains "failed named clean still cleans the Container" \
    "Stopped + data removed:boxa-alpha" "$partial_output"
assert_contains "failed named clean reports the error" \
    "ERROR: boxa-alpha had shutdown or inner cleanup errors." "$partial_output"
assert_eq "failed named clean still removes the swept Container" "1" \
    "$(line_count '^rm [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "failed named clean still removes the project volumes" "6" \
    "$(line_count '^volume rm boxa-alpha-' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "failed named clean still removes route YAMLs" missing \
    "$([ -f "$partial_route" ] && printf present || printf missing)"
assert_eq "failed named clean still removes HTTPS certificates" missing \
    "$([ -f "$partial_cert" ] && printf present || printf missing)"
assert_eq "failed named clean still stops idle Traefik" "1" \
    "$(line_count '^stop boxa_traefik$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "failed named clean still stops idle DNS" "1" \
    "$(line_count '^stop boxa_dns$' "$BOXA_STOP_TEST_DOCKER_LOG")"

reset_case
: > "$partial_route"
: > "$partial_cert"
export BOXA_STOP_TEST_FAIL_PARTIAL=true
export BOXA_PICKER_FZF=0
export BOXA_PICKER_TEST_CHOICE=a
partial_all_output="$(run_boxa stop 2>&1)"
partial_all_rc=$?
assert_eq "interactive Stop all returns non-zero after a failed docker stop" "1" \
    "$partial_all_rc"
assert_contains "failed interactive stop still reports the first Container" \
    "Stopped:boxa-alpha" "$partial_all_output"
assert_contains "failed interactive stop still reports the second Container" \
    "Stopped:boxa-beta" "$partial_all_output"
assert_eq "failed interactive stop still removes swept Containers" "2" \
    "$(line_count '^rm [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "interactive Stop all removes no volume" "0" \
    "$(line_count '^volume rm ' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "interactive Stop all keeps route YAMLs" present \
    "$([ -f "$partial_route" ] && printf present || printf missing)"
assert_eq "interactive Stop all keeps HTTPS certificates" present \
    "$([ -f "$partial_cert" ] && printf present || printf missing)"
assert_eq "failed interactive stop still stops idle Traefik" "1" \
    "$(line_count '^stop boxa_traefik$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "failed interactive stop still stops idle DNS" "1" \
    "$(line_count '^stop boxa_dns$' "$BOXA_STOP_TEST_DOCKER_LOG")"
unset BOXA_PICKER_FZF BOXA_PICKER_TEST_CHOICE

reset_case
export BOXA_STOP_TEST_INNER_FAIL_PROJECT=alpha
named_cleanup_output="$(run_boxa stop alpha 2>&1)"
named_cleanup_rc=$?
assert_eq "named stop returns non-zero after inner cleanup failure" "1" "$named_cleanup_rc"
assert_contains "named stop reports incomplete inner cleanup" \
    "boxa-alpha had shutdown or inner cleanup errors" "$named_cleanup_output"
assert_eq "named stop still removes its outer Container" "1" \
    "$(line_count "^rm $ID_ALPHA\$" "$BOXA_STOP_TEST_DOCKER_LOG")"

reset_case
export BOXA_STOP_TEST_INNER_FAIL_PROJECT=alpha
fleet_cleanup_output="$(run_boxa stop --all 2>&1)"
fleet_cleanup_rc=$?
assert_eq "explicit stop-all aggregates one inner cleanup failure" "1" "$fleet_cleanup_rc"
assert_contains "explicit stop-all reports the failed cleanup batch" \
    "Containers had shutdown or inner cleanup errors" "$fleet_cleanup_output"
assert_eq "partial inner failure still stops every outer Container" "2" \
    "$(line_count '^stop [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"
assert_eq "partial inner failure still removes every outer Container" "2" \
    "$(line_count '^rm [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"

reset_case
export BOXA_STOP_TEST_INNER_FAIL_PROJECT=beta
export BOXA_PICKER_FZF=0
export BOXA_PICKER_TEST_CHOICE=a
interactive_cleanup_output="$(run_boxa stop 2>&1)"
interactive_cleanup_rc=$?
assert_eq "interactive stop-all aggregates inner cleanup failure" "1" \
    "$interactive_cleanup_rc"
assert_contains "interactive stop-all reports incomplete cleanup" \
    "Containers had shutdown or inner cleanup errors" "$interactive_cleanup_output"
assert_eq "interactive cleanup failure still removes the fleet" "2" \
    "$(line_count '^rm [ab][0-9]\{63\}$' "$BOXA_STOP_TEST_DOCKER_LOG")"
unset BOXA_PICKER_FZF BOXA_PICKER_TEST_CHOICE

reset_case
export BOXA_STOP_TEST_INNER_FAIL_PROJECT=alpha
run_boxa stop --all --reason presleep >/dev/null 2>&1
failed_reason_rc=$?
assert_eq "reasoned stop returns non-zero after inner cleanup failure" "1" "$failed_reason_rc"
failed_notification="$(sed -n '1p' "$BOXA_STOP_TEST_NOTIFICATION_LOG")"
assert_contains "failed reason notification describes incomplete cleanup" \
    "Boxes alpha, beta processed; shutdown or inner cleanup was incomplete" "$failed_notification"

reset_case
export BOXA_STOP_TEST_FAIL_RM_PROJECT=alpha
outer_remove_output="$(run_boxa stop --all 2>&1)"
outer_remove_rc=$?
assert_eq "outer removal failure returns non-zero after the fleet" "1" "$outer_remove_rc"
assert_contains "outer removal failure identifies the Container" \
    "Docker answered the removal of outer Container boxa-alpha with an error" "$outer_remove_output"
assert_eq "outer removal failure is not reported as stopped" "0" \
    "$(grep -c '^Stopped:boxa-alpha' <<< "$outer_remove_output")"
assert_eq "outer removal failure does not skip later removals" "1" \
    "$(line_count "^rm $ID_BETA\$" "$BOXA_STOP_TEST_DOCKER_LOG")"

reset_case
export BOXA_STOP_TEST_EMPTY=true
run_boxa stop --all --reason presleep >/dev/null 2>&1
empty_rc=$?
assert_eq "--all with no Containers exits successfully" "0" "$empty_rc"
assert_eq "empty --all sends no notification" "0" \
    "$(line_count '.' "$BOXA_STOP_TEST_NOTIFICATION_LOG")"

reset_case
export BOXA_STOP_TEST_FAIL_LIST=true
run_boxa stop --all >/dev/null 2>&1
list_failure_rc=$?
assert_eq "docker container-list failure exits non-zero" "1" "$list_failure_rc"

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count"
    exit 1
fi

printf '\nAll stop-all tests passed.\n'
