#!/usr/bin/env bash
# Smoke test for lib/provisioning.sh — the host-provisioning registry and
# dispatch (ADR 0017, issue 01). Framework-free: stubs the ensure-*.sh
# scripts under a throwaway BOXA_DIR so the test exercises dispatch logic
# without touching real host state. Run: bash tests/test_provisioning.sh
set -uo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PASS=0
FAIL=0

check() {
    local label="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        printf 'ok   %s\n' "$label"
        PASS=$((PASS + 1))
    else
        printf 'FAIL %s\n     expected: %s\n     actual:   %s\n' "$label" "$expected" "$actual"
        FAIL=$((FAIL + 1))
    fi
}

# --- Fixture -----------------------------------------------------------------
# A stub BOXA_DIR whose ensure-*.sh scripts honour the --quiet-if-noop
# contract: the first one prints once (simulating a repair) then stays silent;
# the rest are immediate no-ops (already provisioned).
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export BOXA_DIR="$tmp"
mkdir -p "$tmp/scripts"

cat > "$tmp/scripts/ensure-allow-for-host-state.sh" <<'EOF'
#!/usr/bin/env bash
[ -f "$BOXA_DIR/_done" ] || { echo "provisioned"; touch "$BOXA_DIR/_done"; }
exit 0
EOF
chmod +x "$tmp/scripts/ensure-allow-for-host-state.sh"
for s in mkcert agent-browser-helpers agent-browser-host-state \
         wsl-mount-guard upstream-agent-browser-skill \
         agent-allowlist-example boxa-skill completions; do
    printf '#!/usr/bin/env bash\nexit 0\n' > "$tmp/scripts/ensure-$s.sh"
    chmod +x "$tmp/scripts/ensure-$s.sh"
done
cat > "$tmp/scripts/ensure-keep-awake.sh" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    probe)
        if [ -f "$BOXA_DIR/_keep_awake_state" ]; then
            cat "$BOXA_DIR/_keep_awake_state"
        else
            printf 'missing\n'
        fi
        ;;
    enable)
        printf '%s\n' "$*" > "$BOXA_DIR/_keep_awake_enable"
        printf 'ok\n' > "$BOXA_DIR/_keep_awake_state"
        ;;
    go-prereq)
        [ ! -f "$BOXA_DIR/_go_missing" ]
        ;;
    go-remedy)
        printf 'Run: install-go-for-test\n'
        ;;
esac
EOF
chmod +x "$tmp/scripts/ensure-keep-awake.sh"
cat > "$tmp/scripts/ensure-ssh-gate.sh" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    probe)
        if [ -f "$BOXA_DIR/_ssh_gate_state" ]; then
            cat "$BOXA_DIR/_ssh_gate_state"
        else
            printf 'missing\n'
        fi
        ;;
    enable)
        printf 'ok\n' > "$BOXA_DIR/_ssh_gate_state"
        ;;
esac
EOF
chmod +x "$tmp/scripts/ensure-ssh-gate.sh"
cat > "$tmp/scripts/ensure-agent-identity.sh" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    probe)
        if [ -f "$BOXA_DIR/_agent_identity_state" ]; then
            cat "$BOXA_DIR/_agent_identity_state"
        else
            printf 'missing\n'
        fi
        ;;
    enable)
        printf 'ok\n' > "$BOXA_DIR/_agent_identity_state"
        ;;
esac
EOF
chmod +x "$tmp/scripts/ensure-agent-identity.sh"
cat > "$tmp/scripts/ensure-git-guard.sh" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    probe)
        if [ -f "$BOXA_DIR/_git_guard_state" ]; then
            cat "$BOXA_DIR/_git_guard_state"
        else
            printf 'declined\n'
        fi
        ;;
    enable)
        [ -f "$BOXA_DIR/_git_guard_refused" ] && exit 1
        printf 'ok\n' > "$BOXA_DIR/_git_guard_state"
        ;;
esac
EOF
chmod +x "$tmp/scripts/ensure-git-guard.sh"

cat > "$tmp/scripts/ensure-host-python.sh" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    probe) cat "$BOXA_DIR/_host_python_state" 2>/dev/null || printf 'ok\n' ;;
    enable)
        [ -f "$BOXA_DIR/_host_python_refused" ] && exit 1
        printf 'ok\n' > "$BOXA_DIR/_host_python_state" ;;
esac
EOF
chmod +x "$tmp/scripts/ensure-host-python.sh"

# shellcheck source=../lib/provisioning.sh disable=SC1091
source "$REPO_DIR/lib/provisioning.sh"

# --- Field accessor ----------------------------------------------------------
entry="allow-for-host-state|scripts/ensure-allow-for-host-state.sh|A"
check "field id"       "allow-for-host-state" "$(boxa::provisioning_field "$entry" id)"
check "field script"   "scripts/ensure-allow-for-host-state.sh" "$(boxa::provisioning_field "$entry" script)"
check "field category" "A" "$(boxa::provisioning_field "$entry" category)"

# --- Registry: 9 category-A + 9 category-B + 6 category-C steps ---------------
check "registry size" "25" "${#BOXA_PROVISIONING_STEPS[@]}"
check "lab requires opt-in" "declined" "$(HOME="$tmp" boxa::provisioning_probe t3-lab)"
check "web requires opt-in" "declined" "$(HOME="$tmp" XDG_STATE_HOME="$tmp/state" boxa::provisioning_probe t3-web)"
mkdir -p "$tmp/state/boxa/t3"
touch "$tmp/state/boxa/t3/web-installed"
check "missing selected web runtime" "missing" "$(XDG_STATE_HOME="$tmp/state" boxa::provisioning_probe t3-web)"

# --- First run repairs the one stub that has work, rest already OK ------------
boxa::run_provisioning repair-a >/dev/null
check "run1 repaired" "allow-for-host-state" "${BOXA_PROVISIONING_REPAIRED[*]}"
check "run1 ok count" "8" "${#BOXA_PROVISIONING_OK[@]}"
check "run1 failed"   ""  "${BOXA_PROVISIONING_FAILED[*]}"

# --- Second run is idempotent: everything already provisioned ----------------
boxa::run_provisioning repair-a >/dev/null
check "run2 repaired (none)" "" "${BOXA_PROVISIONING_REPAIRED[*]}"
check "run2 ok count"        "9" "${#BOXA_PROVISIONING_OK[@]}"

# --- Id filter restricts the run to named steps ------------------------------
boxa::run_provisioning repair-a boxa-skill >/dev/null
check "filter ok" "boxa-skill" "${BOXA_PROVISIONING_OK[*]}"

# --- Python of the host commands: a decline stays, a named step asks again ----
printf 'declined\n' > "$tmp/_host_python_state"
check "host-python declined" "declined" "$(boxa::provisioning_probe host-python)"
touch "$tmp/_host_python_refused"
boxa::run_provisioning fix host-python >/dev/null
check "host-python refused again" "host-python" "${BOXA_PROVISIONING_FAILED[*]}"
rm "$tmp/_host_python_refused"
HOST_PYTHON=/the/old/one
boxa::run_provisioning fix host-python >/dev/null
check "host-python repaired" "host-python" "${BOXA_PROVISIONING_REPAIRED[*]}"
check "later steps look for the new one" "" "$HOST_PYTHON"

# --- Unknown mode is rejected ------------------------------------------------
boxa::run_provisioning bogus >/dev/null 2>&1
check "unknown mode rc" "2" "$?"

# --- Missing/non-executable script is reported as skipped --------------------
rm "$tmp/scripts/ensure-boxa-skill.sh"
boxa::run_provisioning repair-a >/dev/null
check "missing script skipped" "boxa-skill" "${BOXA_PROVISIONING_SKIPPED[*]}"

# A category-A step whose script exits non-zero is recorded as FAILED (this is
# how ensure-completions.sh signals "could not install (no writable fpath / no
# sudo)" so doctor reports it as unhealthy instead of silently OK).
printf '#!/usr/bin/env bash\nexit 1\n' > "$tmp/scripts/ensure-completions.sh"
chmod +x "$tmp/scripts/ensure-completions.sh"
boxa::run_provisioning repair-a completions >/dev/null
check "failing step -> FAILED" "completions" "${BOXA_PROVISIONING_FAILED[*]}"
printf '#!/usr/bin/env bash\nexit 0\n' > "$tmp/scripts/ensure-completions.sh"  # restore

# --- Category-B electives (issue 04) -----------------------------------------
# has_step accessor
if boxa::provisioning_has_step https; then check "has_step https" "0" "0"; else check "has_step https" "0" "1"; fi
if boxa::provisioning_has_step nope;  then check "has_step unknown" "1" "0"; else check "has_step unknown" "1" "1"; fi

# Unknown id is rejected with rc 3 (used by `boxa doctor --fix <bad>`).
boxa::run_provisioning fix bogus-id >/dev/null 2>&1
check "fix unknown id rc" "3" "$?"

# Probe: HTTPS state via a stub lib/https.sh under the throwaway BOXA_DIR.
# TEST_HTTPS_STATE is a plain shell var; the probe's command substitution runs
# in a subshell that inherits it, so it must be assigned on its own line (not
# as a `VAR=val cmd` prefix, which would not reach the substitution).
mkdir -p "$tmp/lib"
cat > "$tmp/lib/https.sh" <<'EOF'
#!/usr/bin/env bash
boxa::https_active() { [ "${TEST_HTTPS_STATE:-}" = "active" ]; }
boxa::https_optout() { [ "${TEST_HTTPS_STATE:-}" = "optout" ]; }
EOF
TEST_HTTPS_STATE=active
check "probe https ok"       "ok"       "$(boxa::provisioning_probe https)"
TEST_HTTPS_STATE=optout
check "probe https declined" "declined" "$(boxa::provisioning_probe https)"
TEST_HTTPS_STATE=""
check "probe https missing"  "missing"  "$(boxa::provisioning_probe https)"

# Probe: claude-token via a controlled HOME (no token / creds / env -> missing).
export HOME="$tmp/home"; mkdir -p "$HOME/.config/boxa"
export XDG_STATE_HOME="$HOME/.local/state"
unset CLAUDE_CODE_OAUTH_TOKEN
check "probe token missing" "missing" "$(boxa::provisioning_probe claude-token)"
printf 'x\n' > "$HOME/.config/boxa/claude-token"
check "probe token ok"      "ok"      "$(boxa::provisioning_probe claude-token)"
rm "$HOME/.config/boxa/claude-token"

# Probe and repair: keep-awake uses the canonical ensure script for both paths.
rm -f "$tmp/_keep_awake_state"

# Probe and repair: SSH gate uses the canonical ensure script for both paths.
rm -f "$tmp/_ssh_gate_state"
check "probe ssh-gate missing" "missing" "$(boxa::provisioning_probe ssh-gate)"
printf 'declined\n' > "$tmp/_ssh_gate_state"
check "probe ssh-gate declined" "declined" "$(boxa::provisioning_probe ssh-gate)"
boxa::run_provisioning fix ssh-gate >/dev/null
check "fix ssh-gate reuses enable" "ssh-gate" "${BOXA_PROVISIONING_REPAIRED[*]}"
check "fix ssh-gate reaches ok" "ok" "$(boxa::provisioning_probe ssh-gate)"
rm -f "$tmp/_agent_identity_state"
check "probe agent-identity missing" "missing" \
    "$(boxa::provisioning_probe agent-identity)"
printf 'declined\n' > "$tmp/_agent_identity_state"
check "probe agent-identity declined" "declined" \
    "$(boxa::provisioning_probe agent-identity)"
boxa::run_provisioning fix agent-identity >/dev/null
check "fix agent-identity reuses enable" "agent-identity" \
    "${BOXA_PROVISIONING_REPAIRED[*]}"
check "fix agent-identity reaches ok" "ok" \
    "$(boxa::provisioning_probe agent-identity)"
check "git-guard is declined while nothing asks for it" "declined" \
    "$(boxa::provisioning_probe git-guard)"
printf 'missing\n' > "$tmp/_git_guard_state"
touch "$tmp/_git_guard_refused"
boxa::run_provisioning fix git-guard >/dev/null
check "git-guard without consent is reported, not faked" "git-guard" \
    "${BOXA_PROVISIONING_FAILED[*]}"
rm "$tmp/_git_guard_refused"
boxa::run_provisioning fix git-guard >/dev/null
check "fix git-guard reuses enable" "git-guard" "${BOXA_PROVISIONING_REPAIRED[*]}"
rm "$tmp/_git_guard_state"
check "probe keep-awake missing" "missing" "$(boxa::provisioning_probe keep-awake)"
printf 'declined\n' > "$tmp/_keep_awake_state"
check "probe keep-awake declined" "declined" "$(boxa::provisioning_probe keep-awake)"
boxa::run_provisioning fix keep-awake >/dev/null
check "fix keep-awake reuses enable" "keep-awake" "${BOXA_PROVISIONING_REPAIRED[*]}"
check "fix keep-awake reaches ok" "ok" "$(boxa::provisioning_probe keep-awake)"
check "fix keep-awake keeps the autostart mode" "enable --autostart recorded" \
    "$(cat "$tmp/_keep_awake_enable")"
rm -f "$tmp/_keep_awake_state" "$tmp/_keep_awake_enable"
export BOXA_PROVISIONING_HOLD_KEEP_AWAKE=true
check "held keep-awake says so" "yes" \
    "$([[ "$(boxa::run_provisioning fix keep-awake)" == *'keep-awake: skipped in this run'* ]] \
        && printf yes || printf no)"
boxa::run_provisioning fix keep-awake >/dev/null
check "held keep-awake stays missing" "keep-awake" "${BOXA_PROVISIONING_MISSING[*]}"
check "held keep-awake is not enabled" "no" \
    "$([ -e "$tmp/_keep_awake_enable" ] && printf yes || printf no)"
unset BOXA_PROVISIONING_HOLD_KEEP_AWAKE

# `boxa doctor --fix <TAB>` offers every registry step and the Windows items.
for file in _boxa boxa.bash; do
    offered="$(sed -n '/^        *doctor)/,/;;/p' "$REPO_DIR/completions/$file" | tr -cs 'a-z0-9-' '\n')"
    absent=""
    for id in "${BOXA_PROVISIONING_STEPS[@]%%|*}" windows-dns windows-ca windows-firewall; do
        grep -qx -- "$id" <<< "$offered" || absent+="$id "
    done
    check "$file offers every doctor step" "" "$absent"
done

# Doctor summary keeps elective disable guidance after repairing the step.
doctor_cli_dir="$tmp/doctor-cli"
mkdir -p "$doctor_cli_dir"
cp "$REPO_DIR/docker-run.sh" "$doctor_cli_dir/docker-run.sh"
cp -R "$REPO_DIR/lib" "$doctor_cli_dir/lib"
cat > "$doctor_cli_dir/lib/provisioning.sh" <<'EOF'
#!/usr/bin/env bash
BOXA_PROVISIONING_STEPS=("ssh-gate|scripts/ensure-ssh-gate.sh|B")
boxa::run_provisioning() {
    BOXA_PROVISIONING_REPAIRED=("ssh-gate")
    BOXA_PROVISIONING_OK=()
    BOXA_PROVISIONING_SKIPPED=()
    BOXA_PROVISIONING_PREREQ_MISSING=()
    BOXA_PROVISIONING_MISSING=()
    BOXA_PROVISIONING_DECLINED=()
    BOXA_PROVISIONING_FAILED=()
}
boxa::prereq_remedy() { :; }
EOF
mkdir -p "$tmp/doctor-home/.config/boxa/shared"
unexpected_shared_name="unexpected.conf"
mkdir -p "$doctor_cli_dir/scripts"
cat > "$doctor_cli_dir/scripts/ensure-git-guard.sh" <<'EOF'
#!/usr/bin/env bash
[ "$1" = doctor ] && echo "WARNING: plain git is not guarded"
EOF
chmod +x "$doctor_cli_dir/scripts/ensure-git-guard.sh"
touch "$tmp/doctor-home/.config/boxa/shared/$unexpected_shared_name"
doctor_output="$(HOME="$tmp/doctor-home" \
    bash "$doctor_cli_dir/docker-run.sh" doctor --fix ssh-gate 2>&1)"
check "doctor repaired ssh-gate includes disable hint" \
    "yes" \
    "$([[ "$doctor_output" == *'  - ssh-gate    (disable: boxa ssh off --global)'* ]] \
        && printf yes || printf no)"
check "doctor shows what the Git guard reports" "yes" \
    "$([[ "$doctor_output" == *'WARNING: plain git is not guarded'* ]] \
        && printf yes || printf no)"
check "doctor warns about a file outside the shared-config manifest" \
    "yes" \
    "$([[ "$doctor_output" == *'WARNING: Unexpected files in ~/.config/boxa/shared/'* ]] \
        && [[ "$doctor_output" == *"  - $unexpected_shared_name"* ]] \
        && printf yes || printf no)"
rm -f "$tmp/doctor-home/.config/boxa/shared/$unexpected_shared_name"

# Doctor reports a missing required host binary as an actionable prerequisite
# and exits non-zero, without attempting to repair it.
cat > "$doctor_cli_dir/lib/provisioning.sh" <<'EOF'
#!/usr/bin/env bash
BOXA_PROVISIONING_STEPS=("host-binaries|-|C")
boxa::run_provisioning() {
    BOXA_PROVISIONING_REPAIRED=()
    BOXA_PROVISIONING_OK=()
    BOXA_PROVISIONING_SKIPPED=()
    BOXA_PROVISIONING_PREREQ_MISSING=("host-binaries")
    BOXA_PROVISIONING_MISSING=()
    BOXA_PROVISIONING_DECLINED=()
    BOXA_PROVISIONING_FAILED=()
}
boxa::prereq_remedy() {
    printf 'Install missing host binary jq via your package manager (e.g. apt install jq / brew install jq).'
}
EOF
doctor_output="$(HOME="$tmp/doctor-home" \
    bash "$doctor_cli_dir/docker-run.sh" doctor 2>&1)"
doctor_rc=$?
check "doctor missing jq exits nonzero" "1" "$doctor_rc"
check "doctor missing jq reports host-binaries" \
    "yes" \
    "$([[ "$doctor_output" == *'  - host-binaries'* ]] && printf yes || printf no)"
check "doctor missing jq prints actionable remedy" \
    "yes" \
    "$([[ "$doctor_output" == *'Install missing host binary jq via your package manager (e.g. apt install jq / brew install jq).'* ]] \
        && printf yes || printf no)"

# Stub the MCP Python core so the mcp-onboarding probe is DETERMINISTIC,
# independent of any ambient `mcp` package in site-packages: shouldOffer=true
# (missing) until a marker file appears, then profileExists=true (ok). The
# probe runs `host_python::mcp "$BOXA_DIR/scripts" onboarding-status`, which puts
# that directory first, so this stub shadows any real install; BOXA_DIR is
# exported, so the subprocess sees the marker path.
mkdir -p "$tmp/scripts/mcp"
: > "$tmp/scripts/mcp/__init__.py"
cat > "$tmp/scripts/mcp/cli.py" <<'PYEOF'
import os
def main(argv):
    if argv != ["onboarding-status"]:
        return
    d = os.environ.get("BOXA_DIR", "")
    if os.path.exists(os.path.join(d, "_mcp_done")):
        print('{ "shouldOffer": false, "profileExists": true, "seen": false }')
    elif os.path.exists(os.path.join(d, "_mcp_declined")):
        print('{ "shouldOffer": false, "profileExists": false, "seen": true }')
    else:
        print('{ "shouldOffer": true, "profileExists": false, "seen": false }')
PYEOF

# Bare fix preserves a declined elective. Keep every other elective already OK
# so this pass proves ssh-gate is classified as declined and left untouched.
TEST_HTTPS_STATE=active
printf 'x\n' > "$HOME/.config/boxa/claude-token"
printf 'ok\n' > "$tmp/_keep_awake_state"
printf 'ok\n' > "$tmp/_agent_identity_state"
printf 'declined\n' > "$tmp/_ssh_gate_state"
touch "$tmp/_mcp_done"
boxa::run_provisioning fix >/dev/null
check "bare fix preserves declined ssh-gate" "declined" "$(boxa::provisioning_probe ssh-gate)"
check "bare fix preserves declined ssh-gate and opt-in steps" "ssh-gate git-guard t3-lab t3-web" "${BOXA_PROVISIONING_DECLINED[*]}"

# A never-decided elective is still repaired by bare fix.
rm "$tmp/_ssh_gate_state"
boxa::run_provisioning fix >/dev/null
check "bare fix repairs missing ssh-gate" "ssh-gate" "${BOXA_PROVISIONING_REPAIRED[*]}"
check "bare fix missing ssh-gate reaches ok" "ok" "$(boxa::provisioning_probe ssh-gate)"
rm -f "$HOME/.config/boxa/claude-token" "$tmp/_keep_awake_state" \
    "$tmp/_agent_identity_state" "$tmp/_ssh_gate_state" "$tmp/_mcp_done"

# report-electives: no mutation, classifies all six as missing in this fixture
# (keep-awake unset; https unset; no token; MCP shouldOffer -> missing).
# shellcheck disable=SC2034  # read by the sourced https.sh stub via subshell
TEST_HTTPS_STATE=""
rm -f "$tmp/_ssh_gate_state"
boxa::run_provisioning report-electives >/dev/null
check "report missing count" "6" "${#BOXA_PROVISIONING_MISSING[@]}"

# fix re-probes after the action (P2): an action that runs but does NOT resolve
# the elective is reported as still-missing, never faked as repaired.
cat > "$tmp/scripts/ensure-mcp-onboarding.sh" <<'EOF'
#!/usr/bin/env bash
touch "$BOXA_DIR/_mcp_ran"   # runs, but does not change onboarding state
EOF
chmod +x "$tmp/scripts/ensure-mcp-onboarding.sh"
rm -f "$tmp/_mcp_done"
boxa::run_provisioning fix mcp-onboarding >/dev/null
case " ${BOXA_PROVISIONING_MISSING[*]} " in
    *" mcp-onboarding "*) check "fix unresolved -> missing" "0" "0" ;;
    *)                    check "fix unresolved -> missing" "0" "1" ;;
esac
check "fix unresolved not repaired" "" "${BOXA_PROVISIONING_REPAIRED[*]}"
if [ -f "$tmp/_mcp_ran" ]; then _r=0; else _r=1; fi
check "fix ran elective" "0" "$_r"

# An action that DOES resolve the elective (stub flips the probe) -> repaired.
cat > "$tmp/scripts/ensure-mcp-onboarding.sh" <<'EOF'
#!/usr/bin/env bash
touch "$BOXA_DIR/_mcp_done"   # flips the stub probe to provisioned
EOF
chmod +x "$tmp/scripts/ensure-mcp-onboarding.sh"
boxa::run_provisioning fix mcp-onboarding >/dev/null
check "fix resolved -> repaired" "mcp-onboarding" "${BOXA_PROVISIONING_REPAIRED[*]}"

# An action whose post-state is declined (user dismissed) -> DECLINED, never
# faked as repaired (Codex round 4).
rm -f "$tmp/_mcp_done"
cat > "$tmp/scripts/ensure-mcp-onboarding.sh" <<'EOF'
#!/usr/bin/env bash
touch "$BOXA_DIR/_mcp_declined"
EOF
chmod +x "$tmp/scripts/ensure-mcp-onboarding.sh"
boxa::run_provisioning fix mcp-onboarding >/dev/null
case " ${BOXA_PROVISIONING_DECLINED[*]} " in
    *" mcp-onboarding "*) check "fix declined -> declined" "0" "0" ;;
    *)                    check "fix declined -> declined" "0" "1" ;;
esac
check "fix declined not repaired" "" "${BOXA_PROVISIONING_REPAIRED[*]}"
rm -f "$tmp/_mcp_declined"

# --- Category-C prerequisites (issue 05) -------------------------------------
# boxa-symlink is fully controllable via BOXA_SYMLINK_PATH (exported so the
# sourced check function reads it; export also keeps shellcheck happy). It must
# be a symlink resolving to THIS checkout's docker-run.sh and be executable.
printf '#!/usr/bin/env bash\n' > "$tmp/docker-run.sh"; chmod +x "$tmp/docker-run.sh"
export BOXA_SYMLINK_PATH="$tmp/no-such-boxa"
check "prereq symlink missing" "missing" "$(boxa::prereq_state boxa-symlink)"
ln -s "$tmp/docker-run.sh" "$tmp/boxa-link"
export BOXA_SYMLINK_PATH="$tmp/boxa-link"
check "prereq symlink ok" "ok" "$(boxa::prereq_state boxa-symlink)"
# a plain file (not a symlink to docker-run.sh) is rejected
: > "$tmp/plain-boxa"
export BOXA_SYMLINK_PATH="$tmp/plain-boxa"
check "prereq symlink rejects non-link" "missing" "$(boxa::prereq_state boxa-symlink)"
# remedy is a non-empty instruction
if [ -n "$(boxa::prereq_remedy docker)" ]; then _r=0; else _r=1; fi
check "prereq remedy nonempty" "0" "$_r"
# The grouped host-binaries prerequisite currently requires jq. Control PATH so
# the check is deterministic regardless of the developer host.
host_binary_path="$tmp/host-binaries"
mkdir -p "$host_binary_path"
printf '#!/usr/bin/env bash\n' > "$host_binary_path/jq"
chmod +x "$host_binary_path/jq"
check "prereq host binaries ok" "ok" \
    "$(PATH="$host_binary_path" boxa::prereq_state host-binaries)"
check "prereq host binaries missing jq" "missing" \
    "$(PATH="$tmp/no-host-binaries" boxa::prereq_state host-binaries)"
check "prereq host binaries remedy names jq" \
    "Install missing host binary jq via your package manager (e.g. apt install jq / brew install jq)." \
    "$(boxa::prereq_remedy host-binaries)"
# Go is a diagnose-only prerequisite while keep-awake still needs its binary.
touch "$tmp/_go_missing"
check "prereq Go missing" "missing" "$(boxa::prereq_state go)"
check "prereq Go exact remedy" "Run: install-go-for-test" "$(boxa::prereq_remedy go)"
rm -f "$tmp/_go_missing"
# default mode diagnoses a forced-missing prerequisite WITHOUT mutating it
export BOXA_SYMLINK_PATH="$tmp/no-such-boxa"
boxa::run_provisioning default >/dev/null 2>&1
case " ${BOXA_PROVISIONING_PREREQ_MISSING[*]} " in
    *" boxa-symlink "*) check "default diagnoses prereq" "0" "0" ;;
    *)                    check "default diagnoses prereq" "0" "1" ;;
esac
check "prereq not mutated" "ok" "$([ ! -e "$tmp/no-such-boxa" ] && echo ok || echo created)"
# `--fix` never repairs a category-C prerequisite, even when named explicitly
boxa::run_provisioning fix boxa-symlink >/dev/null 2>&1
case " ${BOXA_PROVISIONING_PREREQ_MISSING[*]} " in
    *" boxa-symlink "*) check "fix leaves prereq diagnose-only" "0" "0" ;;
    *)                    check "fix leaves prereq diagnose-only" "0" "1" ;;
esac

# --- zsh completion from a checkout made under umask 077 ----------------------
# The root-owned copy must stay readable for the user's zsh. The sudo stub
# opens the read-only fpath dir only for its command, as root could write there.
comp="$tmp/comp"
mkdir -p "$comp/boxa/scripts" "$comp/boxa/completions" "$comp/bin" "$comp/fpath" "$comp/home"
cp "$REPO_DIR/scripts/ensure-completions.sh" "$comp/boxa/scripts/"
cp "$REPO_DIR/completions/_boxa" "$comp/boxa/completions/"
chmod 600 "$comp/boxa/completions/_boxa"
printf '#!/bin/sh\necho "%s"\n' "$comp/fpath" > "$comp/bin/zsh"
cat > "$comp/bin/sudo" <<EOF
#!/bin/sh
shift
chmod 755 "$comp/fpath"
"\$@"; rc=\$?
chmod 555 "$comp/fpath"
exit \$rc
EOF
chmod +x "$comp/bin/zsh" "$comp/bin/sudo"
chmod 555 "$comp/fpath"
completion_out="$(umask 077; env -u BOXA_DIR HOME="$comp/home" SHELL=/bin/zsh \
    PATH="$comp/bin:$PATH" bash "$comp/boxa/scripts/ensure-completions.sh" 2>&1)"
check "completion installed via sudo" \
    "Installed zsh completion in $comp/fpath (via sudo)" "$completion_out"
check "completion readable despite umask 077" "-rw-r--r--" \
    "$(find "$comp/fpath/_boxa" -exec ls -l {} \; | cut -c1-10)"
chmod 755 "$comp/fpath"

# --- Summary -----------------------------------------------------------------
printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
