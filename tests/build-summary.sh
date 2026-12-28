#!/bin/bash
# Plain-bash assertions for the end of build.sh: the summary after a good
# build, the error after a failed one, and no size scan of the Docker store.
# Runs without Docker: a fake `docker` logs every call and answers only what
# build.sh needs. build.sh sees no other directory in PATH, and the suite stops
# before build.sh when the fake does not work. Usage: bash tests/build-summary.sh
# BOXA_TEST_NOEXEC_DIR=<directory mounted noexec> adds the noexec case.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD="$SCRIPT_DIR/../build.sh"

setup_failed() {
    printf 'SETUP FAILED  %s; build.sh was not started\n' "$1" >&2
    exit 2
}

_TMPROOT="$(mktemp -d)" || setup_failed "mktemp gave no temp dir"
[ -d "$_TMPROOT" ] || setup_failed "mktemp gave no temp dir"
trap 'rm -rf "$_TMPROOT"' EXIT
# Plain absolute path, as the fake reports it.
_TMPROOT="$(cd "$_TMPROOT" && pwd)" || setup_failed "cannot enter the temp dir"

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
    case "$haystack" in
        *"$needle"*) printf 'PASS  %s\n' "$label" ;;
        *)
            printf 'FAIL  %s\n      missing:  %q\n      in:       %q\n' \
                "$label" "$needle" "$haystack"
            fail_count=$((fail_count + 1))
            ;;
    esac
}

assert_not_contains() {
    local label="$1" needle="$2" haystack="$3"
    case "$haystack" in
        *"$needle"*)
            printf 'FAIL  %s\n      unwanted: %q\n      in:       %q\n' \
                "$label" "$needle" "$haystack"
            fail_count=$((fail_count + 1))
            ;;
        *) printf 'PASS  %s\n' "$label" ;;
    esac
}

# ---------------------------------------------------------------------------
# Fake docker: no daemon behind it. An unknown call fails and is recorded.
# ---------------------------------------------------------------------------

# Writes stdin to an executable file.
make_script() {
    cat > "$1" || setup_failed "cannot write $1"
    chmod +x "$1" || setup_failed "cannot make $1 executable"
}

_BIN="$_TMPROOT/bin"
mkdir "$_BIN" || setup_failed "cannot create $_BIN"
make_script "$_BIN/docker" <<'EOF'
#!/bin/bash
if [ "$*" = boxa-fake-handshake ]; then echo "fake docker $0"; exit 0; fi
printf '%s\n' "$*" >> "$FAKE_DIR/calls"
case "$*" in
    "images -q --filter dangling=true") echo sha-dangling ;;
    "images -q "*)
        if [ -e "$FAKE_DIR/built" ]; then echo sha-new; else echo sha-old; fi ;;
    "build -t "*)
        [ "$FAKE_BUILD_STATUS" = 0 ] || exit "$FAKE_BUILD_STATUS"
        : > "$FAKE_DIR/built" ;;
    "image inspect --format "*" sha-old") echo "$FAKE_OLD_TAGS" ;;
    "rmi "*) ;;
    "images "*" --format Image: "*) echo "Image: fake-summary" ;;
    "ps --format {{.Names}}") printf 'boxa-demo\nunrelated\n' ;;
    *)
        printf '%s\n' "$*" >> "$FAKE_DIR/unexpected"
        exit 64 ;;
esac
EOF

# The caller's PATH stays out: with only these tools next to the fake, a broken
# fake is an error and never a fall-through to a real docker.
for tool in bash date dirname grep mktemp rm tr; do
    tool_path="$(type -P "$tool")" || setup_failed "$tool is not in PATH"
    ln -s "$tool_path" "$_BIN/$tool" || setup_failed "cannot link $tool"
done

# The one environment for build.sh and for the check of the fake.
in_run_env() {
    local dir="$1" build_status="$2" old_tags="$3"
    shift 3
    env -i PATH="$_BIN" HOME="$dir/home" TMPDIR="$dir/tmp" \
        FAKE_DIR="$dir" FAKE_BUILD_STATUS="$build_status" FAKE_OLD_TAGS="$old_tags" \
        "$@" 2>&1 </dev/null
}

# Only the fake knows the handshake, and it answers with its own path. This
# also catches a temp dir mounted noexec.
handshake="$(in_run_env "$_TMPROOT" 0 0 bash -c 'docker boxa-fake-handshake')"
if [ ! -x "$_BIN/docker" ] || [ "$handshake" != "fake docker $_BIN/docker" ]; then
    setup_failed "docker is not the working fake (${handshake:-no answer})"
fi

# Sets OUT, STATUS, CALLS and UNEXPECTED.
run_build() {
    local dir="$_TMPROOT/$1" build_status="$2" old_tags="$3"
    mkdir -p "$dir/home" "$dir/tmp"
    : > "$dir/calls"
    : > "$dir/unexpected"
    OUT="$(in_run_env "$dir" "$build_status" "$old_tags" bash "$BUILD")"
    STATUS=$?
    CALLS="$(cat "$dir/calls")"
    UNEXPECTED="$(cat "$dir/unexpected")"
}

# `system df`, `builder du`, `buildx du` and `ps --size` all size the store.
assert_no_scan() {
    local label="$1" scans
    scans="$(grep -E '^system |^(builder|buildx) |(^| )(--size|-s|du|df)( |$)' <<< "$CALLS")"
    assert_eq "$label: no store-wide size scan" "" "$scans"
    assert_eq "$label: no other Docker call" "" "$UNEXPECTED"
}

# ---------------------------------------------------------------------------
# Broken setup: this suite runs again with one tool replaced by a broken one
# and a recording decoy `docker` later in PATH. It must stop on its own.
# ---------------------------------------------------------------------------

# Reads the broken tool from stdin; tool "none" replaces nothing.
assert_setup_stops() {
    local label="$1" tool="$2" tmp="$3" message="$4" dir out status
    dir="$_TMPROOT/setup-$1"
    mkdir -p "$dir/broken" "$dir/decoy" || setup_failed "cannot create $dir"
    make_script "$dir/broken/$tool"
    make_script "$dir/decoy/docker" <<EOF
#!/bin/bash
printf '%s\\n' "\$*" >> "$dir/decoy-calls"
EOF
    # The decoy must record, or zero calls would prove nothing.
    "$dir/decoy/docker" control
    [ "$(cat "$dir/decoy-calls")" = control ] || setup_failed "the decoy does not record"
    : > "$dir/decoy-calls"

    out="$(BUILD_SUMMARY_BROKEN_SETUP=1 TMPDIR="$tmp" \
        PATH="$dir/broken:$dir/decoy:$PATH" \
        bash "$SCRIPT_DIR/build-summary.sh" 2>&1 </dev/null)"
    status=$?
    assert_eq "broken setup, $label: exit status" 2 "$status"
    assert_contains "broken setup, $label: message" "SETUP FAILED  $message" "$out"
    assert_not_contains "broken setup, $label: no test case ran" "PASS  " "$out"
    assert_eq "broken setup, $label: decoy docker calls" 0 \
        "$(grep -c '' "$dir/decoy-calls")"
}

# The inner run stops above. The variable only prevents a loop if it does not.
if [ -z "${BUILD_SUMMARY_BROKEN_SETUP:-}" ]; then
    assert_setup_stops mktemp mktemp "$_TMPROOT" "mktemp gave no temp dir" <<'EOF'
#!/bin/bash
exit 1
EOF
    assert_setup_stops chmod chmod "$_TMPROOT" "cannot make " <<'EOF'
#!/bin/bash
exit 1
EOF
    # chmod reports success and changes nothing: only the handshake sees it.
    assert_setup_stops silent-chmod chmod "$_TMPROOT" "docker is not the working fake" <<'EOF'
#!/bin/bash
exit 0
EOF
    if [ -n "${BOXA_TEST_NOEXEC_DIR:-}" ]; then
        assert_setup_stops noexec none "$BOXA_TEST_NOEXEC_DIR" \
            "docker is not the working fake" </dev/null
    else
        printf 'SKIP  broken setup, noexec: BOXA_TEST_NOEXEC_DIR is not set\n'
    fi
fi

# ---------------------------------------------------------------------------
# Success
# ---------------------------------------------------------------------------

run_build success 0 0
assert_eq "success: exit status" 0 "$STATUS"
assert_contains "success: build was called" "build -t " "$CALLS"
assert_contains "success: image summary" "Image: fake-summary" "$OUT"
assert_contains "success: old image notice" "Removing old boxa image (sha-old)..." "$OUT"
assert_contains "success: old image removed" "rmi sha-old" "$CALLS"
assert_contains "success: dangling image removed" "rmi sha-dangling" "$CALLS"
assert_contains "success: running Container notice" "still running the previous image" "$OUT"
assert_contains "success: running Container listed" "  - boxa-demo" "$OUT"
assert_not_contains "success: other Container not listed" "unrelated" "$OUT"
assert_not_contains "success: no cache heading" "Build cache usage" "$OUT"
assert_not_contains "success: no skipped message" "skipped" "$OUT"
assert_no_scan "success"

run_build tagged 0 1
assert_eq "tagged old image: exit status" 0 "$STATUS"
assert_not_contains "tagged old image: kept" "rmi sha-old" "$CALLS"
assert_no_scan "tagged old image"

# ---------------------------------------------------------------------------
# Failure
# ---------------------------------------------------------------------------

run_build failure 17 0
assert_eq "failure: status of docker build" 17 "$STATUS"
assert_contains "failure: build was called" "build -t " "$CALLS"
assert_not_contains "failure: no Done line" "=== Done ===" "$OUT"
assert_not_contains "failure: no image summary" "Image: " "$OUT"
assert_not_contains "failure: no cache heading" "Build cache usage" "$OUT"
assert_not_contains "failure: no image removed" "rmi " "$CALLS"
assert_no_scan "failure"

echo ""
if [ "$fail_count" -gt 0 ]; then
    printf '%d assertion(s) failed\n' "$fail_count"
    exit 1
fi
echo "All assertions passed"
