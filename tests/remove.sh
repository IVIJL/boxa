#!/bin/bash
# Plain-bash integration assertions for `boxa remove` Project-state cleanup.
# Usage: bash tests/remove.sh [names]
# `names` runs only the section "Two similar names".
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
# A regular expression for the questions that get no answer.
if [ -n "${BOXA_REMOVE_TEST_FAILS:-}" ] && [[ "$*" =~ $BOXA_REMOVE_TEST_FAILS ]]; then
    echo "Cannot connect to the Docker daemon" >&2
    exit 1
fi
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
        # Lines of "name state". Without -a Docker leaves out the stopped ones. The
        # filter is a regular expression.
        [[ "$*" =~ name=([^ ]*) ]] || exit 0
        pattern="${BASH_REMATCH[1]}"
        while read -r name state; do
            [[ "$name" =~ $pattern ]] || continue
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

# The entry of a lock is a link, so this is the time between the first look and the
# lock: a name in $BOXA_REMOVE_TEST_RACE gets a volume.
cat > "$_TMPROOT/bin/ln" <<'STUB'
#!/bin/bash
if [ -s "$BOXA_REMOVE_TEST_RACE" ] && [[ "$*" == *project-locks* ]]; then
    echo "boxa-$(cat "$BOXA_REMOVE_TEST_RACE")-history" >> "$BOXA_REMOVE_TEST_VOLUMES"
    : > "$BOXA_REMOVE_TEST_RACE"
fi
exec /bin/ln "$@"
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
    "$_TMPROOT/bin/flock" "$_TMPROOT/bin/sudo" "$_TMPROOT/bin/ln"

export BOXA_REMOVE_TEST_VOLUMES="$_TMPROOT/volumes"
export BOXA_REMOVE_TEST_REMOVED_VOLUMES="$_TMPROOT/removed-volumes"
export BOXA_REMOVE_TEST_CONTAINERS="$_TMPROOT/containers"
export BOXA_REMOVE_TEST_ORDER="$_TMPROOT/order"
export BOXA_REMOVE_TEST_RACE="$_TMPROOT/race"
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
    : > "$BOXA_REMOVE_TEST_RACE"
    unset BOXA_REMOVE_TEST_FAILS
    unset BOXA_REMOVE_TEST_RM BOXA_REMOVE_TEST_HELD_VOLUME
    unset BOXA_REMOVE_TEST_DOCKER_DOWN
    unset BOXA_REMOVE_TEST_REGISTER_ON_LOCK
}

write_projects() {
    local body="$1"
    printf '{"version":1,"projects":%s}\n' "$body" \
        > "$TEST_CONFIG/projects.json"
}

finish() {
    if [ "$fail_count" -gt 0 ]; then
        printf '\n%d test(s) failed.\n' "$fail_count"
        exit 1
    fi
    printf '\nAll remove tests passed.\n'
    exit 0
}

# === Two similar names =======================================================
# A typed name that is converted, such as `a_b`, can mean the Project a-b or data
# with exactly the typed name. The list without a name needs a terminal, see
# tests/test_remove_pty.py.

ROUTES="$TEST_CONFIG/traefik/dynamic"
CERTS="$TEST_CONFIG/certs"
LOCKS="$TEST_HOME/.local/state/boxa/project-locks"
name_pids=()
trap 'kill ${name_pids[@]+"${name_pids[@]}"} 2>/dev/null; rm -rf "$_TMPROOT"' EXIT

reset_names() {
    reset_stores
    rm -rf "$LOCKS"
    mkdir -p "$ROUTES" "$CERTS"
    write_projects '{}'
}

# Register a path. Usage: register <path> <name>
register() {
    jq --arg path "$1" --arg name "$2" '.projects[$path] = {name: $name, lastSeen: "now"}' \
        "$TEST_CONFIG/projects.json" > "$_TMPROOT/projects"
    cp "$_TMPROOT/projects" "$TEST_CONFIG/projects.json"
}

# Give a name something of each kind. Usage: give <name> <kind>...
give() {
    local name="$1" kind
    shift
    for kind in "$@"; do
        case "$kind" in
            container) echo "boxa-$name exited" >> "$BOXA_REMOVE_TEST_CONTAINERS" ;;
            volumes) printf '%s\n' "boxa-$name-history" "boxa-$name-docker" >> "$BOXA_REMOVE_TEST_VOLUMES" ;;
            row) register "/work/$name" "$name" ;;
            route) echo route > "$ROUTES/boxa-$name-3000.yml" ;;
            https) echo cert > "$CERTS/$name.pem" ;;
            settings)
                printf '[/work/%s]\nforge = on\n' "$name" >> "$TEST_CONFIG/forge.conf"
                printf '[/work/%s]\ngate = on\n' "$name" >> "$TEST_CONFIG/ssh.conf"
                printf '[/work/%s]\nkey = /keys/one\n' "$name" >> "$TEST_CONFIG/ssh-key-registry"
                ;;
        esac
    done
}

# The Containers, the volumes and every file below the home directory, also the
# locks and the ssh-agents, with inode, time, target of a link and contents. Without
# the shared configuration, which every command of boxa prepares first.
names_state() {
    cat "$BOXA_REMOVE_TEST_CONTAINERS" "$BOXA_REMOVE_TEST_VOLUMES"
    find "$TEST_HOME" -path "$TEST_CONFIG/shared" -prune -o ! -type d -printf '%p %y %i %T@ %l\n' | sort
    find "$TEST_HOME" -path "$TEST_CONFIG/shared" -prune -o -type f -exec cksum {} + | sort
}

# Sets $output and $rc.
remove_name() {
    output="$(run_boxa remove "$@" 2>&1 </dev/null)"
    rc=$?
}
removals() { tr '\n' '|' < "$BOXA_REMOVE_TEST_ORDER"; }

assert_nothing_done() {
    local label="$1" before="$2"
    assert_eq "$label: exit status" 1 "$rc"
    assert_eq "$label: Docker is not asked to remove anything" "" "$(removals)"
    assert_eq "$label: everything is as before" "$before" "$(names_state)"
}
assert_refused() {
    local label="$1" typed="$2" before="$3" found="$4"
    assert_nothing_done "$label" "$before"
    assert_contains "$label: both names are named" \
        "ERROR: The name $typed fits two names, $typed and a-b, and both have something to delete. Nothing was deleted." \
        "$output"
    assert_contains "$label: what the Project has" $'\n'"    - $found"$'\n' "$output"
    assert_contains "$label: the way to the Project" \
        $'\n'"  To remove the Project a-b: boxa remove a-b"$'\n' "$output"
    assert_eq "$label: no picker, and no command that converts the name" "" \
        "$(grep -F -e Cancel -e Purge -e "boxa remove $typed" <<< "$output")"
}

# One kind on the side of the Project, volumes under the typed name.
for case in "a_b container" "a_b volumes" "a_b row" "a_b route" "a_b https" \
        "a.b container" "a.b volumes" "a.b row"; do
    read -r typed kind <<< "$case"
    reset_names
    give "$typed" volumes
    give a-b "$kind"
    case "$kind" in
        container) found="the Container boxa-a-b" ;;
        volumes) found="the volume boxa-a-b-docker" ;;
        row) found="the registered path /work/a-b" ;;
        route) found="the route file $ROUTES/boxa-a-b-3000.yml" ;;
        https) found="the HTTPS file $CERTS/a-b.pem" ;;
    esac
    before="$(names_state)"
    remove_name "$typed"
    assert_refused "$typed has volumes, a-b only $kind" "$typed" "$before" "$found"
    assert_contains "$typed has volumes, a-b only $kind: the way to the typed name" \
        $'\n'"  To remove only $typed: boxa remove, and choose $typed in the list" "$output"
done

# One kind under the typed name, the Project complete.
for kind in container row route https; do
    reset_names
    give a_b "$kind"
    give a-b container volumes row route https settings
    before="$(names_state)"
    remove_name a_b
    assert_refused "a_b has only $kind, a-b all" a_b "$before" "the Container boxa-a-b"
    # The list has only names with a volume or a registered path.
    offered="$(grep -c "and choose a_b in the list" <<< "$output")"
    missing="$(grep -c "The list of boxa remove does not have a_b" <<< "$output")"
    [ "$kind" = row ] && expected="1 0" || expected="0 1"
    assert_eq "a_b has only $kind, a-b all: the way to the typed name" "$expected" "$offered $missing"
done

# Everything on both sides, a living ssh-agent for each path and used locks.
name_agent() {
    HOME="$TEST_HOME" bash -c 'source "$1/lib/ssh.sh"; _boxa::ssh_ensure_project_agent "$2" >&2 && echo "$SSH_AGENT_PID"' \
        _ "$TEST_BOXA_DIR" "$1" 2>/dev/null
}
living() {
    local pid
    for pid in "$@"; do ! kill -0 "$pid" 2>/dev/null || printf 'alive '; done
}
unset BOXA_SSH_AGENTS_DIR BOXA_AGENT_SOCKET_DIR BOXA_AGENT_SOCKET BOXA_AGENT_SSH_ENV
reset_names
give a_b volumes
remove_name a_b
: > "$BOXA_REMOVE_TEST_ORDER"
for name in a_b a-b; do give "$name" container volumes row route https settings; done
name_pids=("$(name_agent /work/a_b)" "$(name_agent /work/a-b)")
before="$(names_state)"
remove_name a_b
assert_nothing_done "all on both sides" "$before"
assert_eq "all on both sides: the state has the locks of both names" 2 \
    "$(grep -cE '/p-a[-_]b/generation ' <<< "$before")"
assert_eq "all on both sides: both ssh-agents still run" "alive alive " "$(living "${name_pids[@]}")"
assert_eq "all on both sides: the whole refusal" \
    "ERROR: The name a_b fits two names, a_b and a-b, and both have something to delete. Nothing was deleted.
  a_b, exactly as typed, has:
    - the Container boxa-a_b
    - the volume boxa-a_b-history
    - the volume boxa-a_b-docker
    - the route file $ROUTES/boxa-a_b-3000.yml
    - the HTTPS file $CERTS/a_b.pem
    - the registered path /work/a_b
  a-b, the name of the Project in a folder a_b, has:
    - the Container boxa-a-b
    - the volume boxa-a-b-history
    - the volume boxa-a-b-docker
    - the route file $ROUTES/boxa-a-b-3000.yml
    - the HTTPS file $CERTS/a-b.pem
    - the registered path /work/a-b
  To remove the Project a-b: boxa remove a-b
  To remove only a_b: boxa remove, and choose a_b in the list" "$output"

# The way to the Project removes it alone. Then the typed name is the only one.
remove_name a-b
assert_eq "the exact name with both present: only its own is removed" \
    "0 rm boxa-a-b|volume boxa-a-b-history|volume boxa-a-b-docker|" "$rc $(removals)"
assert_eq "the exact name with both present: the other row, files and ssh-agent stay" \
    "a_b route cert alive " "$(jq -r '.projects[].name' "$TEST_CONFIG/projects.json") $(cat \
        "$ROUTES/boxa-a_b-3000.yml") $(cat "$CERTS/a_b.pem") $(living "${name_pids[@]}")"
: > "$BOXA_REMOVE_TEST_ORDER"
remove_name a_b
assert_eq "the typed name alone is left: it is removed" \
    "0 rm boxa-a_b|volume boxa-a_b-history|volume boxa-a_b-docker| 0 " \
    "$rc $(removals) $(jq '.projects | length' "$TEST_CONFIG/projects.json") $(living "${name_pids[@]}")"

# One folder a_b: its data has the old name, a later start registered it as a-b.
same_folder() {
    reset_names
    give a_b volumes
    register /work/a_b a-b
    printf '[/work/a_b]\nforge = on\n' > "$TEST_CONFIG/forge.conf"
    printf '[/work/a_b]\ngate = on\n' > "$TEST_CONFIG/ssh.conf"
}
same_folder
name_pids=("$(name_agent /work/a_b)")
remove_name a_b
assert_eq "old data and the row of the same folder: removed as before" \
    "0 Removing data for project: a_b
  Removed volume: boxa-a_b-history
  Removed volume: boxa-a_b-docker
  Note: no Traefik route files.
  Note: no HTTPS artifacts.
  Note: no agent-browser archives.
  Removed forge.conf section: /work/a_b
  Removed ssh.conf section: /work/a_b
  Note: no SSH key registry section for /work/a_b.
  Removed projects.json entry: /work/a_b
  Removed ssh-agent: /work/a_b" "$rc $output"
assert_eq "old data and the row of the same folder: the lock covers both names" "p-a-b p-a_b " \
    "$(find "$LOCKS" -name 'p-*' -printf '%f\n' | LC_ALL=C sort | tr '\n' ' ')"
# Less proof is a refusal: another folder with the same converted name, or a sign of
# the converted name besides its rows.
for more in folder container volumes route https; do
    same_folder
    found="the registered path /work/a_b"
    if [ "$more" = folder ]; then
        register /other/a.b a-b
        found="the registered path /other/a.b"
    else
        give a-b "$more"
    fi
    before="$(names_state)"
    remove_name a_b
    assert_refused "old data and the row of the same folder, also $more" a_b "$before" "$found"
done
# A row under the typed name is no old data.
reset_names
register /elsewhere/a_b a_b
register /work/a_b a-b
before="$(names_state)"
remove_name a_b
assert_refused "two rows without data" a_b "$before" "the registered path /work/a_b"

# Docker gives no answer.
for question in volume ps "ps -a"; do
    reset_names
    [ "$question" = "ps -a" ] || give a_b volumes
    give a-b container volumes row
    before="$(names_state)"
    export BOXA_REMOVE_TEST_FAILS="^$question "
    remove_name a_b
    assert_nothing_done "no answer to docker $question" "$before"
    [ "$question" = volume ] && what=volumes || what=Containers
    assert_contains "no answer to docker $question: it says which one is missing" \
        "ERROR: Docker did not say which $what exist for a_b, so it is not known what the name a_b stands for. Nothing was deleted."$'\n'"  When Docker answers, run the same command again." \
        "$output"
done
# A name without a conversion: the volumes are asked before the Container goes.
reset_names
give a-b container volumes row
export BOXA_REMOVE_TEST_FAILS="^volume "
remove_name a-b
assert_eq "no answer about the volumes of an exact name: nothing is removed" \
    "1  boxa-a-b exited" "$rc $(removals) $(cat "$BOXA_REMOVE_TEST_CONTAINERS")"
assert_contains "no answer about the volumes of an exact name: it says so" \
    "ERROR: Docker did not list the volumes. No data of the Project was deleted." "$output"

# Between the first look and the lock the other name gets a volume.
for case in "a_b a-b" "a-b a_b"; do
    reset_names
    give "${case% *}" volumes
    echo "${case#* }" > "$BOXA_REMOVE_TEST_RACE"
    remove_name a_b
    assert_eq "${case#* } gets a volume before the lock: nothing is removed" \
        "1  boxa-${case#* }-history" "$rc $(removals) $(tail -n 1 "$BOXA_REMOVE_TEST_VOLUMES")"
    assert_contains "${case#* } gets a volume before the lock: refused" \
        "ERROR: The name a_b fits two names, a_b and a-b," "$output"
done
reset_names
echo a_b > "$BOXA_REMOVE_TEST_RACE"
remove_name a_b
assert_eq "the only volume comes before the lock: nothing is removed" "1  boxa-a_b-history" \
    "$rc $(removals) $(cat "$BOXA_REMOVE_TEST_VOLUMES")"
assert_eq "the only volume comes before the lock: it says so" \
    "ERROR: a_b stands for another Container, name or path than before. Nothing was deleted.
  Look at it and run again: boxa remove" "$output"

# One name only: <what is there> <typed> <what is removed>. A similar name stays.
for case in "a-b a-b a-b a.b" "a-b a_b a-b a.b" "a-b a.b a-b a_b" "a_b a_b a_b a.b"; do
    read -r there typed removed similar <<< "$case"
    reset_names
    give "$there" container volumes row
    give "$similar" container volumes
    remove_name "$typed"
    assert_eq "remove $typed with only $there" "0 Removing data for project: $removed
  Removed Container: boxa-$removed
  Removed volume: boxa-$removed-history
  Removed volume: boxa-$removed-docker
  Note: no Traefik route files.
  Note: no HTTPS artifacts.
  Note: no agent-browser archives.
  Note: no forge.conf section for /work/$removed.
  Note: no ssh.conf section for /work/$removed.
  Note: no SSH key registry section for /work/$removed.
  Removed projects.json entry: /work/$removed
  Note: no ssh-agent for /work/$removed." "$rc $output"
    assert_eq "remove $typed with only $there: $similar stays" \
        "boxa-$similar exited|boxa-$similar-history|boxa-$similar-docker|" \
        "$(cat "$BOXA_REMOVE_TEST_CONTAINERS" "$BOXA_REMOVE_TEST_VOLUMES" | tr '\n' '|')"
done
for typed in a-b a_b; do
    reset_names
    remove_name "$typed"
    assert_eq "nothing at all for $typed" "1 Removing data for project: a-b
  Note: no volumes for project a-b.
  Note: no Traefik route files.
  Note: no HTTPS artifacts.
  Note: no agent-browser archives.
  Note: no projects.json path mapping for a-b; config purge skipped.
nothing to remove for $typed" "$rc $output"
done

# A hint to type it again would now mean the Project a-b.
reset_names
give a_b volumes
mkdir -p "$TEST_ARCHIVE"
chmod 000 "$TEST_ARCHIVE"
mv "$_TMPROOT/bin/sudo" "$_TMPROOT/sudo"
printf '#!/bin/bash\nexit 1\n' > "$_TMPROOT/bin/sudo"
chmod +x "$_TMPROOT/bin/sudo"
remove_name a_b
mv "$_TMPROOT/sudo" "$_TMPROOT/bin/sudo"
rmdir "$TEST_ARCHIVE"
assert_contains "logs that cannot be read: a warning" \
    "it is not known whether agent-browser logs of boxa-a_b remain there" "$output"
assert_eq "logs that cannot be read: no command that means a-b" "" \
    "$(grep "&& boxa remove" <<< "$output")"

# A name that no volume or file can have never leads out of the directories of Boxa.
for typed in "a b" "../a-b"; do
    reset_names
    give a-b volumes
    echo keep > "$TEST_CONFIG/a-b.pem"
    remove_name "$typed"
    assert_eq "remove '$typed': the converted name, and a file elsewhere stays" \
        "0 volume boxa-a-b-history|volume boxa-a-b-docker| keep" \
        "$rc $(removals) $(cat "$TEST_CONFIG/a-b.pem")"
done

# A path means its Project and nothing with exactly the name of the folder.
for registered in yes no; do
    reset_names
    give a_b container volumes route https
    before="$(names_state | grep -E 'boxa-a_b|/a_b\.pem')"
    [ "$registered" = no ] || register /work/a_b a-b
    give a-b container volumes route https
    remove_name /work/a_b
    assert_eq "a path, registered: $registered: only its Project" \
        "0 rm boxa-a-b|volume boxa-a-b-history|volume boxa-a-b-docker|" "$rc $(removals)"
    assert_eq "a path, registered: $registered: the name of the folder keeps all" "$before" \
        "$(names_state | grep -E 'boxa-a_b|/a_b\.pem')"
done
reset_names
[ "${1:-}" != names ] || finish

# === One Project ==============================================================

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

# Legacy literal volume cleanup still resolves the sanitized registry name, when
# the folder has the literal name.
reset_stores
write_projects '{"/work/legacy.name":{"name":"legacy-name","lastSeen":"now"}}'
printf '%s\n' boxa-legacy.name-history > "$BOXA_REMOVE_TEST_VOLUMES"
legacy_output="$(run_boxa remove legacy.name 2>&1)"
legacy_rc=$?
assert_eq "legacy literal volume target succeeds" 0 "$legacy_rc"
assert_contains "legacy literal volume is still removed" \
    "Removed volume: boxa-legacy.name-history" "$legacy_output"
assert_eq "legacy target also purges its sanitized registry mapping" 0 \
    "$(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# The row of another folder is not removed with it.
reset_stores
write_projects '{"/work/legacy":{"name":"legacy-name","lastSeen":"now"}}'
printf '%s\n' boxa-legacy.name-history > "$BOXA_REMOVE_TEST_VOLUMES"
legacy_output="$(run_boxa remove legacy.name 2>&1)"
legacy_rc=$?
assert_eq "a row of another folder is refused" 1 "$legacy_rc"
assert_contains "a row of another folder: the refusal names both" \
    "ERROR: The name legacy.name fits two names, legacy.name and legacy-name," "$legacy_output"
assert_eq "a row of another folder: volume and row stay" "boxa-legacy.name-history 1" \
    "$(cat "$BOXA_REMOVE_TEST_VOLUMES") $(jq '.projects | length' "$TEST_CONFIG/projects.json")"

# A running Container under the sanitized name keeps everything.
reset_stores
write_projects '{"/work/legacy-running":{"name":"legacy-running","lastSeen":"now"}}'
printf '%s\n' boxa-legacy.running-history > "$BOXA_REMOVE_TEST_VOLUMES"
echo "boxa-legacy-running running" > "$BOXA_REMOVE_TEST_CONTAINERS"
running_output="$(run_boxa remove legacy.running 2>&1)"
running_rc=$?
assert_eq "sanitized running Container blocks legacy removal" 1 "$running_rc"
assert_contains "the refusal names the sanitized Container" \
    "    - the Container boxa-legacy-running" "$running_output"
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

# A Container under the other name is never removed too, whatever its state is.
for state in exited running; do
    reset_stores
    write_projects '{"/work/legacy":{"name":"legacy-name","lastSeen":"now"}}'
    printf '%s\n' boxa-legacy.name-history > "$BOXA_REMOVE_TEST_VOLUMES"
    printf '%s\n' "boxa-legacy.name exited" "boxa-legacy-name $state" \
        > "$BOXA_REMOVE_TEST_CONTAINERS"
    held_output="$(run_boxa remove legacy.name 2>&1)"
    held_rc=$?
    assert_eq "Containers under both names, the other one $state: both stay" "1 2" \
        "$held_rc $(wc -l < "$BOXA_REMOVE_TEST_CONTAINERS" | tr -d ' ')"
    assert_eq "Containers under both names, the other one $state: the volume stays" \
        boxa-legacy.name-history "$(cat "$BOXA_REMOVE_TEST_VOLUMES")"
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

finish
