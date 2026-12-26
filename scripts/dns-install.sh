#!/bin/bash
set -euo pipefail
# Per-OS host-side DNS resolver setup so *.test hostnames route to 127.0.0.1
# (the dnsmasq container started by docker-run.sh::bootstrap_dns). Companion
# to ADR 0007.
#
# Actions:
#   install   detect platform, configure resolver, verify, persist mode
#   status    show platform + active mode + resolver-file state + verification
#   uninstall remove resolver entries and ~/.config/boxa/dns.conf
#
# Mode preference is persisted in ~/.config/boxa/dns.conf
# (override path with BOXA_DNS_CONF). lib/naming.sh parses the file
# strictly; we write it with a key=value updater that preserves unknown
# lines.
#
# Failures cascade to external mode rather than aborting: WARNINGS=()
# collects every issue and prints a colored end-summary so the user knows
# exactly which mode they ended up in and why.

CYAN='\033[1;36m'; YELLOW='\033[1;33m'; GREEN='\033[1;32m'; RED='\033[1;31m'; NC='\033[0m'

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BOXA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# shellcheck source-path=SCRIPTDIR source=../lib/naming.sh disable=SC1091
source "$BOXA_DIR/lib/naming.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/mkcert.sh disable=SC1091
source "$BOXA_DIR/lib/mkcert.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/https.sh disable=SC1091
source "$BOXA_DIR/lib/https.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/cert.sh disable=SC1091
source "$BOXA_DIR/lib/cert.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/brand.sh disable=SC1091
source "$BOXA_DIR/lib/brand.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/system-file.sh disable=SC1091
source "$BOXA_DIR/lib/system-file.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/windows-host-state.sh disable=SC1091
source "$BOXA_DIR/lib/windows-host-state.sh"

DNS_CONF_FILE="${BOXA_DNS_CONF:-$HOME/.config/boxa/dns.conf}"
DEFAULT_EXTERNAL_DOMAIN="127.0.0.1.sslip.io"
DEFAULT_EXTERNAL_PROVIDER="sslip.io"

WARNINGS=()
_warn() {
    WARNINGS+=("$1")
    printf "${YELLOW}WARN: %s${NC}\n" "$1" >&2
}
_info() { printf "${CYAN}%s${NC}\n" "$*"; }
_ok()   { printf "${GREEN}%s${NC}\n" "$*"; }
_fail() { printf "${RED}%s${NC}\n" "$*" >&2; }

usage() {
    cat <<USAGE
Usage: dns-install.sh [install] [--local | --external | --auto]
       dns-install.sh status
       dns-install.sh uninstall
       dns-install.sh purge-ca
       dns-install.sh --enable-https
       dns-install.sh --disable-https

Actions:
  install         Configure host resolver so *.test → 127.0.0.1 (default).
  status          Show platform, active mode, resolver state, verification.
  uninstall       Remove resolver config (per OS) and dns.conf.
  purge-ca        Remove mkcert root CA from native trust stores (WSL2: also
                  Windows certutil Root store + Firefox policies.json merge),
                  delete https.conf, and remove the mkcert CAROOT directory.
                  Fires a UAC prompt on WSL2 / sudo on Linux native.
  --enable-https  Install CA into host trust stores (WSL2: triggers UAC for
                  the Windows side once) and flip https.conf active=true.
  --disable-https Set https.conf active=false (CA stays installed; restore
                  HTTP-only on next 'boxa <project>').

Mode flags (install only):
  --auto       Try local; fall back to external on conflict/failure (default).
  --local      Force local mode; do not fall back.
  --external   Skip resolver setup; persist external (*.${DEFAULT_EXTERNAL_DOMAIN}).
USAGE
}

# --- Platform detection ------------------------------------------------------

# Returns one of: macos | wsl2 | linux-resolved | linux-nm | unsupported.
# WSL2 is checked before generic Linux because it needs two-sided setup
# (Linux-internal resolver + Windows NRPT) that other Linux variants do not.
_dns::detect_platform() {
    local uname_s
    uname_s="$(uname -s 2>/dev/null || echo Unknown)"
    case "$uname_s" in
        Darwin) echo "macos"; return 0 ;;
        Linux)  ;;
        *) echo "unsupported"; return 0 ;;
    esac
    if grep -qi microsoft /proc/version 2>/dev/null; then
        echo "wsl2"
        return 0
    fi
    if command -v systemctl >/dev/null 2>&1 \
        && systemctl is-active --quiet systemd-resolved 2>/dev/null; then
        echo "linux-resolved"
        return 0
    fi
    if _dns::nm_dnsmasq_enabled; then
        echo "linux-nm"
        return 0
    fi
    echo "unsupported"
}

# Check whether NetworkManager is configured to use the dnsmasq plugin
# (the only mode where the NM drop-in approach works).
_dns::nm_dnsmasq_enabled() {
    local rc=0
    grep -hE '^[[:space:]]*dns[[:space:]]*=' \
        /etc/NetworkManager/NetworkManager.conf \
        /etc/NetworkManager/conf.d/*.conf 2>/dev/null \
        | grep -q dnsmasq || rc=$?
    return "$rc"
}

# --- Pre-flight --------------------------------------------------------------

# Is port 53 currently held by something that would conflict with us?
# Returns 0 (yes) on conflict; 1 if free or already ours.
#
# Docker publishes boxa_dns on 127.0.0.1:53 specifically. The conflict
# set is therefore narrow: anything bound to 127.0.0.1:53 itself, or to a
# wildcard (0.0.0.0:53 / *:53 / [::]:53 / [::1]:53) that would also serve
# 127.0.0.1. Resolver listeners on *other* loopback addresses are fine:
#  - systemd-resolved listens on 127.0.0.53:53
#  - NetworkManager-dnsmasq listens on 127.0.1.1:53
# Both coexist with a Docker bind on 127.0.0.1:53, and the per-TLD routing
# we install (`Domains=~test` / `server=/test/...`) is what makes them
# forward .test queries into our container.
_dns::port_53_held_by_other() {
    if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx boxa_dns; then
        return 1
    fi
    local listeners=""
    if command -v ss >/dev/null 2>&1; then
        listeners="$(ss -lntu 2>/dev/null | awk 'NR>1 {print $5}')"
    elif command -v lsof >/dev/null 2>&1; then
        listeners="$({ lsof -nP -iTCP:53 -sTCP:LISTEN 2>/dev/null
                       lsof -nP -iUDP:53 2>/dev/null
                     } | awk 'NR>1 {print $9}')"
    else
        return 1
    fi
    [ -z "$listeners" ] && return 1
    local rc=1
    printf '%s\n' "$listeners" \
        | grep -qE '^(127\.0\.0\.1|0\.0\.0\.0|\*|\[::\]|\[::1\]):53$' && rc=0
    return "$rc"
}

_dns::sudo_available() {
    command -v sudo >/dev/null 2>&1
}

# --- Resolver writers (per platform) -----------------------------------------

_dns::install_macos() {
    local target="/etc/resolver/$BOXA_LOCAL_TLD"
    _info "Installing $target (sudo)..."
    if ! _dns::sudo_available; then
        _warn "sudo not available — cannot write $target"
        return 1
    fi
    # /etc/resolver does not exist on a fresh macOS — the Apple Resolver
    # framework only reads it when present. The helper creates it.
    if ! boxa::write_system_file "$target" "nameserver 127.0.0.1"; then
        _warn "Failed to write $target"
        return 1
    fi
}

_dns::install_linux_resolved() {
    local drop="/etc/systemd/resolved.conf.d/boxa.conf"
    _info "Installing systemd-resolved drop-in $drop (sudo)..."
    if ! _dns::sudo_available; then
        _warn "sudo not available — cannot write $drop"
        return 1
    fi
    # systemd-resolved reads it as its own user, not as root.
    if ! boxa::write_system_file "$drop" "# Managed by boxa dns-install — do not edit.
[Resolve]
DNS=127.0.0.1
Domains=~$BOXA_LOCAL_TLD"; then
        _warn "Failed to write $drop"
        return 1
    fi
    if ! sudo systemctl restart systemd-resolved 2>/dev/null; then
        _warn "systemd-resolved restart failed (drop-in written but not active)"
        return 1
    fi
}

_dns::install_linux_nm() {
    local drop="/etc/NetworkManager/dnsmasq.d/boxa.conf"
    _info "Installing NetworkManager-dnsmasq drop-in $drop (sudo)..."
    if ! _dns::sudo_available; then
        _warn "sudo not available — cannot write $drop"
        return 1
    fi
    if ! boxa::write_system_file "$drop" "server=/$BOXA_LOCAL_TLD/127.0.0.1"; then
        _warn "Failed to write $drop"
        return 1
    fi
    if ! sudo systemctl reload NetworkManager 2>/dev/null; then
        _warn "NetworkManager reload failed (drop-in written but not active)"
        return 1
    fi
}

# WSL2 is two-sided: the WSL2 distro needs systemd-resolved (for WSL2-side
# curl) and the Windows host needs an NRPT rule (for browser + native Windows
# tools). Both ultimately route to 127.0.0.1:53 inside WSL2 via WSL2
# localhost forwarding. Either side may fail independently; we keep what
# worked and warn loudly about the rest. Returns 0 when all applicable sides
# are configured, 1 when nothing applicable is configured, 2 for a partial
# setup, and 3 when Windows sends .test to another DNS server. Normal install
# accepts rc=2 as "local mode is at least partially functional"; automatic
# recovery requires rc=0 before advertising .test again.
_dns::install_wsl2() {
    local linux_applicable=0 linux_ok=0 windows_ok=0 nrpt_rc=0
    _DNS_WSL2_INSTALL_FAILURE=""

    if command -v systemctl >/dev/null 2>&1 \
        && systemctl is-active --quiet systemd-resolved 2>/dev/null; then
        linux_applicable=1
        if _dns::install_linux_resolved; then
            linux_ok=1
        fi
    else
        _warn "systemd-resolved not active in this WSL2 distro — WSL2-side .test won't resolve. Enable it via /etc/wsl.conf [boot] systemd=true."
    fi

    if command -v powershell.exe >/dev/null 2>&1; then
        # Without this look, recovery would open UAC on every Container start
        # only to find the same foreign rule again.
        case "$(_dns::windows_facts true "" "")" in
            dns=ok)        ;;
            dns=conflict*) _dns::warn_nrpt_conflict; nrpt_rc=3 ;;
            *)             _dns::install_wsl2_nrpt || nrpt_rc=$? ;;
        esac
        if [ "$nrpt_rc" -eq 3 ]; then
            _DNS_WSL2_INSTALL_FAILURE="Windows has a .${BOXA_LOCAL_TLD} DNS (NRPT) rule for another server"
            return 3
        fi
        [ "$nrpt_rc" -ne 0 ] || windows_ok=1
    else
        _warn "powershell.exe not found — cannot configure Windows NRPT. Run from a WSL2 distro with Windows interop enabled."
    fi

    if [ "$linux_applicable" -eq 0 ]; then
        if [ "$windows_ok" -eq 1 ]; then
            return 0
        fi
        _DNS_WSL2_INSTALL_FAILURE="Windows NRPT setup failed"
        return 1
    fi

    if [ "$linux_ok" -eq 1 ] && [ "$windows_ok" -eq 1 ]; then
        return 0
    elif [ "$linux_ok" -eq 0 ] && [ "$windows_ok" -eq 0 ]; then
        _DNS_WSL2_INSTALL_FAILURE="WSL2-side systemd-resolved and Windows NRPT setup failed"
        return 1
    elif [ "$linux_ok" -eq 0 ]; then
        _DNS_WSL2_INSTALL_FAILURE="WSL2-side systemd-resolved setup failed"
    else
        _DNS_WSL2_INSTALL_FAILURE="Windows NRPT setup failed"
    fi
    return 2
}

# Run a script in an elevated PowerShell (the UAC prompt appears here) and
# return its exit code. Both layers travel as UTF-16LE base64, which side-steps
# the nested quoting of Start-Process -ArgumentList. `-PassThru` is the only way
# to observe ExitCode; without it Start-Process returns nothing.
#
# Two codes belong to the wrapper, so the script must not use them:
#   3  The user declined (Win32 error 1223, ERROR_CANCELLED). Start-Process
#      wraps the Win32Exception into an InvalidOperationException that keeps
#      only its localised message, so the message is what gets compared.
#   1  Any other Start-Process error (missing exe, COM init failure, etc.).
#
# `-ErrorAction Stop` is load-bearing: by default Start-Process emits the
# UAC-cancel as a NON-terminating error, which exits the try-block without ever
# reaching the catch.
_dns::run_elevated() {
    local encoded_inner outer encoded_outer rc=0
    encoded_inner="$(printf '%s' "$1" | iconv -t UTF-16LE | base64 -w0)"
    outer="try { \$p = Start-Process powershell -Verb RunAs -Wait -PassThru -ErrorAction Stop -ArgumentList '-NoProfile','-EncodedCommand','${encoded_inner}'; exit \$p.ExitCode } catch { if (\$_.Exception.Message.Contains([ComponentModel.Win32Exception]::new(1223).Message)) { exit 3 } exit 1 }"
    encoded_outer="$(printf '%s' "$outer" | iconv -t UTF-16LE | base64 -w0)"
    powershell.exe -NoProfile -EncodedCommand "$encoded_outer" >/dev/null 2>&1 || rc=$?
    return "$rc"
}

# PowerShell lines that set $rules (the .test rules) and $servers (theirs).
_dns::nrpt_lookup() {
    cat <<PS_LOOKUP
    \$rules = @(Get-DnsClientNrptRule -ErrorAction Stop | Where-Object { \$_.Namespace -contains '.${BOXA_LOCAL_TLD}' })
    \$servers = @(\$rules | ForEach-Object { \$_.NameServers } | Where-Object { \$_ } | ForEach-Object { [string]\$_ })
PS_LOOKUP
}

_dns::warn_nrpt_conflict() {
    _warn "Windows already has a DNS (NRPT) rule for .${BOXA_LOCAL_TLD} that points to another server — boxa added nothing. Resolve it by hand (see: boxa dns-status)."
}

# Add the Windows NRPT rule, and nothing else. Returns 0 only when Windows
# shows the rule afterwards, 3 when a .test rule for another server is there (a
# second one is never added next to it), 1 for a declined UAC and any failure.
_dns::install_wsl2_nrpt() {
    if ! command -v iconv >/dev/null 2>&1 || ! command -v base64 >/dev/null 2>&1; then
        _warn "iconv / base64 missing — cannot encode PowerShell command for NRPT setup."
        return 1
    fi
    local tld="$BOXA_LOCAL_TLD"
    local ps_cmd
    # The rules are read again here: they can change while UAC waits.
    ps_cmd="\$ErrorActionPreference = 'Stop'
try {
$(_dns::nrpt_lookup)
    if (\$servers -contains '127.0.0.1') { exit 0 }
    if (\$rules.Count -gt 0) { exit 4 }
    \$null = Add-DnsClientNrptRule -Namespace '.${tld}' -NameServers '127.0.0.1'
} catch { exit 2 }
exit 0"
    _info "Adding the Windows DNS (NRPT) rule .${tld} -> 127.0.0.1 (UAC will prompt)..."
    # Tells doctor that the user was already asked for the rule in this run.
    [ -z "${_BOXA_NRPT_ATTEMPT_FILE:-}" ] || echo asked > "$_BOXA_NRPT_ATTEMPT_FILE"
    local rc=0 reason
    _dns::run_elevated "$ps_cmd" || rc=$?
    case "$rc" in
        0)
            [ "$(_dns::windows_facts true "" "")" != "dns=ok" ] || return 0
            reason="Windows does not show the new NRPT rule"
            ;;
        3) reason="UAC was declined, the Windows NRPT rule was not added" ;;
        4) _dns::warn_nrpt_conflict; return 3 ;;
        *) reason="Windows NRPT setup failed (exit $rc)" ;;
    esac
    _warn "$reason — Windows browser will not resolve .${tld} URLs in local mode."
    return 1
}

# --- Post-verify -------------------------------------------------------------

# Returns 0 iff a probe *.test hostname resolves to 127.0.0.1. Tries libc
# resolver first (honors /etc/resolver on macOS, NRPT on Windows-as-WSL2-
# host, systemd-resolved on Linux), then falls back to dscacheutil (macOS)
# and `dig @127.0.0.1` (direct query to our dnsmasq).
_dns::resolver_works() {
    local probe="boxa-probe-$$.${BOXA_LOCAL_TLD}"
    if command -v getent >/dev/null 2>&1 \
        && getent hosts "$probe" 2>/dev/null | grep -q '127\.0\.0\.1'; then
        return 0
    fi
    if command -v dscacheutil >/dev/null 2>&1 \
        && dscacheutil -q host -a name "$probe" 2>/dev/null | grep -q '127\.0\.0\.1'; then
        return 0
    fi
    if command -v dig >/dev/null 2>&1 \
        && dig +short +time=1 +tries=1 "$probe" @127.0.0.1 2>/dev/null | grep -q '127\.0\.0\.1'; then
        return 0
    fi
    return 1
}

# --- Functional WSL2 DNS path probes ----------------------------------------

# Print the boxa_dns lifecycle state consumed by both status output and the
# functional probes: running | stopped | not-created.
_dns::resolver_container_state() {
    if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx boxa_dns; then
        printf 'running'
    elif docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx boxa_dns; then
        printf 'stopped'
    else
        printf 'not-created'
    fi
}

# Start the shared resolver so a fresh WSL2 install can probe the functional
# path before deciding whether the host artifacts would be useful. This is the
# same container shape as docker-run.sh's normal bootstrap; failure stays
# inconclusive and therefore cannot be mistaken for DNS degradation.
_dns::wait_for_probe_resolver() {
    local timeout_seconds="${BOXA_DNS_RESOLVER_READY_TIMEOUT_SECONDS:-3}"
    local poll_seconds="${BOXA_DNS_RESOLVER_READY_POLL_SECONDS:-0.2}"
    local deadline result
    deadline=$((SECONDS + timeout_seconds))

    while true; do
        result="$(_dns::probe_wsl_path "boxa-ready-probe-$$-${RANDOM}.${BOXA_LOCAL_TLD}")"
        case "$result" in
            ok|unknown) return 0 ;;
        esac
        [ "$SECONDS" -lt "$deadline" ] || return 1
        sleep "$poll_seconds"
    done
}

_dns::start_probe_resolver() {
    local config_dir="$HOME/.config/$CLI_NAME/dns"
    local template="$BOXA_DIR/config/dns/boxa.conf"
    local runtime="$config_dir/boxa.conf"

    docker image inspect "$BRAND_IMAGE" >/dev/null 2>&1 || return 1
    docker network inspect devproxy >/dev/null 2>&1 \
        || docker network create devproxy >/dev/null
    mkdir -p "$config_dir"
    if [ ! -f "$runtime" ] || ! cmp -s "$template" "$runtime"; then
        cat "$template" > "$runtime"
    fi

    if docker ps -a --filter "name=^boxa_dns$" --filter "status=exited" \
            --format '{{.ID}}' | grep -q .; then
        docker start boxa_dns >/dev/null
    elif ! docker ps --format '{{.Names}}' | grep -qx boxa_dns; then
        docker run -d --name boxa_dns --pull=never --restart unless-stopped \
            --network devproxy \
            -u root \
            -p 127.0.0.1:53:53/udp \
            -p 127.0.0.1:53:53/tcp \
            -v "$runtime:/etc/boxa-dns.conf:ro" \
            --entrypoint dnsmasq \
            "$BRAND_IMAGE" \
            --keep-in-foreground --conf-file=/etc/boxa-dns.conf >/dev/null
    fi

    # Docker reports the container running before dnsmasq has necessarily
    # bound port 53. Bound the readiness wait, then let the full probe own the
    # eventual broken/unknown verdict even when startup remains slow.
    _dns::wait_for_probe_resolver || true
    return 0
}

# Query the exact WSL-side path used by local .test URLs. Prints
# ok | broken | unknown; missing tooling is never evidence of degradation.
_dns::probe_wsl_path() {
    local probe="$1"
    if ! command -v dig >/dev/null 2>&1; then
        printf 'unknown'
        return 0
    fi
    if dig +short +time=1 +tries=1 "$probe" @127.0.0.1 2>/dev/null \
            | grep -q '127\.0\.0\.1'; then
        printf 'ok'
    else
        printf 'broken'
    fi
}

# Query the exact Windows path used by NRPT. The PowerShell job provides the
# timeout, so a wedged resolver cannot hold a boxa command open indefinitely.
# Exit 1 from the encoded command is a completed/expired DNS query (broken);
# every other PowerShell/tooling failure is unknown and must never trigger DNS
# degradation. Prints ok | broken | unknown.
_dns::probe_windows_path() {
    local probe="$1"
    if ! command -v powershell.exe >/dev/null 2>&1 \
        || ! command -v iconv >/dev/null 2>&1 \
        || ! command -v base64 >/dev/null 2>&1; then
        printf 'unknown'
        return 0
    fi

    local ps_cmd encoded rc=0 ps_pid watchdog_pid
    local timeout_seconds="${BOXA_DNS_INTEROP_TIMEOUT_SECONDS:-5}"
    local kill_grace_seconds="${BOXA_DNS_INTEROP_KILL_GRACE_SECONDS:-1}"
    ps_cmd="$(cat <<PS_PROBE
\$ErrorActionPreference = 'Stop'
try {
    if (-not (Get-Command Resolve-DnsName -ErrorAction SilentlyContinue)) { exit 2 }
    \$job = Start-Job -ScriptBlock {
        param(\$Probe)
        try {
            \$answer = Resolve-DnsName -Name \$Probe -Server '127.0.0.1' -DnsOnly -Type A -ErrorAction Stop
            if (@(\$answer | Where-Object { \$_.IPAddress -eq '127.0.0.1' }).Count -gt 0) { 'ok' } else { 'broken' }
        } catch { 'broken' }
    } -ArgumentList '${probe}'
    if (\$null -eq (Wait-Job -Job \$job -Timeout 3)) {
        Stop-Job -Job \$job -ErrorAction SilentlyContinue
        Remove-Job -Job \$job -Force -ErrorAction SilentlyContinue
        exit 1
    }
    if (\$job.State -ne 'Completed') {
        Remove-Job -Job \$job -Force -ErrorAction SilentlyContinue
        exit 2
    }
    \$result = @(Receive-Job -Job \$job -ErrorAction Stop)
    Remove-Job -Job \$job -Force -ErrorAction SilentlyContinue
    if (\$result -contains 'ok') { exit 0 }
    if (\$result -contains 'broken') { exit 1 }
    exit 2
} catch { exit 2 }
PS_PROBE
)"
    encoded="$(printf '%s' "$ps_cmd" | iconv -t UTF-16LE | base64 -w0)"
    powershell.exe -NoProfile -EncodedCommand "$encoded" >/dev/null 2>&1 &
    ps_pid=$!
    # The in-PowerShell job bounds the DNS query itself. This outer watchdog
    # also bounds interop startup/tooling hangs; those map to unknown below.
    # Its output must go to /dev/null: callers read this function through a
    # command substitution, and a watchdog (or its orphaned `sleep`) holding
    # that pipe open would stall every probe for the full timeout.
    (
        sleep "$timeout_seconds"
        kill "$ps_pid" 2>/dev/null || exit 0
        sleep "$kill_grace_seconds"
        kill -KILL "$ps_pid" 2>/dev/null || true
    ) >/dev/null 2>&1 &
    watchdog_pid=$!
    wait "$ps_pid" || rc=$?
    kill "$watchdog_pid" 2>/dev/null || true
    wait "$watchdog_pid" 2>/dev/null || true
    case "$rc" in
        0) printf 'ok' ;;
        1) printf 'broken' ;;
        *) printf 'unknown' ;;
    esac
}

# Best-effort WSL configuration reader. Configuration only names a failed
# functional probe; it never participates in the verdict. Tests may point the
# reader at a fixture with BOXA_WSLCONFIG_FILE.
_dns::wslconfig_value() {
    local wanted="$1" config="${BOXA_WSLCONFIG_FILE:-}"
    if [ -z "$config" ]; then
        command -v cmd.exe >/dev/null 2>&1 || return 0
        command -v wslpath >/dev/null 2>&1 || return 0
        local windows_home
        windows_home="$(cmd.exe /c 'echo %USERPROFILE%' 2>/dev/null | tr -d '\r\n')"
        [ -n "$windows_home" ] || return 0
        config="$(wslpath -u "$windows_home" 2>/dev/null)/.wslconfig"
    fi
    [ -f "$config" ] || return 0
    awk -v wanted="$wanted" '
        function trim(s) { sub(/^[[:space:]]+/, "", s); sub(/[[:space:]]+$/, "", s); return s }
        /^[[:space:]]*\[/ {
            section=tolower($0)
            gsub(/[[:space:]\[\]]/, "", section)
            next
        }
        section == "wsl2" && index($0, "=") {
            key=tolower(trim(substr($0, 1, index($0, "=") - 1)))
            value=trim(substr($0, index($0, "=") + 1))
            sub(/[[:space:]]*[#;].*$/, "", value)
            if (key == tolower(wanted)) { print tolower(trim(value)); exit }
        }
    ' "$config" 2>/dev/null
}

# Print a human explanation for a broken functional path. This is deliberately
# best-effort and separate from `_dns::probe_paths`' decision.
_dns::probe_cause() {
    local networking_mode="" configured_mode="" localhost_forwarding=""
    if command -v wslinfo >/dev/null 2>&1; then
        networking_mode="$(wslinfo --networking-mode 2>/dev/null | tr '[:upper:]' '[:lower:]' | tr -d '\r\n')"
    fi
    configured_mode="$(_dns::wslconfig_value networkingMode)"
    localhost_forwarding="$(_dns::wslconfig_value localhostForwarding)"

    if [ "$networking_mode" = "mirrored" ] || [ "$configured_mode" = "mirrored" ]; then
        printf 'WSL2 mirrored networking (networkingMode=mirrored) blocks loopback DNS on port 53'
    elif [ "$localhost_forwarding" = "false" ]; then
        printf 'WSL2 localhost forwarding is disabled (localhostForwarding=false)'
    else
        printf 'WSL2 loopback DNS path is unavailable (cause not identified from configuration)'
    fi
}

# Probe both sides once and populate reusable result globals. Prints exactly
# one verdict: both-ok | windows-broken | wsl-broken | resolver-not-running.
# A probe tooling failure leaves that side unknown but deliberately maps to the
# non-degrading both-ok verdict when the other path is healthy because there is
# no evidence of breakage.
_dns::probe_paths() {
    local container_state probe
    container_state="$(_dns::resolver_container_state)"
    _DNS_WSL_PROBE_RESULT="not-run"
    _DNS_WINDOWS_PROBE_RESULT="not-run"
    _DNS_PROBE_CAUSE=""
    if [ "$container_state" != "running" ]; then
        _DNS_PATH_PROBE_STATE="resolver-not-running"
        printf '%s' "$_DNS_PATH_PROBE_STATE"
        return 0
    fi

    probe="boxa-path-probe-$$-${RANDOM}.${BOXA_LOCAL_TLD}"
    _DNS_WSL_PROBE_RESULT="$(_dns::probe_wsl_path "$probe")"
    _DNS_WINDOWS_PROBE_RESULT="$(_dns::probe_windows_path "$probe")"
    if [ "$_DNS_WSL_PROBE_RESULT" = "broken" ]; then
        _DNS_PATH_PROBE_STATE="wsl-broken"
    elif [ "$_DNS_WINDOWS_PROBE_RESULT" = "broken" ]; then
        _DNS_PATH_PROBE_STATE="windows-broken"
    else
        _DNS_PATH_PROBE_STATE="both-ok"
    fi
    if [ "$_DNS_PATH_PROBE_STATE" = "wsl-broken" ] \
        || [ "$_DNS_PATH_PROBE_STATE" = "windows-broken" ]; then
        _DNS_PROBE_CAUSE="$(_dns::probe_cause)"
    fi
    printf '%s' "$_DNS_PATH_PROBE_STATE"
}

# Stable key=value bridge for other boxa commands. Non-WSL2 hosts are marked
# inapplicable and perform no DNS probes, preserving their existing behaviour.
_dns::probe_report() {
    if [ "$(_dns::detect_platform)" != "wsl2" ]; then
        printf 'applicable=false\n'
        return 0
    fi
    _dns::probe_paths >/dev/null
    printf 'applicable=true\nstate=%s\nwsl=%s\nwindows=%s\ncause=%s\n' \
        "$_DNS_PATH_PROBE_STATE" "$_DNS_WSL_PROBE_RESULT" \
        "$_DNS_WINDOWS_PROBE_RESULT" "$_DNS_PROBE_CAUSE"
}

# Return success only for a conclusive functional-path failure. A missing probe
# tool makes the observation inconclusive even when the other side reported a
# failure, so provisioning continues exactly as before in that case.
_dns::probe_is_broken() {
    case "${_DNS_PATH_PROBE_STATE:-}" in
        windows-broken|wsl-broken) ;;
        *) return 1 ;;
    esac
    [ "${_DNS_WSL_PROBE_RESULT:-unknown}" != "unknown" ] \
        && [ "${_DNS_WINDOWS_PROBE_RESULT:-unknown}" != "unknown" ]
}

# --- Windows host state (drift) ----------------------------------------------

# Read the requested Windows facts with ONE PowerShell call, not elevated.
# Arguments: "true" to look for the NRPT rule, the CA thumbprint, the firewall
# rule name; an empty argument leaves that query out. Prints one line per
# answered query: `dns=ok|missing|conflict <servers>`, `ca=ok|user|missing`,
# `firewall=ok|missing|n/a`. No line means that Windows gave no answer; "not
# found" is only printed when the query itself succeeded.
_dns::windows_facts() {
    local want_dns="$1" thumbprint="$2" firewall_rule="$3" ps_cmd encoded tool
    for tool in powershell.exe iconv base64 timeout; do
        command -v "$tool" >/dev/null 2>&1 || return 0
    done

    ps_cmd="\$ErrorActionPreference = 'Stop'; \$ProgressPreference = 'SilentlyContinue'"
    if [ -n "$want_dns" ]; then
        ps_cmd+="
try {
$(_dns::nrpt_lookup)
    if (\$rules.Count -eq 0) { 'dns=missing' }
    elseif (\$servers -contains '127.0.0.1') { 'dns=ok' }
    else { 'dns=conflict ' + (\$servers -join ' ') }
} catch { }"
    fi
    # CurrentUser\Root also shows the machine store, so the machine store is
    # asked first. The .NET class instead of the Cert: drive: the drive comes from
    # a module, and a caller started from PowerShell 7 or an app that ships it
    # hands down a PSModulePath where Windows PowerShell finds the wrong one.
    if [ -n "$thumbprint" ]; then
        ps_cmd+="
try {
    \$trusted = {
        param(\$location)
        \$store = [Security.Cryptography.X509Certificates.X509Store]::new('Root', \$location)
        \$store.Open('ReadOnly')
        @(\$store.Certificates | Where-Object { \$_.Thumbprint -eq '${thumbprint}' }).Count -gt 0
    }
    if (& \$trusted 'LocalMachine') { 'ca=ok' }
    elseif (& \$trusted 'CurrentUser') { 'ca=user' }
    else { 'ca=missing' }
} catch { }"
    fi
    # Mirrored networking has no WSL adapter, and the rule is bound to it.
    # A missing cmdlet is an "ObjectNotFound" too; the error id is exact.
    if [ -n "$firewall_rule" ]; then
        ps_cmd+="
try {
    if (@(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | Where-Object { \$_.InterfaceAlias -like 'vEthernet (WSL*' }).Count -eq 0) { 'firewall=n/a' }
    else { \$null = Get-NetFirewallRule -Name '${firewall_rule}' -ErrorAction Stop; 'firewall=ok' }
} catch {
    if (\$_.FullyQualifiedErrorId -like 'CmdletizationQuery_NotFound*') { 'firewall=missing' }
}"
    fi

    encoded="$(printf '%s' "$ps_cmd" | iconv -t UTF-16LE | base64 -w0)"
    # `timeout` kills the whole process group, so nothing is left that could
    # hold the caller's pipe open (see _dns::probe_windows_path). The limit is
    # longer than there, because three Windows modules have to load.
    timeout -k "${BOXA_DNS_INTEROP_KILL_GRACE_SECONDS:-1}" \
        "${BOXA_DNS_DRIFT_TIMEOUT_SECONDS:-15}" \
        powershell.exe -NoProfile -NonInteractive -EncodedCommand "$encoded" \
        </dev/null 2>/dev/null | tr -d '\r' || true
}

# Resolve a .test name the way programs in this distro do. Prints
# ok | missing | unknown.
_dns::probe_libc() {
    local answer rc=0
    answer="$(timeout -k "${BOXA_DNS_INTEROP_KILL_GRACE_SECONDS:-1}" \
        "${BOXA_DNS_LIBC_TIMEOUT_SECONDS:-5}" \
        getent hosts "boxa-libc-probe-$$-${RANDOM}.${BOXA_LOCAL_TLD}" \
        </dev/null 2>/dev/null)" || rc=$?
    # getent: 0 = found, 2 = no such name; the rest is a failed lookup.
    case "$rc" in
        0|2) ;;
        *) printf 'unknown'; return 0 ;;
    esac
    case "$answer" in
        127.0.0.1[[:space:]]*) printf 'ok' ;;
        *)                     printf 'missing' ;;
    esac
}

# Compare what boxa installed on the Windows host with what is there now
# (ADR 0024 § 7): a distro moved to another Windows brings its configuration
# along, but not the Windows side. Read-only and never elevated; the DNS path
# verdict and the advertised domain do not depend on it. Prints stable
# key=value lines for lib/windows-host-state.sh.
_dns::drift_report() {
    if [ "$(_dns::detect_platform)" != "wsl2" ]; then
        printf 'applicable=false\n'
        return 0
    fi

    local no_answer="Windows did not answer the query"
    command -v powershell.exe >/dev/null 2>&1 || no_answer="powershell.exe not found"
    local dns="n/a" dns_detail="" ca="n/a" ca_detail="" firewall="n/a"
    local firewall_detail="" libc="n/a" libc_detail=""
    local want_dns="" thumbprint="" firewall_rule="" key value

    if [ ! -f "$DNS_CONF_FILE" ]; then
        dns_detail="local DNS is not installed"
    elif [ "$(boxa::route_domain)" != "$BOXA_LOCAL_TLD" ]; then
        dns_detail="the active domain is not .${BOXA_LOCAL_TLD}"
    else
        want_dns=true dns=unknown dns_detail="$no_answer"
    fi

    if ! boxa::https_active; then
        ca_detail="HTTPS is off"
    else
        case ",$(boxa::ca_installed_platforms)," in
            *,windows,*)
                ca=unknown
                if thumbprint="$(_mkcert::ca_thumbprint)"; then
                    ca_detail="$no_answer"
                else
                    thumbprint=""
                    ca_detail="cannot read the mkcert rootCA.pem"
                fi
                ;;
            *) ca_detail="not recorded as installed in Windows" ;;
        esac
    fi

    firewall_rule="$("$BOXA_DIR/scripts/ensure-keep-awake.sh" \
        expected-firewall-rule 2>/dev/null || true)"
    if [ -n "$firewall_rule" ]; then
        firewall=unknown firewall_detail="$no_answer"
    else
        firewall_detail="keep-awake is not enabled"
    fi

    if [ -n "$want_dns$thumbprint$firewall_rule" ]; then
        while IFS='=' read -r key value; do
            case "$key=$value" in
                dns=ok) dns=ok dns_detail="" ;;
                dns=missing)
                    dns=missing
                    dns_detail="no Windows DNS (NRPT) rule for .${BOXA_LOCAL_TLD}"
                    ;;
                dns=conflict*)
                    value="$(printf '%s' "${value#conflict}" | tr -cd '0-9A-Za-z.: ')"
                    [ -n "${value// /}" ] || value=" no name server"
                    dns=conflict
                    dns_detail="the Windows DNS (NRPT) rule for .${BOXA_LOCAL_TLD} points to${value}; boxa does not change it, resolve it by hand"
                    ;;
                ca=ok) ca=ok ca_detail="" ;;
                ca=user) ca=ok ca_detail="only in CurrentUser\\Root, other Windows users do not trust it" ;;
                ca=missing) ca=missing ca_detail="Windows does not trust the current mkcert root CA" ;;
                firewall=ok) firewall=ok firewall_detail="" ;;
                firewall=missing)
                    firewall=missing
                    firewall_detail="no Windows firewall rule for keep-awake"
                    ;;
                firewall=n/a) firewall="n/a" firewall_detail="no WSL network adapter in Windows (mirrored networking)" ;;
            esac
        done < <(_dns::windows_facts "$want_dns" "$thumbprint" "$firewall_rule")
    fi

    if [ -z "$want_dns" ]; then
        libc_detail="$dns_detail"
    elif [ "$(_dns::resolver_container_state)" != "running" ]; then
        libc_detail="boxa_dns is not running"
    else
        libc="$(_dns::probe_libc)"
        case "$libc:$dns" in
            ok:*)       ;;
            unknown:*)  libc_detail="the lookup failed or took too long" ;;
            missing:ok) libc_detail="programs in this distro cannot resolve .${BOXA_LOCAL_TLD} although the Windows rule is there; check /etc/resolv.conf and /etc/nsswitch.conf" ;;
            *)          libc_detail="programs in this distro cannot resolve .${BOXA_LOCAL_TLD}, possibly a consequence of windows-dns" ;;
        esac
    fi

    printf 'applicable=true\n'
    printf 'windows-dns=%s\nwindows-dns-detail=%s\n' "$dns" "$dns_detail"
    printf 'windows-ca=%s\nwindows-ca-detail=%s\n' "$ca" "$ca_detail"
    printf 'windows-firewall=%s\nwindows-firewall-detail=%s\n' "$firewall" "$firewall_detail"
    printf 'wsl-libc=%s\nwsl-libc-detail=%s\n' "$libc" "$libc_detail"
}

# --- dns.conf writer ---------------------------------------------------------

# Atomically rewrite ~/.config/boxa/dns.conf, replacing the values for
# `preferred`, `active_domain`, and `external_provider` while leaving any
# unknown lines and comments untouched.
_dns::write_mode() {
    local preferred="$1" active_domain="$2" provider="${3:-$DEFAULT_EXTERNAL_PROVIDER}"
    local conf="$DNS_CONF_FILE"
    mkdir -p "$(dirname "$conf")"
    local tmp
    tmp="$(mktemp "${conf}.XXXXXX")"
    if [ -f "$conf" ]; then
        awk -v p="$preferred" -v ad="$active_domain" -v pr="$provider" '
            BEGIN { seen_p=0; seen_ad=0; seen_pr=0 }
            /^[[:space:]]*preferred[[:space:]]*=/         { print "preferred=" p;         seen_p=1;  next }
            /^[[:space:]]*active_domain[[:space:]]*=/     { print "active_domain=" ad;    seen_ad=1; next }
            /^[[:space:]]*external_provider[[:space:]]*=/ { print "external_provider=" pr; seen_pr=1; next }
            { print }
            END {
                if (!seen_p)  print "preferred=" p
                if (!seen_ad) print "active_domain=" ad
                if (!seen_pr) print "external_provider=" pr
            }
        ' "$conf" > "$tmp"
    else
        {
            echo "# Boxa DNS preferences — managed by 'boxa dns-install'."
            echo "preferred=$preferred"
            echo "active_domain=$active_domain"
            echo "external_provider=$provider"
        } > "$tmp"
    fi
    mv "$tmp" "$conf"
    boxa::reset_dns_cache
}

# --- Install orchestration ---------------------------------------------------

# Loud, actionable end-banner for the degraded state: the user asked for (or
# defaulted to) local `.test` but the host resolver setup failed for a
# *fixable* reason (declined sudo / Touch ID, write error). We deliberately do
# NOT print a green "External mode active" here — a silent green fallback is
# exactly what leaves users staring at `.test` URLs that never resolve, with
# the real reason buried in the trailing WARN summary. Pairs with the degraded
# dns.conf write (preferred=local + active_domain=sslip) so URLs advertise the
# *working* sslip.io fallback meanwhile and self-heal retries the resolver on
# the next `boxa update`.
_dns::degraded_banner() {
    local cause="${1:-}"
    local external_domain="${2:-$DEFAULT_EXTERNAL_DOMAIN}"
    local provisioning_failure="${3:-}"
    if [ -n "$cause" ]; then
        echo >&2
        printf "${RED}%s${NC}\n" "==> .test DNS is degraded: $cause." >&2
        printf "${YELLOW}%s${NC}\n" \
            "    This is a system limitation, not a boxa bug: this WSL2 mode systemically cannot carry loopback DNS on port 53." \
            "    Use the external URL form: https://<port>.<project>.${external_domain}" \
            "    .test keeps working inside Containers, and HTTPS works on both domains." \
            '    Recovery: in %UserProfile%\.wslconfig, remove networkingMode=mirrored and set localhostForwarding=true.' \
            '    Then run in Windows PowerShell: wsl --shutdown' \
            '    Still degraded afterwards? Reboot Windows — a service started by the old mode (Internet Connection Sharing) can keep holding port 53 until then.' \
            "    Start boxa again; boxa will switch back to .test automatically when DNS is restored." >&2
        return 0
    fi

    echo >&2
    if [ -n "$provisioning_failure" ]; then
        printf "${RED}%s${NC}\n" \
            "==> .test host resolver was NOT set up completely: ${provisioning_failure}." >&2
    else
        printf "${RED}%s${NC}\n" "==> .test host resolver was NOT set up." >&2
    fi
    printf "${YELLOW}%s${NC}\n" \
        "    Boxa URLs use the sslip.io fallback for now: <port>.<project>.${DEFAULT_EXTERNAL_DOMAIN}" \
        "    To get the shorter .test URLs working, re-run:  boxa dns-install --local" \
        "    (boxa update retries this automatically once the resolver drop-in is missing)." >&2
}

# Reconcile the sticky local preference with the functional WSL2 DNS path.
# Called after the resolver bootstrap on every Container start. Probe/tooling
# uncertainty and a stopped resolver are observation-only: neither may change
# the advertised domain. An already degraded state stays loud on every start,
# including those inconclusive cases.
_dns::auto_transition() {
    [ "$(_dns::detect_platform)" = "wsl2" ] || return 0
    [ "$(boxa::dns_preferred)" = "local" ] || return 0

    local active state cause provider external_domain install_rc
    active="$(boxa::route_domain)"
    provider="$(boxa::external_provider)"
    external_domain="127.0.0.1.${provider}"
    _dns::probe_paths >/dev/null
    state="$_DNS_PATH_PROBE_STATE"
    cause="${_DNS_PROBE_CAUSE:-$(_dns::probe_cause)}"

    # Any tooling uncertainty makes the overall observation inconclusive,
    # even if the other side reported broken in the same probe pass.
    if ! _dns::probe_is_broken \
        && { [ "${_DNS_WSL_PROBE_RESULT:-unknown}" = "unknown" ] \
            || [ "${_DNS_WINDOWS_PROBE_RESULT:-unknown}" = "unknown" ]; }; then
        [ "$active" = "$BOXA_LOCAL_TLD" ] \
            || _dns::degraded_banner "$cause" "$external_domain"
        return 0
    fi

    case "$state" in
        windows-broken|wsl-broken)
            if [ "$active" = "$BOXA_LOCAL_TLD" ]; then
                _dns::write_mode local "$external_domain" "$provider"
            fi
            _dns::degraded_banner "$cause" "$external_domain"
            ;;
        both-ok)
            if [ "$active" != "$BOXA_LOCAL_TLD" ]; then
                # A fresh incompatible/inconclusive install deliberately has
                # neither host artifact. Recovery therefore cannot be only a
                # dns.conf flip: whichever normal bootstrap first proves both
                # paths healthy must run the same WSL2 provisioning writers as
                # dns-install/update/doctor. This may prompt once for sudo/UAC,
                # at the first moment those artifacts are demonstrably useful.
                _dns::prime_sudo
                install_rc=0
                _dns::install_wsl2 || install_rc=$?
                case "$install_rc" in
                    0)
                        _dns::write_mode local "$BOXA_LOCAL_TLD" "$provider"
                        _ok ".test DNS restored — boxa installed the host DNS artifacts and switched back automatically."
                        ;;
                    *)
                        # Do not advertise .test until both host sides are
                        # provisioned. The writers emitted their precise WARNs;
                        # repeat the failed side in the persistent loud banner.
                        _dns::degraded_banner "" "$external_domain" \
                            "${_DNS_WSL2_INSTALL_FAILURE:-WSL2 host provisioning failed}"
                        ;;
                esac
            fi
            ;;
        resolver-not-running)
            [ "$active" = "$BOXA_LOCAL_TLD" ] \
                || _dns::degraded_banner "$cause" "$external_domain"
            ;;
    esac
}

# Prime a single sudo session before the resolver write and the CA install
# that follows it. Without this, macOS users face two independent auth
# moments — a terminal sudo for /etc/resolver/test, then a separate Touch ID
# for `mkcert -install`. Missing the first while approving the second silently
# strands .test on the sslip.io fallback while the CA looks fine — the exact
# failure this whole change is fixing. No-op when sudo is unavailable, already
# cached, or there is no TTY to prompt on (non-interactive installs).
_dns::prime_sudo() {
    _dns::sudo_available || return 0
    [ -t 0 ] || return 0
    case "$(_dns::detect_platform)" in
        macos|linux-resolved|linux-nm|wsl2) ;;
        *) return 0 ;;
    esac
    sudo -n true 2>/dev/null && return 0
    _info "Host DNS + CA setup needs elevated access — you may be prompted once."
    sudo -v 2>/dev/null || true
}

# Mode preferences: auto | local | external
#  - external          → no resolver setup, persist external mode.
#  - local             → setup required; fail loud on any error.
#  - auto (default)    → try local. A genuine, durable conflict (port 53 busy,
#                         unsupported platform) settles calmly into external
#                         mode. A *fixable* resolver-setup failure (declined
#                         sudo / write error) instead degrades LOUDLY and
#                         returns non-zero: dns.conf keeps preferred=local (so
#                         self-heal retries) while advertising sslip.io URLs,
#                         and the caller (install.sh) surfaces it as an action
#                         item rather than a silent success.
#                         A post-write verify failure stays in local mode and
#                         only warns — bootstrap_dns has not started dnsmasq
#                         yet on first install, so probing now would fall back
#                         spuriously.
_dns::install() {
    local mode_pref="${1:-auto}"
    local platform fresh_install=false
    platform="$(_dns::detect_platform)"
    [ -f "$DNS_CONF_FILE" ] || fresh_install=true
    _info "Detected platform: $platform"
    _info "Preferred mode:    $mode_pref"

    if [ "$mode_pref" = "external" ]; then
        _dns::write_mode external "$DEFAULT_EXTERNAL_DOMAIN" "$DEFAULT_EXTERNAL_PROVIDER"
        _ok "External mode active. URLs: <port>.<project>.${DEFAULT_EXTERNAL_DOMAIN}"
        return 0
    fi

    # Unsupported platform is a DURABLE reason to live on sslip.io — there is
    # no host resolver we know how to wire up, so retrying buys nothing.
    # Settle into external mode calmly (no degraded retry marker).
    if [ "$platform" = "unsupported" ]; then
        _warn "Unsupported platform — cannot configure host resolver."
        if [ "$mode_pref" = "local" ]; then
            _fail "--local requested but this platform has no supported resolver setup."
            return 1
        fi
        _dns::write_mode external "$DEFAULT_EXTERNAL_DOMAIN" "$DEFAULT_EXTERNAL_PROVIDER"
        _ok "External mode active. URLs: <port>.<project>.${DEFAULT_EXTERNAL_DOMAIN}"
        return 0
    fi

    # A real host listener is a DURABLE reason to live on sslip.io and must be
    # checked before WSL2's fresh-install probe bootstrap. Otherwise the
    # attempted boxa_dns bind itself fails, the probe becomes inconclusive, and
    # the heal-later state incorrectly masks a conflict that cannot self-heal.
    # boxa_dns itself is excluded by the predicate, so an existing healthy local
    # installation still proceeds to the functional path probe below.
    if _dns::port_53_held_by_other; then
        _warn "Port 53 is in use by another process — local mode would conflict."
        if [ "$mode_pref" = "local" ]; then
            _fail "--local requested but port 53 is busy. Aborting."
            return 1
        fi
        _info "Falling back to external mode."
        _dns::write_mode external "$DEFAULT_EXTERNAL_DOMAIN" "$DEFAULT_EXTERNAL_PROVIDER"
        _ok "External mode active."
        return 0
    fi

    # On WSL2 the functional path is the only compatibility signal. A
    # conclusive failure means both host artifacts would be dead
    # configuration, so do not write the resolved drop-in or enter the
    # elevated NRPT installer. Keep the local preference sticky, advertise
    # the working external URLs, and report success: certificates are
    # provisioned by main after this function returns in either mode.
    if [ "$platform" = "wsl2" ]; then
        _dns::probe_paths >/dev/null
        if [ "$_DNS_PATH_PROBE_STATE" = "resolver-not-running" ] \
            && _dns::start_probe_resolver; then
            _dns::probe_paths >/dev/null
        fi
        if _dns::probe_is_broken; then
            local provider external_domain
            provider="$(boxa::external_provider)"
            external_domain="127.0.0.1.${provider}"
            _dns::write_mode local "$external_domain" "$provider"
            _dns::degraded_banner "${_DNS_PROBE_CAUSE:-$(_dns::probe_cause)}" \
                "$external_domain"
            return 0
        fi
        # A fresh install has no harmless pre-existing artifacts to preserve.
        # If bootstrap or either probe side is inconclusive, fail safe: keep
        # the local intent for self-heal but do not add NRPT/drop-in until a
        # later provisioning pass observes both functional paths working.
        if [ "$fresh_install" = true ] \
            && { [ "$_DNS_PATH_PROBE_STATE" != "both-ok" ] \
                || [ "${_DNS_WSL_PROBE_RESULT:-unknown}" != "ok" ] \
                || [ "${_DNS_WINDOWS_PROBE_RESULT:-unknown}" != "ok" ]; }; then
            local provider external_domain
            provider="$(boxa::external_provider)"
            external_domain="127.0.0.1.${provider}"
            _dns::write_mode local "$external_domain" "$provider"
            _dns::degraded_banner
            return 0
        fi
    fi

    local setup_rc=0
    case "$platform" in
        macos)          _dns::install_macos          || setup_rc=$? ;;
        linux-resolved) _dns::install_linux_resolved || setup_rc=$? ;;
        linux-nm)       _dns::install_linux_nm       || setup_rc=$? ;;
        wsl2)           _dns::install_wsl2           || setup_rc=$? ;;
    esac

    # Fresh/manual WSL2 provisioning has always supported NRPT-only or
    # resolved-only local mode. Preserve that contract while exposing the
    # partial result to stricter callers such as automatic recovery.
    if [ "$platform" = "wsl2" ] && [ "$setup_rc" -eq 2 ]; then
        setup_rc=0
    fi

    if [ "$setup_rc" -ne 0 ]; then
        # rc=3 is kept apart: a foreign .test rule in Windows is not a partial
        # setup, the user has to resolve it.
        [ "$setup_rc" -eq 3 ] || setup_rc=1
        if [ "$mode_pref" = "local" ]; then
            _fail "--local requested but resolver setup failed."
            return "$setup_rc"
        fi
        # FIXABLE failure under auto mode → degraded state. Persist
        # preferred=local (intent) + active_domain=sslip (what works now), so
        # `boxa ports` advertises the resolvable sslip.io URLs instead of dead
        # `.test` ones, while self-heal still knows local was wanted. Loud +
        # non-zero so the user (and install.sh's action list) can't miss it.
        _dns::write_mode local "$DEFAULT_EXTERNAL_DOMAIN" "$DEFAULT_EXTERNAL_PROVIDER"
        if [ "$setup_rc" -eq 3 ]; then
            _dns::degraded_banner "" "" "$_DNS_WSL2_INSTALL_FAILURE"
        else
            _dns::degraded_banner
        fi
        return "$setup_rc"
    fi

    _dns::write_mode local "$BOXA_LOCAL_TLD" "$DEFAULT_EXTERNAL_PROVIDER"

    if _dns::resolver_works; then
        _ok "Local mode active. URLs: <port>.<project>.${BOXA_LOCAL_TLD}"
        return 0
    fi

    # *.test does not resolve. That is only a problem if boxa_dns is actually
    # running — if it is not (the expected state right after install, e.g. on
    # `boxa update` with no container up), resolution simply cannot work yet
    # and the _ok below already explains it starts with the next boxa. Don't
    # cry wolf with a WARN in that benign case (a WARN that fires in a normal
    # state trains the user to ignore WARNs).
    if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx boxa_dns; then
        _warn "Post-install verification failed: *.${BOXA_LOCAL_TLD} does not resolve to 127.0.0.1 even though boxa_dns is running. Check the host resolver drop-in and that nothing else holds 127.0.0.1:53."
    fi
    _ok "Local mode persisted. Resolver files are in place; dnsmasq will be started by the next 'boxa <project>'."
}

# --- CA install (HTTPS Phase 1) ----------------------------------------------

# Install the mkcert root CA into the host's native trust store. Runs after
# the DNS resolver setup so the user's one sudo/Touch ID prompt for HTTPS
# bootstrap shares a session with the DNS sudo prompts. Non-fatal: a missing
# binary or `mkcert -install` failure ends with a warning and lets DNS
# install report success on its own.
#
# Scope per ADR 0008 Phase 1: Linux/macOS-native trust stores only. On WSL2
# this configures the Linux-distro side only; Windows browser trust lands
# in Phase 6.
#
# Returns 0 only when the CA was actually installed (or was already installed
# and `mkcert -install` was a no-op). Returns 1 on missing binary or any
# `mkcert -install` failure — including the user cancelling sudo / Touch ID,
# which Phase 6's `_dns::enable_https` reads to refuse flipping `active=true`
# against an untrusted root. The `dns-install` action keeps swallowing this
# rc (HTTPS CA is best-effort for plain DNS install), so the stricter return
# only tightens the enable-https path.
_dns::install_ca() {
    # Auto-provision mkcert when missing. Users who installed boxa before
    # HTTPS Phase 1 shipped have no $HOME/.local/bin/mkcert — and `boxa
    # update` (their only update path) does a `git pull` + image rebuild
    # but never re-runs install.sh, so the binary never lands. Without
    # this hook the HTTPS upgrade prompt at the end of `boxa update`
    # would fail with "Run install.sh first", which is misleading: full
    # install.sh would also try to clone the repo + reset the /usr/local
    # symlink, both destructive for users on a custom boxa path.
    # scripts/install-mkcert.sh is the side-effect-scoped provisioner that
    # does ONLY the mkcert step.
    if ! _mkcert::resolve_bin >/dev/null 2>&1; then
        _info "No usable mkcert >= $BOXA_MKCERT_MIN_VERSION on PATH — provisioning the pinned version now..."
        if ! "$BOXA_DIR/scripts/install-mkcert.sh" --with-nss >/dev/null; then
            _warn "Failed to auto-install mkcert; HTTPS will not be available until this is resolved."
            return 1
        fi
        boxa::reset_mkcert_cache
        if ! _mkcert::resolve_bin >/dev/null 2>&1; then
            _warn "mkcert auto-install completed but no usable binary on PATH afterwards; HTTPS will not be available."
            return 1
        fi
    fi
    _info "Installing mkcert root CA (sudo / Touch ID may prompt)..."
    local caroot
    if ! caroot="$(seed_local_ca)"; then
        _warn "mkcert -install failed; HTTPS will not be available until this is resolved."
        return 1
    fi
    _ok "Root CA installed at $caroot."
    _dns::record_ca_install
    if [ "$(_dns::detect_platform)" = "wsl2" ]; then
        _info "WSL2: Windows-side browser trust will be installed in a later boxa release."
    fi
    # Explicit success return. The function's contract is "rc=0 on a fully
    # successful install"; without this, the rc would silently fold in
    # whatever the final `if` evaluates to, which today happens to land
    # on 0 (bash returns 0 from an `if` whose test fails and has no else),
    # but adding any statement after this block — or flipping the test —
    # would silently break the gate in `_dns::enable_https`.
    return 0
}

# Persist the CA install metadata to ~/.config/boxa/https.conf so later
# phases — Traefik bootstrap (4), cert lifecycle (3), dns-status (8) — can
# detect CA churn and report install state without re-running mkcert. We do
# NOT flip `active=true` here: that decision belongs to the user-visible
# Phase 6 upgrade prompt. Phase 1's job is only to capture provenance.
#
# Best-effort: failures to read fingerprint/version warn and continue. A
# missing https.conf write would block the entire dns-install command for
# what is, at this stage, purely diagnostic state.
_dns::record_ca_install() {
    local fingerprint version installed_at platform_tag
    if ! fingerprint="$(_mkcert::ca_fingerprint 2>/dev/null)" || [ -z "$fingerprint" ]; then
        _warn "Could not read rootCA fingerprint; https.conf CA metadata will be incomplete."
        fingerprint=""
    fi
    if ! version="$(_mkcert::version 2>/dev/null)" || [ -z "$version" ]; then
        version=""
    fi
    installed_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    platform_tag="$(_dns::ca_platform_tag)"

    boxa::write_https_field ca_fingerprint  "$fingerprint"  || _warn "Failed writing ca_fingerprint to https.conf."
    boxa::write_https_field mkcert_version  "$version"      || _warn "Failed writing mkcert_version to https.conf."
    boxa::write_https_field ca_installed_at "$installed_at" || _warn "Failed writing ca_installed_at to https.conf."
    if [ -n "$platform_tag" ]; then
        boxa::add_ca_installed_platform "$platform_tag" || _warn "Failed updating ca_installed_platforms in https.conf."
    fi
}

# Map _dns::detect_platform output to the lib/https.sh trust-store taxonomy
# (linux | macos | windows). WSL2 maps to `linux` because phase 1's mkcert
# -install only writes the WSL2-distro's Linux trust store; the Windows-side
# import that earns the `windows` tag lands in phase 6.
_dns::ca_platform_tag() {
    case "$(_dns::detect_platform)" in
        macos)                        printf 'macos' ;;
        linux-resolved|linux-nm|wsl2) printf 'linux' ;;
        *)                            printf '' ;;
    esac
}

# --- CA purge (Phase 7) ------------------------------------------------------

# Remove the mkcert root CA from the native trust store via `mkcert -uninstall`.
# Inverse of `_dns::install_ca` / `seed_local_ca`. Best-effort: a missing
# binary or a sudo / Touch ID decline returns 1 but never aborts the
# enclosing purge — `_dns::purge_ca` keeps going so https.conf + the CAROOT
# directory are still cleaned, and the user can re-run with sudo cached.
_dns::purge_ca_native() {
    if ! _mkcert::resolve_bin >/dev/null 2>&1; then
        _warn "mkcert binary unavailable — skipping native trust-store uninstall."
        return 1
    fi
    local bin
    bin="$(_mkcert::resolve_bin)"
    _info "Running 'mkcert -uninstall' (sudo / Touch ID may prompt)..."
    # Same TRUST_STORES pin as seed_local_ca so an unwritable Java keystore
    # (e.g. Android Studio's JBR under /Applications) cannot fail the
    # system/NSS cleanup that actually matters.
    if ! TRUST_STORES="system,nss" "$bin" -uninstall >&2; then
        _warn "mkcert -uninstall failed — native trust store may still contain a boxa CA."
        return 1
    fi
    # Legacy sweep: boxa versions before the TRUST_STORES pin ran an unscoped
    # `mkcert -install`, which also seeded any writable Java cacerts. Try to
    # clean that up too, but strictly best-effort — mkcert only attempts the
    # Java store when it detects one, and an unwritable store must not turn a
    # successful system/NSS uninstall into a purge failure.
    if [ -n "${JAVA_HOME:-}" ] || command -v java >/dev/null 2>&1; then
        if ! TRUST_STORES="java" "$bin" -uninstall >/dev/null 2>&1; then
            _warn "Could not remove the boxa CA from the Java trust store (best-effort; it may never have been installed there, or the keystore is read-only)."
        fi
    fi
    return 0
}

# Inverse of `_dns::install_windows_ca` for the WSL2 path. One elevated
# PowerShell child handles both:
#   1. Windows LocalMachine\Root store: find every cert whose Subject matches
#      `mkcert development CA *` and remove it via `certutil.exe -delstore
#      Root <thumbprint>`. We look the thumbprint up on the Windows side
#      rather than passing https.conf's fingerprint in because certutil
#      keys off the cert's SHA-1 thumbprint while https.conf stores the
#      SHA-256 of rootCA.pem; the two are not interchangeable and there is
#      no portable WSL2-side tool that emits a SHA-1 of the in-store cert.
#   2. Firefox policies.json: merge-aware removal — drop ONLY the
#      ImportEnterpriseRoots key we set. Per Phase 6 risk register, an
#      org-managed `Certificates` branch with other keys (e.g. `Install`)
#      stays intact; we only collapse the branch (and then the file) when
#      it becomes empty as a result of our removal. This guarantees boxa
#      uninstall never wipes a corporate Firefox policy.
#
# Returns 0 when the elevated child exits cleanly. Non-zero on UAC decline,
# missing tooling, or any certutil failure.
_dns::purge_ca_windows() {
    if ! command -v powershell.exe >/dev/null 2>&1; then
        _warn "powershell.exe not found — cannot remove CA from Windows trust store."
        return 1
    fi
    if ! command -v iconv >/dev/null 2>&1 || ! command -v base64 >/dev/null 2>&1; then
        _warn "iconv / base64 missing — cannot encode PowerShell command for Windows CA purge."
        return 1
    fi

    local inner
    inner="$(cat <<'PS_INNER'
$ErrorActionPreference = 'Continue'
$hadFailure = $false
try {
    $certs = Get-ChildItem -Path Cert:\LocalMachine\Root -ErrorAction SilentlyContinue |
        Where-Object { $_.Subject -like '*mkcert development CA*' }
    foreach ($c in @($certs)) {
        & certutil.exe -delstore Root $c.Thumbprint | Out-Null
        if ($LASTEXITCODE -ne 0) { $hadFailure = $true }
    }
} catch {
    $hadFailure = $true
}
try {
    $pjson = 'C:\Program Files\Mozilla Firefox\distribution\policies.json'
    if (Test-Path $pjson) {
        $existing = $null
        try { $existing = Get-Content $pjson -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $existing = $null }
        if ($null -ne $existing -and $existing.policies -and $existing.policies.PSObject.Properties.Match('Certificates').Count) {
            if ($existing.policies.Certificates.PSObject.Properties.Match('ImportEnterpriseRoots').Count) {
                $existing.policies.Certificates.PSObject.Properties.Remove('ImportEnterpriseRoots')
            }
            if (($existing.policies.Certificates.PSObject.Properties | Measure-Object).Count -eq 0) {
                $existing.policies.PSObject.Properties.Remove('Certificates')
            }
            if (($existing.policies.PSObject.Properties | Measure-Object).Count -eq 0) {
                Remove-Item -Path $pjson -Force
            } else {
                ($existing | ConvertTo-Json -Depth 10) | Set-Content -Path $pjson -Encoding UTF8
            }
        }
    }
} catch {
    # Firefox policy merge is best-effort.
}
if ($hadFailure) { exit 2 }
exit 0
PS_INNER
)"

    local encoded_inner
    encoded_inner="$(printf '%s' "$inner" | iconv -t UTF-16LE | base64 -w0)"

    # Outer wrapper does the Start-Process -Verb RunAs (UAC trigger) and
    # propagates the elevated child's exit code. Same shape as
    # `_dns::install_windows_ca` — `-PassThru` is the only way to observe
    # ExitCode through Start-Process.
    local outer
    outer="try { \$p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile','-EncodedCommand','${encoded_inner}'; exit \$p.ExitCode } catch { exit 1 }"
    local encoded_outer
    encoded_outer="$(printf '%s' "$outer" | iconv -t UTF-16LE | base64 -w0)"

    _info "Removing root CA from Windows trust store (UAC will prompt)..."
    local rc=0
    powershell.exe -NoProfile -EncodedCommand "$encoded_outer" >/dev/null 2>&1 || rc=$?
    if [ "$rc" -ne 0 ]; then
        _warn "Windows CA removal failed or UAC declined (exit $rc) — browsers may still trust boxa certs until manual cleanup."
        return 1
    fi
    return 0
}

# Orchestrate the full CA purge. Inverse of `_dns::enable_https`'s install
# pass. Each sub-step is independently best-effort: a failure in one does
# not block the next, because partial cleanup is strictly better than
# leaving every artifact behind. We do, however, preserve order:
#
#   1. mkcert -uninstall on the host's native trust store (uses CAROOT to
#      identify which CA to remove — must run BEFORE we delete CAROOT).
#   2. (WSL2 only) Windows-side certutil + Firefox policy merge — uses the
#      cert Subject to find what to delete, so it is independent of CAROOT.
#   3. Delete ~/.config/boxa/https.conf — drops the cached fingerprint
#      and active flag, so the next `--enable-https` re-records everything
#      from a fresh `mkcert -install`.
#   4. Delete the mkcert CAROOT directory (rootCA.pem + rootCA-key.pem).
#      This is the paranoid step — opt-out via BOXA_PURGE_MKCERT_DIR=0
#      for users who share mkcert with non-boxa projects. Default is
#      "yes, nuke it" because the user just asked for `--purge-ca`.
_dns::purge_ca() {
    local platform
    platform="$(_dns::detect_platform)"
    _info "Purging mkcert root CA (platform: $platform)..."

    local rc=0
    case "$platform" in
        macos|linux-resolved|linux-nm)
            _dns::purge_ca_native || rc=$?
            ;;
        wsl2)
            # Linux-side first (uses CAROOT), then Windows-side (UAC).
            _dns::purge_ca_native  || rc=$?
            _dns::purge_ca_windows || rc=$?
            ;;
        *)
            _warn "Unsupported platform — cannot purge CA programmatically."
            rc=1
            ;;
    esac

    # Capture CAROOT BEFORE removing https.conf — the path itself comes
    # from `mkcert -CAROOT`, not from https.conf, but doing the capture
    # first keeps the ordering intuitive: "compute, then delete".
    local caroot=""
    caroot="$(_mkcert::caroot 2>/dev/null || true)"

    local https_conf="${BOXA_HTTPS_CONF:-$HOME/.config/boxa/https.conf}"
    if [ -f "$https_conf" ]; then
        rm -f "$https_conf"
        echo "Removed $https_conf"
    fi
    boxa::reset_https_cache

    if [ "${BOXA_PURGE_MKCERT_DIR:-1}" = "1" ]; then
        if [ -n "$caroot" ] && [ -d "$caroot" ]; then
            rm -rf "$caroot"
            echo "Removed $caroot"
        fi
    fi

    if [ "$rc" -eq 0 ]; then
        _ok "CA purge complete."
    else
        _warn "CA purge finished with errors — review warnings above."
    fi
    return "$rc"
}

# --- HTTPS enable / disable (Phase 6) ----------------------------------------

# Print a PowerShell single-quoted literal. PowerShell ends one at the
# typographic single quotes (U+2018 to U+201B) too.
_dns::powershell_literal() {
    local text="$1" quote
    for quote in "'" $'\xe2\x80\x98' $'\xe2\x80\x99' $'\xe2\x80\x9a' $'\xe2\x80\x9b'; do
        text="${text//"$quote"/$quote$quote}"
    done
    printf "'%s'" "$text"
}

# Install the mkcert root CA into the Windows trust store from inside a WSL2
# distro. One elevated PowerShell child handles both the Windows Root store
# (`LocalMachine\Root`) and the Firefox enterprise-roots policy
# (`policies.json` with `Certificates.ImportEnterpriseRoots=true`), so the
# user only sees a single UAC prompt across both browsers' trust paths.
#
# The certificate is staged in the user's %TEMP%, where any process of that user
# can swap it before the elevated child reads it. The child therefore reads the
# bytes once, compares their SHA-256 with the value computed here, and imports
# exactly those bytes from memory. Older mkcert roots are left alone.
#
# The Firefox `policies.json` is merged, not overwritten: an existing
# org-managed policy keeps every other key it already had. We add the
# Certificates branch (or set `ImportEnterpriseRoots=true` inside an existing
# one) and leave the rest intact — per the Phase 6 risk-register entry.
#
# Return codes:
#   0  Success (Windows Root store accepted the cert; Firefox merge is
#      best-effort and does not gate success).
#   2  User declined UAC. Surfaced as a distinct rc so `_dns::enable_https`
#      can persist `optout=true` for this single explicit-decline case
#      while transient failures (rc=1) still let the next `boxa update`
#      offer the prompt again.
#   1  Any other failure: missing powershell.exe / wslpath / iconv / base64,
#      unreachable Windows %TEMP%, a swapped certificate, a rejected import
#      (corporate policy block), Start-Process error, staging failure, etc.
#      — all treated as transient/setup conditions by the caller.
_dns::install_windows_ca() {
    if ! command -v powershell.exe >/dev/null 2>&1; then
        _warn "powershell.exe not found — cannot install CA into Windows trust store."
        return 1
    fi
    if ! command -v iconv >/dev/null 2>&1 || ! command -v base64 >/dev/null 2>&1; then
        _warn "iconv / base64 missing — cannot encode PowerShell command for Windows CA install."
        return 1
    fi
    if ! command -v wslpath >/dev/null 2>&1; then
        _warn "wslpath missing — cannot translate WSL2 path to Windows path for CA copy."
        return 1
    fi

    local caroot
    if ! caroot="$(_mkcert::caroot)" || [ -z "$caroot" ] || [ ! -f "$caroot/rootCA.pem" ]; then
        _warn "mkcert CAROOT or rootCA.pem missing — run 'boxa dns-install' first."
        return 1
    fi

    local sha256
    if ! sha256="$(_mkcert::ca_der_digest sha256 64)"; then
        _warn "Could not read $caroot/rootCA.pem as a certificate — cannot install it into the Windows trust store."
        return 1
    fi

    # Stage the root CA into Windows %TEMP%, as DER, so that the digest covers
    # the whole file. The elevated child only needs read access; placing it
    # under the calling user's TEMP keeps cleanup trivial and side-steps
    # writability quirks of C:\Windows\Temp on locked-down corporate machines.
    local win_temp_raw win_temp_linux
    win_temp_raw="$(cmd.exe /c 'echo %TEMP%' 2>/dev/null | tr -d '\r\n')"
    if [ -z "$win_temp_raw" ]; then
        _warn "Could not read Windows %TEMP% via cmd.exe — cannot stage CA file."
        return 1
    fi
    if ! win_temp_linux="$(wslpath -u "$win_temp_raw" 2>/dev/null)" \
        || [ -z "$win_temp_linux" ] || [ ! -d "$win_temp_linux" ]; then
        _warn "Windows %TEMP% ($win_temp_raw) is not reachable from WSL2 — cannot stage CA."
        return 1
    fi
    local staged_linux="$win_temp_linux/boxa-rootCA.cer"
    if ! openssl x509 -in "$caroot/rootCA.pem" -outform DER -out "$staged_linux" 2>/dev/null; then
        _warn "Failed to write the root CA to $staged_linux."
        rm -f "$staged_linux"
        return 1
    fi
    local staged_win
    staged_win="$(wslpath -w "$staged_linux" 2>/dev/null)"
    if [ -z "$staged_win" ]; then
        _warn "wslpath failed to compute Windows path for $staged_linux."
        rm -f "$staged_linux"
        return 1
    fi

    # Inner script runs elevated.
    local inner
    inner="$(cat <<PS_INNER
\$ErrorActionPreference = 'Stop'
try {
    \$bytes = [IO.File]::ReadAllBytes($(_dns::powershell_literal "$staged_win"))
    \$hash = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash(\$bytes)) -replace '-', ''
    if (\$hash -ne '${sha256}') { exit 4 }
    \$cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new(\$bytes)
    \$store = [Security.Cryptography.X509Certificates.X509Store]::new('Root', 'LocalMachine')
    \$store.Open('ReadWrite')
    \$store.Add(\$cert)
    \$store.Close()
} catch {
    exit 2
}
try {
    \$ffDir = 'C:\\Program Files\\Mozilla Firefox'
    if (Test-Path \$ffDir) {
        \$distDir = Join-Path \$ffDir 'distribution'
        New-Item -Force -ItemType Directory -Path \$distDir | Out-Null
        \$pjson = Join-Path \$distDir 'policies.json'
        \$existing = \$null
        if (Test-Path \$pjson) {
            try { \$existing = Get-Content \$pjson -Raw -Encoding UTF8 | ConvertFrom-Json } catch { \$existing = \$null }
        }
        if (\$null -eq \$existing) { \$existing = New-Object PSObject }
        if (-not (\$existing.PSObject.Properties.Match('policies').Count)) {
            \$existing | Add-Member -NotePropertyName policies -NotePropertyValue (New-Object PSObject) -Force
        }
        if (-not (\$existing.policies.PSObject.Properties.Match('Certificates').Count)) {
            \$existing.policies | Add-Member -NotePropertyName Certificates -NotePropertyValue (New-Object PSObject) -Force
        }
        if (\$existing.policies.Certificates.PSObject.Properties.Match('ImportEnterpriseRoots').Count) {
            \$existing.policies.Certificates.ImportEnterpriseRoots = \$true
        } else {
            \$existing.policies.Certificates | Add-Member -NotePropertyName ImportEnterpriseRoots -NotePropertyValue \$true -Force
        }
        (\$existing | ConvertTo-Json -Depth 10) | Set-Content -Path \$pjson -Encoding UTF8
    }
} catch {
    # Firefox policy merge is best-effort.
}
exit 0
PS_INNER
)"

    _info "Adding the mkcert root CA to Windows (LocalMachine\\Root) and letting Firefox trust it (policy ImportEnterpriseRoots); UAC will prompt..."
    local rc=0
    _dns::run_elevated "$inner" || rc=$?
    rm -f "$staged_linux"
    case "$rc" in
        0)  return 0 ;;
        3)
            _warn "UAC was declined — the root CA was not added to Windows."
            return 2
            ;;
        4)
            _warn "The certificate staged in $win_temp_raw was changed by another program — nothing was imported into Windows."
            return 1
            ;;
        *)
            _warn "Windows CA install failed (exit $rc) — browsers on Windows will not trust boxa certs."
            return 1
            ;;
    esac
}

# Orchestrate the full HTTPS enable flow:
#   1. Make sure mkcert -install has run on the host's native trust store
#      (Linux NSS, macOS Keychain, or WSL2-distro NSS — phase 1's path).
#      _dns::install_ca auto-provisions the mkcert binary itself when the
#      pinned version isn't on disk yet, so users who installed boxa
#      before HTTPS Phase 1 shipped don't have to re-run install.sh.
#   2. On WSL2, additionally install the CA into the Windows side (Root store
#      + Firefox policy) — the only step that fires UAC.
#   3. Flip https.conf `active=true` + `optout=false` and tag the platforms.
#
# Failure handling distinguishes TRANSIENT issues from EXPLICIT USER DECLINE:
#   - Transient (download error, native sudo decline, hash mismatch, etc.):
#     return 1 and leave `optout` untouched so the next `boxa update`
#     still offers the prompt. The previous "always set optout=true on
#     any failure" behavior wedged users into HTTP-only the moment a
#     missing mkcert tripped the gate — they would never see the prompt
#     again even after the underlying problem was fixed.
#   - Explicit decline (WSL2 Windows UAC cancel): set `optout=true` per
#     ADR 0008 § risk table. UAC is the only step where a user can
#     unambiguously say "no, I do not want HTTPS"; everything else is
#     plumbing that may succeed on a retry.
_dns::enable_https() {
    _info "Enabling HTTPS for boxa..."

    # _dns::install_ca is idempotent and self-provisioning: it auto-downloads
    # the pinned mkcert when missing (via scripts/install-mkcert.sh) and a
    # second `mkcert -install` on a host whose trust store already has our
    # CA is a no-op. A failed CA install MUST block flipping `active=true`:
    # every advertised `https://...` URL would otherwise serve a cert
    # signed by a root the host does not trust.
    if ! _dns::install_ca; then
        return 1
    fi

    local platform
    platform="$(_dns::detect_platform)"
    if [ "$platform" = "wsl2" ]; then
        _dns::install_windows_ca
        local wca_rc=$?
        if [ "$wca_rc" -ne 0 ]; then
            # rc=2 is the dedicated UAC-cancel signal — the only branch
            # where the user has unambiguously said "no, do not enable
            # HTTPS". Every other non-zero rc is environmental (missing
            # tooling, a rejected import, COM init failure), so we leave
            # `optout` untouched and let the next `boxa update` retry.
            if [ "$wca_rc" -eq 2 ]; then
                boxa::write_https_field optout true || true
                _warn "Boxa recorded the HTTPS opt-out and stops asking on future updates."
            else
                _warn "Next 'boxa update' will offer HTTPS again."
            fi
            return 1
        fi
        boxa::add_ca_installed_platform windows \
            || _warn "Failed updating ca_installed_platforms with 'windows'."
    fi

    if ! boxa::write_https_field active true; then
        _warn "Failed flipping https.conf active=true."
        return 1
    fi
    if ! boxa::write_https_field optout false; then
        _warn "Failed clearing https.conf optout flag."
    fi
    _ok "HTTPS enabled. Per-project leaf certs land on the next 'boxa <project>'."
}

# Counterpart to enable: flip active=false in https.conf. The CA stays in
# the trust stores — uninstall is the place that pulls it. We deliberately
# do NOT touch `optout` here: `--disable-https` is "for now"; `optout` is
# the long-lived "do not ask me again" signal owned by the Phase 6 update
# prompt.
#
# This function is intentionally pure — it touches only https.conf and
# does NOT recreate Traefik or rewrite route YAMLs. Container + route
# orchestration lives in docker-run.sh's `_boxa::run_https_downgrade`,
# which calls this function (with `_BOXA_HTTPS_FLIP_ONLY=1`) after the
# orchestration has been entered. A direct `scripts/dns-install.sh
# --disable-https` invocation is re-exec'd through the docker-run.sh
# wrapper by the main dispatcher below, so the half-disabled state
# (active=false in config but Traefik still HTTPS, route YAMLs still
# websecure) cannot leak out to the user regardless of entry point.
_dns::disable_https() {
    if ! boxa::write_https_field active false; then
        _fail "Failed setting https.conf active=false."
        return 1
    fi
    _ok "HTTPS marked inactive in https.conf."
}

# --- Status ------------------------------------------------------------------

_dns::status() {
    local platform resolver_state
    platform="$(_dns::detect_platform)"
    echo "Platform:           $platform"
    echo "Active domain:      $(boxa::route_domain)"
    echo "External provider:  $(boxa::external_provider)"
    if [ -f "$DNS_CONF_FILE" ]; then
        echo "dns.conf:           $DNS_CONF_FILE (present)"
    else
        echo "dns.conf:           $DNS_CONF_FILE (missing — defaults in effect)"
    fi
    case "$platform" in
        macos)
            local r="/etc/resolver/$BOXA_LOCAL_TLD"
            echo "Resolver file:      $r $([ -f "$r" ] && echo "(present)" || echo "(missing)")"
            ;;
        linux-resolved|wsl2)
            local d="/etc/systemd/resolved.conf.d/boxa.conf"
            echo "Resolved drop-in:   $d $([ -f "$d" ] && echo "(present)" || echo "(missing)")"
            ;;
        linux-nm)
            local d="/etc/NetworkManager/dnsmasq.d/boxa.conf"
            echo "NM drop-in:         $d $([ -f "$d" ] && echo "(present)" || echo "(missing)")"
            ;;
    esac
    resolver_state="$(_dns::resolver_container_state)"
    if [ "$resolver_state" = "running" ]; then
        echo "Resolver container: boxa_dns (running)"
    elif [ "$resolver_state" = "stopped" ]; then
        echo "Resolver container: boxa_dns (stopped — starts with next boxa)"
    else
        echo "Resolver container: boxa_dns (not created — starts with next boxa)"
    fi
    echo
    if [ "$platform" = "wsl2" ]; then
        _dns::probe_paths >/dev/null
        echo "DNS path probes:"
        printf '  WSL side:      %s\n' "$_DNS_WSL_PROBE_RESULT"
        printf '  Windows side:  %s\n' "$_DNS_WINDOWS_PROBE_RESULT"
        printf '  Verdict:       %s\n' "$_DNS_PATH_PROBE_STATE"
        if [ -n "$_DNS_PROBE_CAUSE" ]; then
            printf '  Cause:         %s\n' "$_DNS_PROBE_CAUSE"
        fi
        windows_host_state::read < <(_dns::drift_report)
        windows_host_state::print
    elif _dns::resolver_works; then
        _ok "Verification: *.${BOXA_LOCAL_TLD} resolves to 127.0.0.1."
    elif [ "$(boxa::route_domain)" = "$BOXA_LOCAL_TLD" ]; then
        _warn "Verification: *.${BOXA_LOCAL_TLD} does NOT currently resolve to 127.0.0.1. Ensure boxa_dns is running ('boxa <project>')."
    else
        echo "Verification: skipped (external mode active)."
    fi

    _dns::status_https "$platform"
}

# Append the HTTPS section to `_dns::status` output: high-level state from
# https.conf plus a project-cert inventory (count + nearest expiry parsed
# from meta files). Best-effort: a cert meta with an unreadable `expires_at`
# still counts toward the project total, it just sits out of the nearest-
# expiry computation. Empty fields are surfaced as `(not installed)` /
# `(none)` rather than blanks so an uninitialised state reads cleanly.
_dns::status_https() {
    local active="false" optout="false"
    boxa::https_active && active="true"
    boxa::https_optout && optout="true"

    local fingerprint platforms
    fingerprint="$(boxa::ca_fingerprint)"
    platforms="$(boxa::ca_installed_platforms)"

    local ca_display="(not installed)"
    [ -n "$fingerprint" ] && ca_display="sha256:${fingerprint}"

    local trust_display="(none)"
    [ -n "$platforms" ] && trust_display="$platforms"
    # On WSL2 "Windows host state" says what is really there.
    if [ -n "$platforms" ] && [ "${1:-}" = "wsl2" ]; then
        trust_display+=" (recorded, not verified)"
    fi

    local count=0 nearest_epoch=""
    if [ -d "$BOXA_CERTS_DIR" ]; then
        local meta_path
        for meta_path in "$BOXA_CERTS_DIR"/*.meta; do
            [ -f "$meta_path" ] || continue
            count=$((count + 1))
            local m_issued_at m_expires_at m_ca_fingerprint
            local m_mkcert_version m_external_provider m_sans
            _cert::read_meta "$meta_path" m
            # Only m_expires_at participates in the aggregation; the other
            # fields are read for the side-effect (they leak as locals from
            # the eval inside _cert::read_meta) — silence the unused warning.
            : "${m_issued_at-}" "${m_ca_fingerprint-}" "${m_mkcert_version-}" \
                "${m_external_provider-}" "${m_sans-}"
            if [ -n "$m_expires_at" ] && [ "$m_expires_at" -gt 0 ] 2>/dev/null; then
                if [ -z "$nearest_epoch" ] || [ "$m_expires_at" -lt "$nearest_epoch" ]; then
                    nearest_epoch="$m_expires_at"
                fi
            fi
        done
    fi

    local certs_display="$count"
    if [ "$count" -gt 0 ] && [ -n "$nearest_epoch" ]; then
        # GNU date understands `-d "@<epoch>"`; BSD date (macOS) needs
        # `-r <epoch>`. Try both so dns-status reads correctly on either
        # host. If neither lands a date, fall back to the bare count —
        # we never want a missing tool to produce a noisy traceback in
        # the middle of a status command.
        local nearest_date now days
        nearest_date="$(date -u -d "@$nearest_epoch" +%Y-%m-%d 2>/dev/null \
                       || date -u -r "$nearest_epoch" +%Y-%m-%d 2>/dev/null \
                       || true)"
        now="$(date +%s)"
        days=$(( (nearest_epoch - now) / 86400 ))
        if [ -n "$nearest_date" ]; then
            certs_display="$count (nearest expiry: $nearest_date, in $days days)"
        fi
    fi

    echo
    echo "HTTPS state:"
    printf '  %-15s %s\n' "active:"        "$active"
    printf '  %-15s %s\n' "CA:"            "$ca_display"
    printf '  %-15s %s\n' "trust stores:"  "$trust_display"
    printf '  %-15s %s\n' "project certs:" "$certs_display"
    printf '  %-15s %s\n' "optout:"        "$optout"
}

# --- Uninstall ---------------------------------------------------------------

_dns::uninstall() {
    local platform
    platform="$(_dns::detect_platform)"
    _info "Uninstalling boxa DNS resolver config (platform: $platform)..."

    case "$platform" in
        macos)
            local r="/etc/resolver/$BOXA_LOCAL_TLD"
            if [ -f "$r" ]; then
                if _dns::sudo_available; then
                    sudo rm -f "$r"
                    echo "Removed $r"
                else
                    _warn "sudo not available — cannot remove $r"
                fi
            fi
            ;;
        linux-resolved)
            _dns::uninstall_resolved_drop_in
            ;;
        linux-nm)
            local d="/etc/NetworkManager/dnsmasq.d/boxa.conf"
            if [ -f "$d" ]; then
                if _dns::sudo_available; then
                    sudo rm -f "$d"
                    echo "Removed $d"
                    sudo systemctl reload NetworkManager 2>/dev/null \
                        || _warn "NetworkManager reload failed"
                else
                    _warn "sudo not available — cannot remove $d"
                fi
            fi
            ;;
        wsl2)
            _dns::uninstall_resolved_drop_in
            _dns::uninstall_wsl2_nrpt
            ;;
    esac

    if [ -f "$DNS_CONF_FILE" ]; then
        rm -f "$DNS_CONF_FILE"
        echo "Removed $DNS_CONF_FILE"
    fi
    boxa::reset_dns_cache
    _ok "Uninstall complete."
}

_dns::uninstall_resolved_drop_in() {
    local d="/etc/systemd/resolved.conf.d/boxa.conf"
    [ -f "$d" ] || return 0
    if ! _dns::sudo_available; then
        _warn "sudo not available — cannot remove $d"
        return 0
    fi
    sudo rm -f "$d"
    echo "Removed $d"
    sudo systemctl restart systemd-resolved 2>/dev/null \
        || _warn "systemd-resolved restart failed"
}

_dns::uninstall_wsl2_nrpt() {
    command -v powershell.exe >/dev/null 2>&1 || return 0
    if ! command -v iconv >/dev/null 2>&1 || ! command -v base64 >/dev/null 2>&1; then
        _warn "iconv / base64 missing — cannot remove Windows NRPT rule programmatically."
        return 0
    fi
    local tld="$BOXA_LOCAL_TLD"
    local ps_cmd
    ps_cmd="Get-DnsClientNrptRule -ErrorAction SilentlyContinue | Where-Object { \$_.Namespace -eq '.${tld}' -and \$_.NameServers -contains '127.0.0.1' } | Remove-DnsClientNrptRule -Force -ErrorAction SilentlyContinue"
    local encoded
    encoded="$(printf '%s' "$ps_cmd" | iconv -t UTF-16LE | base64 -w0)"
    _info "Removing Windows NRPT rule (UAC will prompt)..."
    powershell.exe -NoProfile -Command \
        "Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile','-EncodedCommand','$encoded'" \
        >/dev/null 2>&1 \
        || _warn "Windows NRPT removal failed or UAC declined."
}

# --- Argument dispatch -------------------------------------------------------

print_warnings() {
    [ "${#WARNINGS[@]}" -eq 0 ] && return 0
    echo
    printf "${RED}==> dns-install finished with %d warning(s):${NC}\n" "${#WARNINGS[@]}"
    local w
    for w in "${WARNINGS[@]}"; do
        printf "    ${YELLOW}- %s${NC}\n" "$w"
    done
}

main() {
    local action="install"
    local mode_pref="auto"
    while [ "$#" -gt 0 ]; do
        case "$1" in
            install|status|uninstall|purge-ca|probe|drift|auto-transition) action="$1" ;;
            repair-windows-dns|repair-windows-ca) action="$1" ;;
            --local)          mode_pref="local" ;;
            --external)       mode_pref="external" ;;
            --auto)           mode_pref="auto" ;;
            --status)         action="status" ;;
            --uninstall)      action="uninstall" ;;
            --purge-ca)       action="purge-ca" ;;
            --enable-https)   action="enable-https" ;;
            --disable-https)  action="disable-https" ;;
            -h|--help)        usage; exit 0 ;;
            *) _fail "Unknown argument: $1"; usage >&2; exit 2 ;;
        esac
        shift
    done

    local rc=0
    case "$action" in
        install)
            # Prime one sudo session up front so the resolver write and the
            # CA install below share a single auth moment (see _dns::prime_sudo).
            _dns::prime_sudo
            _dns::install "$mode_pref" || rc=$?
            # A foreign .test rule (3) is an ordinary failure for the shell.
            [ "$rc" -ne 3 ] || rc=1
            # CA install is intentionally best-effort for `dns-install` —
            # DNS resolver setup can succeed on a host where mkcert is missing
            # or where the user cancels sudo / Touch ID. Tightening
            # _dns::install_ca to return 1 (so --enable-https can refuse to
            # flip active=true on a failed trust install) means set -e would
            # otherwise kill the script here before print_warnings runs and
            # turn a non-fatal CA hiccup into an apparent dns-install failure.
            _dns::install_ca || true
            ;;
        status)         _dns::status        || rc=$? ;;
        probe)          _dns::probe_report  || rc=$? ;;
        drift)          _dns::drift_report  || rc=$? ;;
        auto-transition) _dns::auto_transition || rc=$? ;;
        # One Windows item each, for `boxa doctor --fix`: no dns.conf, no
        # https.conf, no resolver drop-in.
        repair-windows-dns) _dns::install_wsl2_nrpt  || rc=$? ;;
        repair-windows-ca)  _dns::install_windows_ca || rc=$? ;;
        uninstall)      _dns::uninstall     || rc=$? ;;
        purge-ca)       _dns::purge_ca      || rc=$? ;;
        enable-https|disable-https)
            # `--enable-https` and `--disable-https` only flip https.conf
            # state and (for enable) install the CA — they deliberately
            # do NOT touch Traefik or route YAMLs. The full lifecycle is
            # owned by `_boxa::run_https_upgrade` / `_boxa::run_https_downgrade`
            # in docker-run.sh, which the `boxa dns-install --enable-https`
            # wrapper invokes. A direct call to this script with the same
            # flag would otherwise leave the system in a half-flipped state
            # (config says one thing, route YAMLs + Traefik say the other),
            # so when invoked outside the wrapper we re-exec through it
            # and let the orchestration drive the full sequence. The
            # wrapper calls us back with `_BOXA_HTTPS_FLIP_ONLY=1` set,
            # which breaks the otherwise-infinite recursion and signals
            # us to do the bare state flip the orchestration is delegating.
            if [ "${_BOXA_HTTPS_FLIP_ONLY:-0}" != "1" ]; then
                exec "$BOXA_DIR/docker-run.sh" dns-install "--$action"
            fi
            case "$action" in
                enable-https)  _dns::enable_https  || rc=$? ;;
                disable-https) _dns::disable_https || rc=$? ;;
            esac
            ;;
    esac
    case "$action" in
        status|repair-*) ;;
        *) print_warnings ;;
    esac
    return "$rc"
}

# Auto-run only when executed directly. Sourcing the script (tests) exposes the
# `_dns::*` functions without firing main and its side effects.
if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    main "$@"
fi
