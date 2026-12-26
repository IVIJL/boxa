#!/usr/bin/env bash
# Drift of the Windows host state: `dns-install.sh drift`, and how `dns-status`
# and `boxa doctor` show it.
#
# Usage: bash tests/windows-host-state.sh
#
# Runs the real docker-run.sh, dns-install.sh and ensure-keep-awake.sh from a
# fixture checkout. powershell.exe, getent, docker, mkcert and curl are stubs;
# the powershell.exe stub answers from TEST_* variables and logs every decoded
# command, so the number of calls and the absence of an elevation are checked.
set -euo pipefail

BOXA_REPO="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT

export HOME="$ROOT/home"
export XDG_CONFIG_HOME="$HOME/.config" XDG_STATE_HOME="$HOME/.local/state"
export BOXA_DNS_CONF="$ROOT/dns.conf" BOXA_HTTPS_CONF="$ROOT/https.conf"
export BOXA_CERTS_DIR="$ROOT/certs"
export BOXA_KEEP_AWAKE_PLATFORM=wsl2
export REAL_DNS_INSTALL="$BOXA_REPO/scripts/dns-install.sh"
export TEST_LOG="$ROOT/powershell.log" TEST_CAROOT="$ROOT/caroot" TEST_APPDATA="$ROOT/appdata"
KEEP_AWAKE_CONF="$XDG_CONFIG_HOME/boxa/keep-awake.conf"
CLI="$ROOT/cli"
mkdir -p "$HOME" "$XDG_CONFIG_HOME/boxa/connect" "$ROOT/bin" "$CLI/scripts" \
    "$TEST_CAROOT" "$TEST_APPDATA"

fail_count=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() {
    printf 'FAIL  %s\n%s\n' "$1" "$2"
    fail_count=$((fail_count + 1))
}
assert_eq() {
    if [ "$2" = "$3" ]; then pass "$1"; else fail "$1" "      expected: $2
      actual:   $3"; fi
}
assert_contains() {
    if [[ "$3" == *"$2"* ]]; then pass "$1"; else fail "$1" "      missing: $2
$3"; fi
}
assert_not_contains() {
    if [[ "$3" != *"$2"* ]]; then pass "$1"; else fail "$1" "      unexpected: $2
$3"; fi
}

# --- Fixture checkout --------------------------------------------------------

cp "$BOXA_REPO/docker-run.sh" "$CLI/docker-run.sh"
cp -R "$BOXA_REPO/lib" "$CLI/lib"
cp "$BOXA_REPO/scripts/ensure-keep-awake.sh" "$CLI/scripts/"
# The real probe and dispatch, only with a short list of steps.
cat >> "$CLI/lib/provisioning.sh" <<'EOF'
BOXA_PROVISIONING_STEPS=("git|-|C" "keep-awake|scripts/ensure-keep-awake.sh|B")
EOF
# The real script on a chosen platform. `install` is the older resolver
# self-heal of doctor (no drop-in in the test environment), not the drift check.
cat > "$CLI/scripts/dns-install.sh" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" != install ] || exit 0
source "$REAL_DNS_INSTALL"
_dns::detect_platform() { printf '%s\n' "${TEST_PLATFORM:-wsl2}"; }
main "$@"
EOF
chmod +x "$CLI/scripts/dns-install.sh"

# --- Stubs -------------------------------------------------------------------

cat > "$ROOT/bin/powershell.exe" <<'EOF'
#!/usr/bin/env bash
script="${*: -1}"
case " $* " in
    *' -EncodedCommand '*) script="$(printf '%s' "$script" | base64 -d | iconv -f UTF-16LE)" ;;
esac
printf 'CALL %s\n' "$script" >> "$TEST_LOG"
case "${TEST_POWERSHELL:-answer}" in
    # A child process, so that a killed parent alone would keep the pipe open.
    hang) sleep 30; exit 0 ;;
    # The path probe reads exit 1 as "broken" and 2 as "no answer".
    fail) [[ "$script" != *Resolve-DnsName* ]] || exit 2
          printf '#< CLIXML\r\n<Objs Version="1.1.0.1"></Objs>' >&2; exit 1 ;;
esac
case "$script" in
    *Get-DnsClientNrptRule*|*X509Store*|*'Cert:\LocalMachine'*|*Get-NetIPAddress*)
        printf '#< CLIXML\r\n' >&2
        if [[ "$script" == *Get-DnsClientNrptRule* ]]; then
            [ -z "${TEST_DNS-dns=ok}" ] || printf '%s\r\n' "${TEST_DNS-dns=ok}"
        fi
        # Like a Windows PowerShell that finds the modules of PowerShell 7 first:
        # it has no Cert: drive.
        if [[ "$script" == *X509Store* && "$script" != *Cert:* ]]; then
            wanted="$(sed -n "s/.*Thumbprint -eq '\([0-9A-F]*\)'.*/\1/p" <<< "$script")"
            if [[ " ${TEST_CA_MACHINE:-} " == *" $wanted "* ]]; then printf 'ca=ok\r\n'
            elif [[ " ${TEST_CA_USER:-} " == *" $wanted "* ]]; then printf 'ca=user\r\n'
            else printf 'ca=missing\r\n'; fi
        fi
        if [[ "$script" == *Get-NetIPAddress* ]]; then
            [ -z "${TEST_FIREWALL-firewall=ok}" ] || printf '%s\r\n' "${TEST_FIREWALL-firewall=ok}"
        fi
        ;;
    *Get-NetFirewallRule*) [ "${TEST_FIREWALL-firewall=ok}" = firewall=ok ] || exit 3 ;;
    *LocalApplicationData*) printf 'C:\\Users\\Test\\AppData\\Local\r\n' ;;
esac
exit 0
EOF
cat > "$ROOT/bin/wslpath" <<'EOF'
#!/usr/bin/env bash
printf '%s/Boxa\n' "$TEST_APPDATA"
EOF
cat > "$ROOT/bin/getent" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" = hosts ] || exec /usr/bin/getent "$@"
printf 'getent\n' >> "$TEST_LOG.getent"
case "${TEST_GETENT:-ok}" in
    ok)    printf '127.0.0.1       %s\n' "$2" ;;
    wrong) printf '203.0.113.9     %s\n' "$2" ;;
    hang)  sleep 30 ;;
    *)     exit 2 ;;
esac
EOF
cat > "$ROOT/bin/docker" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" != ps ] || [ "${TEST_RESOLVER:-running}" != running ] || printf 'boxa_dns\n'
exit 0
EOF
cat > "$ROOT/bin/mkcert" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    -version) printf 'v1.4.4\n' ;;
    -CAROOT)  printf '%s\n' "$TEST_CAROOT" ;;
esac
EOF
printf '#!/bin/sh\nprintf "127.0.0.1\\n"\n' > "$ROOT/bin/dig"
printf '#!/bin/sh\nprintf "{\\"activeHolders\\":[]}\\n"\n' > "$ROOT/bin/curl"
printf '#!/bin/sh\nexit 0\n' > "$ROOT/bin/schtasks.exe"
printf '#!/bin/sh\nexit 0\n' > "$ROOT/bin/setsid"
chmod +x "$ROOT/bin"/*
# The same without any powershell.exe.
cp -R "$ROOT/bin" "$ROOT/bin-no-powershell"
rm "$ROOT/bin-no-powershell/powershell.exe"
# Without the Windows directories, where a WSL2 host has the real one.
BASE_PATH="$(tr ':' '\n' <<< "$PATH" | grep -v '^/mnt/' | paste -sd: -)"
export PATH="$ROOT/bin:$BASE_PATH"

# Two mkcert roots: the current one and the one of an earlier installation.
new_root() {
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=mkcert test" \
        -keyout /dev/null -out "$1" 2>/dev/null
    openssl x509 -in "$1" -outform DER | sha1sum | awk '{ print toupper($1) }'
}
OLD_CA="$(new_root "$ROOT/old.pem")"
CURRENT_CA="$(new_root "$TEST_CAROOT/rootCA.pem")"

# --- Scenario helpers --------------------------------------------------------

export TEST_PLATFORM TEST_POWERSHELL TEST_DNS TEST_CA_MACHINE TEST_CA_USER
export TEST_FIREWALL TEST_GETENT TEST_RESOLVER

# A healthy WSL2 host with local DNS, HTTPS in Windows and keep-awake.
healthy_host() {
    TEST_PLATFORM=wsl2 TEST_POWERSHELL=answer TEST_DNS="dns=ok"
    TEST_CA_MACHINE="$CURRENT_CA" TEST_CA_USER="" TEST_FIREWALL="firewall=ok"
    TEST_GETENT=ok TEST_RESOLVER=running
    BOXA_KEEP_AWAKE_PLATFORM=wsl2
    printf 'preferred=local\nactive_domain=test\n' > "$BOXA_DNS_CONF"
    printf 'active=true\nca_installed_platforms=linux,windows\n' > "$BOXA_HTTPS_CONF"
    printf 'enabled=true\noptout=false\nautostart=terminal\nconnection=ok\n' > "$KEEP_AWAKE_CONF"
    printf 'keep-awake\thost\t17777\t17777\n' > "$XDG_CONFIG_HOME/boxa/connect/_all.tsv"
    mkdir -p "$TEST_APPDATA/Boxa"
    printf '#!/bin/sh\n' > "$TEST_APPDATA/Boxa/keep-awake.exe"
    chmod +x "$TEST_APPDATA/Boxa/keep-awake.exe"
}

drift() { : > "$TEST_LOG"; : > "$TEST_LOG.getent"; REPORT="$(bash "$CLI/scripts/dns-install.sh" drift)"; }
field() { sed -n "s|^$1=||p" <<< "$REPORT"; }
assert_field() { assert_eq "$1" "$3" "$(field "$2")"; }
calls() { grep -c '^CALL ' "$TEST_LOG" || true; }

run_doctor() {
    : > "$TEST_LOG"
    DOCTOR_RC=0
    DOCTOR="$(bash "$CLI/docker-run.sh" doctor 2>&1)" || DOCTOR_RC=$?
}
run_status() { STATUS="$(bash "$CLI/scripts/dns-install.sh" status 2>&1)"; }
assert_no_elevation() { assert_not_contains "$1" "RunAs" "$(cat "$TEST_LOG")"; }

# --- Healthy host ------------------------------------------------------------

healthy_host
drift
assert_field "healthy: applicable" applicable true
for item in windows-dns windows-ca windows-firewall wsl-libc; do
    assert_field "healthy: $item" "$item" ok
done
assert_eq "healthy: one PowerShell call for all facts" 1 "$(calls)"
facts_script="$(cat "$TEST_LOG")"
assert_contains "query: NRPT rule by namespace" "Namespace -contains '.test'" "$facts_script"
assert_contains "query: current CA by thumbprint" "'$CURRENT_CA'" "$facts_script"
assert_contains "query: rule name of ensure-keep-awake.sh" \
    "Get-NetFirewallRule -Name 'BoxaKeepAwakeWSL' -ErrorAction Stop" "$facts_script"
assert_contains "query: only the exact error id means not found" \
    "-like 'CmdletizationQuery_NotFound*'" "$facts_script"

run_doctor
assert_eq "healthy doctor: exit 0" 0 "$DOCTOR_RC"
assert_contains "healthy doctor: verdict" "Host provisioning is healthy." "$DOCTOR"
assert_contains "healthy doctor: keep-awake is OK" "  - keep-awake " "$DOCTOR"
assert_contains "healthy doctor: section" "Windows host state:" "$DOCTOR"
assert_not_contains "healthy doctor: no repair command" "Repair:" "$DOCTOR"
assert_eq "healthy doctor: one drift query" 1 "$(grep -c 'Get-DnsClientNrptRule' "$TEST_LOG")"
assert_no_elevation "healthy doctor: no elevation"

run_status
assert_contains "dns-status: section" "Windows host state:" "$STATUS"
assert_contains "dns-status: trust stores are only recorded" \
    "linux,windows (recorded, not verified)" "$STATUS"

# --- NRPT rule ---------------------------------------------------------------

healthy_host
TEST_DNS="dns=missing" TEST_GETENT=missing
conf_before="$(cat "$BOXA_DNS_CONF" "$BOXA_HTTPS_CONF" "$KEEP_AWAKE_CONF")"
drift
assert_field "rule missing: state" windows-dns missing
assert_field "rule missing: libc fails too" wsl-libc missing
assert_contains "rule missing: libc is a consequence" \
    "possibly a consequence of windows-dns" "$(field wsl-libc-detail)"
run_doctor
assert_eq "rule missing: doctor exits 1" 1 "$DOCTOR_RC"
assert_contains "rule missing: doctor names the repair" \
    "Repair: boxa doctor --fix windows-dns" "$DOCTOR"
assert_not_contains "rule missing: doctor is not healthy" "Host provisioning is healthy" "$DOCTOR"
assert_contains "rule missing: the path verdict stays" "Verdict:       both-ok" "$DOCTOR"
assert_no_elevation "rule missing: doctor does not elevate"
: > "$TEST_LOG"
run_status
assert_contains "rule missing: dns-status names the repair" \
    "Repair: boxa doctor --fix windows-dns" "$STATUS"
assert_contains "rule missing: the domain stays" "Active domain:      test" "$STATUS"
assert_no_elevation "rule missing: dns-status does not elevate"
assert_eq "rule missing: configuration unchanged" "$conf_before" \
    "$(cat "$BOXA_DNS_CONF" "$BOXA_HTTPS_CONF" "$KEEP_AWAKE_CONF")"

healthy_host
TEST_DNS="dns=conflict 10.0.0.53 10.0.0.54"
run_doctor
assert_eq "foreign rule: doctor exits 1" 1 "$DOCTOR_RC"
assert_contains "foreign rule: conflict names the servers" \
    "conflict - the Windows DNS (NRPT) rule for .test points to 10.0.0.53 10.0.0.54;" "$DOCTOR"
assert_contains "foreign rule: to be resolved by hand" "by hand" "$DOCTOR"
assert_not_contains "foreign rule: no repair command" "Repair:" "$DOCTOR"
TEST_DNS="dns=conflict "
drift
assert_contains "rule without a server: said so" "points to no name server;" "$(field windows-dns-detail)"

# --- libc on its own ---------------------------------------------------------

healthy_host
for TEST_GETENT in missing wrong; do
    drift
    assert_field "healthy rule, getent $TEST_GETENT: own item" wsl-libc missing
done
assert_not_contains "own libc item: no consequence" "consequence" "$(field wsl-libc-detail)"
assert_contains "own libc item: own text" "/etc/resolv.conf" "$(field wsl-libc-detail)"
run_doctor
assert_eq "own libc item: doctor exits 1" 1 "$DOCTOR_RC"
assert_not_contains "own libc item: no repair command" "Repair:" "$DOCTOR"

export BOXA_DNS_LIBC_TIMEOUT_SECONDS=0.3
TEST_GETENT=hang
drift
assert_field "hanging getent: unknown" wsl-libc unknown
unset BOXA_DNS_LIBC_TIMEOUT_SECONDS

# --- Root CA -----------------------------------------------------------------

healthy_host
TEST_CA_MACHINE="$OLD_CA" TEST_CA_USER="$OLD_CA"
run_doctor
assert_eq "only an old mkcert root: doctor exits 1" 1 "$DOCTOR_RC"
assert_contains "only an old mkcert root: the current one is missing" \
    "Repair: boxa doctor --fix windows-ca" "$DOCTOR"
TEST_CA_MACHINE="" TEST_CA_USER="$OLD_CA $CURRENT_CA"
drift
assert_field "CurrentUser only: ok" windows-ca ok
assert_contains "CurrentUser only: remark" "only in CurrentUser\\Root" "$(field windows-ca-detail)"
run_doctor
assert_eq "CurrentUser only: doctor exits 0" 0 "$DOCTOR_RC"

mv "$TEST_CAROOT/rootCA.pem" "$ROOT/current.pem"
for broken in missing garbage; do
    [ "$broken" = missing ] || printf "'; evil '\n" > "$TEST_CAROOT/rootCA.pem"
    drift
    assert_field "rootCA.pem $broken: unknown" windows-ca unknown
    assert_not_contains "rootCA.pem $broken: no certificate query" "X509Store" "$(cat "$TEST_LOG")"
done
mv "$ROOT/current.pem" "$TEST_CAROOT/rootCA.pem"

# --- Firewall rule -----------------------------------------------------------

healthy_host
TEST_FIREWALL="firewall=missing"
run_doctor
assert_eq "firewall rule missing: doctor exits 1" 1 "$DOCTOR_RC"
assert_contains "firewall rule missing: repair" "Repair: boxa doctor --fix windows-firewall" "$DOCTOR"
assert_not_contains "firewall rule missing: keep-awake is not OK" "  - keep-awake" "$DOCTOR"
assert_contains "firewall rule missing: other steps stay OK" "  - git" "$DOCTOR"
assert_contains "firewall rule missing: relay target stays" "Relay target: loopback" "$DOCTOR"
assert_eq "firewall rule missing: reported once" 1 "$(grep -ci 'firewall rule' <<< "$DOCTOR")"
assert_no_elevation "firewall rule missing: no elevation"

# --- n/a ---------------------------------------------------------------------

healthy_host
printf 'preferred=external\nactive_domain=127.0.0.1.sslip.io\n' > "$BOXA_DNS_CONF"
drift
assert_field "external mode: rule n/a" windows-dns n/a
assert_field "external mode: libc n/a" wsl-libc n/a
printf 'preferred=local\nactive_domain=127.0.0.1.sslip.io\n' > "$BOXA_DNS_CONF"
drift
assert_field "degraded domain: rule n/a" windows-dns n/a
rm "$BOXA_DNS_CONF"
drift
assert_field "no dns.conf: rule n/a" windows-dns n/a
assert_field "no dns.conf: libc n/a" wsl-libc n/a
assert_eq "no dns.conf: no lookup" "" "$(cat "$TEST_LOG.getent")"

healthy_host
printf 'active=false\nca_installed_platforms=linux,windows\n' > "$BOXA_HTTPS_CONF"
drift
assert_field "HTTPS off: CA n/a" windows-ca n/a
printf 'active=true\nca_installed_platforms=linux\n' > "$BOXA_HTTPS_CONF"
drift
assert_field "windows not recorded: CA n/a" windows-ca n/a
printf 'enabled=false\noptout=true\n' > "$KEEP_AWAKE_CONF"
drift
assert_field "keep-awake off: rule n/a" windows-firewall n/a
assert_not_contains "keep-awake off: no firewall query" "Firewall" "$(cat "$TEST_LOG")"
rm "$BOXA_DNS_CONF"
drift
assert_eq "nothing to check: no PowerShell" 0 "$(calls)"

healthy_host
TEST_FIREWALL="firewall=n/a"
run_doctor
assert_eq "mirrored networking: doctor exits 0" 0 "$DOCTOR_RC"
assert_contains "mirrored networking: said so" "n/a - no WSL network adapter" "$DOCTOR"

healthy_host
TEST_RESOLVER=stopped TEST_DNS="dns=missing"
drift
assert_field "stopped boxa_dns: rule still checked" windows-dns missing
assert_field "stopped boxa_dns: libc n/a" wsl-libc n/a
assert_eq "stopped boxa_dns: no lookup" "" "$(cat "$TEST_LOG.getent")"

# --- unknown -----------------------------------------------------------------

export BOXA_DNS_DRIFT_TIMEOUT_SECONDS=0.5 BOXA_KEEP_AWAKE_INTEROP_TIMEOUT_SECONDS=0.5
export BOXA_DNS_INTEROP_TIMEOUT_SECONDS=0.5 BOXA_DNS_INTEROP_KILL_GRACE_SECONDS=0.2
for mode in hang fail absent; do
    healthy_host
    if [ "$mode" = absent ]; then
        PATH="$ROOT/bin-no-powershell:$BASE_PATH"
    else
        TEST_POWERSHELL="$mode"
    fi
    started=$SECONDS
    drift
    for item in windows-dns windows-ca windows-firewall; do
        assert_field "PowerShell $mode: $item" "$item" unknown
    done
    run_doctor
    assert_eq "PowerShell $mode: doctor exits 0" 0 "$DOCTOR_RC"
    assert_contains "PowerShell $mode: shown" "windows-dns:       unknown" "$DOCTOR"
    assert_eq "PowerShell $mode: in time" true \
        "$([ $((SECONDS - started)) -lt 20 ] && echo true || echo false)"
    PATH="$ROOT/bin:$BASE_PATH"
done
# One failed query leaves the other answers alone.
healthy_host
TEST_FIREWALL="" TEST_DNS="dns=missing"
drift
assert_field "partial answer: the failed query is unknown" windows-firewall unknown
assert_field "partial answer: the other one counts" windows-dns missing

TEST_DNS="" TEST_FIREWALL="firewall=ok" TEST_GETENT=missing
run_doctor
assert_contains "unknown rule, failing getent: only a possible consequence" \
    "possibly a consequence of windows-dns" "$DOCTOR"
assert_eq "unknown rule, failing getent: doctor exits 0" 0 "$DOCTOR_RC"

# The toast registration is the other PowerShell call that doctor makes.
toast="$(TEST_POWERSHELL=hang BOXA_ALLOW_FOR_INTEROP_TIMEOUT_SECONDS=0.3 bash -c '
    eval "$(sed -n "/^ensure_wsl_app_id() {/,/^}/p" "$1")"
    is_wsl2() { :; }
    _warn() { printf "WARN %s\n" "$1"; }
    WSL_APP_ID=Test
    ensure_wsl_app_id' _ "$BOXA_REPO/scripts/ensure-allow-for-host-state.sh")"
assert_contains "hanging toast registration ends" "powershell rc=124" "$toast"

# --- Not WSL2 ----------------------------------------------------------------

healthy_host
TEST_PLATFORM=linux-resolved BOXA_KEEP_AWAKE_PLATFORM=linux
rm "$KEEP_AWAKE_CONF"
drift
assert_eq "not WSL2: report" "applicable=false" "$REPORT"
run_doctor
assert_eq "not WSL2: doctor exits 0" 0 "$DOCTOR_RC"
assert_contains "not WSL2: healthy" "Host provisioning is healthy." "$DOCTOR"
assert_not_contains "not WSL2: no section in doctor" "Windows host state" "$DOCTOR"
run_status
assert_not_contains "not WSL2: no section in dns-status" "Windows host state" "$STATUS"
assert_contains "not WSL2: trust stores as before" "trust stores:   linux,windows
" "$STATUS"
assert_eq "not WSL2: no PowerShell" 0 "$(calls)"

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count"
    exit 1
fi
printf '\nAll Windows host state tests passed.\n'
