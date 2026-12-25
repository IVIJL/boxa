#!/bin/bash
# Plain-bash assertions for live resource-limit convergence decisions.
# Usage: bash tests/resource-convergence.sh

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BOXA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source-path=SCRIPTDIR source=../lib/resources.sh disable=SC1091
source "$SCRIPT_DIR/../lib/resources.sh"

_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT

fail_count=0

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

# docker-run.sh is not source-safe, so extract the invocation-time resource
# sweep helper and verify durable mutations defer their only convergence until
# after the config write.
invocation_sweep_extracted="$_TMPROOT/sweep_invocation_resource_limits.sh"
awk '
    /^_boxa::sweep_invocation_resource_limits\(\) \{$/ { capture=1 }
    capture { print }
    capture && /^\}$/ { exit }
' "$BOXA_DIR/docker-run.sh" > "$invocation_sweep_extracted"
if [ ! -s "$invocation_sweep_extracted" ]; then
    printf 'FAIL  could not extract _boxa::sweep_invocation_resource_limits from docker-run.sh\n'
    fail_count=$((fail_count + 1))
else
    # shellcheck source=/dev/null
    source "$invocation_sweep_extracted"
    invocation_calls="$_TMPROOT/invocation.calls"
    : > "$invocation_calls"
    desired_limit=old

    # shellcheck disable=SC2317
    _boxa::cli_override_container() { :; }
    # shellcheck disable=SC2317
    _boxa::sweep_running_resource_limits() {
        printf 'converge:%s\n' "$desired_limit" >> "$invocation_calls"
    }

    _boxa::sweep_invocation_resource_limits mem set 2g
    desired_limit=new
    printf 'write:%s\n' "$desired_limit" >> "$invocation_calls"
    _boxa::sweep_running_resource_limits
    assert_eq "mem set converges only with the post-write limit" \
        $'write:new\nconverge:new' "$(< "$invocation_calls")"

    : > "$invocation_calls"
    desired_limit=old
    _boxa::sweep_invocation_resource_limits mem unset
    desired_limit=fallback
    printf 'write:%s\n' "$desired_limit" >> "$invocation_calls"
    _boxa::sweep_running_resource_limits
    assert_eq "mem unset converges only with the post-write fallback" \
        $'write:fallback\nconverge:fallback' "$(< "$invocation_calls")"

    : > "$invocation_calls"
    desired_limit=current
    _boxa::sweep_invocation_resource_limits mem
    assert_eq "plain mem still runs the invocation sweep" \
        "converge:current" "$(< "$invocation_calls")"

    : > "$invocation_calls"
    _boxa::sweep_invocation_resource_limits ls
    assert_eq "other commands still run the invocation sweep" \
        "converge:current" "$(< "$invocation_calls")"
fi

_boxa::plan_resource_convergence boxa-app 536870912 536870912 536870912 536870912 400000000
assert_eq "matching limits skip update" "" "$_BOXA_RESOURCE_UPDATE_NEEDED"
assert_eq "matching limits print nothing" "" "$_BOXA_RESOURCE_UPDATE_NOTICE"
assert_eq "matching limits do not warn" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 0 0 1073741824 1073741824 500000000
assert_eq "legacy unlimited Container needs update" "1" "$_BOXA_RESOURCE_UPDATE_NEEDED"
assert_eq "legacy migration notice" \
    "Memory limits updated for boxa-app: memory unlimited -> 1g; memory+swap unlimited -> 1g." \
    "$_BOXA_RESOURCE_UPDATE_NOTICE"
assert_eq "safe migration does not warn" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 2147483648 3221225472 1073741824 1610612736 1500000000
assert_eq "changed memory and swap need update" "1" "$_BOXA_RESOURCE_UPDATE_NEEDED"
assert_eq "changed values appear in notice" \
    "Memory limits updated for boxa-app: memory 2g -> 1g; memory+swap 3g -> 1.5g." \
    "$_BOXA_RESOURCE_UPDATE_NOTICE"
assert_eq "lowering below usage warns" \
    "WARNING: boxa-app currently uses 1.4g, above its new 1g Memory limit; an immediate OOM kill may follow." \
    "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 1073741824 1073741824 2147483648 2147483648 3000000000
assert_eq "raising below current usage does not warn" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 2147483648 3221225472 2147483648 2147483648 2500000000
assert_eq "swap-only convergence needs update" "1" "$_BOXA_RESOURCE_UPDATE_NEEDED"
assert_eq "swap-only lowering does not claim Memory-limit OOM risk" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 0 0 1073741824 1073741824 500000000 1
assert_eq "one-shot notice points to mem set" \
    "Memory limits updated for boxa-app: memory unlimited -> 1g; memory+swap unlimited -> 1g. One-shot override; use boxa mem set for a durable setting." \
    "$_BOXA_RESOURCE_UPDATE_NOTICE"

_boxa::plan_resource_convergence boxa-app 2147483648 2147483648 1073741824 1073741824 ""
assert_eq "stopped Container with no usage does not warn" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 1073741824 1073741824 17179869184 17179869184 "" "" 8589934592
assert_eq "limit above host RAM warns that protection is void" \
    "WARNING: Memory limit exceeds host RAM; protection is void." \
    "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 1073741824 1073741824 4294967296 4294967296 "" "" 8589934592
assert_eq "limit below host RAM does not warn" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

_boxa::plan_resource_convergence boxa-app 1073741824 1073741824 17179869184 17179869184 "" "" ""
assert_eq "unavailable host RAM skips unsafe-limit warning" "" "$_BOXA_RESOURCE_UPDATE_WARNING"

# The first needed convergence update sweeps OOM evidence synchronously; all
# later updates in the same invocation reuse the once-only guard.
pre_update_boxa_dir="$_TMPROOT/pre-update-boxa"
pre_update_calls="$_TMPROOT/pre-update.calls"
mkdir -p "$pre_update_boxa_dir/scripts"
# shellcheck disable=SC2016 # Expanded by the generated stub at runtime.
printf '%s\n' \
    '#!/bin/sh' \
    'printf "sweep\n" >> "$BOXA_RESOURCE_TEST_PRE_UPDATE_CALLS"' \
    > "$pre_update_boxa_dir/scripts/sweep-oom-events.sh"
chmod +x "$pre_update_boxa_dir/scripts/sweep-oom-events.sh"
export BOXA_RESOURCE_TEST_PRE_UPDATE_CALLS="$pre_update_calls"
_BOXA_OOM_PRE_UPDATE_SWEEP_DONE=
BOXA_DIR="$pre_update_boxa_dir" _boxa::sweep_oom_before_resource_update
BOXA_DIR="$pre_update_boxa_dir" _boxa::sweep_oom_before_resource_update
assert_eq "pre-update OOM sweep runs once per invocation" \
    "1" "$(wc -l < "$pre_update_calls" | tr -d ' ')"

converge_extracted="$_TMPROOT/converge_container_resources.sh"
awk '
    /^_boxa::converge_container_resources\(\) \{$/ { capture=1 }
    capture { print }
    capture && /^\}$/ { exit }
' "$BOXA_DIR/docker-run.sh" > "$converge_extracted"
if [ ! -s "$converge_extracted" ]; then
    printf 'FAIL  could not extract _boxa::converge_container_resources from docker-run.sh\n'
    fail_count=$((fail_count + 1))
else
    # shellcheck source=/dev/null
    source "$converge_extracted"
    convergence_calls="$_TMPROOT/convergence.calls"
    export BOXA_RESOURCE_TEST_PRE_UPDATE_CALLS="$convergence_calls"
    _BOXA_OOM_PRE_UPDATE_SWEEP_DONE=

    # shellcheck disable=SC2317
    _boxa::resolve_resources() {
        _BOXA_MEMORY_BYTES=2147483648
        _BOXA_MEMORY_SWAP_BYTES=2147483648
        _BOXA_HOST_MEMTOTAL_BYTES=8589934592
    }
    # shellcheck disable=SC2317
    docker() {
        case "$1" in
            inspect) printf '%s\n' '1073741824 1073741824' ;;
            update) printf '%s\n' 'docker:update' >> "$convergence_calls" ;;
        esac
    }

    BOXA_DIR="$pre_update_boxa_dir" \
        _boxa::converge_container_resources boxa-app /work/app >/dev/null
    assert_eq "OOM events archive before the first resource update" \
        $'sweep\ndocker:update' "$(< "$convergence_calls")"
fi

# docker-run.sh is not source-safe, so extract only the restart helper and
# verify its stopped-Container convergence wiring with mocked dependencies.
extracted="$_TMPROOT/restart_exited_container.sh"
awk '
    /^restart_exited_container\(\) \{$/ { capture=1 }
    capture { print }
    capture && /^\}$/ { exit }
' "$BOXA_DIR/docker-run.sh" > "$extracted"

if [ ! -s "$extracted" ]; then
    printf 'FAIL  could not extract restart_exited_container from docker-run.sh\n'
    fail_count=$((fail_count + 1))
else
    # shellcheck source=/dev/null
    source "$extracted"
    # The Git protection (ADR 0040) is inert without a review policy file.
    # shellcheck source-path=SCRIPTDIR source=../lib/protection.sh disable=SC1091
    source "$BOXA_DIR/lib/protection.sh"
    BOXA_REVIEW_POLICY="$_TMPROOT/no-review-policy.json"
    calls="$_TMPROOT/restart.calls"
    : > "$calls"
    SHARED_CONFIG_CONTAINER_DIR=/etc/boxa-shared/config

    # shellcheck disable=SC2317
    docker() {
        if [ "$1" = inspect ]; then
            printf '%s\n' "$SHARED_CONFIG_CONTAINER_DIR"
        else
            printf 'docker:%s\n' "$*" >> "$calls"
        fi
    }
    # shellcheck disable=SC2317
    write_dns_upstream_file() { printf '%s\n' write-dns >> "$calls"; }
    # shellcheck disable=SC2317
    refresh_mac_claude_bin_volume() { :; }
    # shellcheck disable=SC2317
    _boxa::converge_container_resources() { printf 'converge:%s\n' "$*" >> "$calls"; }
    # shellcheck disable=SC2317
    _boxa::container_project_path() { printf '%s\n' /work/from-container-env; }
    # shellcheck disable=SC2317
    wait_for_boxa_ready() { :; }
    # shellcheck disable=SC2317
    warn_if_dns_broken() { :; }
    # shellcheck disable=SC2317
    apply_port_routes() { :; }
    # shellcheck disable=SC2317
    start_boxa_connections() { :; }
    # shellcheck disable=SC2317
    reevaluate_pending_mcp() { printf 'pending:%s\n' "$*" >> "$calls"; }

    restart_exited_container boxa-app /work/app 2g 3g >/dev/null
    restart_calls="$(< "$calls")"
    assert_eq "stopped Container converges before docker start" \
        $'write-dns\nconverge:boxa-app /work/app 2g 3g stopped\ndocker:start boxa-app\ndocker:exec -u node boxa-app bash -c /usr/local/bin/start-rootless-docker.sh && /usr/local/bin/setup-chezmoi.sh && { /usr/local/bin/setup-claude.sh || [ "$?" -eq 75 ]; }\npending:/work/app' \
        "$restart_calls"

    : > "$calls"
    restart_exited_container boxa-app "" 2g 3g >/dev/null
    pending_call="$(awk -F: '$1 == "pending" { print $2 }' "$calls")"
    assert_eq "restart by name derives Project key for pending MCP recheck" \
        "/work/from-container-env" "$pending_call"
fi

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count" >&2
    exit 1
fi
printf '\nAll tests passed.\n'
