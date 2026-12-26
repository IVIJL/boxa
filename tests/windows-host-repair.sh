#!/usr/bin/env bash
# Repair of the Windows host state: `boxa doctor --fix`, and the elevated
# writers of dns-install.sh behind it.
#
# Usage: bash tests/windows-host-repair.sh
#
# Runs the real docker-run.sh, dns-install.sh and ensure-keep-awake.sh from a
# fixture checkout. The powershell.exe stub is a small Windows: its state lives
# in $WIN, and it logs every elevated script (= one UAC prompt) decoded. It does
# not run PowerShell, so the scripts themselves need a real host.
set -euo pipefail

BOXA_REPO="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT

export HOME="$ROOT/home"
export XDG_CONFIG_HOME="$HOME/.config" XDG_STATE_HOME="$HOME/.local/state"
export BOXA_DNS_CONF="$HOME/.config/boxa/dns.conf"
export BOXA_HTTPS_CONF="$HOME/.config/boxa/https.conf"
export BOXA_CERTS_DIR="$ROOT/certs"
export BOXA_KEEP_AWAKE_INSTALL_DIR="$ROOT/appdata"
export REAL_REPO="$BOXA_REPO" CLI="$ROOT/cli" WIN="$ROOT/windows"
export STEPS_LOG="$ROOT/steps.log" DROP_IN="$ROOT/boxa.conf" TEST_CAROOT="$ROOT/caroot"
KEEP_AWAKE_CONF="$HOME/.config/boxa/keep-awake.conf"
mkdir -p "$HOME/.config/boxa/connect" "$ROOT/bin" "$CLI/scripts" "$WIN" \
    "$TEST_CAROOT" "$BOXA_KEEP_AWAKE_INSTALL_DIR"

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

cp -R "$BOXA_REPO/lib" "$CLI/lib"
# The drop-in path is absolute; on a real host the file would be there.
sed "s|/etc/systemd/resolved.conf.d/boxa.conf|$DROP_IN|" \
    "$BOXA_REPO/docker-run.sh" > "$CLI/docker-run.sh"
cat >> "$CLI/lib/provisioning.sh" <<'EOF'
BOXA_PROVISIONING_STEPS=("step-a|scripts/step-a.sh|A" "keep-awake|scripts/ensure-keep-awake.sh|B")
EOF
cat > "$CLI/scripts/step-a.sh" <<'EOF'
#!/usr/bin/env bash
echo step-a >> "$STEPS_LOG"
EOF
# Only what would touch the machine that runs the test is replaced.
cat > "$CLI/scripts/dns-install.sh" <<'EOF'
#!/usr/bin/env bash
echo "dns-install $*" >> "$STEPS_LOG"
source "$REAL_REPO/scripts/dns-install.sh"
_dns::detect_platform() { printf '%s\n' "${TEST_PLATFORM:-wsl2}"; }
_dns::install_linux_resolved() { : > "$DROP_IN"; chmod 644 "$DROP_IN"; }
_dns::port_53_held_by_other() { return 1; }
_dns::prime_sudo() { :; }
_dns::install_ca() { :; }
main "$@"
EOF
cat > "$CLI/scripts/ensure-keep-awake.sh" <<'EOF'
#!/usr/bin/env bash
echo "keep-awake $*" >> "$STEPS_LOG"
[ "${1:-}" != enable ] || exit 0
exec "$REAL_REPO/scripts/ensure-keep-awake.sh" "$@"
EOF
chmod +x "$CLI/scripts/"*

# --- Stubs -------------------------------------------------------------------

cat > "$ROOT/bin/powershell.exe" <<'EOF'
#!/usr/bin/env bash
decode() { printf '%s' "$1" | base64 -d | iconv -f UTF-16LE; }
script="${*: -1}"
case " $* " in *' -EncodedCommand '*) script="$(decode "$script")" ;; esac
is() { [ "$(cat "$WIN/$1")" = "$2" ]; }

if [[ "$script" == *'-Verb RunAs'* ]]; then
    inner="$(sed -n "s/.*'-EncodedCommand','\([^']*\)'.*/\1/p" <<< "$script")"
    # What Windows gets as the two command lines, with the longest usual path.
    echo $((${#inner} + 100)) >> "$WIN/lengths"
    line="$*"
    echo $((${#line} + 100)) >> "$WIN/lengths"
    inner="$(decode "$inner")"
    printf 'ELEVATED %s\n' "$inner" >> "$WIN/elevated"
    [ "${TEST_UAC:-accept}" = accept ] || exit 3
    case "$inner" in
        *Add-DnsClientNrptRule*)
            [ -z "${TEST_DNS_RACE:-}" ] || echo "$TEST_DNS_RACE" > "$WIN/dns"
            if is dns ok; then exit 0; elif ! is dns missing; then exit 4; fi
            [ -n "${TEST_DNS_LOST:-}" ] || echo ok > "$WIN/dns"
            ;;
        *ReadAllBytes*)
            [ -z "${TEST_SWAP:-}" ] || cp "$TEST_SWAP" "$WIN/temp/boxa-rootCA.cer"
            path="$(sed -n "s/.*ReadAllBytes('\(.*\)').*/\1/p" <<< "$inner")"
            [ "$path" = "C:\\Users\\Pat O''Neil\\Temp\\boxa-rootCA.cer" ] || exit 2
            wanted="$(sed -n "s/.*-ne '\([0-9A-F]\{64\}\)'.*/\1/p" <<< "$inner")"
            hash="$(sha256sum "$WIN/temp/boxa-rootCA.cer")"
            [ "$(tr a-f A-F <<< "${hash%% *}")" = "$wanted" ] || exit 4
            sha1sum "$WIN/temp/boxa-rootCA.cer" | awk '{ print toupper($1) }' >> "$WIN/ca"
            ;;
        *New-NetFirewallRule*) echo ok > "$WIN/firewall" ;;
        *) exit 9 ;;
    esac
    exit 0
fi

echo call >> "$WIN/calls"
case "$script" in
    *Resolve-DnsName*) exit 0 ;;
    *Get-DnsClientNrptRule*|*X509Store*|*'Cert:\LocalMachine'*|*Get-NetIPAddress*)
        echo snapshot >> "$WIN/snapshots"
        [ -z "${TEST_NO_ANSWER:-}" ] || exit 1
        if [[ "$script" == *Get-DnsClientNrptRule* ]]; then
            printf 'dns=%s\r\n' "$(cat "$WIN/dns")"
        fi
        if [[ "$script" == *X509Store* && "$script" != *Cert:* ]]; then
            wanted="$(sed -n "s/.*Thumbprint -eq '\([0-9A-F]*\)'.*/\1/p" <<< "$script")"
            if grep -qx "$wanted" "$WIN/ca"; then printf 'ca=ok\r\n'; else printf 'ca=missing\r\n'; fi
        fi
        if [[ "$script" == *Get-NetIPAddress* ]]; then
            printf 'firewall=%s\r\n' "$(cat "$WIN/firewall")"
        fi
        ;;
    *Get-NetFirewallRule*) is firewall ok || exit 3 ;;
    *"Name='keep-awake.exe'"*) is daemon yes || exit 1 ;;
esac
exit 0
EOF
# %TEMP% of a user with an apostrophe and a space in the name.
cat > "$ROOT/bin/cmd.exe" <<'EOF'
#!/usr/bin/env bash
printf "C:\\\\Users\\\\Pat O'Neil\\\\Temp\r\n"
EOF
cat > "$ROOT/bin/wslpath" <<'EOF'
#!/usr/bin/env bash
case "$1 $2" in
    "-u C:\\Users\\Pat O'Neil\\Temp") printf '%s\n' "$WIN/temp" ;;
    "-w $WIN/temp/"*) printf "C:\\\\Users\\\\Pat O'Neil\\\\Temp\\\\%s\n" "${2##*/}" ;;
    *) printf 'C:\\other\n' ;;
esac
EOF
# Without the firewall rule the daemon cannot be reached from WSL2.
cat > "$ROOT/bin/curl" <<'EOF'
#!/usr/bin/env bash
[ "$(cat "$WIN/firewall" "$WIN/daemon")" = "$(printf 'ok\nyes')" ] || exit 7
printf '{"activeHolders":[]}\n'
EOF
cat > "$ROOT/bin/docker" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" != ps ] || printf 'boxa_dns\n'
EOF
cat > "$ROOT/bin/getent" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" = hosts ] || exec /usr/bin/getent "$@"
[ "$(cat "$WIN/dns")" = ok ] || exit 2
printf '127.0.0.1 %s\n' "$2"
EOF
cat > "$ROOT/bin/mkcert" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    -version) printf 'v1.4.4\n' ;;
    -CAROOT)  printf '%s\n' "$TEST_CAROOT" ;;
esac
EOF
printf '#!/bin/sh\necho 127.0.0.1\n' > "$ROOT/bin/dig"
for stub in setsid systemctl schtasks.exe; do
    printf '#!/bin/sh\nexit 0\n' > "$ROOT/bin/$stub"
done
chmod +x "$ROOT/bin"/*
BASE_PATH="$(tr ':' '\n' <<< "$PATH" | grep -v '^/mnt/' | paste -sd: -)"
export PATH="$ROOT/bin:$BASE_PATH"

new_root() {
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=mkcert test" \
        -keyout /dev/null -out "$1" 2>/dev/null
    openssl x509 -in "$1" -outform DER | sha1sum | awk '{ print toupper($1) }'
}
CURRENT_CA="$(new_root "$TEST_CAROOT/rootCA.pem")"
OLD_CA="$(new_root "$ROOT/other.pem")"
openssl x509 -in "$ROOT/other.pem" -outform DER -out "$ROOT/other.cer"

# --- Scenario helpers --------------------------------------------------------

export TEST_UAC TEST_DNS_RACE TEST_DNS_LOST TEST_SWAP TEST_NO_ANSWER TEST_PLATFORM
export BOXA_KEEP_AWAKE_PLATFORM

healthy_host() {
    TEST_UAC=accept TEST_DNS_RACE="" TEST_DNS_LOST="" TEST_SWAP="" TEST_NO_ANSWER=""
    TEST_PLATFORM=wsl2 BOXA_KEEP_AWAKE_PLATFORM=wsl2
    rm -rf "$WIN"
    mkdir -p "$WIN/temp"
    echo ok > "$WIN/dns"
    printf '%s\n%s\n' "$OLD_CA" "$CURRENT_CA" > "$WIN/ca"
    echo ok > "$WIN/firewall"
    echo yes > "$WIN/daemon"
    : > "$DROP_IN"; chmod 644 "$DROP_IN"
    printf 'preferred=local\nactive_domain=test\nexternal_provider=sslip.io\n' > "$BOXA_DNS_CONF"
    printf 'active=true\noptout=false\nca_installed_platforms=linux,windows\n' > "$BOXA_HTTPS_CONF"
    printf 'enabled=true\noptout=false\nautostart=terminal\nconnection=ok\n' > "$KEEP_AWAKE_CONF"
    printf 'keep-awake\thost\t17777\t17777\n' > "$HOME/.config/boxa/connect/_all.tsv"
    printf '#!/bin/sh\n' > "$BOXA_KEEP_AWAKE_INSTALL_DIR/keep-awake.exe"
    chmod +x "$BOXA_KEEP_AWAKE_INSTALL_DIR/keep-awake.exe"
}
lose() {
    local item
    for item in "$@"; do
        case "$item" in
            windows-dns)      echo missing > "$WIN/dns" ;;
            windows-ca)       echo "$OLD_CA" > "$WIN/ca" ;;
            windows-firewall) echo missing > "$WIN/firewall" ;;
        esac
    done
}
configs() { cat "$BOXA_DNS_CONF" "$BOXA_HTTPS_CONF" "$KEEP_AWAKE_CONF"; }
doctor() {
    : > "$STEPS_LOG"
    rm -f "$WIN/elevated" "$WIN/snapshots"
    touch "$WIN/elevated" "$WIN/snapshots"
    CONF_BEFORE="$(configs)"
    RC=0
    OUT="$(bash "$CLI/docker-run.sh" doctor "$@" 2>&1)" || RC=$?
}
prompts() { grep -c "^ELEVATED" "$WIN/elevated" || true; }
prompts_for() { grep -c "$1" "$WIN/elevated" || true; }
snapshots() { grep -c . "$WIN/snapshots" || true; }
item_state() { sed -n "s/^  $1: *\([^ ]*\).*/\1/p" <<< "$OUT"; }
assert_configs_unchanged() { assert_eq "$1" "$CONF_BEFORE" "$(configs)"; }

ITEMS=(windows-dns windows-ca windows-firewall)

# --- One item by name --------------------------------------------------------

for item in "${ITEMS[@]}"; do
    healthy_host
    lose "${ITEMS[@]}"
    doctor --fix "$item"
    assert_eq "--fix $item: one prompt" 1 "$(prompts)"
    assert_eq "--fix $item: item is ok" ok "$(item_state "$item")"
    for other in "${ITEMS[@]}"; do
        [ "$other" = "$item" ] \
            || assert_eq "--fix $item: $other untouched" missing "$(item_state "$other")"
    done
    assert_eq "--fix $item: UAC is announced once" 1 "$(grep -c 'UAC will prompt' <<< "$OUT")"
    assert_eq "--fix $item: the others still fail the run" 1 "$RC"
    assert_configs_unchanged "--fix $item: configuration unchanged"
    assert_not_contains "--fix $item: no registry step" "step-a" "$(cat "$STEPS_LOG")"

    healthy_host
    lose "$item"
    doctor --fix "$item"
    assert_eq "only $item missing: exit 0" 0 "$RC"
    assert_contains "only $item missing: listed as repaired" "Repaired:
  - $item" "$OUT"

    doctor --fix "$item"
    assert_contains "--fix $item again: says that it is ok" "$item: ok, nothing to repair." "$OUT"
    assert_eq "--fix $item again: no prompt" 0 "$(prompts)"
    assert_eq "--fix $item again: one snapshot" 1 "$(snapshots)"
    assert_eq "--fix $item again: exit 0" 0 "$RC"
done

healthy_host
lose windows-ca
doctor --fix windows-ca windows-ca
assert_eq "an item named twice: one prompt" 1 "$(prompts)"
assert_contains "CA: the prompt names the Firefox policy" "ImportEnterpriseRoots" "$OUT"
assert_eq "CA: older roots stay, the current one is added" "$OLD_CA
$CURRENT_CA" "$(cat "$WIN/ca")"
assert_eq "CA: nothing is left in %TEMP%" "" "$(ls "$WIN/temp")"
ca_script="$(cat "$WIN/elevated")"
assert_not_contains "CA: no certutil" "certutil" "$ca_script"
assert_eq "CA: the staged file is read once" 1 "$(grep -c "O''Neil" <<< "$ca_script")"
assert_contains "CA: Firefox policy is still merged" "ConvertTo-Json -Depth 10" "$ca_script"

# --- Bare --fix --------------------------------------------------------------

healthy_host
lose "${ITEMS[@]}"
doctor --fix
assert_eq "bare fix: one prompt per item" 3 "$(prompts)"
assert_eq "bare fix: exit 0" 0 "$RC"
for item in "${ITEMS[@]}"; do
    assert_eq "bare fix: $item ok" ok "$(item_state "$item")"
done
assert_configs_unchanged "bare fix: configuration and autostart unchanged"
assert_not_contains "bare fix: keep-awake is not enabled again" "keep-awake enable" "$(cat "$STEPS_LOG")"
assert_contains "bare fix: registry steps run too" "step-a" "$(cat "$STEPS_LOG")"

healthy_host
doctor --fix
assert_eq "healthy bare fix: exit 0" 0 "$RC"
assert_eq "healthy bare fix: no prompt" 0 "$(prompts)"
assert_eq "healthy bare fix: one snapshot" 1 "$(snapshots)"
assert_not_contains "healthy bare fix: silent about the items" "nothing to repair" "$OUT"
assert_contains "healthy bare fix: verdict" "Host provisioning is healthy." "$OUT"

healthy_host
lose "${ITEMS[@]}"
doctor
assert_eq "plain doctor: no prompt" 0 "$(prompts)"
assert_eq "plain doctor: exit 1" 1 "$RC"

# --- Declined UAC ------------------------------------------------------------

healthy_host
lose "${ITEMS[@]}"
TEST_UAC=decline
for round in first second; do
    doctor --fix
    assert_eq "declined, $round run: exit 1" 1 "$RC"
    assert_eq "declined, $round run: one prompt per item" 3 "$(prompts)"
    assert_configs_unchanged "declined, $round run: configuration unchanged"
done
assert_contains "declined: DNS says so" "UAC was declined, the Windows NRPT rule was not added" "$OUT"
assert_contains "declined: CA says so" "UAC was declined — the root CA was not added" "$OUT"
assert_contains "declined: firewall says so" "elevation was declined" "$OUT"
assert_contains "declined: items are listed as failed" "Failed:
  - windows-dns
  - windows-ca
  - windows-firewall" "$OUT"
assert_not_contains "declined: no word about an opt-out" "opt-out" "$OUT"
assert_contains "declined: keep-awake repair is skipped" "keep-awake: skipped in this run" "$OUT"
assert_not_contains "declined: no enable" "keep-awake enable" "$(cat "$STEPS_LOG")"

# The resolver self-heal has its own prompt for the NRPT rule.
healthy_host
lose windows-dns
rm "$DROP_IN"
TEST_UAC=decline
doctor --fix
assert_contains "drop-in missing: the installer runs" "dns-install install --local" "$(cat "$STEPS_LOG")"
assert_eq "drop-in missing, declined: one prompt" 1 "$(prompts)"
assert_eq "drop-in missing, declined: exit 1" 1 "$RC"
assert_contains "drop-in missing, declined: rule listed as failed" "Failed:
  - windows-dns" "$OUT"
assert_configs_unchanged "drop-in missing, declined: configuration unchanged"

rm "$DROP_IN"
TEST_UAC=accept
doctor --fix
assert_eq "drop-in missing, accepted: one prompt" 1 "$(prompts)"
assert_eq "drop-in missing, accepted: exit 0" 0 "$RC"

healthy_host
lose windows-ca
rm "$DROP_IN"
doctor --fix windows-ca
assert_not_contains "--fix windows-ca: no DNS installer" "dns-install install" "$(cat "$STEPS_LOG")"
assert_eq "--fix windows-ca: drop-in untouched" false "$([ -e "$DROP_IN" ] && echo true || echo false)"
assert_eq "--fix windows-ca without drop-in: one prompt" 1 "$(prompts)"

# --- Foreign .test rule ------------------------------------------------------

healthy_host
echo "conflict 10.0.0.53" > "$WIN/dns"
doctor --fix windows-dns
assert_eq "foreign rule: exit 1" 1 "$RC"
assert_eq "foreign rule: no prompt" 0 "$(prompts)"
assert_contains "foreign rule: says why" "windows-dns: conflict, not repaired: the Windows DNS (NRPT) rule for .test points to 10.0.0.53" "$OUT"
doctor --fix
assert_eq "foreign rule, bare fix: exit 1" 1 "$RC"
assert_eq "foreign rule, bare fix: no prompt" 0 "$(prompts)"

run_dns() {
    : > "$WIN/elevated"
    RC=0
    OUT="$(bash "$CLI/scripts/dns-install.sh" "$@" 2>&1)" || RC=$?
}
CONF_BEFORE="$(configs)"
run_dns install --local
assert_eq "foreign rule, dns-install --local: exit 1" 1 "$RC"
assert_eq "foreign rule, dns-install --local: no prompt" 0 "$(prompts)"
assert_configs_unchanged "foreign rule, dns-install --local: dns.conf kept"

# The rule appears while UAC waits; only the elevated script can see it.
healthy_host
lose windows-dns
TEST_DNS_RACE="conflict 10.0.0.53"
CONF_BEFORE="$(configs)"
run_dns install --local
assert_eq "rule appears during UAC: exit 1" 1 "$RC"
assert_eq "rule appears during UAC: nothing added" "conflict 10.0.0.53" "$(cat "$WIN/dns")"
assert_configs_unchanged "rule appears during UAC: dns.conf kept"
nrpt_script="$(cat "$WIN/elevated")"
assert_contains "elevated script: looks again before it adds" \
    "if (\$rules.Count -gt 0) { exit 4 }
    \$null = Add-DnsClientNrptRule" "$nrpt_script"

# Recovery on a Container start must not ask again and again.
healthy_host
echo "conflict 10.0.0.53" > "$WIN/dns"
printf 'preferred=local\nactive_domain=127.0.0.1.sslip.io\n' > "$BOXA_DNS_CONF"
run_dns auto-transition
assert_eq "foreign rule, Container start: no prompt" 0 "$(prompts)"
assert_contains "foreign rule, Container start: stays external" "active_domain=127.0.0.1.sslip.io" "$(configs)"
assert_contains "foreign rule, Container start: names the reason" "rule for another server" "$OUT"

# The exit code alone is no proof.
healthy_host
lose windows-dns
TEST_DNS_LOST=1
run_dns repair-windows-dns
assert_eq "rule not there after a success: exit 1" 1 "$RC"
assert_contains "rule not there after a success: said so" "does not show the new NRPT rule" "$OUT"

# --- CA import ---------------------------------------------------------------

healthy_host
lose windows-ca
TEST_SWAP="$ROOT/other.cer"
doctor --fix windows-ca
assert_eq "swapped certificate: exit 1" 1 "$RC"
assert_eq "swapped certificate: nothing imported" "$OLD_CA" "$(cat "$WIN/ca")"
assert_contains "swapped certificate: said so" "was changed by another program" "$OUT"

# Declining keeps its meaning where HTTPS is being enabled.
healthy_host
lose windows-ca
TEST_UAC=decline
RC=0
OUT="$(_BOXA_HTTPS_FLIP_ONLY=1 bash "$CLI/scripts/dns-install.sh" --enable-https 2>&1)" || RC=$?
assert_eq "enable-https declined: exit 1" 1 "$RC"
assert_contains "enable-https declined: opt-out recorded" "optout=true" "$(cat "$BOXA_HTTPS_CONF")"
assert_contains "enable-https declined: opt-out announced" "opt-out" "$OUT"

# shellcheck source=../scripts/dns-install.sh disable=SC1091
literal() { (source "$BOXA_REPO/scripts/dns-install.sh"; _dns::powershell_literal "$1"); }
assert_eq "literal: apostrophe" "'C:\\O''Neil'" "$(literal "C:\\O'Neil")"
curly=$'\xe2\x80\x99'
assert_eq "literal: typographic quote" "'C:\\O$curly${curly}Neil'" "$(literal "C:\\O${curly}Neil")"

# --- Firewall rule without a daemon ------------------------------------------

healthy_host
lose windows-firewall
echo no > "$WIN/daemon"
doctor --fix windows-firewall
assert_eq "no daemon: exit 1" 1 "$RC"
assert_eq "no daemon: no prompt" 0 "$(prompts)"
assert_contains "no daemon: said so" "the keep-awake daemon is not running" "$OUT"

# The keep-awake step starts the daemon and adds the rule, so a run that
# includes it must reach it: this is a distro on a new Windows.
for steps in "" "windows-firewall keep-awake"; do
    # shellcheck disable=SC2086  # a list of steps
    doctor --fix $steps
    assert_contains "no daemon, --fix ${steps:-bare}: left to keep-awake" \
        "left to the keep-awake step" "$OUT"
    assert_contains "no daemon, --fix ${steps:-bare}: keep-awake is repaired" \
        "keep-awake enable --autostart recorded" "$(cat "$STEPS_LOG")"
done

# Named alone, the keep-awake repair runs, in the recorded autostart mode.
doctor --fix keep-awake
assert_contains "--fix keep-awake keeps the autostart mode" \
    "keep-awake enable --autostart recorded" "$(cat "$STEPS_LOG")"

# --- unknown, n/a, names -----------------------------------------------------

healthy_host
TEST_NO_ANSWER=1
for item in "${ITEMS[@]}"; do
    doctor --fix "$item"
    assert_eq "no answer, --fix $item: exit 1" 1 "$RC"
    assert_eq "no answer, --fix $item: no prompt" 0 "$(prompts)"
    assert_contains "no answer, --fix $item: says why" \
        "$item: unknown, not repaired: Windows did not answer the query" "$OUT"
done
doctor --fix
assert_eq "no answer, bare fix: exit 0" 0 "$RC"
assert_eq "no answer, bare fix: no prompt" 0 "$(prompts)"

healthy_host
sed -i 's/active=true/active=false/' "$BOXA_HTTPS_CONF"
doctor --fix windows-ca
assert_eq "HTTPS off: exit 0" 0 "$RC"
assert_contains "HTTPS off: n/a" "windows-ca: n/a (HTTPS is off), nothing to repair." "$OUT"

healthy_host
lose "${ITEMS[@]}"
rm "$DROP_IN"
doctor --fix windows-ca step-a no-such-step
assert_eq "unknown id: exit 3" 3 "$RC"
assert_eq "unknown id: nothing ran" "" "$(cat "$STEPS_LOG" "$WIN/elevated")"
assert_contains "unknown id: named" "unknown step 'no-such-step'" "$OUT"
for item in step-a keep-awake "${ITEMS[@]}"; do
    assert_contains "unknown id: $item is listed" "
  - $item" "$OUT"
done

healthy_host
lose windows-ca windows-firewall
doctor --fix step-a windows-ca
assert_eq "mixed ids: one prompt" 1 "$(prompts)"
assert_eq "mixed ids: CA repaired" ok "$(item_state windows-ca)"
assert_eq "mixed ids: registry step ran" 1 "$(grep -c '^step-a' "$STEPS_LOG")"
assert_eq "mixed ids: Windows goes first" "dns-install repair-windows-ca
step-a" "$(grep -E '^step-a|repair' "$STEPS_LOG")"

healthy_host
lose "${ITEMS[@]}"
TEST_PLATFORM=linux-resolved BOXA_KEEP_AWAKE_PLATFORM=linux
rm "$KEEP_AWAKE_CONF"
printf 'optout=true\n' > "$KEEP_AWAKE_CONF"
doctor --fix
assert_eq "not WSL2: exit 0" 0 "$RC"
assert_not_contains "not WSL2: no word about Windows" "indows" "$OUT"
doctor --fix windows-dns
assert_eq "not WSL2, --fix windows-dns: exit 0" 0 "$RC"
assert_contains "not WSL2, --fix windows-dns: n/a" "windows-dns: n/a (not a WSL2 host)" "$OUT"
assert_eq "not WSL2: no prompt" 0 "$(prompts)"

# --- Command line length -----------------------------------------------------

# The longest one is the CA import; Windows allows 32767 characters.
healthy_host
lose "${ITEMS[@]}"
doctor --fix
longest="$(sort -n "$WIN/lengths" | tail -n1)"
printf 'longest PowerShell command line: %s characters\n' "$longest"
assert_eq "command lines fit into Windows" true "$([ "$longest" -lt 30000 ] && echo true || echo false)"

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count"
    exit 1
fi
printf '\nAll Windows host repair tests passed.\n'
