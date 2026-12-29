#!/bin/bash
# Plain-bash integration assertions for `boxa remove` Project-state cleanup.
# Usage: bash tests/remove.sh
# The picker of `boxa remove` without a name needs a terminal, see
# tests/test_remove_pty.py.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
_TMPROOT="$(mktemp -d)"
trap 'rm -rf "$_TMPROOT"' EXIT

TEST_BOXA_DIR="$_TMPROOT/boxa"
TEST_HOME="$_TMPROOT/home"
TEST_CONFIG="$TEST_HOME/.config/boxa"
mkdir -p "$TEST_BOXA_DIR" "$_TMPROOT/bin" "$TEST_CONFIG"
TEST_ARCHIVE="$_TMPROOT/agent-browser"
sed "s|local archive_dir=\"/var/log/boxa/agent-browser\"|local archive_dir=\"$TEST_ARCHIVE\"|" \
    "$SCRIPT_DIR/../docker-run.sh" > "$TEST_BOXA_DIR/docker-run.sh"
cp -R "$SCRIPT_DIR/../lib" "$TEST_BOXA_DIR/lib"
cp -R "$SCRIPT_DIR/../config" "$TEST_BOXA_DIR/config"

cat > "$_TMPROOT/bin/docker" <<'STUB'
#!/bin/bash
case "${1:-}" in
    volume)
        case "${2:-}" in
            ls) [ ! -f "$BOXA_REMOVE_TEST_VOLUMES" ] || cat "$BOXA_REMOVE_TEST_VOLUMES" ;;
            inspect)
                grep -qxF -- "${3:-}" "$BOXA_REMOVE_TEST_VOLUMES" 2>/dev/null
                ;;
            rm)
                volume="${3:-}"
                printf 'volume %s\n' "$volume" >> "$BOXA_REMOVE_TEST_ORDER"
                # A Container that still exists holds its volumes.
                while read -r name _; do
                    [[ "$volume" != "$name"-* ]] || held=true
                done < "$BOXA_REMOVE_TEST_CONTAINERS"
                if [ "${held:-}" = true ] \
                        || [ "$volume" = "${BOXA_REMOVE_TEST_HELD_VOLUME:-}" ]; then
                    echo "Error response from daemon: remove $volume: volume is in use - [c0ffee]" >&2
                    exit 1
                fi
                printf '%s\n' "$volume" >> "$BOXA_REMOVE_TEST_REMOVED_VOLUMES"
                grep -vxF -- "$volume" "$BOXA_REMOVE_TEST_VOLUMES" \
                    > "$BOXA_REMOVE_TEST_VOLUMES.tmp" || true
                mv "$BOXA_REMOVE_TEST_VOLUMES.tmp" "$BOXA_REMOVE_TEST_VOLUMES"
                ;;
        esac
        ;;
    ps)
        if [ -n "${BOXA_REMOVE_TEST_DOCKER_DOWN:-}" ]; then
            echo "Cannot connect to the Docker daemon" >&2
            exit 1
        fi
        # Lines of "name state". Without -a Docker leaves out the stopped ones.
        while read -r name state; do
            [[ " $* " == *" name=^$name$ "* ]] || continue
            case "$state" in
                exited|created) [[ " $* " == *" -a "* ]] || continue ;;
            esac
            printf '%s\n' "$name"
        done < "$BOXA_REMOVE_TEST_CONTAINERS"
        ;;
    rm)
        printf '%s\n' "$*" >> "$BOXA_REMOVE_TEST_ORDER"
        case "${BOXA_REMOVE_TEST_RM:-}" in
            starts)
                echo "$2 running" > "$BOXA_REMOVE_TEST_CONTAINERS"
                echo "Error response from daemon: cannot remove container \"$2\": container is running: stop the container before removing or force remove" >&2
                exit 1
                ;;
            fails)
                echo "Error response from daemon: driver failed to remove root filesystem" >&2
                exit 1
                ;;
            gone) : > "$BOXA_REMOVE_TEST_CONTAINERS"; exit 1 ;;
        esac
        grep -v -- "^$2 " "$BOXA_REMOVE_TEST_CONTAINERS" \
            > "$BOXA_REMOVE_TEST_CONTAINERS.tmp" || true
        mv "$BOXA_REMOVE_TEST_CONTAINERS.tmp" "$BOXA_REMOVE_TEST_CONTAINERS"
        ;;
esac
STUB

# Runs what boxa-agent would run, as the caller, and only when it is told never
# to ask for a password. A real `find` of another user prints its result and then
# fails when it may not enter the directory it started in.
cat > "$_TMPROOT/bin/sudo" <<'STUB'
#!/bin/bash
[ "$1 $2 $3" = "-n -u boxa-agent" ] || { echo "sudo would ask" >&2; exit 1; }
shift 3
"$@" || exit
if [ "$1" = find ] && [ -n "$(find . -prune ! -perm -001)" ]; then
    echo "find: Failed to restore initial working directory: $PWD: Permission denied" >&2
    exit 1
fi
STUB

cat > "$_TMPROOT/bin/flock" <<'STUB'
#!/bin/bash
if [ -d "$BOXA_REMOVE_TEST_FORGE_LOCK" ] \
        && [ -d "$BOXA_REMOVE_TEST_SSH_LOCK" ]; then
    printf 'held\n' >> "$BOXA_REMOVE_TEST_PROJECT_LOCK_ORDER"
else
    printf 'released\n' >> "$BOXA_REMOVE_TEST_PROJECT_LOCK_ORDER"
fi
if [ -n "${BOXA_REMOVE_TEST_REGISTER_ON_LOCK:-}" ]; then
    jq -n --arg path "$BOXA_REMOVE_TEST_REGISTER_ON_LOCK" \
        '{version: 1, projects: {
            ($path): {name: "registered-under-lock", lastSeen: "now"}
        }}' > "$BOXA_REMOVE_TEST_PROJECTS"
fi
STUB
chmod +x "$TEST_BOXA_DIR/docker-run.sh" "$_TMPROOT/bin/docker" \
    "$_TMPROOT/bin/flock" "$_TMPROOT/bin/sudo"

export BOXA_REMOVE_TEST_VOLUMES="$_TMPROOT/volumes"
export BOXA_REMOVE_TEST_REMOVED_VOLUMES="$_TMPROOT/removed-volumes"
export BOXA_REMOVE_TEST_CONTAINERS="$_TMPROOT/containers"
export BOXA_REMOVE_TEST_ORDER="$_TMPROOT/order"
export BOXA_REMOVE_TEST_FORGE_LOCK="$TEST_CONFIG/forge.conf.lock"
export BOXA_REMOVE_TEST_SSH_LOCK="$TEST_CONFIG/ssh-key-registry.lock"
export BOXA_REMOVE_TEST_PROJECT_LOCK_ORDER="$_TMPROOT/project-lock-order"
export BOXA_REMOVE_TEST_PROJECTS="$TEST_CONFIG/projects.json"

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

assert_file_eq() {
    local label="$1" expected="$2" actual="$3"
    if cmp -s "$expected" "$actual"; then
        printf 'PASS  %s\n' "$label"
    else
        printf 'FAIL  %s\n' "$label"
        fail_count=$((fail_count + 1))
    fi
}

run_boxa() {
    HOME="$TEST_HOME" XDG_CONFIG_HOME="$TEST_HOME/.config" \
        PATH="$_TMPROOT/bin:$PATH" BOXA_PICKER_FZF=0 \
        bash "$TEST_BOXA_DIR/docker-run.sh" "$@"
}

reset_stores() {
    rm -rf "$TEST_CONFIG"
    mkdir -p "$TEST_CONFIG"
    : > "$BOXA_REMOVE_TEST_VOLUMES"
    : > "$BOXA_REMOVE_TEST_REMOVED_VOLUMES"
    : > "$BOXA_REMOVE_TEST_PROJECT_LOCK_ORDER"
    : > "$BOXA_REMOVE_TEST_CONTAINERS"
    : > "$BOXA_REMOVE_TEST_ORDER"
    unset BOXA_REMOVE_TEST_RM BOXA_REMOVE_TEST_HELD_VOLUME
    unset BOXA_REMOVE_TEST_DOCKER_DOWN
    unset BOXA_REMOVE_TEST_REGISTER_ON_LOCK
}

write_projects() {
    local body="$1"
    printf '{"version":1,"projects":%s}\n' "$body" \
        > "$TEST_CONFIG/projects.json"
}

# Config-only removal purges all four stores while preserving unrelated bytes.
reset_stores
target=/work/remove-me
other=/work/keep-me
write_projects '{"/work/remove-me":{"name":"remove-me","lastSeen":"now"},"/work/keep-me":{"name":"keep-me","lastSeen":"then"}}'
cat > "$TEST_CONFIG/forge.conf" <<EOF
# global forge bytes
forge = off

[$target]
# target comment
forge = on
identity = alpha

[$other]
  forge = off # keep formatting
EOF
cat > "$TEST_CONFIG/ssh.conf" <<EOF
gate = off

[$target]
gate = on

[$other]
  gate = off # keep formatting
EOF
cat > "$TEST_CONFIG/ssh-key-registry" <<EOF
[$target]
key = /keys/remove

[$other]
# unrelated registry bytes
key = /keys/keep
EOF
cat > "$_TMPROOT/expected-forge" <<EOF
# global forge bytes
forge = off

[$other]
  forge = off # keep formatting
EOF
cat > "$_TMPROOT/expected-ssh" <<EOF
gate = off

[$other]
  gate = off # keep formatting
EOF
cat > "$_TMPROOT/expected-registry" <<EOF
[$other]
# unrelated registry bytes
key = /keys/keep
EOF
output="$(run_boxa remove remove-me 2>&1)"
rc=$?
assert_eq "config-only Project succeeds without volumes" 0 "$rc"
assert_contains "missing volumes are a note" \
    "Note: no volumes for project remove-me." "$output"
assert_eq "projects.json drops only the target path" \
    'keep-me' "$(jq -r '.projects | keys[] as $path | .[$path].name' \
        "$TEST_CONFIG/projects.json")"
assert_file_eq "forge purge preserves unrelated bytes" \
    "$_TMPROOT/expected-forge" "$TEST_CONFIG/forge.conf"
assert_file_eq "SSH purge preserves unrelated bytes" \
    "$_TMPROOT/expected-ssh" "$TEST_CONFIG/ssh.conf"
assert_file_eq "registry purge preserves unrelated bytes" \
    "$_TMPROOT/expected-registry" "$TEST_CONFIG/ssh-key-registry"
assert_eq "projects.json mutates while forge and SSH locks are held" held \
    "$(cat "$BOXA_REMOVE_TEST_PROJECT_LOCK_ORDER")"

# The missing-registry decision is made after acquiring all purge locks.
reset_stores
lock_publish_path=/work/published-at-lock
printf '[%s]\nforge = on\n' "$lock_publish_path" > "$TEST_CONFIG/forge.conf"
export BOXA_REMOVE_TEST_REGISTER_ON_LOCK="$lock_publish_path"
lock_publish_output="$(run_boxa remove "$lock_publish_path" 2>&1)"
lock_publish_rc=$?
unset BOXA_REMOVE_TEST_REGISTER_ON_LOCK
assert_eq "registry published at lock acquisition is removed" 0 "$lock_publish_rc"
assert_contains "lock-time registration is reported as removed" \
    "Removed projects.json entry: $lock_publish_path" "$lock_publish_output"
assert_eq "lock-time registration leaves no registry entry" 0 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# JSON registry rows preserve tabs and backslashes through name resolution.
reset_stores
special_path=$'/work/back\\slash\tsegment'
jq -n --arg path "$special_path" --arg name special-name \
    '{version: 1, projects: {($path): {name: $name, lastSeen: "now"}}}' \
    > "$TEST_CONFIG/projects.json"
printf '[%s]\nforge = on\n' "$special_path" > "$TEST_CONFIG/forge.conf"
run_boxa remove special-name >/dev/null 2>&1
special_rc=$?
assert_eq "registry path with tab and backslash resolves exactly" 0 "$special_rc"
assert_eq "special-character registry path is purged" 0 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"
assert_eq "special-character config section is purged" 0 \
    "$(wc -c < "$TEST_CONFIG/forge.conf" | tr -d ' ')"

# projects.json-only paths are not constrained by the SSH registry grammar.
reset_stores
hash_path='/work/hash#project'
jq -n --arg path "$hash_path" --arg name hash-project \
    '{version: 1, projects: {($path): {name: $name, lastSeen: "now"}}}' \
    > "$TEST_CONFIG/projects.json"
run_boxa remove hash-project >/dev/null 2>&1
hash_rc=$?
assert_eq "projects.json-only path containing # is removable" 0 "$hash_rc"
assert_eq "# path is removed from projects.json" 0 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# Encoded path tokens keep LF-containing paths as one removal target.
reset_stores
lf_path=$'/work/line\n/work/unrelated'
unrelated_path=/work/unrelated
jq -n --arg target "$lf_path" --arg unrelated "$unrelated_path" \
    '{version: 1, projects: {
        ($target): {name: "line-break", lastSeen: "now"},
        ($unrelated): {name: "keep-unrelated", lastSeen: "now"}
    }}' > "$TEST_CONFIG/projects.json"
run_boxa remove line-break >/dev/null 2>&1
lf_rc=$?
assert_eq "LF-containing path remains one purge target" 0 "$lf_rc"
assert_eq "LF purge preserves the separately keyed path" "$unrelated_path" \
    "$(jq -r '.projects | keys[]' "$TEST_CONFIG/projects.json")"

# An absolute path uses its registered name for legacy artifact cleanup.
reset_stores
path_target=/work/path-target
write_projects '{"/work/path-target":{"name":"mapped-name","lastSeen":"now"}}'
printf '%s\n' boxa-mapped-name-history > "$BOXA_REMOVE_TEST_VOLUMES"
path_output="$(run_boxa remove "$path_target" 2>&1)"
path_rc=$?
assert_eq "absolute path target succeeds" 0 "$path_rc"
assert_contains "path target reports mapped Project name" \
    "Removing data for project: mapped-name" "$path_output"
assert_eq "path target removes mapped-name volumes" boxa-mapped-name-history \
    "$(cat "$BOXA_REMOVE_TEST_REMOVED_VOLUMES")"

# Legacy literal volume cleanup still resolves the sanitized registry name.
reset_stores
write_projects '{"/work/legacy":{"name":"legacy-name","lastSeen":"now"}}'
printf '%s\n' boxa-legacy.name-history > "$BOXA_REMOVE_TEST_VOLUMES"
legacy_output="$(run_boxa remove legacy.name 2>&1)"
legacy_rc=$?
assert_eq "legacy literal volume target succeeds" 0 "$legacy_rc"
assert_contains "legacy literal volume is still removed" \
    "Removed volume: boxa-legacy.name-history" "$legacy_output"
assert_eq "legacy target also purges its sanitized registry mapping" 0 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# Every literal/sanitized name is guarded before legacy cleanup starts.
reset_stores
write_projects '{"/work/legacy-running":{"name":"legacy-running","lastSeen":"now"}}'
printf '%s\n' boxa-legacy.running-history > "$BOXA_REMOVE_TEST_VOLUMES"
echo "boxa-legacy-running running" > "$BOXA_REMOVE_TEST_CONTAINERS"
running_output="$(run_boxa remove legacy.running 2>&1)"
running_rc=$?
assert_eq "sanitized running Container blocks legacy removal" 1 "$running_rc"
assert_contains "running guard names the sanitized Container" \
    "Container boxa-legacy-running is running" "$running_output"
assert_eq "blocked legacy removal preserves its volume" \
    boxa-legacy.running-history "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
assert_eq "blocked legacy removal preserves its registry path" 1 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# A stopped Container is removed first, because it holds the volumes.
held_project() {
    reset_stores
    write_projects '{"/work/held":{"name":"held","lastSeen":"now"}}'
    printf '[/work/held]\nforge = on\n' > "$TEST_CONFIG/forge.conf"
    printf '[/work/held]\ngate = on\n' > "$TEST_CONFIG/ssh.conf"
    printf '%s\n' boxa-held-history boxa-held-docker > "$BOXA_REMOVE_TEST_VOLUMES"
    printf '%s\n' "$@" > "$BOXA_REMOVE_TEST_CONTAINERS"
}
held_state() {
    cat "$BOXA_REMOVE_TEST_VOLUMES" "$TEST_CONFIG/projects.json" \
        "$TEST_CONFIG/forge.conf" "$TEST_CONFIG/ssh.conf"
}
for state in exited created; do
    for how in held /work/held; do
        held_project "boxa-held $state"
        held_output="$(run_boxa remove "$how" 2>&1)"
        assert_eq "$state Container, $how: removal succeeds" 0 "$?"
        assert_contains "$state Container, $how: the removal says so" \
            "  Removed Container: boxa-held" "$held_output"
        assert_eq "$state Container, $how: no Docker error is shown" "" \
            "$(grep -i error <<< "$held_output")"
        assert_eq "$state Container, $how: it goes before the volumes, not by force" \
            "rm boxa-held|volume boxa-held-history|volume boxa-held-docker|" \
            "$(tr '\n' '|' < "$BOXA_REMOVE_TEST_ORDER")"
        assert_eq "$state Container, $how: Container, volumes and settings are gone" 0 \
            "$(cat "$BOXA_REMOVE_TEST_CONTAINERS" "$BOXA_REMOVE_TEST_VOLUMES" \
                "$TEST_CONFIG/forge.conf" "$TEST_CONFIG/ssh.conf" \
                <(jq -r '.projects | keys[]' "$TEST_CONFIG/projects.json") | wc -c | tr -d ' ')"
    done
done

for state in running paused restarting; do
    held_project "boxa-held $state"
    held_before="$(held_state)"
    held_output="$(run_boxa remove held 2>&1)"
    assert_eq "$state Container: removal is refused" 1 "$?"
    assert_eq "$state Container: only the refusal is printed" \
        "Container boxa-held is running — stop it first." "$held_output"
    assert_eq "$state Container: nothing is deleted" "$held_before" "$(held_state)"
    assert_eq "$state Container: Docker is not asked to remove anything" "" \
        "$(cat "$BOXA_REMOVE_TEST_ORDER")"
done

# The stopped Container under the other name of a legacy Project goes too, and
# a running one there keeps both.
for state in exited running; do
    reset_stores
    write_projects '{"/work/legacy":{"name":"legacy-name","lastSeen":"now"}}'
    printf '%s\n' boxa-legacy.name-history > "$BOXA_REMOVE_TEST_VOLUMES"
    printf '%s\n' "boxa-legacy.name exited" "boxa-legacy-name $state" \
        > "$BOXA_REMOVE_TEST_CONTAINERS"
    held_output="$(run_boxa remove legacy.name 2>&1)"
    held_rc=$?
    if [ "$state" = exited ]; then
        assert_eq "stopped Containers under both names are removed" "0 0" \
            "$held_rc $(wc -l < "$BOXA_REMOVE_TEST_CONTAINERS" | tr -d ' ')"
    else
        assert_eq "a running Container under one name keeps the stopped one" "1 2" \
            "$held_rc $(wc -l < "$BOXA_REMOVE_TEST_CONTAINERS" | tr -d ' ')"
        assert_eq "a running Container under one name keeps the volume" \
            boxa-legacy.name-history "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
    fi
done

# A Container that Docker does not remove keeps all data.
for fault in starts fails; do
    held_project "boxa-held exited"
    held_before="$(held_state)"
    export BOXA_REMOVE_TEST_RM="$fault"
    held_output="$(run_boxa remove held 2>&1)"
    assert_eq "Container removal $fault: exit code" 1 "$?"
    case "$fault" in
        starts) held_reason="ERROR: Container boxa-held was started meanwhile — stop it first." ;;
        fails) held_reason="ERROR: Container boxa-held could not be removed: driver failed" ;;
    esac
    assert_contains "Container removal $fault: the reason is given" "$held_reason" "$held_output"
    assert_contains "Container removal $fault: nothing is lost" \
        "No data of the Project was deleted." "$held_output"
    assert_eq "Container removal $fault: nothing is deleted" "$held_before" "$(held_state)"
    assert_eq "Container removal $fault: tried once, without force" "rm boxa-held" \
        "$(cat "$BOXA_REMOVE_TEST_ORDER")"
done

held_project "boxa-held exited"
export BOXA_REMOVE_TEST_RM=gone
held_output="$(run_boxa remove held 2>&1)"
assert_eq "a Container that vanished meanwhile is no error" "0 0" \
    "$? $(wc -c < "$BOXA_REMOVE_TEST_VOLUMES" | tr -d ' ')"

# Path-keyed state that cannot be purged is found before the Container goes.
held_project "boxa-held exited"
printf '[/work/held]\ngarbage\n' > "$TEST_CONFIG/ssh-key-registry"
held_output="$(run_boxa remove held 2>&1)"
assert_eq "invalid path-keyed state keeps the stopped Container" "1 boxa-held exited" \
    "$? $(cat "$BOXA_REMOVE_TEST_CONTAINERS")"

# Without an answer from Docker the settings must not go while data may stay.
held_project "boxa-held exited"
held_before="$(held_state)"
export BOXA_REMOVE_TEST_DOCKER_DOWN=1
held_output="$(run_boxa remove held 2>&1)"
assert_eq "Docker does not answer: exit code" 1 "$?"
assert_contains "Docker does not answer: the reason is given" \
    "ERROR: Docker did not say whether Container boxa-held is running." "$held_output"
assert_eq "Docker does not answer: nothing is deleted" "$held_before" "$(held_state)"

# A volume that cannot be deleted keeps the settings, and a second run ends it.
held_project
export BOXA_REMOVE_TEST_HELD_VOLUME=boxa-held-history
held_output="$(run_boxa remove held 2>&1)"
assert_eq "undeletable volume: exit code" 1 "$?"
assert_contains "undeletable volume: the error names it" \
    "ERROR: volume boxa-held-history could not be deleted: " "$held_output"
assert_eq "undeletable volume: only the deleted one is reported" \
    "  Removed volume: boxa-held-docker" "$(grep "Removed" <<< "$held_output")"
assert_eq "undeletable volume: it is still there" boxa-held-history \
    "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
assert_eq "undeletable volume: the settings stay" "held|[/work/held]|[/work/held]" \
    "$(jq -r '.projects[].name' "$TEST_CONFIG/projects.json")|$(head -1 "$TEST_CONFIG/forge.conf")|$(head -1 "$TEST_CONFIG/ssh.conf")"
unset BOXA_REMOVE_TEST_HELD_VOLUME
held_output="$(run_boxa remove held 2>&1)"
assert_eq "undeletable volume: the second run removes the rest" "0 0" \
    "$? $(cat "$BOXA_REMOVE_TEST_VOLUMES" "$TEST_CONFIG/forge.conf" "$TEST_CONFIG/ssh.conf" | wc -c | tr -d ' ')"

# Only a stopped Container is something to remove.
reset_stores
echo "boxa-bare exited" > "$BOXA_REMOVE_TEST_CONTAINERS"
held_output="$(run_boxa remove bare 2>&1)"
assert_eq "only a stopped Container: removed" "0 0" \
    "$? $(wc -c < "$BOXA_REMOVE_TEST_CONTAINERS" | tr -d ' ')"

# Malformed SSH registry data fails loudly before any config rewrite.
reset_stores
malformed_path=/work/malformed-registry
write_projects '{"/work/malformed-registry":{"name":"malformed-registry","lastSeen":"now"}}'
printf '[%s]\ngate = on\n' "$malformed_path" > "$TEST_CONFIG/ssh.conf"
printf '[%s]\nkey = /keys/valid\ngarbage\n' "$malformed_path" \
    > "$TEST_CONFIG/ssh-key-registry"
printf '%s\n' boxa-malformed-registry-history > "$BOXA_REMOVE_TEST_VOLUMES"
malformed_output="$(run_boxa remove malformed-registry 2>&1)"
malformed_rc=$?
assert_eq "malformed SSH registry fails outer remove loudly" 1 "$malformed_rc"
assert_contains "malformed registry reports preflight failure" \
    "ERROR: invalid path-keyed state prevents removal" "$malformed_output"
assert_eq "malformed registry preflight preserves Project volumes" \
    boxa-malformed-registry-history "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
assert_eq "malformed registry preflight removes no Project volumes" '' \
    "$(cat "$BOXA_REMOVE_TEST_REMOVED_VOLUMES")"
assert_contains "failed malformed purge preserves ssh.conf" \
    "[$malformed_path]" "$(cat "$TEST_CONFIG/ssh.conf")"
assert_eq "failed malformed purge preserves projects.json" 1 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# Malformed projects.json fails before any path-keyed or artifact mutation.
reset_stores
malformed_projects_path=/work/malformed-projects
printf '{"version":1,"projects":' > "$TEST_CONFIG/projects.json"
cp "$TEST_CONFIG/projects.json" "$_TMPROOT/expected-malformed-projects"
printf '[%s]\nforge = on\n' "$malformed_projects_path" \
    > "$TEST_CONFIG/forge.conf"
printf '[%s]\ngate = on\n' "$malformed_projects_path" \
    > "$TEST_CONFIG/ssh.conf"
printf '[%s]\nkey = /keys/keep\n' "$malformed_projects_path" \
    > "$TEST_CONFIG/ssh-key-registry"
cp "$TEST_CONFIG/forge.conf" "$_TMPROOT/expected-malformed-projects-forge"
cp "$TEST_CONFIG/ssh.conf" "$_TMPROOT/expected-malformed-projects-ssh"
cp "$TEST_CONFIG/ssh-key-registry" \
    "$_TMPROOT/expected-malformed-projects-registry"
printf '%s\n' boxa-malformed-projects-history > "$BOXA_REMOVE_TEST_VOLUMES"
malformed_projects_output="$(run_boxa remove "$malformed_projects_path" 2>&1)"
malformed_projects_rc=$?
assert_eq "malformed projects.json fails outer remove loudly" 1 \
    "$malformed_projects_rc"
assert_contains "malformed projects.json reports preflight failure" \
    "ERROR: malformed or unsupported projects.json; removal aborted." \
    "$malformed_projects_output"
assert_eq "malformed projects.json preserves Project volumes" \
    boxa-malformed-projects-history "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
assert_eq "malformed projects.json removes no Project volumes" '' \
    "$(cat "$BOXA_REMOVE_TEST_REMOVED_VOLUMES")"
assert_file_eq "malformed projects.json preserves forge.conf" \
    "$_TMPROOT/expected-malformed-projects-forge" "$TEST_CONFIG/forge.conf"
assert_file_eq "malformed projects.json preserves ssh.conf" \
    "$_TMPROOT/expected-malformed-projects-ssh" "$TEST_CONFIG/ssh.conf"
assert_file_eq "malformed projects.json preserves SSH key registry" \
    "$_TMPROOT/expected-malformed-projects-registry" \
    "$TEST_CONFIG/ssh-key-registry"
assert_file_eq "malformed projects.json remains byte-identical" \
    "$_TMPROOT/expected-malformed-projects" "$TEST_CONFIG/projects.json"

# Multiple top-level JSON values are not a valid version-1 Project registry.
reset_stores
multi_projects_path=/work/multi-projects
printf '{"version":1,"projects":{"%s":{"name":"multi-projects","lastSeen":"now"}}}\n' \
    "$multi_projects_path" > "$TEST_CONFIG/projects.json"
printf '{"version":1,"projects":{}}\n' >> "$TEST_CONFIG/projects.json"
cp "$TEST_CONFIG/projects.json" "$_TMPROOT/expected-multi-projects"
printf '[%s]\nforge = on\n' "$multi_projects_path" \
    > "$TEST_CONFIG/forge.conf"
printf '[%s]\ngate = on\n' "$multi_projects_path" \
    > "$TEST_CONFIG/ssh.conf"
printf '[%s]\nkey = /keys/keep\n' "$multi_projects_path" \
    > "$TEST_CONFIG/ssh-key-registry"
cp "$TEST_CONFIG/forge.conf" "$_TMPROOT/expected-multi-projects-forge"
cp "$TEST_CONFIG/ssh.conf" "$_TMPROOT/expected-multi-projects-ssh"
cp "$TEST_CONFIG/ssh-key-registry" \
    "$_TMPROOT/expected-multi-projects-registry"
printf '%s\n' boxa-multi-projects-history > "$BOXA_REMOVE_TEST_VOLUMES"
multi_projects_output="$(run_boxa remove "$multi_projects_path" 2>&1)"
multi_projects_rc=$?
assert_eq "multi-document projects.json fails outer remove loudly" 1 \
    "$multi_projects_rc"
assert_contains "multi-document projects.json reports malformed preflight" \
    "ERROR: malformed or unsupported projects.json; removal aborted." \
    "$multi_projects_output"
assert_eq "multi-document projects.json preserves Project volumes" \
    boxa-multi-projects-history "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
assert_eq "multi-document projects.json removes no Project volumes" '' \
    "$(cat "$BOXA_REMOVE_TEST_REMOVED_VOLUMES")"
assert_file_eq "multi-document projects.json preserves forge.conf" \
    "$_TMPROOT/expected-multi-projects-forge" "$TEST_CONFIG/forge.conf"
assert_file_eq "multi-document projects.json preserves ssh.conf" \
    "$_TMPROOT/expected-multi-projects-ssh" "$TEST_CONFIG/ssh.conf"
assert_file_eq "multi-document projects.json preserves SSH key registry" \
    "$_TMPROOT/expected-multi-projects-registry" \
    "$TEST_CONFIG/ssh-key-registry"
assert_file_eq "multi-document projects.json remains byte-identical" \
    "$_TMPROOT/expected-multi-projects" "$TEST_CONFIG/projects.json"

# Missing and valid-empty Project registries remain non-errors.
reset_stores
absent_projects_path=/work/absent-projects
printf '[%s]\nforge = on\n' "$absent_projects_path" \
    > "$TEST_CONFIG/forge.conf"
absent_projects_output="$(run_boxa remove "$absent_projects_path" 2>&1)"
absent_projects_rc=$?
assert_eq "absent projects.json still permits removal" 0 "$absent_projects_rc"
assert_contains "absent projects.json is reported as a note" \
    "Note: no projects.json entry for $absent_projects_path." \
    "$absent_projects_output"

reset_stores
empty_projects_path=/work/empty-projects
write_projects '{}'
printf '[%s]\nforge = on\n' "$empty_projects_path" \
    > "$TEST_CONFIG/forge.conf"
empty_projects_output="$(run_boxa remove "$empty_projects_path" 2>&1)"
empty_projects_rc=$?
assert_eq "valid-empty projects.json still permits removal" 0 \
    "$empty_projects_rc"
assert_contains "valid-empty projects.json is reported as a note" \
    "Note: no projects.json entry for $empty_projects_path." \
    "$empty_projects_output"

# Ambiguous names prompt and purge only the explicitly selected path.
reset_stores
write_projects '{"/work/ambiguous-a":{"name":"ambiguous","lastSeen":"a"},"/work/ambiguous-b":{"name":"ambiguous","lastSeen":"b"}}'
printf '[/work/ambiguous-a]\nforge = on\n\n[/work/ambiguous-b]\nforge = off\n' \
    > "$TEST_CONFIG/forge.conf"
ambiguous_output="$(BOXA_PICKER_TEST_CHOICE=2 \
    run_boxa remove ambiguous 2>&1)"
ambiguous_rc=$?
assert_eq "ambiguous name selection succeeds" 0 "$ambiguous_rc"
assert_contains "ambiguous name lists the path picker" \
    "Purge Project path:" "$ambiguous_output"
assert_eq "ambiguous selection keeps the unselected registry path" \
    '/work/ambiguous-a' "$(jq -r '.projects | keys[]' \
        "$TEST_CONFIG/projects.json")"
assert_contains "ambiguous selection keeps the unselected forge section" \
    '[/work/ambiguous-a]' "$(cat "$TEST_CONFIG/forge.conf")"

# The Project's own ssh-agent ends with it; the agent of another Project stays.
agent_lib() {
    HOME="$TEST_HOME" bash -c '
        source "$1/lib/ssh.sh"
        "${@:2}"
        rc=$?
        [ "$2" != _boxa::ssh_ensure_project_agent ] || printf "%s\n" "$SSH_AGENT_PID"
        exit "$rc"
    ' _ "$TEST_BOXA_DIR" "$@"
}
agent_alive() { kill -0 "$1" 2>/dev/null && echo alive || echo gone; }
agent_projects() {
    write_projects '{"/work/agent-a":{"name":"agent-a","lastSeen":"a"},"/work/agent-b":{"name":"agent-b","lastSeen":"b"}}'
}
agent_pids=()
trap 'kill "${agent_pids[@]}" 2>/dev/null; rm -rf "$_TMPROOT"' EXIT
unset BOXA_SSH_AGENTS_DIR BOXA_AGENT_SOCKET_DIR BOXA_AGENT_SOCKET BOXA_AGENT_SSH_ENV

for how in agent-a /work/agent-a; do
    reset_stores
    agent_projects
    pid_a="$(agent_lib _boxa::ssh_ensure_project_agent /work/agent-a)"
    pid_b="$(agent_lib _boxa::ssh_ensure_project_agent /work/agent-b)"
    agent_pids+=("$pid_a" "$pid_b")
    dir_a="$(agent_lib _boxa::ssh_project_agent_dir /work/agent-a)"
    dir_b="$(agent_lib _boxa::ssh_project_agent_dir /work/agent-b)"
    assert_eq "both ssh-agents run before the removal" "alive alive" \
        "$(agent_alive "$pid_a") $(agent_alive "$pid_b")"
    agent_output="$(run_boxa remove "$how" 2>&1)"
    assert_eq "$how: removal with an ssh-agent succeeds" 0 "$?"
    assert_contains "$how: removal names the ssh-agent" \
        "Removed ssh-agent: /work/agent-a" "$agent_output"
    assert_eq "$how: only the ssh-agent of the removed Project ends" "gone alive" \
        "$(agent_alive "$pid_a") $(agent_alive "$pid_b")"
    assert_eq "$how: only its directory is deleted" "missing present" \
        "$([ -e "$dir_a" ] && echo present || echo missing) $([ -e "$dir_b" ] && echo present || echo missing)"
    kill "$pid_b"
done

# An agent that has ended leaves its socket and directory behind.
reset_stores
agent_projects
pid_a="$(agent_lib _boxa::ssh_ensure_project_agent /work/agent-a)"
dir_a="$(agent_lib _boxa::ssh_project_agent_dir /work/agent-a)"
kill -KILL "$pid_a"
agent_output="$(run_boxa remove agent-a 2>&1)"
assert_eq "the rest of an ended ssh-agent is removed without an error" "0 missing" \
    "$? $([ -e "$dir_a" ] && echo present || echo missing)"
agent_output="$(run_boxa remove agent-b 2>&1)"
assert_eq "a Project without an ssh-agent is no error" 0 "$?"
assert_contains "a missing ssh-agent is a note" \
    "Note: no ssh-agent for /work/agent-b." "$agent_output"

# An agent Boxa cannot stop, or one that is not this Project's, is kept.
for fault in agent.env project-path; do
    reset_stores
    agent_projects
    pid_a="$(agent_lib _boxa::ssh_ensure_project_agent /work/agent-a)"
    agent_pids+=("$pid_a")
    dir_a="$(agent_lib _boxa::ssh_project_agent_dir /work/agent-a)"
    echo /work/another > "$dir_a/$fault"
    agent_output="$(run_boxa remove agent-a 2>&1)"
    assert_eq "damaged $fault: the removal fails" 1 "$?"
    assert_contains "damaged $fault: the reason is given" "ERROR: " "$agent_output"
    assert_eq "damaged $fault: agent and directory stay" "alive present" \
        "$(agent_alive "$pid_a") $([ -e "$dir_a" ] && echo present || echo missing)"
    assert_eq "damaged $fault: the rest of the Project is removed" agent-b \
        "$(jq -r '.projects[].name' "$TEST_CONFIG/projects.json")"
    kill "$pid_a"
done

# The agent-browser logs of the Project go, also when boxa-agent may not enter
# the directory `boxa remove` runs in. Those of a longer name stay.
private_cwd="$_TMPROOT/private"
mkdir -m 700 "$private_cwd"
for cwd in / "$private_cwd"; do
    reset_stores
    write_projects '{"/work/logs":{"name":"logs","lastSeen":"now"}}'
    mkdir -p "$TEST_ARCHIVE"
    touch "$TEST_ARCHIVE"/boxa-logs{,-other}-20261227T083505Z.{netlog.json,proxy.log,summary.md}
    logs_output="$(cd "$cwd" && run_boxa remove logs 2>&1)"
    assert_eq "logs, from ${cwd##*/}/: the removal succeeds" 0 "$?"
    assert_contains "logs, from ${cwd##*/}/: they are reported" \
        "Removed 3 agent-browser archive file(s)" "$logs_output"
    assert_eq "logs, from ${cwd##*/}/: only those of the other Project stay" \
        "boxa-logs-other-20261227T083505Z.netlog.json boxa-logs-other-20261227T083505Z.proxy.log boxa-logs-other-20261227T083505Z.summary.md" \
        "$(cd "$TEST_ARCHIVE" && echo *)"
done

# Only a target absent from every store fails.
reset_stores
missing_output="$(run_boxa remove nowhere 2>&1)"
missing_rc=$?
assert_eq "target absent everywhere exits non-zero" 1 "$missing_rc"
assert_contains "absent target reports nothing to remove" \
    "nothing to remove for nowhere" "$missing_output"

if [ "$fail_count" -gt 0 ]; then
    printf '\n%d test(s) failed.\n' "$fail_count"
    exit 1
fi

printf '\nAll remove tests passed.\n'
