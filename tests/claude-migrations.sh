#!/usr/bin/env bash
set -euo pipefail

# Migrations of the seeded Claude config (scripts/setup-claude.sh): retirement
# of hooks boxa used to seed but no longer ships. The agent-awake hook
# migrations live in tests/keep-awake.sh with the rest of that feature. Below:
# what a whole run of the script does when a move of a migration fails.

BOXA_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMPROOT="$(mktemp -d)"
trap 'rm -rf "$TMPROOT"' EXIT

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

file_exists() {
    [ -e "$1" ] && printf true || printf false
}

claude_defaults="$BOXA_DIR/config/claude"
claude_target="$TMPROOT/claude-target"
mkdir -p "$claude_target/hooks"

# Managed defaults ship neither the notify hooks nor the interaction hook
# (notifications are user-brought, ADR 0025).
assert_eq "managed defaults ship no notify hook wiring" 0 \
    "$(jq '[.hooks[][]?.hooks[]? | select(.command | test("(success_notify|question_notify|check_error)"))] | length' \
        "$claude_defaults/settings.json")"
assert_eq "managed defaults ship no notify hook files" 0 \
    "$(find "$claude_defaults/hooks" \
        \( -name 'success_notify.sh' -o -name 'question_notify.sh' -o -name 'check_error.sh' \) | wc -l)"
assert_eq "managed defaults ship no interaction hook" 0 \
    "$(jq '[.hooks[][]?.hooks[]? | select(.command | endswith("/interaction_notify.sh"))] | length' \
        "$claude_defaults/settings.json")"

# The retired Interaction hook is unwired and deleted only while the file is
# still byte-for-byte the copy boxa shipped; a customized copy is the user's
# and keeps both its file and its wiring.
run_interaction_retirement() {
    BOXA_CLAUDE_DEFAULTS="$claude_defaults" BOXA_CLAUDE_TARGET="$claude_target" \
        bash -c 'source "$1"; migrate_remove_interaction_notify' \
        _ "$BOXA_DIR/scripts/setup-claude.sh"
}
retired_hook="$claude_target/hooks/interaction_notify.sh"
cp "$BOXA_DIR/tests/fixtures/claude-hooks/interaction_notify_shipped.sh" "$retired_hook"
cat > "$claude_target/settings.json" <<'EOF'
{
  "hooks": {
    "UserPromptSubmit": [
      {"hooks": [{"type": "command", "command": "/home/node/.claude/hooks/interaction_notify.sh"}]},
      {"hooks": [{"type": "command", "command": "~/.claude/hooks/agent-awake.sh busy"}]}
    ]
  }
}
EOF
run_interaction_retirement
assert_eq "interaction retirement deletes the shipped copy" false \
    "$(file_exists "$retired_hook")"
assert_eq "interaction retirement unwires the settings entry" 0 \
    "$(jq '[.hooks[][]?.hooks[]? | select(.command | endswith("/interaction_notify.sh"))] | length' \
        "$claude_target/settings.json")"
assert_eq "interaction retirement keeps the prompt heartbeat" 1 \
    "$(jq '[.hooks.UserPromptSubmit[]?.hooks[]? | select(.command == "~/.claude/hooks/agent-awake.sh busy")] | length' \
        "$claude_target/settings.json")"
run_interaction_retirement
assert_eq "interaction retirement is idempotent" 1 \
    "$(jq '.hooks.UserPromptSubmit | length' "$claude_target/settings.json")"
cp "$BOXA_DIR/tests/fixtures/claude-hooks/interaction_notify_shipped.sh" "$retired_hook"
printf '# my custom tweak\n' >> "$retired_hook"
jq '.hooks.UserPromptSubmit += [{"hooks": [{"type": "command", "command": "~/.claude/hooks/interaction_notify.sh"}]}]' \
    "$claude_target/settings.json" > "$claude_target/settings.json.tmp" \
    && mv "$claude_target/settings.json.tmp" "$claude_target/settings.json"
run_interaction_retirement
assert_eq "customized interaction hook keeps its file" true \
    "$(file_exists "$retired_hook")"
assert_eq "customized interaction hook keeps its wiring" 1 \
    "$(jq '[.hooks[][]?.hooks[]? | select(.command | endswith("/interaction_notify.sh"))] | length' \
        "$claude_target/settings.json")"
rm -f "$retired_hook"
run_interaction_retirement
assert_eq "dangling interaction wiring is removed once the file is gone" 0 \
    "$(jq '[.hooks[][]?.hooks[]? | select(.command | endswith("/interaction_notify.sh"))] | length' \
        "$claude_target/settings.json")"

# The retired notify hooks are unwired and deleted only while the file is
# still byte-for-byte a copy boxa shipped; a customized copy — or a shipped
# copy the user wired up themselves — is the user's and stays untouched.
run_notify_retirement() {
    BOXA_CLAUDE_DEFAULTS="$claude_defaults" BOXA_CLAUDE_TARGET="$claude_target" \
        bash -c 'source "$1"; migrate_retire_notify_hooks' \
        _ "$BOXA_DIR/scripts/setup-claude.sh"
}
cp "$BOXA_DIR/tests/fixtures/claude-hooks/success_notify_ntfy_shipped.sh" \
    "$claude_target/hooks/success_notify.sh"
cp "$BOXA_DIR/tests/fixtures/claude-hooks/question_notify_ntfy_shipped.sh" \
    "$claude_target/hooks/question_notify.sh"
printf '# my custom tweak\n' >> "$claude_target/hooks/question_notify.sh"
cp "$BOXA_DIR/tests/fixtures/claude-hooks/check_error_ntfy_shipped.sh" \
    "$claude_target/hooks/check_error.sh"
cat > "$claude_target/settings.json" <<'EOF'
{
  "hooks": {
    "Stop": [
      {"hooks": [{"type": "command", "command": "/home/node/.claude/hooks/success_notify.sh"}]},
      {"hooks": [{"type": "command", "command": "~/.claude/hooks/agent-awake.sh idle"}]}
    ],
    "Notification": [
      {"hooks": [{"type": "command", "command": "/home/node/.claude/hooks/question_notify.sh"}]}
    ]
  }
}
EOF
run_notify_retirement
assert_eq "notify retirement deletes the shipped success copy" false \
    "$(file_exists "$claude_target/hooks/success_notify.sh")"
assert_eq "notify retirement unwires the success entry, keeps agent-awake" \
    '["~/.claude/hooks/agent-awake.sh idle"]' \
    "$(jq -c '[.hooks.Stop[]?.hooks[]?.command]' "$claude_target/settings.json")"
assert_eq "customized question hook keeps its file" true \
    "$(file_exists "$claude_target/hooks/question_notify.sh")"
assert_eq "customized question hook keeps its wiring" \
    '["/home/node/.claude/hooks/question_notify.sh"]' \
    "$(jq -c '[.hooks.Notification[]?.hooks[]?.command]' "$claude_target/settings.json")"
assert_eq "unwired check_error shipped copy is deleted" false \
    "$(file_exists "$claude_target/hooks/check_error.sh")"
cp "$BOXA_DIR/tests/fixtures/claude-hooks/check_error_ntfy_shipped.sh" \
    "$claude_target/hooks/check_error.sh"
jq '.hooks.PostToolUse = [{"hooks": [{"type": "command", "command": "/home/node/.claude/hooks/check_error.sh"}]}]' \
    "$claude_target/settings.json" > "$claude_target/settings.json.tmp" \
    && mv "$claude_target/settings.json.tmp" "$claude_target/settings.json"
run_notify_retirement
assert_eq "user-wired check_error shipped copy is kept" true \
    "$(file_exists "$claude_target/hooks/check_error.sh")"
# An entry the user extended (matcher/timeout/extra command) is no longer
# the seeded shape — wiring and file both stay.
cp "$BOXA_DIR/tests/fixtures/claude-hooks/success_notify_ntfy_shipped.sh" \
    "$claude_target/hooks/success_notify.sh"
jq '.hooks.Stop += [{"matcher": "custom", "hooks": [{"type": "command", "command": "/home/node/.claude/hooks/success_notify.sh"}]}]' \
    "$claude_target/settings.json" > "$claude_target/settings.json.tmp" \
    && mv "$claude_target/settings.json.tmp" "$claude_target/settings.json"
run_notify_retirement
assert_eq "customized wiring of a shipped copy survives retirement" 1 \
    "$(jq '[.hooks.Stop[]? | select(.matcher? == "custom")] | length' \
        "$claude_target/settings.json")"
assert_eq "its shipped file survives too" true \
    "$(file_exists "$claude_target/hooks/success_notify.sh")"

# A whole start: main runs, only the steps that write outside the Claude config
# are replaced. The mv in front of the PATH fails for the file $MV_FAIL; with
# MV_HALF=1 it first takes the target away, like a copy that stopped half way.
start_dir="$TMPROOT/start"
start_target="$start_dir/claude"
start_notice="$start_dir/notice"
mkdir -p "$start_dir/bin" "$start_target"
real_mv="$(command -v mv)"
cat > "$start_dir/bin/mv" <<EOF
#!/bin/bash
if [ -n "\${MV_FAIL:-}" ] && [ "\${!#}" = "\$MV_FAIL" ]; then
    [ "\${MV_HALF:-}" != 1 ] || rm -f -- "\$MV_FAIL"
    echo "mv: cannot move: No space left on device" >&2
    exit 1
fi
exec "$real_mv" "\$@"
EOF
# The cp fails for the source $CP_FAIL after half of the file, like on a full
# disk. After the copy of $CP_RACE somebody else makes the file $CP_RACE_TO.
real_cp="$(command -v cp)"
cat > "$start_dir/bin/cp" <<EOF
#!/bin/bash
from="\${*: -2:1}"
if [ -n "\${CP_FAIL:-}" ] && [ "\$from" = "\$CP_FAIL" ]; then
    head -c "\$((\$(wc -c < "\$from") / 2))" "\$from" > "\${!#}"
    echo "cp: error writing: No space left on device" >&2
    exit 1
fi
"$real_cp" "\$@" || exit
if [ -n "\${CP_RACE:-}" ] && [ "\$from" = "\$CP_RACE" ]; then
    echo mine > "\$CP_RACE_TO"
fi
EOF
chmod +x "$start_dir/bin/mv" "$start_dir/bin/cp"

# run_start [file whose replacement fails]: sets start_rc, start_steps; the
# output is in $start_dir/out.
run_start() {
    start_rc=0
    : > "$start_dir/steps"
    # shellcheck disable=SC2016
    PATH="$start_dir/bin:$PATH" MV_FAIL="${1:-}" STEPS="$start_dir/steps" \
        BOXA_CLAUDE_DEFAULTS="$claude_defaults" BOXA_CLAUDE_TARGET="$start_target" \
        BOXA_SETUP_NOTICE="$start_notice" \
        BOXA_PROJECT_NAME=demo BOXA_PROJECT_HOST_PATH=/work/demo \
        bash -c '
            source "$1"
            for step in make_workspace_symlink ensure_npm_global_path bootstrap_codex_cli \
                    bootstrap_agent_browser_cli repair_claude_bin repair_codex_bin; do
                eval "$step() { echo $step >> \"\$STEPS\"; }"
            done
            main' _ "$BOXA_DIR/scripts/setup-claude.sh" \
        > "$start_dir/out" 2>&1 < /dev/null || start_rc=$?
    start_steps="$(wc -l < "$start_dir/steps" | tr -d ' ')"
}
staging_files() {
    find "$start_target" -name '*.json.*' ! -name '*.lock' -o -name 'agent-awake.sh.*' \
        -o -name '.boxa-seed.*'
}
tree_digest() {
    (cd "$start_target" && find . -type f -exec sha256sum {} + | LC_ALL=C sort -k2)
}

run_start
assert_eq "first start ends with 0" 0 "$start_rc"
assert_eq "first start seeds" 1 "$(grep -c 'config seeded' "$start_dir/out")"
assert_eq "first start runs every later step" 6 "$start_steps"
first_digest="$(tree_digest)"
run_start
assert_eq "second start ends with 0" 0 "$start_rc"
assert_eq "second start says only that the config is OK" "Claude Code config OK" \
    "$(< "$start_dir/out")"
assert_eq "second start changes nothing" "$first_digest" "$(tree_digest)"
assert_eq "a good start leaves no notice" false "$(file_exists "$start_notice")"

settings="$start_target/settings.json"
edit_settings() {
    jq "$@" "$settings" > "$start_dir/edited.json"
    cat "$start_dir/edited.json" > "$settings"
}
wire_shipped() {    # <name> <event> <fixture>
    cp "$BOXA_DIR/tests/fixtures/claude-hooks/$3" "$start_target/hooks/$1"
    # shellcheck disable=SC2016
    edit_settings --arg ev "$2" --arg cmd "/home/node/.claude/hooks/$1" \
        '.hooks[$ev] = ((.hooks[$ev] // []) + [{hooks: [{type: "command", command: $cmd}]}])'
}

# assert_failed_move <label> <file> <check>: the prepared migration fails at
# the move of <file>, keeps it, says so, and the next start completes it.
assert_failed_move() {
    local label="$1" file="$2" check="$3" before after
    before="$(sha256sum < "$file")"
    assert_eq "$label: is pending" false "$("$check")"
    run_start "$file"
    after="$(sha256sum < "$file")"
    assert_eq "$label: failed move ends with 75" 75 "$start_rc"
    assert_eq "$label: original is unchanged" "$before" "$after"
    assert_eq "$label: says what failed and where the data is" 1 \
        "$(grep 'boxa: ERROR: ' "$start_dir/out" | grep -F "$file" | grep -c 'The next start tries again')"
    assert_eq "$label: notice for docker logs has the same line" \
        "$(sed -n 's/^boxa: ERROR: //p' "$start_dir/out")" "$(cat "$start_notice" 2>/dev/null)"
    assert_eq "$label: does not say OK" 0 "$(grep -c 'config OK' "$start_dir/out")"
    assert_eq "$label: later steps still run" 6 "$start_steps"
    assert_eq "$label: no staging file stays" "" "$(staging_files)"
    rm -f "$start_notice"
    run_start
    assert_eq "$label: next start ends with 0" 0 "$start_rc"
    assert_eq "$label: next start completes it" true "$("$check")"
}

# Checks are called by name from assert_failed_move.
# shellcheck disable=SC2317,SC2329
{
approval_retired() { jq 'has("enableAllProjectMcpServers") | not' "$settings"; }
awake_wired() { jq '[.hooks.PreToolUse[]?.hooks[]?.command] | any(endswith("agent-awake.sh busy"))' "$settings"; }
awake_current() { cmp -s "$claude_defaults/hooks/agent-awake.sh" "$start_target/hooks/agent-awake.sh" && echo true || echo false; }
project_trusted() { jq '.projects["/work/demo"].hasTrustDialogAccepted == true' "$start_target/.claude.json"; }
retired() {
    if [ -e "$start_target/hooks/$1" ] || grep -qF "$1" "$settings"; then echo false; else echo true; fi
}
interaction_retired() { retired interaction_notify.sh; }
success_retired() { retired success_notify.sh; }
question_retired() { retired question_notify.sh; }
}

edit_settings '.enableAllProjectMcpServers = true | .mine = "keep"'
rm -f "$start_target/.boxa-migrations/enable-all-project-mcp-servers"
assert_failed_move "project MCP approval" "$settings" approval_retired
edit_settings 'del(.hooks.PreToolUse)'
assert_failed_move "keep-awake wiring" "$settings" awake_wired
printf '# older\n' >> "$start_target/hooks/agent-awake.sh"
assert_failed_move "keep-awake hook file" "$start_target/hooks/agent-awake.sh" awake_current
wire_shipped interaction_notify.sh UserPromptSubmit interaction_notify_shipped.sh
assert_failed_move "interaction hook" "$settings" interaction_retired
wire_shipped success_notify.sh Stop success_notify_ntfy_shipped.sh
assert_failed_move "success hook" "$settings" success_retired
wire_shipped question_notify.sh Notification question_notify_ntfy_shipped.sh
assert_failed_move "question hook" "$settings" question_retired
printf '{"projects": {"/other": {"mine": 1}}}\n' > "$start_target/.claude.json"
assert_failed_move "Project trust" "$start_target/.claude.json" project_trusted
assert_eq "user data outlives all failures" '["keep",1]' \
    "$(jq -c --slurpfile c "$start_target/.claude.json" '[.mine, $c[0].projects["/other"].mine]' "$settings")"

# The move took the old file away and did not finish: the copy stays, is named.
edit_settings 'del(.hooks.PreToolUse)'
before="$(< "$settings")"
MV_HALF=1 run_start "$settings"
kept="$(sed -n 's/^boxa: ERROR: .* its earlier content is in \(.*\)\. Compare.*/\1/p' "$start_dir/out" | head -n 1)"
assert_eq "half-done move ends with 75" 75 "$start_rc"
assert_eq "half-done move keeps the earlier content and names the file" "$before" \
    "$(cat "${kept:-/nonexistent}" 2>/dev/null)"

# A first start whose copy or move of a default file fails: nothing of the file
# is there, the failure is said, and the next start copies it.
default_files=(settings.json statusline-info.sh hooks/agent-awake.sh hooks/other.sh)
seed_defaults_dir="$start_dir/defaults"
cp -R "$claude_defaults" "$seed_defaults_dir"
printf '#!/bin/sh\necho a second default hook\n' > "$seed_defaults_dir/hooks/other.sh"
chmod 755 "$seed_defaults_dir/hooks/other.sh"
claude_defaults="$seed_defaults_dir"
new_home() {
    start_target="$start_dir/seed"
    rm -rf "$start_target" "$start_notice"
    mkdir -p "$start_target/hooks"
}
assert_error_said() {    # <label> <file>
    assert_eq "$1: ends with 75" 75 "$start_rc"
    assert_eq "$1: says once what failed" 1 \
        "$(grep 'boxa: ERROR: ' "$start_dir/out" | grep -F "$2" | grep -c 'The next start tries again')"
    assert_eq "$1: notice for docker logs has the same line" \
        "$(sed -n 's/^boxa: ERROR: //p' "$start_dir/out")" "$(cat "$start_notice" 2>/dev/null)"
    assert_eq "$1: later steps still run" 6 "$start_steps"
    assert_eq "$1: no staging file stays" "" "$(staging_files)"
}
for file in "${default_files[@]}"; do
    for step in copy move; do
        label="first start, failed $step of $file"
        new_home
        if [ "$step" = copy ]; then
            CP_FAIL="$claude_defaults/$file" run_start
        else
            run_start "$start_target/$file"
        fi
        assert_error_said "$label" "$start_target/$file"
        assert_eq "$label: nothing is at the target" false "$(file_exists "$start_target/$file")"
        for other in "${default_files[@]}"; do
            [ "$other" != "$file" ] || continue
            assert_eq "$label: $other is there" true "$(file_exists "$start_target/$other")"
        done
        run_start
        assert_eq "$label: next start ends with 0" 0 "$start_rc"
        assert_eq "$label: next start copies it" "$(sha256sum < "$claude_defaults/$file")" \
            "$(sha256sum < "$start_target/$file")"
    done
done
new_home
rmdir "$start_target/hooks"
: > "$start_target/hooks"
run_start
assert_eq "no hooks directory: ends with 75" 75 "$start_rc"
assert_eq "no hooks directory: is said" 1 "$(grep -c 'ERROR: The directory .*/hooks could not' "$start_dir/out")"
assert_eq "no hooks directory: later steps still run" 6 "$start_steps"

# Mode and owner are those of a plain copy.
for mask in 022 077; do
    new_home
    old_mask="$(umask)"
    umask "$mask"
    run_start
    for file in "${default_files[@]}"; do
        rm -f "$start_dir/plain"
        cp "$claude_defaults/$file" "$start_dir/plain"
        assert_eq "umask $mask: mode and owner of $file" "$(stat -c '%a %u %g' "$start_dir/plain")" \
            "$(stat -c '%a %u %g' "$start_target/$file")"
    done
    umask "$old_mask"
done

# What the user has is not touched: an empty file, a link, a dangling link, and
# a file that comes up while the default is copied.
for file in "${default_files[@]}"; do
    new_home
    : > "$start_target/$file"
    run_start
    assert_eq "empty $file stays, start ends with 0" "0 0" "$start_rc $(wc -c < "$start_target/$file" | tr -d ' ')"
    new_home
    cp "$claude_defaults/$file" "$start_dir/own"
    [ "$file" = settings.json ] || echo mine > "$start_dir/own"
    before="$(sha256sum < "$start_dir/own")"
    ln -s "$start_dir/own" "$start_target/$file"
    run_start
    assert_eq "link $file stays, start ends with 0" "0 $start_dir/own" "$start_rc $(readlink "$start_target/$file")"
    assert_eq "link $file: its file is unchanged" "$before" "$(sha256sum < "$start_dir/own")"
    new_home
    ln -s "$start_dir/gone" "$start_target/$file"
    run_start
    assert_eq "dangling link $file stays, start ends with 0" "0 $start_dir/gone" \
        "$start_rc $(readlink "$start_target/$file")"
    assert_eq "dangling link $file: nothing is written through it" false "$(file_exists "$start_dir/gone")"
    [ "$file" != settings.json ] || continue    # "mine" is no JSON for the migrations
    new_home
    CP_RACE="$claude_defaults/$file" CP_RACE_TO="$start_target/$file" run_start
    assert_eq "$file made meanwhile stays, start ends with 0" "0 mine" "$start_rc $(cat "$start_target/$file")"
    assert_eq "$file made meanwhile: no staging file stays" "" "$(staging_files)"
done

# The Project trust starts a missing or corrupt .claude.json from {}: not before
# the whole new file is ready.
for content in missing '{"projects": {"/other"' ''; do
    label="Project trust, .claude.json '$content'"
    new_home
    [ "$content" = missing ] || printf '%s' "$content" > "$start_target/.claude.json"
    run_start "$start_target/.claude.json"
    assert_error_said "$label" "$start_target/.claude.json is unchanged"
    assert_eq "$label: failure leaves it as it was" "$content" \
        "$(cat "$start_target/.claude.json" 2>/dev/null || printf missing)"
    run_start
    assert_eq "$label: next start ends with 0" 0 "$start_rc"
    assert_eq "$label: next start completes it" true "$(project_trusted)"
    assert_eq "$label: only the user can read it" 600 "$(stat -c %a "$start_target/.claude.json")"
done

# The launcher: 75 does not stop the start, every other failure still does.
mkdir -p "$start_dir/launch"
launch_lines="$(sed -n "s/^ *'\(.*setup-claude\.sh.*\)'\$/\1/p" "$BOXA_DIR/docker-run.sh")"
assert_eq "both launcher calls run the same setup" "2 1" \
    "$(wc -l <<< "$launch_lines" | tr -d ' ') $(sort -u <<< "$launch_lines" | wc -l | tr -d ' ')"
launch_line="$(head -n 1 <<< "$launch_lines")"
for case in "0 0 0" "0 75 0" "0 1 1" "75 0 75"; do
    read -r docker_rc claude_rc want <<< "$case"
    printf '#!/bin/sh\nexit %s\n' "$docker_rc" > "$start_dir/launch/start-rootless-docker.sh"
    printf '#!/bin/sh\nexit 0\n' > "$start_dir/launch/setup-chezmoi.sh"
    printf '#!/bin/sh\nexit %s\n' "$claude_rc" > "$start_dir/launch/setup-claude.sh"
    chmod +x "$start_dir/launch/"*.sh
    rc=0
    bash -c "${launch_line//\/usr\/local\/bin/$start_dir/launch}" || rc=$?
    assert_eq "launcher with docker setup $docker_rc, Claude setup $claude_rc" "$want" "$rc"
done

# PID 1 copies the notice to its stderr, which is `docker logs`.
relay="$(sed -n '/^relay_setup_notice() {$/,/^}$/p' "$BOXA_DIR/scripts/boxa-entrypoint.sh")"
run_relay() { bash -c "set -euo pipefail; $relay"$'\nrelay_setup_notice "$1"; echo alive' _ "$start_notice" 2>&1; }
printf 'first \033[31mred\nsecond' > "$start_notice"
assert_eq "PID 1 logs each line, without control characters" \
    $'boxa: ERROR: Claude setup: first [31mred\nboxa: ERROR: Claude setup: second\nalive' "$(run_relay)"
assert_eq "PID 1 logs a notice once" alive "$(run_relay)"

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count"
    exit 1
fi

printf '\nAll claude-migrations tests passed.\n'
