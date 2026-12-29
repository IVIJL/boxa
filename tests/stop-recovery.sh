#!/bin/bash
# Plain-bash assertions for lib/stop-recovery.sh alone: the clock of the countdown,
# the lines of the report and what the controller makes of them. No Docker and no
# terminal. tests/test_stop_recovery_pty.py runs the whole command.
# Usage: bash tests/stop-recovery.sh
#
# The variables of the controller are set here and read there.
# shellcheck disable=SC2034

set -u

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source-path=SCRIPTDIR source=../lib/deadline.sh disable=SC1091
source "$REPO_DIR/lib/deadline.sh"
# shellcheck source-path=SCRIPTDIR source=../lib/stop-recovery.sh disable=SC1091
source "$REPO_DIR/lib/stop-recovery.sh"

pass_count=0
fail_count=0
assert_eq() {
    if [ "$2" = "$3" ]; then
        printf 'PASS  %s\n' "$1"
        pass_count=$((pass_count + 1))
    else
        printf 'FAIL  %s\n      expected: %q\n      actual: %q\n' "$1" "$2" "$3"
        fail_count=$((fail_count + 1))
    fi
}

# --- The numbers --------------------------------------------------------------

assert_eq "the window has 120 s" 120000 "$BOXA_STOP_RECOVERY_MS"
assert_eq "the grace of the emergency stop is 10 s" 10 "$BOXA_STOP_FORCE_GRACE_S"
assert_eq "the limit of the inner cleanup is unchanged" "120000 60000" \
    "$BOXA_STOP_CLEANUP_MIN_MS $BOXA_STOP_CLEANUP_MARGIN_MS"

# --- The clock ----------------------------------------------------------------

recover_now=0
# shellcheck disable=SC2218 # The one of the library, sourced above. The fake comes later.
_boxa::recover_clock
first="$recover_now"
read -r uptime _ < /proc/uptime
assert_eq "the real clock is the uptime of the host" 1 \
    "$((first > 0 && 10#${uptime%.*} * 1000 + 999 - first >= 0 && 10#${uptime%.*} * 1000 - first <= 1000))"
printf '7.00 0.00\n' > "${TMPDIR:-/tmp}/recovery-uptime.$$"
# shellcheck disable=SC2030,SC2031 # Only this subshell has it.
other="$(export BOXA_UPTIME_FILE="${TMPDIR:-/tmp}/recovery-uptime.$$"; _boxa::recover_clock; echo "$recover_now")"
rm -f "${TMPDIR:-/tmp}/recovery-uptime.$$"
assert_eq "no variable gives it another clock" 1 "$((other >= first && other != 7000))"

# From here on the clock is the variable `clock`, `bad` for one without an answer.
_boxa::recover_clock() { [ "$clock" != bad ] || return 1; recover_now="$clock"; }
# charge <left> <time before> <time now>: what is left, or `bad`.
charge() {
    local clock="$3" recover_now="$2"
    local -a window_left=([1]="$1") window_next=([1]=15000)
    if _boxa::recover_charge; then echo "${window_left[1]}"; else echo bad; fi
}
assert_eq "a sample takes its time" 119800 "$(charge 120000 1000 1200)"
assert_eq "119.999 s are not 120 s" 1 "$(charge 200 1000 1199)"
assert_eq "120 s are" 0 "$(charge 200 1000 1200)"
assert_eq "the same time again takes nothing" 200 "$(charge 200 1000 1000)"
assert_eq "a gap that nobody could see counts 5 s at most" 115000 "$(charge 120000 1000 9000000)"
assert_eq "a gap of 5 s counts in full" 115000 "$(charge 120000 1000 6000)"
assert_eq "a clock that went back is no clock" bad "$(charge 120000 1000 999)"
assert_eq "a clock without an answer is no clock" bad "$(charge 120000 1000 bad)"

# --- The report ---------------------------------------------------------------

id="$(printf 'a%.0s' {1..64})"
other_id="$(printf 'b%.0s' {1..64})"
valid() { if [[ "$1" =~ $_BOXA_RECOVER_LINE ]]; then echo yes; else echo no; fi; }
while IFS= read -r line; do
    assert_eq "valid: $line" yes "$(valid "boxa-stop 1 $id $line")"
done <<'EOT'
step outer
long 700 500
browser files-unknown
stalled probe-silent 10 0 123456
stalled cleanup-lost 0 300 123456
eligible direct
eligible 8:48/77
recheck done-255
emergency sent
result stopped
EOT
while IFS= read -r line; do
    assert_eq "not valid: $line" no "$(valid "$line")"
done <<EOT

boxa-stop 2 $id step outer
boxa-stop 1 ${id:1} step outer
boxa-stop 1 $id step force
boxa-stop 1 $id step outer now
boxa-stop 1 $id  step outer
boxa-stop 1 $id stalled probe-silent 10 0
boxa-stop 1 $id stalled anything 10 0 123
boxa-stop 1 $id stalled probe-silent -1 0 123
boxa-stop 1 $id eligible 8:48
boxa-stop 1 $id recheck done-0001
boxa-stop 1 $id emergency
incomplete boxa-stop 1 $id step outer
EOT

# after <line>...: feed the controller and print what it knows.
after() {
    local recover_broken='' recover_failed='' recover_stalled='' recover_shown='' recover_tty=''
    local line
    local -a job_kind=() job_target=()
    local -A target_record=([$id]=x) target_step=() target_stall=() target_waits=()
    local -A target_look=() target_recheck=() target_forced=()
    for line in "$@"; do _boxa::recover_event "$line" 2>/dev/null; done
    echo "broken=$recover_broken waits=${#target_waits[@]} step=${target_step[$id]:-} forced=${target_forced[$id]:-}"
}
stall="boxa-stop 1 $id stalled"
assert_eq "a stall asks for a window" "broken= waits=1 step=prepare forced=" \
    "$(after "boxa-stop 1 $id step prepare" "$stall probe-silent 10 0 1")"
assert_eq "a stall after an outer stop never does" "broken=1 waits=0 step=outer forced=" \
    "$(after "boxa-stop 1 $id step outer" "$stall cleanup-lost 0 0 1")"
assert_eq "a second stall of a cleanup never does" "broken=1 waits=1 step= forced=" \
    "$(after "$stall cleanup-silent 120 0 1" "$stall cleanup-silent 120 0 1")"
assert_eq "a line about another Container breaks the report" "broken=1 waits=0 step= forced=" \
    "$(after "boxa-stop 1 $other_id step outer")"
assert_eq "an unknown line breaks the report" "broken=1 waits=0 step= forced=" "$(after "boxa-stop 3 hello")"
assert_eq "a sent emergency stop is remembered" "broken= waits=0 step= forced=sent" \
    "$(after "boxa-stop 1 $id emergency sent")"
assert_eq "the end of an unknown job is nothing" "broken= waits=0 step= forced=" "$(after "end 123")"

# --- The owner ----------------------------------------------------------------

if _boxa::recover_in_foreground; then found=yes; else found=no; fi
assert_eq "a script is not typed at a prompt" no "$found"

echo
echo "$pass_count passed, $fail_count failed"
[ "$fail_count" -eq 0 ]
