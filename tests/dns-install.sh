#!/bin/bash
# Unit assertions for `_dns::install`'s mode/fallback decision tree in
# scripts/dns-install.sh — specifically the distinction between a FIXABLE
# resolver-setup failure (degraded: loud, non-zero, preferred=local +
# active_domain=sslip so URLs still resolve and self-heal retries) and a
# DURABLE fallback (port 53 conflict / unsupported platform → calm external).
#
# Usage: bash tests/dns-install.sh
#
# Sources the script (guarded `main` does not fire) and overrides the
# platform-specific writers + probes so the decision tree runs deterministically
# on any host, with no real sudo / resolver mutation.
#
# The function overrides below are invoked indirectly (through `_dns::install`),
# which shellcheck cannot see — disable the unreachable-command warning file-wide.
# shellcheck disable=SC2317

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BOXA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT

export BOXA_DNS_CONF="$_TMPROOT/dns.conf"
# Keep the CA-install side effects out of these resolver-only assertions.
export BOXA_HTTPS_CONF="$_TMPROOT/https.conf"

# shellcheck source=../scripts/dns-install.sh disable=SC1091
source "$BOXA_DIR/scripts/dns-install.sh"
# dns-install.sh sets `set -euo pipefail`; relax it so a non-zero return from
# the function under test does not abort the harness.
set +e +u +o pipefail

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

assert_match() {
    local label="$1" haystack="$2" pattern="$3"
    if grep -qE "$pattern" <<< "$haystack"; then
        printf 'PASS  %s\n' "$label"
    else
        printf 'FAIL  %s\n      pattern: %q\n      output:\n%s\n' \
            "$label" "$pattern" "$haystack"
        fail_count=$((fail_count + 1))
    fi
}

assert_no_match() {
    local label="$1" haystack="$2" pattern="$3"
    if grep -qE "$pattern" <<< "$haystack"; then
        printf 'FAIL  %s\n      unexpected pattern: %q\n      output:\n%s\n' \
            "$label" "$pattern" "$haystack"
        fail_count=$((fail_count + 1))
    else
        printf 'PASS  %s\n' "$label"
    fi
}

conf_val() {
    # Echo the value of key $1 from the dns.conf under test (empty if absent).
    [ -f "$BOXA_DNS_CONF" ] || return 0
    grep -E "^$1=" "$BOXA_DNS_CONF" | tail -1 | cut -d= -f2-
}

reset_conf() { rm -f "$BOXA_DNS_CONF"; boxa::reset_dns_cache; }

# Neutralise real side effects shared across cases.
_dns::port_53_held_by_other() { return 1; }   # port free unless a case overrides
_dns::resolver_works()        { return 1; }   # post-write verify deferred
_dns::sudo_available()        { return 0; }
boxa::reset_dns_cache()       { :; }            # no live container cache to poke

# --- Case 1: fixable resolver-write failure under auto → DEGRADED ------------

reset_conf
_dns::detect_platform()        { echo "linux-resolved"; }
_dns::install_linux_resolved() { _warn "simulated write failure"; return 1; }

out="$(_dns::install auto 2>&1)"; rc=$?
assert_eq    "degraded: non-zero rc"          "1"                    "$rc"
assert_match "degraded: loud banner"          "$out" 'was NOT set up'
assert_eq    "degraded: preferred=local"      "local"                "$(conf_val preferred)"
assert_eq    "degraded: active_domain=sslip"  "127.0.0.1.sslip.io"   "$(conf_val active_domain)"

# --- Case 2: same failure under --local → fail loud, NO degraded write -------

reset_conf
out="$(_dns::install local 2>&1)"; rc=$?
assert_eq    "local-fail: non-zero rc"        "1"   "$rc"
assert_eq    "local-fail: no dns.conf written" ""   "$(conf_val preferred)"

# --- Case 3: port 53 conflict under auto → DURABLE external (calm) -----------

reset_conf
_dns::port_53_held_by_other() { return 0; }
out="$(_dns::install auto 2>&1)"; rc=$?
assert_eq    "conflict: rc 0"                 "0"          "$(printf '%s' "$rc")"
assert_eq    "conflict: preferred=external"   "external"   "$(conf_val preferred)"
assert_match "conflict: no degraded banner"   "$out" 'External mode active'
_dns::port_53_held_by_other() { return 1; }

# --- Case 4: unsupported platform under auto → DURABLE external (calm) -------

reset_conf
_dns::detect_platform() { echo "unsupported"; }
out="$(_dns::install auto 2>&1)"; rc=$?
assert_eq    "unsupported: rc 0"              "0"          "$rc"
assert_eq    "unsupported: preferred=external" "external"  "$(conf_val preferred)"

# --- Case 5: successful resolver setup under auto → local/.test -------------

reset_conf
_dns::detect_platform()        { echo "linux-resolved"; }
_dns::install_linux_resolved() { return 0; }
out="$(_dns::install auto 2>&1)"; rc=$?
assert_eq    "success: rc 0"                  "0"       "$rc"
assert_eq    "success: preferred=local"       "local"   "$(conf_val preferred)"
assert_eq    "success: active_domain=test"    "test"    "$(conf_val active_domain)"

# --- WSL2 artifact provisioning follows the functional probe ----------------

wsl_bin="$_TMPROOT/wsl-bin"
wsl_artifacts="$_TMPROOT/wsl-artifacts"
wsl_uninstall_log="$_TMPROOT/wsl-uninstall.log"
mkdir -p "$wsl_bin" "$wsl_artifacts"
cat > "$wsl_bin/systemctl" <<'EOF'
#!/bin/sh
[ "${TEST_SYSTEMCTL_ACTIVE:-1}" = "1" ]
EOF
cat > "$wsl_bin/powershell.exe" <<'EOF'
#!/bin/sh
exit 0
EOF
chmod +x "$wsl_bin/systemctl" "$wsl_bin/powershell.exe"
PATH="$wsl_bin:$PATH"
export PATH
export TEST_SYSTEMCTL_ACTIVE=1

TEST_INSTALL_STATE="windows-broken"
TEST_INSTALL_WSL="ok"
TEST_INSTALL_WINDOWS="broken"
TEST_INSTALL_CA_MARKER="$_TMPROOT/ca-installed"
_dns::detect_platform() { printf 'wsl2\n'; }
_dns::probe_paths() {
    _DNS_PATH_PROBE_STATE="$TEST_INSTALL_STATE"
    _DNS_WSL_PROBE_RESULT="$TEST_INSTALL_WSL"
    _DNS_WINDOWS_PROBE_RESULT="$TEST_INSTALL_WINDOWS"
    _DNS_PROBE_CAUSE="WSL2 mirrored networking (networkingMode=mirrored) blocks loopback DNS on port 53"
}
_dns::install_linux_resolved() { touch "$wsl_artifacts/resolved"; }
_dns::install_wsl2_nrpt() { touch "$wsl_artifacts/nrpt"; }
_dns::uninstall_resolved_drop_in() { printf 'resolved\n' >> "$wsl_uninstall_log"; }
_dns::uninstall_wsl2_nrpt() { printf 'nrpt\n' >> "$wsl_uninstall_log"; }
_dns::prime_sudo() { :; }
_dns::install_ca() { touch "$TEST_INSTALL_CA_MARKER"; }

# The two WSL2 host writers fail independently. Preserve that distinction so
# recovery orchestration cannot mistake a half-installed resolver for a full
# restoration.
rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
_dns::install_linux_resolved() { touch "$wsl_artifacts/resolved"; }
_dns::install_wsl2_nrpt() { return 1; }
_dns::install_wsl2 >/dev/null 2>&1; rc=$?
assert_eq "WSL provisioning partial: Linux-only returns partial" "2" "$rc"

rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
_dns::install_linux_resolved() { return 1; }
_dns::install_wsl2_nrpt() { touch "$wsl_artifacts/nrpt"; }
_dns::install_wsl2 >/dev/null 2>&1; rc=$?
assert_eq "WSL provisioning partial: Windows-only returns partial" "2" "$rc"

rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
TEST_SYSTEMCTL_ACTIVE=0
_dns::install_linux_resolved() { return 1; }
_dns::install_wsl2_nrpt() { touch "$wsl_artifacts/nrpt"; }
_dns::install_wsl2 >/dev/null 2>&1; rc=$?
assert_eq "WSL provisioning NRPT-only: inapplicable resolved side returns success" "0" "$rc"
TEST_SYSTEMCTL_ACTIVE=1

reset_conf
TEST_INSTALL_STATE="both-ok"
TEST_INSTALL_WSL="ok"
TEST_INSTALL_WINDOWS="ok"
_dns::install local >/dev/null 2>&1; rc=$?
assert_eq "WSL provisioning partial: fresh --local still succeeds" "0" "$rc"
assert_eq "WSL provisioning partial: fresh --local stays local" \
    "test" "$(conf_val active_domain)"

# A .test rule for another server is no partial success.
_dns::install_linux_resolved() { touch "$wsl_artifacts/resolved"; }
_dns::install_wsl2_nrpt() { return 3; }
_dns::install_wsl2 >/dev/null 2>&1; rc=$?
assert_eq "WSL foreign rule: own return value" "3" "$rc"
conf_before="$(cat "$BOXA_DNS_CONF")"
_dns::install local >/dev/null 2>&1; rc=$?
assert_eq "WSL foreign rule: --local fails with it" "3" "$rc"
assert_eq "WSL foreign rule: --local keeps dns.conf" "$conf_before" "$(cat "$BOXA_DNS_CONF")"
out="$(_dns::install auto 2>&1)"; rc=$?
assert_eq "WSL foreign rule: auto fails with it" "3" "$rc"
assert_match "WSL foreign rule: auto names the reason" "$out" 'NOT set up completely: .*rule for another server'

_dns::install_linux_resolved() { touch "$wsl_artifacts/resolved"; }
_dns::install_wsl2_nrpt() { touch "$wsl_artifacts/nrpt"; }

TEST_INSTALL_STATE="windows-broken"
TEST_INSTALL_WSL="ok"
TEST_INSTALL_WINDOWS="broken"

reset_conf
rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt" \
    "$wsl_uninstall_log" "$TEST_INSTALL_CA_MARKER"
out="$(main install --auto 2>&1)"; rc=$?
assert_eq "WSL broken fresh: rc 0" "0" "$rc"
assert_eq "WSL broken fresh: preferred stays local" \
    "local" "$(conf_val preferred)"
assert_eq "WSL broken fresh: active domain is external" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"
assert_match "WSL broken fresh: degradation banner" "$out" \
    '\.test DNS is degraded:.*mirrored networking'
assert_eq "WSL broken fresh: resolved drop-in skipped" \
    "missing" "$([ -e "$wsl_artifacts/resolved" ] && printf present || printf missing)"
assert_eq "WSL broken fresh: NRPT skipped" \
    "missing" "$([ -e "$wsl_artifacts/nrpt" ] && printf present || printf missing)"
assert_eq "WSL broken fresh: CA still provisioned" \
    "present" "$([ -e "$TEST_INSTALL_CA_MARKER" ] && printf present || printf missing)"

# A genuinely fresh install has no resolver container yet. The installer must
# start it and repeat the functional probe before deciding whether either host
# artifact is useful.
reset_conf
rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
TEST_INSTALL_STATE="resolver-not-running"
TEST_INSTALL_WSL="not-run"
TEST_INSTALL_WINDOWS="not-run"
TEST_INSTALL_PROBE_CALLS=0
TEST_INSTALL_RESOLVER_STARTS=0
_dns::probe_paths() {
    TEST_INSTALL_PROBE_CALLS=$((TEST_INSTALL_PROBE_CALLS + 1))
    _DNS_PATH_PROBE_STATE="$TEST_INSTALL_STATE"
    _DNS_WSL_PROBE_RESULT="$TEST_INSTALL_WSL"
    _DNS_WINDOWS_PROBE_RESULT="$TEST_INSTALL_WINDOWS"
    _DNS_PROBE_CAUSE="WSL2 mirrored networking (networkingMode=mirrored) blocks loopback DNS on port 53"
}
_dns::start_probe_resolver() {
    TEST_INSTALL_RESOLVER_STARTS=$((TEST_INSTALL_RESOLVER_STARTS + 1))
    TEST_INSTALL_STATE="windows-broken"
    TEST_INSTALL_WSL="ok"
    TEST_INSTALL_WINDOWS="broken"
}
_dns::install auto >/dev/null 2>&1
assert_eq "WSL fresh resolver down: resolver started for probe" \
    "1" "$TEST_INSTALL_RESOLVER_STARTS"
assert_eq "WSL fresh resolver down: functional probe repeated" \
    "2" "$TEST_INSTALL_PROBE_CALLS"
assert_eq "WSL fresh resolver down: resolved drop-in skipped after broken verdict" \
    "missing" "$([ -e "$wsl_artifacts/resolved" ] && printf present || printf missing)"
assert_eq "WSL fresh resolver down: NRPT skipped after broken verdict" \
    "missing" "$([ -e "$wsl_artifacts/nrpt" ] && printf present || printf missing)"

# When the image is not available yet, resolver bootstrap is inconclusive. A
# fresh install must fail safe: advertise the external domain but leave both
# dead host artifacts for a later conclusive self-heal pass.
reset_conf
rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
TEST_INSTALL_STATE="resolver-not-running"
TEST_INSTALL_WSL="not-run"
TEST_INSTALL_WINDOWS="not-run"
_dns::start_probe_resolver() { return 1; }
_dns::install auto >/dev/null 2>&1
assert_eq "WSL fresh bootstrap inconclusive: active domain is external" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"
assert_eq "WSL fresh bootstrap inconclusive: resolved drop-in skipped" \
    "missing" "$([ -e "$wsl_artifacts/resolved" ] && printf present || printf missing)"
assert_eq "WSL fresh bootstrap inconclusive: NRPT skipped" \
    "missing" "$([ -e "$wsl_artifacts/nrpt" ] && printf present || printf missing)"

# A genuine external port-53 owner is a durable conflict, even when it also
# prevents the fresh-install resolver bootstrap from producing a conclusive
# probe. Detect it before attempting boxa_dns and settle into external mode.
reset_conf
TEST_INSTALL_STATE="resolver-not-running"
TEST_INSTALL_WSL="not-run"
TEST_INSTALL_WINDOWS="not-run"
fresh_conflict_start_marker="$_TMPROOT/fresh-conflict-resolver-started"
rm -f "$fresh_conflict_start_marker"
_dns::start_probe_resolver() {
    touch "$fresh_conflict_start_marker"
    return 1
}
_dns::port_53_held_by_other() { return 0; }
out="$(_dns::install auto 2>&1)"; rc=$?
assert_eq "WSL fresh port conflict: rc 0" "0" "$rc"
assert_eq "WSL fresh port conflict: resolver bootstrap skipped" \
    "missing" "$([ -e "$fresh_conflict_start_marker" ] && printf present || printf missing)"
assert_eq "WSL fresh port conflict: preferred settles external" \
    "external" "$(conf_val preferred)"
assert_match "WSL fresh port conflict: calm durable fallback" "$out" \
    'External mode active'
_dns::port_53_held_by_other() { return 1; }

# Existing artifacts are deliberately left untouched when a later probe
# fails; none of the uninstall helpers belongs to this transition path.
TEST_INSTALL_STATE="windows-broken"
TEST_INSTALL_WSL="ok"
TEST_INSTALL_WINDOWS="broken"
touch "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
_dns::install auto >/dev/null 2>&1
assert_eq "WSL degrade-later: resolved drop-in remains" \
    "present" "$([ -e "$wsl_artifacts/resolved" ] && printf present || printf missing)"
assert_eq "WSL degrade-later: NRPT remains" \
    "present" "$([ -e "$wsl_artifacts/nrpt" ] && printf present || printf missing)"
assert_eq "WSL degrade-later: no uninstall helper called" \
    "missing" "$([ -e "$wsl_uninstall_log" ] && printf present || printf missing)"

# A later passing probe enters both normal installers. Their writes are
# naturally idempotent here just as the real drop-in rewrite and NRPT
# existence guard are; a repeated run leaves the same artifact set.
rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
TEST_INSTALL_STATE="both-ok"
TEST_INSTALL_WSL="ok"
TEST_INSTALL_WINDOWS="ok"
_dns::install auto >/dev/null 2>&1
assert_eq "WSL heal-later: resolved drop-in installed" \
    "present" "$([ -e "$wsl_artifacts/resolved" ] && printf present || printf missing)"
assert_eq "WSL heal-later: NRPT installed" \
    "present" "$([ -e "$wsl_artifacts/nrpt" ] && printf present || printf missing)"
assert_eq "WSL heal-later: active domain returns local" \
    "test" "$(conf_val active_domain)"
wsl_artifacts_before="$(cksum "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt")"
_dns::install auto >/dev/null 2>&1
wsl_artifacts_after="$(cksum "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt")"
assert_eq "WSL heal-later: repeated install is idempotent" \
    "$wsl_artifacts_before" "$wsl_artifacts_after"

# --- Functional WSL2 path probe matrix --------------------------------------

# Restore the real probe functions after the install-specific overrides above.
# shellcheck source=../scripts/dns-install.sh disable=SC1091
source "$BOXA_DIR/scripts/dns-install.sh"
set +e +u +o pipefail

# Resolver lifecycle commands return before dnsmasq is necessarily ready.
# Exercise both start paths with a probe that succeeds on its third attempt.
start_probe_count="$_TMPROOT/start-probe-count"
start_docker_log="$_TMPROOT/start-docker.log"
TEST_START_RESOLVER_MODE="start"
docker() {
    printf '%s\n' "$*" >> "$start_docker_log"
    case "$1:$2" in
        image:inspect|network:inspect) return 0 ;;
        ps:-a)
            [ "$TEST_START_RESOLVER_MODE" = "start" ] && printf 'container-id\n'
            ;;
        ps:--format) return 0 ;;
        start:boxa_dns|run:-d) return 0 ;;
        *) return 1 ;;
    esac
}
_dns::probe_wsl_path() {
    local count=0
    [ ! -f "$start_probe_count" ] || read -r count < "$start_probe_count"
    count=$((count + 1))
    printf '%s\n' "$count" > "$start_probe_count"
    if [ "$count" -ge 3 ]; then
        printf 'ok'
    else
        printf 'broken'
    fi
}
export BOXA_DNS_RESOLVER_READY_TIMEOUT_SECONDS=2
export BOXA_DNS_RESOLVER_READY_POLL_SECONDS=0.01

HOME="$_TMPROOT/start-home"
export HOME
mkdir -p "$HOME"
rm -f "$start_probe_count" "$start_docker_log"
_dns::start_probe_resolver >/dev/null 2>&1
assert_eq "resolver readiness after docker start: retries until ready" \
    "3" "$(cat "$start_probe_count" 2>/dev/null)"

TEST_START_RESOLVER_MODE="run"
rm -f "$start_probe_count" "$start_docker_log"
_dns::start_probe_resolver >/dev/null 2>&1
assert_eq "resolver readiness after docker run: retries until ready" \
    "3" "$(cat "$start_probe_count" 2>/dev/null)"

# Timeout is deliberately non-fatal: the caller must continue to the real
# two-sided probe, which owns the broken/unknown verdict.
_dns::probe_wsl_path() { printf 'broken'; }
BOXA_DNS_RESOLVER_READY_TIMEOUT_SECONDS=0
_dns::start_probe_resolver >/dev/null 2>&1
assert_eq "resolver readiness timeout: bootstrap still succeeds" "0" "$?"
unset BOXA_DNS_RESOLVER_READY_TIMEOUT_SECONDS BOXA_DNS_RESOLVER_READY_POLL_SECONDS
HOME="$_TMPROOT"
export HOME

# Restore the real WSL path probe after the readiness-specific override.
# shellcheck source=../scripts/dns-install.sh disable=SC1091
source "$BOXA_DIR/scripts/dns-install.sh"
set +e +u +o pipefail

probe_bin="$_TMPROOT/probe-bin"
mkdir -p "$probe_bin"
cat > "$probe_bin/dig" <<'EOF'
#!/bin/sh
[ "${TEST_DIG_RESULT:-broken}" = "ok" ] && printf '127.0.0.1\n'
exit 0
EOF
cat > "$probe_bin/powershell.exe" <<'EOF'
#!/bin/sh
[ -z "${TEST_POWERSHELL_SLEEP:-}" ] || sleep "$TEST_POWERSHELL_SLEEP"
exit "${TEST_POWERSHELL_RC:-2}"
EOF
chmod +x "$probe_bin/dig" "$probe_bin/powershell.exe"
PATH="$probe_bin:$PATH"
export PATH TEST_DIG_RESULT TEST_POWERSHELL_RC
export TEST_POWERSHELL_SLEEP BOXA_DNS_INTEROP_TIMEOUT_SECONDS
export BOXA_DNS_INTEROP_KILL_GRACE_SECONDS

TEST_RESOLVER_STATE=running
_dns::resolver_container_state() { printf '%s' "$TEST_RESOLVER_STATE"; }

assert_probe_case() {
    local label="$1" dig_result="$2" powershell_rc="$3"
    local expected_state="$4" expected_wsl="$5" expected_windows="$6"
    TEST_DIG_RESULT="$dig_result"
    TEST_POWERSHELL_RC="$powershell_rc"
    _dns::probe_paths >/dev/null
    assert_eq "$label: verdict" "$expected_state" "$_DNS_PATH_PROBE_STATE"
    assert_eq "$label: WSL side" "$expected_wsl" "$_DNS_WSL_PROBE_RESULT"
    assert_eq "$label: Windows side" "$expected_windows" "$_DNS_WINDOWS_PROBE_RESULT"
}

assert_probe_case "both paths ok" ok 0 both-ok ok ok
assert_probe_case "Windows path broken" ok 1 windows-broken ok broken
assert_probe_case "WSL path broken" broken 0 wsl-broken broken ok
assert_probe_case "both paths broken" broken 1 wsl-broken broken broken
assert_probe_case "PowerShell tooling error is fail-safe" ok 2 both-ok ok unknown

TEST_POWERSHELL_SLEEP=1
BOXA_DNS_INTEROP_TIMEOUT_SECONDS=0.05
BOXA_DNS_INTEROP_KILL_GRACE_SECONDS=0.05
assert_probe_case "PowerShell hang is timeout-bounded" ok 0 both-ok ok unknown
TEST_POWERSHELL_SLEEP=""
unset BOXA_DNS_INTEROP_TIMEOUT_SECONDS BOXA_DNS_INTEROP_KILL_GRACE_SECONDS

# A fast interop answer must return immediately: the watchdog must not hold the
# probe's command-substitution pipe open until its timeout expires.
BOXA_DNS_INTEROP_TIMEOUT_SECONDS=5
probe_started="$EPOCHREALTIME"
assert_probe_case "fast interop answer does not wait for the watchdog" ok 0 both-ok ok ok
probe_elapsed="$(awk -v a="$probe_started" -v b="$EPOCHREALTIME" 'BEGIN { print (b - a < 2) ? "prompt" : "stalled" }')"
assert_eq "fast interop answer: probe returns promptly" prompt "$probe_elapsed"
unset BOXA_DNS_INTEROP_TIMEOUT_SECONDS

TEST_RESOLVER_STATE=stopped
TEST_DIG_RESULT=broken
TEST_POWERSHELL_RC=1
run_probe_paths() { _dns::probe_paths; }
run_probe_paths >/dev/null
assert_eq "resolver down: verdict" "resolver-not-running" "$_DNS_PATH_PROBE_STATE"
assert_eq "resolver down: WSL not run" "not-run" "$_DNS_WSL_PROBE_RESULT"
assert_eq "resolver down: Windows not run" "not-run" "$_DNS_WINDOWS_PROBE_RESULT"

# Configuration inspection names a cause only; it remains outside the probe
# state matrix above.
wslconfig_fixture="$_TMPROOT/.wslconfig"
cat > "$wslconfig_fixture" <<'EOF'
[wsl2]
networkingMode=nat
localhostForwarding=false
EOF
export BOXA_WSLCONFIG_FILE="$wslconfig_fixture"
assert_eq "cause names disabled forwarding" \
    "WSL2 localhost forwarding is disabled (localhostForwarding=false)" \
    "$(_dns::probe_cause)"

# --- Automatic degradation transitions -------------------------------------

seed_mode() {
    _dns::write_mode "$1" "$2" "${3:-sslip.io}"
}

TEST_AUTO_STATE="both-ok"
TEST_AUTO_WSL="ok"
TEST_AUTO_WINDOWS="ok"
TEST_AUTO_CAUSE="WSL2 mirrored networking (networkingMode=mirrored) blocks loopback DNS on port 53"
_dns::detect_platform() { printf 'wsl2\n'; }
_dns::probe_paths() {
    _DNS_PATH_PROBE_STATE="$TEST_AUTO_STATE"
    _DNS_WSL_PROBE_RESULT="$TEST_AUTO_WSL"
    _DNS_WINDOWS_PROBE_RESULT="$TEST_AUTO_WINDOWS"
    _DNS_PROBE_CAUSE="$TEST_AUTO_CAUSE"
}

reset_conf
seed_mode local test
TEST_AUTO_STATE="windows-broken"
out="$(_dns::auto_transition 2>&1)"
assert_eq "auto-degrade: preferred stays local" "local" "$(conf_val preferred)"
assert_eq "auto-degrade: active domain flips external" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"
assert_match "auto-degrade: names cause" "$out" 'mirrored networking'
assert_match "auto-degrade: says system limitation, not bug" "$out" \
    'system limitation, not a boxa bug'
assert_match "auto-degrade: gives external URL form" "$out" \
    'https://<port>\.<project>\.127\.0\.0\.1\.sslip\.io'
assert_match "auto-degrade: keeps Container .test" "$out" \
    '\.test keeps working inside Containers'
assert_match "auto-degrade: promises automatic recovery" "$out" \
    'switch back to \.test automatically'

out_repeat="$(_dns::auto_transition 2>&1)"
assert_match "auto-degrade: banner repeats" "$out_repeat" \
    '^.*\.test DNS is degraded:'

TEST_AUTO_STATE="both-ok"
rm -f "$wsl_artifacts/resolved" "$wsl_artifacts/nrpt"
_dns::port_53_held_by_other() { return 1; }
_dns::install_linux_resolved() { touch "$wsl_artifacts/resolved"; }
_dns::install_wsl2_nrpt() { touch "$wsl_artifacts/nrpt"; }
out="$(_dns::auto_transition 2>&1)"
assert_eq "auto-heal: preferred stays local" "local" "$(conf_val preferred)"
assert_eq "auto-heal: active domain flips local" "test" "$(conf_val active_domain)"
assert_eq "auto-heal: plain-up path installs resolved drop-in" \
    "present" "$([ -e "$wsl_artifacts/resolved" ] && printf present || printf missing)"
assert_eq "auto-heal: plain-up path installs NRPT" \
    "present" "$([ -e "$wsl_artifacts/nrpt" ] && printf present || printf missing)"
assert_match "auto-heal: restored confirmation" "$out" '\.test DNS restored'

reset_conf
seed_mode local 127.0.0.1.sslip.io
_dns::install_linux_resolved() { return 1; }
_dns::install_wsl2_nrpt() { return 1; }
out="$(_dns::auto_transition 2>&1)"
assert_eq "auto-heal provisioning failure: remains external" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"
assert_match "auto-heal provisioning failure: remains visibly degraded" "$out" \
    '\.test host resolver was NOT set up'

reset_conf
seed_mode local 127.0.0.1.sslip.io
_dns::install_linux_resolved() { touch "$wsl_artifacts/resolved"; }
_dns::install_wsl2_nrpt() { return 1; }
out="$(_dns::auto_transition 2>&1)"
assert_eq "auto-heal partial provisioning: remains external" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"
assert_no_match "auto-heal partial provisioning: no restored confirmation" \
    "$out" '\.test DNS restored'
assert_match "auto-heal partial provisioning: banner names Windows side" \
    "$out" 'Windows NRPT setup failed'

reset_conf
seed_mode external 127.0.0.1.sslip.io
TEST_AUTO_STATE="windows-broken"
_dns::auto_transition >/dev/null 2>&1
assert_eq "user external: preferred untouched" "external" "$(conf_val preferred)"
assert_eq "user external: active domain untouched" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"

reset_conf
seed_mode local 127.0.0.1.sslip.io
TEST_AUTO_STATE="resolver-not-running"
_dns::auto_transition >/dev/null 2>&1
assert_eq "resolver down: no transition" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"

TEST_AUTO_STATE="both-ok"
TEST_AUTO_WINDOWS="unknown"
_dns::auto_transition >/dev/null 2>&1
assert_eq "tooling failure: no transition" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"

reset_conf
seed_mode local test
TEST_AUTO_STATE="wsl-broken"
TEST_AUTO_WSL="broken"
_dns::auto_transition >/dev/null 2>&1
assert_eq "partial tooling failure: no degrade transition" \
    "test" "$(conf_val active_domain)"
TEST_AUTO_WSL="ok"
TEST_AUTO_WINDOWS="ok"

reset_conf
seed_mode local 127.0.0.1.sslip.io
_dns::detect_platform() { printf 'unsupported\n'; }
TEST_AUTO_STATE="both-ok"
_dns::auto_transition >/dev/null 2>&1
assert_eq "non-WSL: no transition" \
    "127.0.0.1.sslip.io" "$(conf_val active_domain)"

echo
if [ "$fail_count" -eq 0 ]; then
    echo "All assertions passed."
else
    echo "$fail_count assertion(s) failed."
    exit 1
fi
