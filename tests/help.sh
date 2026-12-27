#!/bin/bash
# Plain-bash assertions for docker-run.sh command help.
# Usage: bash tests/help.sh

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BOXA="$SCRIPT_DIR/../docker-run.sh"
_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT

mkdir -p "$_TMPROOT/bin" "$_TMPROOT/home"
printf '%s\n' '#!/bin/sh' 'exit 0' > "$_TMPROOT/bin/docker"
printf '%s\n' '#!/bin/sh' 'exit 0' > "$_TMPROOT/bin/setsid"
chmod +x "$_TMPROOT/bin/docker" "$_TMPROOT/bin/setsid"

fail_count=0

run_boxa() {
    HOME="$_TMPROOT/home" PATH="$_TMPROOT/bin:$PATH" bash "$BOXA" "$@"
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

for command in agent-browser mcp review allow-for mem forge doctor keep-awake build ports connect remove; do
    direct_help="$(run_boxa "$command" --help)"
    help_command="$(run_boxa help "$command")"
    assert_eq "$command help forms match" "$help_command" "$direct_help"
done

forge_help="$(run_boxa help forge)"
assert_contains "forge help documents hidden credential input" \
    "reads a token from a hidden prompt" "$forge_help"
assert_contains "forge help documents offline retention" \
    "Probe failures keep the credential" "$forge_help"

keep_awake_help="$(run_boxa help keep-awake)"
assert_contains "keep-awake help documents lifecycle commands" \
    "Usage: boxa keep-awake <enable|refresh|disable|status>" "$keep_awake_help"
assert_contains "keep-awake help documents refresh" \
    "refresh  Rebuild the enabled daemon" "$keep_awake_help"
assert_contains "keep-awake help documents global Host connection" \
    "creates a global Host connection on port" "$keep_awake_help"

review_help="$(run_boxa help review)"
assert_contains "review help names the terminal way" "in this terminal alone" \
    "$(printf '%s' "$review_help" | tr -s ' \n' ' ')"
for command in show approve reject history restore; do
    assert_contains "boxa help names review $command" "$command" \
        "$(run_boxa help | grep -A 4 'boxa review <cmd>')"
done

agent_help="$(run_boxa help agent-browser)"
assert_contains "agent-browser lists blocked" \
    "blocked [--project|-p NAME]" "$agent_help"
assert_contains "agent-browser keeps ADR pointer" "See ADR 0010." "$agent_help"
assert_eq "agent-browser -h uses unified text" \
    "$agent_help" "$(run_boxa agent-browser -h)"

mcp_help="$(run_boxa help mcp)"
assert_contains "mcp lists reload" "reload      Re-stage changed MCP secrets" "$mcp_help"
assert_contains "mcp keeps current ADR pointer" "ADR 0021" "$mcp_help"
assert_eq "mcp -h uses unified text" "$mcp_help" "$(run_boxa mcp -h)"

dns_install_help="$(run_boxa dns-install --help)"
assert_contains "dns-install delegates detailed mode options" \
    "--local | --external | --auto" "$dns_install_help"
assert_contains "dns-install delegates detailed HTTPS options" \
    "--enable-https" "$dns_install_help"
assert_eq "dns-install help forms match" \
    "$(run_boxa help dns-install)" "$dns_install_help"
for command in dns-status dns-uninstall; do
    assert_contains "$command delegates shared DNS usage" \
        "--disable-https" "$(run_boxa "$command" --help)"
done

doctor_help="$(run_boxa help doctor)"
for item in windows-dns windows-ca windows-firewall; do
    assert_contains "doctor help documents $item" "  $item " "$doctor_help"
done

fallback_help="$(run_boxa help ls)"
assert_contains "fallback prints overview line" \
    "boxa ls                        List running containers" "$fallback_help"
assert_contains "fallback prints standard footer" \
    "Run 'boxa <command> --help' for details." "$fallback_help"

stop_help="$(run_boxa help stop)"
assert_contains "stop help documents non-interactive all" \
    "boxa stop --all [--reason TOKEN]" "$stop_help"
assert_contains "stop help documents preserved project state" \
    "preserves volumes, routes, and HTTPS artifacts" "$stop_help"
assert_contains "stop help documents closeout notification" \
    "raises a Closeout notification" "$stop_help"
assert_contains "stop help says that clean needs the name in full" \
    "and only of a Project named in full" "$stop_help"

remove_help="$(run_boxa help remove)"
assert_contains "remove help says that a choice must be typed" \
    "then type what the picker showed, its name or its path" "$remove_help"
assert_contains "remove help names the answer for all Projects" \
    '"* Remove all" you type: remove all.' "$remove_help"
assert_contains "remove help says that a given name is not asked for" \
    "With a name or a path you are not asked to confirm" "$remove_help"
assert_contains "remove help says what happens to a stopped Container" \
    "A stopped Container is removed too." "$remove_help"

overview_help="$(run_boxa help)"
assert_contains "overview advertises command help" \
    "Run 'boxa <command> --help' for details." "$overview_help"
assert_contains "overview summarizes Host port selection order" \
    "Auto-port: host port, checksum slot," "$overview_help"
assert_contains "overview documents global Host scope" \
    "[--all]" "$overview_help"
assert_contains "overview warns global Host scope trusts every box" \
    "--all trusts it in every present/future box" "$overview_help"
assert_contains "overview lists keep-awake" \
    "boxa keep-awake <command>" "$overview_help"

connect_help="$(run_boxa help connect)"
assert_contains "connect help documents Host port selection order" \
    "host port -> 15000-15999 checksum slot -> slot+1" "$connect_help"
assert_contains "connect help documents prompt fallback" \
    "slot+1 ->" "$connect_help"
assert_contains "connect help documents explicit local port precedence" \
    "explicit local-port always wins" "$connect_help"
assert_contains "connect help documents global Host add and rm" \
    "[--from source | --all]" "$connect_help"
assert_contains "connect help keeps Host scope per-box by default" \
    "Host connections are per-box by default." "$connect_help"
assert_contains "connect help warns --all deliberately widens trust" \
    "--all deliberately widens trust to" "$connect_help"
assert_contains "connect help rejects --all with --from" \
    "cannot be combined with --from" "$connect_help"

unknown_output="$(run_boxa help not-a-command 2>&1)"
unknown_rc=$?
assert_eq "unknown command exits 2" "2" "$unknown_rc"
assert_contains "unknown command is named" \
    "Unknown boxa command: not-a-command" "$unknown_output"
assert_contains "unknown command points at boxa help" \
    "Run 'boxa help' for the command overview." "$unknown_output"

literal_help_output="$(run_boxa stop help 2>&1 || true)"
assert_contains "literal help target reaches command parsing" \
    "There is no Container boxa-help." "$literal_help_output"

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count"
    exit 1
fi

printf '\nAll help tests passed.\n'
