# shellcheck shell=bash
# The variables of a target are shared with docker-run.sh, see below.
# shellcheck disable=SC2034,SC2154
# =============================================================================
# The recovery of an interactive `boxa stop` (ADR 0035, tenth amendment)
# =============================================================================
# A healthy stop only passes through here. When the preparation inside a
# Container cannot finish and nothing confirms a failure, the owner sees why and a
# countdown of 120 s, and can look again, stop it by force at once, or cancel.
# When it ends without an answer, the one verified emergency stop of `--force` is
# sent. A trustworthy end of the preparation goes on with the ordinary stop.
#
# Who does what:
#   - This shell, the main one, is the controller. It alone reads the terminal, has
#     the clock and decides. It never waits for Docker. Everything is decided in
#     one place, one after another, so exactly one of the end of the preparation, a
#     cancel, the choice of the owner and the end of the countdown wins.
#   - The work runs in jobs, each one in a process group of its own and without
#     terminal input, as in _boxa::run_guarded. The first job is the ordinary stop
#     of all targets. A stalled target leaves it, the others go on. Then the target
#     has at most one job at a time: `check` before the window, `recheck` in it,
#     and `resume` or `act` after it.
#   - The jobs report on a pipe with the lines of _boxa::stop_report. A line that
#     is not exactly one of them ends every window without an emergency stop.
#
# Who counts as the owner: _boxa::recover_in_foreground and run_stop in
# docker-run.sh. A terminal alone does not show a person. The ADR has the limits.
#
# More lines of the report, from the jobs here:
#   boxa-stop 1 <full ID> eligible <direct|<major>:<minor>/<inode>>
#   boxa-stop 1 <full ID> recheck <same|ready|ended|done-<status>>
#   boxa-stop 1 <full ID> emergency <sent|stopped|pending|refused|unknown>
#   end <PID>            a job has ended
#
# T3 Lab has a controller of its own (scripts/t3-host-lab/stopping.py) and runs the
# same jobs one at a time through _boxa::recover_step at the end of this file. One
# more line is only for it:
#   boxa-stop 1 <full ID> blocked <docker|state|owner>
#
# The steps of the stop, their texts and the variables of a target (stop_*,
# force_*, inner_*, stall_*) are in docker-run.sh.
# =============================================================================

_BOXA_RECOVER_LINE='^boxa-stop 1 ([0-9a-f]{64}) (step (check|prepare|inner|outer|remove)'
_BOXA_RECOVER_LINE+='|long [0-9]{1,12} [0-9]{1,9}'
_BOXA_RECOVER_LINE+='|browser (processes|display-grant|firewall-rule|files|files-unknown|unknown)'
_BOXA_RECOVER_LINE+='|stalled (probe-silent|probe-lost|grace-unreadable|helper-silent|helper-lost|helper-unusable|helper-missing|helper-failed|cleanup-silent|cleanup-lost) [0-9]{1,9} [0-9]{1,9} [0-9]{1,40}'
_BOXA_RECOVER_LINE+='|eligible (direct|[0-9]{1,10}:[0-9]{1,10}/[0-9]{1,20})'
_BOXA_RECOVER_LINE+='|recheck (same|ready|ended|done-(0|[1-9][0-9]{0,2}))'
_BOXA_RECOVER_LINE+='|emergency (sent|stopped|pending|refused|unknown)'
_BOXA_RECOVER_LINE+='|result (stopped|stopped-errors|gone|changed|unknown|unverified|refused|no-grace|no-helper))$'

# --- The owner and the clock -------------------------------------------------

# True when an interactive shell started this very process as its foreground job on
# this terminal, that is when the command was typed at its prompt: the process leads
# its own process group, that group has the terminal, and its parent leads the
# session. A command in a script or a pipe, a background job, and a program that
# opened a terminal for `boxa` alone do not look like that.
_boxa::recover_in_foreground() {
    local line='' parent group session terminal foreground
    { read -r line < "/proc/$$/stat"; } 2>/dev/null || return 1
    read -r _ parent group session terminal foreground _ <<< "${line##*) }"
    [ "$group" = "$$" ] && [ "$foreground" = "$$" ] && [ "$terminal" != 0 ] \
        && [ "$session" != "$$" ] && [ "$session" = "$parent" ]
}

# Read the monotonic clock of the host in ms into recover_now of the caller.
# There is no other clock: the wall clock can jump, and no variable changes the
# file. So macOS has no recovery window.
_boxa::recover_clock() {
    local raw=''
    { read -r raw _ < /proc/uptime; } 2>/dev/null || return 1
    [[ "$raw" =~ ^([0-9]{1,12})\.([0-9]{2})$ ]] || return 1
    recover_now=$((10#${BASH_REMATCH[1]} * 1000 + 10#${BASH_REMATCH[2]} * 10))
}

# May this command get a recovery window? Asked once before the work.
_boxa::recover_allowed() {
    local recover_now
    [ -t 1 ] && picker::has_terminal && _boxa::recover_in_foreground && _boxa::recover_clock
}

# Take the time since the last sample from every countdown. Time that nobody could
# see it does not count: after a gap, for example of a suspended machine or a
# stopped job, only BOXA_STOP_RECOVERY_GAP_MS does. Returns 1 for a clock that
# cannot be read or went back.
_boxa::recover_charge() {
    local before="$recover_now" passed index
    _boxa::recover_clock || return 1
    [ "$recover_now" -ge "$before" ] || return 1
    passed=$((recover_now - before))
    [ "$passed" -le "$BOXA_STOP_RECOVERY_GAP_MS" ] || passed="$BOXA_STOP_RECOVERY_GAP_MS"
    for index in "${!window_left[@]}"; do
        window_left[index]=$((window_left[index] - passed))
        window_next[index]=$((window_next[index] - passed))
    done
}

# --- The terminal ------------------------------------------------------------

# Keys count without Enter while a window is open.
_boxa::recover_terminal_raw() {
    local size=''
    [ -z "$recover_saved" ] || return 0
    size="$(stty size <&"$recover_tty" 2>/dev/null)" || size=''
    if [[ "$size" =~ ^[0-9]+\ ([0-9]{2,4})$ ]]; then recover_columns="${BASH_REMATCH[1]}"; fi
    recover_saved="$(stty -g <&"$recover_tty" 2>/dev/null)" || recover_saved=''
    [ -z "$recover_saved" ] \
        || stty -icanon -echo min 1 time 0 <&"$recover_tty" 2>/dev/null || true
}

_boxa::recover_terminal_restore() {
    _boxa::recover_clear
    [ -z "$recover_saved" ] || stty "$recover_saved" <&"$recover_tty" 2>/dev/null || true
    recover_saved=''
}

_boxa::recover_clear() {
    [ -n "$recover_shown" ] || return 0
    printf '\r%*s\r' "${#recover_shown}" '' 2>/dev/null 1>&"$recover_tty" || true
    recover_shown=''
}

# The countdown is one line that is written over itself.
_boxa::recover_draw() {
    local index text='' name keys="[s] stop now  [c] cancel"
    [ "${#window_left[@]}" -gt 0 ] || return 0
    for index in "${!window_left[@]}"; do
        name="${window_name[index]}"
        [ "${#window_left[@]}" -eq 1 ] || name="$index) $name"
        text+="${text:+, }$name $(((window_left[index] + 999) / 1000)) s"
    done
    [ "${#window_left[@]}" -eq 1 ] || keys="[1-9] stop one now  [c] cancel all"
    text="Emergency stop in: $text  [r] check again  $keys"
    text="${text:0:recover_columns - 1}"
    [ "$text" != "$recover_shown" ] || return 0
    printf '\r%-*s' "${#recover_shown}" "$text" 2>/dev/null 1>&"$recover_tty" || true
    recover_shown="$text"
}

# Usage: _boxa::recover_say <text>
_boxa::recover_say() {
    _boxa::recover_clear
    printf '%s\n' "$1" >&2 || true
}

# Read all keys that wait already. A cancel among them counts, the others do not.
# Returns 1 when there was none. With `drop` nothing counts.
# Usage: _boxa::recover_drain [drop]
_boxa::recover_drain() {
    local key count=0
    while [ "$count" -lt 4096 ] && read -r -t 0 -u "$recover_tty"; do
        key=''
        IFS= read -r -s -n 1 -t 0.05 -u "$recover_tty" key || break
        count=$((count + 1))
        case "${1:-}$key" in [cCqQ]) _boxa::recover_ask_cancel ;; esac
    done
    [ "$count" -gt 0 ]
}

_boxa::recover_ask_cancel() { [ -n "$recover_cancel" ] || recover_cancel=asked; }

# --- Jobs --------------------------------------------------------------------

# Usage: _boxa::recover_start <kind> <full ID or empty> <function> [args...]
_boxa::recover_start() {
    local kind="$1" id="$2" pid
    shift 2
    [ -z "$recover_cancel" ] || return 0
    recover_starting=1
    set -m
    (
        set +m
        # As in _boxa::run_guarded. Only the controller may read the terminal.
        trap '' TTOU TTIN
        exec {recover_tty}>&-
        trap 'printf "end %s\n" "$BASHPID" >&"$recover_events"' EXIT
        "$@"
    ) </dev/null &
    pid=$!
    set +m
    job_kind[pid]="$kind" job_target[pid]="$id"
    recover_starting=''
    [ -z "$recover_caught" ] || _boxa::recover_abort "$recover_caught"
}

# Kill a job and take what it still reported.
# Usage: _boxa::recover_kill <pid>
_boxa::recover_kill() {
    kill -TERM -- "-$1" 2>/dev/null || true
    _boxa::recover_wait "$1"
    unset "job_kind[$1]" "job_target[$1]"
    _boxa::recover_take_events
}

# Wait for a job that has ended or gets killed. A signal to this shell ends `wait`
# too early, then ask again. Sets recover_rc.
_boxa::recover_wait() {
    local signals
    while :; do
        signals="$recover_signals" recover_rc=0
        { wait "$1"; } 2>/dev/null || recover_rc=$?
        [ "$recover_signals" -ne "$signals" ] || return 0
    done
}

# Print the PID of the job of <full ID>, if there is one, into recover_pid.
_boxa::recover_job_of() {
    local pid
    recover_pid=''
    for pid in "${!job_kind[@]}"; do
        [ "${job_target[pid]}" != "$1" ] || recover_pid="$pid"
    done
}

# Runs in the traps of _boxa::recover_run.
_boxa::recover_signal() {
    recover_signals=$((recover_signals + 1))
    if [ "$1" = INT ] && [ -n "$recover_stalled" ] && [ -z "$recover_cancel" ]; then
        recover_cancel=asked
    elif [ -n "$recover_starting" ]; then
        # The new job is not in the list yet.
        recover_caught="$1"
    else
        _boxa::recover_abort "$1"
    fi
}

# End all jobs and then this shell by the same signal, as _boxa::guard_interrupted
# does. Nothing is started after it.
_boxa::recover_abort() {
    local pid
    trap - HUP INT TERM
    for pid in "${!job_kind[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || true; done
    _boxa::recover_terminal_restore
    kill "-$1" "$BASHPID"
}

# --- Events ------------------------------------------------------------------

_boxa::recover_take_events() {
    local line
    while read -r -t 0 -u "$recover_events"; do
        line=''
        IFS= read -r -t 1 -u "$recover_events" line || line="incomplete $line"
        _boxa::recover_event "$line"
    done
}

_boxa::recover_event() {
    local line="$1" id what value rest
    if [[ "$line" =~ ^end\ ([0-9]{1,10})$ ]]; then
        [ -z "${job_kind[${BASH_REMATCH[1]}]:-}" ] || _boxa::recover_ended "${BASH_REMATCH[1]}"
        return 0
    fi
    if [[ ! "$line" =~ $_BOXA_RECOVER_LINE ]] || [ -z "${target_record[${BASH_REMATCH[1]}]:-}" ]; then
        _boxa::recover_broken
        return 0
    fi
    read -r _ _ id what value rest <<< "$line"
    case "$what" in
        step) target_step[$id]="$value" ;;
        result) target_step[$id]=result ;;
        eligible) target_look[$id]="$value" ;;
        recheck) target_recheck[$id]="$value" ;;
        emergency) target_forced[$id]="$value" ;;
        stalled)
            recover_stalled=1
            # After an outer stop nothing may open a window, and a cleanup is
            # started only once.
            case "${target_step[$id]:-}:${target_stall[$id]:-}" in
                outer:*|remove:*|result:*|*:cleanup-*)
                    _boxa::recover_broken
                    return 0
                    ;;
            esac
            target_stall[$id]="$value $rest"
            target_waits[$id]=1
            ;;
    esac
}

# The report does not have the expected form, so what the jobs did is not known.
_boxa::recover_broken() {
    [ -z "$recover_broken" ] || return 0
    recover_broken=1 recover_failed=1
    _boxa::recover_say "The internal report of the stop has an unexpected form. No emergency stop is started."
}

# A job has ended. Its last lines were read before.
# Usage: _boxa::recover_ended <pid>
_boxa::recover_ended() {
    local kind="${job_kind[$1]}" id="${job_target[$1]}" state
    _boxa::recover_wait "$1"
    unset "job_kind[$1]" "job_target[$1]"
    case "$kind:$recover_rc" in
        *:"$BOXA_STOP_STALLED")
            # Without its line nobody knows which target stalled.
            [ -n "$recover_stalled" ] || recover_failed=1
            ;;
        main:0|resume:0) ;;
        check:0|recheck:0|act:0)
            state="${target_recheck[$id]:-}"
            unset "target_recheck[$id]"
            case "$state" in
                ''|same)
                    case "$kind" in
                        check) _boxa::recover_open "$id" ;;
                        act) ;;
                        *) window_next[${target_window[$id]}]="$BOXA_STOP_RECOVERY_RECHECK_MS" ;;
                    esac
                    ;;
                *) _boxa::recover_resume_target "$id" "$state" ;;
            esac
            ;;
        # The job has said why. Gone is no failure, as in the ordinary stop.
        *)
            [ "$recover_rc" -eq "$BOXA_STOP_GONE" ] || recover_failed=1
            [ -z "$id" ] || _boxa::recover_close "$id"
            ;;
    esac
}

# A job that was killed leaves no line. Read the others first: such a job can have
# written its last lines right before.
_boxa::recover_reap() {
    local pid
    for pid in "${!job_kind[@]}"; do
        ! kill -0 "$pid" 2>/dev/null || continue
        _boxa::recover_take_events
        [ -z "${job_kind[pid]:-}" ] || _boxa::recover_ended "$pid"
    done
}

# --- Windows -----------------------------------------------------------------

# Start the check of every target that stalled since the last look.
_boxa::recover_check_stalled() {
    local id reason rest
    for id in "${!target_waits[@]}"; do
        # The job that stalled it may need a moment to end.
        _boxa::recover_job_of "$id"
        [ -z "$recover_pid" ] || continue
        unset "target_waits[$id]"
        if [ -n "$recover_broken" ]; then
            _boxa::recover_explain "$id"
            continue
        fi
        if [ -z "${target_window[$id]:-}" ]; then
            recover_windows=$((recover_windows + 1))
            target_window[$id]="$recover_windows"
        fi
        # What was left when the target answered for a moment is not given again. A
        # cleanup that ran since then gets its own window, and first the rest of its
        # time limit, because the configured grace of the services is in it.
        read -r reason _ rest _ <<< "${target_stall[$id]}"
        case "$reason" in
            cleanup-*) target_left[$id]=$((BOXA_STOP_RECOVERY_MS + rest * 1000)) ;;
            *) target_left[$id]="${target_left[$id]:-$BOXA_STOP_RECOVERY_MS}" ;;
        esac
        unset "target_look[$id]" "target_recheck[$id]"
        _boxa::recover_start check "$id" _boxa::recover_check "${target_record[$id]}" \
            "${target_stall[$id]}" "$(((${target_left[$id]} + 999) / 1000))"
    done
}

# The target is verified and the reason is on the screen. Count from now on.
_boxa::recover_open() {
    local id="$1" index="${target_window[$1]}"
    if [ -n "$recover_broken" ] || [ -z "${target_look[$id]:-}" ]; then
        _boxa::recover_broken
        _boxa::recover_explain "$id"
        return 0
    fi
    if ! _boxa::recover_charge; then
        _boxa::recover_bad_clock
        _boxa::recover_explain "$id"
        return 0
    fi
    # What was typed before the first window was shown answers nothing.
    if [ "${#window_left[@]}" -eq 0 ]; then
        _boxa::recover_terminal_raw
        _boxa::recover_drain drop || true
    fi
    window_left[index]="${target_left[$id]}" window_next[index]="$BOXA_STOP_RECOVERY_RECHECK_MS"
    window_id[index]="$id"
    IFS='|' read -r _ "window_name[index]" _ <<< "${target_record[$id]}"
    _boxa::recover_draw
}

# Close the window of <full ID>, if it has one, and end a look that still runs.
_boxa::recover_close() {
    local id="$1" index="${target_window[$1]:-}"
    if [ -z "$index" ] || [ -z "${window_left[index]:-}" ]; then return 0; fi
    target_left[$id]="${window_left[index]}"
    unset "window_left[$index]" "window_next[$index]"
    _boxa::recover_job_of "$id"
    [ -z "$recover_pid" ] || _boxa::recover_kill "$recover_pid"
    if [ "${#window_left[@]}" -eq 0 ]; then _boxa::recover_terminal_restore; fi
}

# The preparation has a trustworthy end now, or can start again without a repeat of
# any work. The ordinary stop goes on.
_boxa::recover_resume_target() {
    local id="$1" state="$2" name
    _boxa::recover_close "$id"
    IFS='|' read -r _ name _ <<< "${target_record[$id]}"
    [ -z "$recover_cancel" ] || return 0
    case "$state" in
        ready) _boxa::recover_say "$name answers again. The ordinary stop goes on." ;;
        ended) _boxa::recover_say "$name has ended by itself. The ordinary stop goes on." ;;
        *) _boxa::recover_say "The inner cleanup of $name has finished. The ordinary stop goes on." ;;
    esac
    _boxa::recover_start resume "$id" _boxa::recover_resume "${target_record[$id]}" "$state"
}

# Say in this shell why a target is left as it is. It counts as a failure.
_boxa::recover_explain() {
    recover_failed=1
    _boxa::recover_clear
    _boxa::recover_note "${target_record[$1]}" "${target_stall[$1]}"
}

# End all windows without an emergency stop.
# Usage: _boxa::recover_give_up <reason>
_boxa::recover_give_up() {
    local index id
    _boxa::recover_say "$1 No emergency stop was started."
    for index in "${!window_left[@]}"; do
        id="${window_id[index]}"
        _boxa::recover_close "$id"
        _boxa::recover_explain "$id"
    done
    recover_failed=1
}

_boxa::recover_bad_clock() {
    _boxa::recover_give_up "The monotonic clock of this host cannot be read or went back, so there is no countdown."
}

# The choice of the owner or the end of the countdown: start the emergency stop of
# one window. This is the only place that does. What came in until now goes first:
# an end of the preparation, a cancel, a signal.
# Usage: _boxa::recover_commit <window>
_boxa::recover_commit() {
    local index="$1" id="${window_id[$1]}" state
    _boxa::recover_take_events
    _boxa::recover_drain || true
    if [ -n "$recover_cancel" ] || [ -n "$recover_broken" ] || [ -z "${window_left[index]:-}" ]; then
        return 0
    fi
    if ! picker::has_terminal || ! _boxa::recover_in_foreground; then
        _boxa::recover_give_up "The command does not run in the foreground of its terminal any more."
        return 0
    fi
    _boxa::recover_close "$id"
    # A look that ran until now can have found the end, and a signal can have come.
    state="${target_recheck[$id]:-}"
    unset "target_recheck[$id]"
    if [ -n "$recover_cancel" ] || [ -n "$recover_broken" ]; then return 0; fi
    case "$state" in
        ''|same) ;;
        *)
            _boxa::recover_resume_target "$id" "$state"
            return 0
            ;;
    esac
    _boxa::recover_start act "$id" _boxa::recover_act "${target_record[$id]}" "${target_look[$id]}"
}

# Usage: _boxa::recover_look_again <window> <by hand>
_boxa::recover_look_again() {
    local id="${window_id[$1]}"
    _boxa::recover_job_of "$id"
    [ -z "$recover_pid" ] || return 0
    _boxa::recover_start recheck "$id" _boxa::recover_recheck "${target_record[$id]}" \
        "${target_stall[$id]}" "$2"
}

# Usage: _boxa::recover_key <key>
_boxa::recover_key() {
    local index
    # Several characters at once are a paste or a key like an arrow, no choice.
    ! _boxa::recover_drain || return 0
    [ -z "$recover_cancel" ] || return 0
    case "$1" in
        [rR])
            for index in "${!window_left[@]}"; do
                _boxa::recover_say "Checking ${window_name[index]} again..."
                _boxa::recover_look_again "$index" true
            done
            ;;
        [sS])
            if [ "${#window_left[@]}" -eq 1 ]; then
                for index in "${!window_left[@]}"; do _boxa::recover_commit "$index"; done
            else
                _boxa::recover_say "Several Projects wait. Press the number of the one to stop by force now."
            fi
            ;;
        [1-9]) [ -z "${window_left[$1]:-}" ] || _boxa::recover_commit "$1" ;;
    esac
}

# One round while a window is open.
_boxa::recover_round() {
    local key='' status=0 index
    IFS= read -r -s -n 1 -t "$recover_tick" -u "$recover_tty" key || status=$?
    _boxa::recover_take_events
    _boxa::recover_reap
    if [ "$status" -gt 0 ] && [ "$status" -le 128 ]; then
        _boxa::recover_give_up "The terminal is gone."
        return 0
    fi
    case "$key" in [cCqQ]) _boxa::recover_ask_cancel ;; esac
    if [ "$status" -eq 0 ] && [ "${#window_left[@]}" -gt 0 ]; then _boxa::recover_key "$key"; fi
    if [ -n "$recover_cancel" ] || [ "${#window_left[@]}" -eq 0 ]; then return 0; fi
    if [ -n "$recover_broken" ]; then
        _boxa::recover_give_up "The state of the stop is not known."
        return 0
    fi
    if ! _boxa::recover_charge; then
        _boxa::recover_bad_clock
        return 0
    fi
    for index in "${!window_left[@]}"; do
        [ -n "${window_left[index]:-}" ] || continue
        if [ "${window_left[index]}" -le 0 ]; then
            _boxa::recover_commit "$index"
        elif [ "${window_next[index]}" -le 0 ]; then
            _boxa::recover_look_again "$index" false
        fi
    done
    _boxa::recover_draw
}

# --- Cancel ------------------------------------------------------------------

# End everything that is not sent yet. Only the watch over an emergency stop that
# may have reached Docker goes on, it has its own limit.
_boxa::recover_cancel_all() {
    local pid
    recover_cancel="done"
    window_left=() window_next=() target_waits=()
    _boxa::recover_terminal_restore
    _boxa::recover_take_events
    for pid in "${!job_kind[@]}"; do
        if [ "${job_kind[pid]:-}" = act ] && [ "${target_forced[${job_target[pid]}]:-}" = sent ]; then
            continue
        fi
        [ -z "${job_kind[pid]:-}" ] || _boxa::recover_kill "$pid"
    done
}

# Say for each target what was already done or sent.
_boxa::recover_report_cancel() {
    local id name
    echo "Cancelled. Nothing more is stopped, and nothing is started again." >&2
    for id in "${recover_order[@]}"; do
        IFS='|' read -r _ name _ <<< "${target_record[$id]}"
        case "${target_forced[$id]:-}:${target_step[$id]:-}" in
            stopped:*|pending:*|refused:*|unknown:*) ;; # its job has said it
            sent:*|:outer|:remove) _boxa::run_guarded _boxa::recover_observe "${target_record[$id]}" ;;
            :result) echo "  $name: its stop had finished before." >&2 ;;
            :inner)
                echo "  $name: no outer stop was sent. Its inner cleanup had started and can still go on inside." >&2 ;;
            :prepare)
                echo "  $name: no outer stop was sent. The closeout of Allow-for and Agent-browser had begun." >&2 ;;
            *) echo "  $name: no stop was sent." >&2 ;;
        esac
    done
}

# --- The controller ----------------------------------------------------------

# Run the ordinary stop as _boxa::run_guarded does, with a recovery for the
# targets in <args> that stall. The status goes into _BOXA_GUARDED_RC.
# Resets the traps for HUP, INT and TERM.
# Usage: _boxa::recover_run <function> [args...]
_boxa::recover_run() {
    local recover_tty='' recover_events='' recover_now=0 recover_tick recover_columns=80
    local recover_saved='' recover_shown='' recover_cancel='' recover_caught=''
    local recover_starting='' recover_stalled='' recover_broken=''
    local recover_failed='' recover_signals=0 recover_windows=0 recover_rc=0 recover_pid=''
    local argument signal line status
    local -a job_kind=() job_target=() recover_order=()
    local -a window_left=() window_next=() window_id=() window_name=()
    local -A target_record=() target_step=() target_stall=() target_waits=() target_window=()
    local -A target_look=() target_left=() target_recheck=() target_forced=()

    # The second one is a pipe that both sides can use and that has no end.
    if ! { exec {recover_tty}<>/dev/tty; } 2>/dev/null \
        || ! { exec {recover_events}<> <(:); } 2>/dev/null; then
        _boxa::run_guarded "$@"
        return 0
    fi
    printf -v recover_tick '%d.%03d' "$((BOXA_STOP_RECOVERY_TICK_MS / 1000))" \
        "$((BOXA_STOP_RECOVERY_TICK_MS % 1000))"
    for argument in "$@"; do
        [[ "$argument" =~ ^[0-9]+\|[^|]+\|([0-9a-f]{64})\| ]] || continue
        target_record[${BASH_REMATCH[1]}]="$argument"
        recover_order+=("${BASH_REMATCH[1]}")
    done
    _BOXA_BOUNDED_REPORT_FD="$recover_events" _BOXA_STOP_STALLS=window

    for signal in HUP INT TERM; do
        # shellcheck disable=SC2064 # The value is fixed now.
        trap "_boxa::recover_signal $signal" "$signal"
    done
    _boxa::recover_start main '' "$@"
    while [ "${#job_kind[@]}" -gt 0 ] || [ "${#window_left[@]}" -gt 0 ] \
        || { [ -z "$recover_cancel" ] && [ "${#target_waits[@]}" -gt 0 ]; }; do
        if [ "$recover_cancel" = asked ]; then
            _boxa::recover_cancel_all
        elif [ "${#window_left[@]}" -gt 0 ]; then
            _boxa::recover_round
        else
            # Nothing but the report can happen, so a healthy stop waits for nothing
            # else. A signal right before `read` does not wake it, a second does.
            line='' status=0
            IFS= read -r -t 1 -u "$recover_events" line || status=$?
            [ "$status" -ne 0 ] || _boxa::recover_event "$line"
            _boxa::recover_take_events
            _boxa::recover_reap
        fi
        if [ -z "$recover_cancel" ]; then _boxa::recover_check_stalled; fi
    done
    trap - HUP INT TERM

    _boxa::recover_terminal_restore
    _BOXA_BOUNDED_REPORT_FD='' _BOXA_STOP_STALLS=''
    exec {recover_tty}>&- {recover_events}>&-
    _BOXA_GUARDED_RC=0
    if [ -n "$recover_cancel" ]; then
        _boxa::recover_report_cancel
        recover_failed=1
    elif [ -n "$recover_stalled" ] && [ "${#target_forced[@]}" -eq 0 ] && [ -z "$recover_broken" ]; then
        # The first job left this to the end. Once an emergency stop was sent, Traefik
        # and DNS stay, however it ended.
        _boxa::run_guarded stop_idle_shared_containers
    fi
    [ -z "$recover_failed" ] || _BOXA_GUARDED_RC=1
}

# --- What the jobs do --------------------------------------------------------

# The note of the ordinary stop for a target that stalled.
# Usage: _boxa::recover_note <target record> <stall>
_boxa::recover_note() {
    local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why stop_clean=false
    local stall_label stall_text stall_undone stall_check stall_next reason number
    _boxa::stop_load_target "$1"
    read -r reason number _ <<< "$2"
    _boxa::stop_stall_text "$reason" "$number"
    _boxa::stop_note "$stall_label" "$stall_text" "$stall_undone" "$stall_check"
}

# Is the target a running Container that the emergency stop may stop? This is its
# first half, only from outside and without a word from inside. Sets the force_*
# variables of the caller. Returns 1 after it said why not.
_boxa::recover_identify() {
    local identified
    force_container="$stop_name" force_project="${stop_name#boxa-}"
    _boxa::deadline_start "$BOXA_STOP_FORCE_TOTAL_MS"
    identified="$(_boxa::stop_force_identify)" || return 1
    if ! _boxa::stop_force_take "$identified"; then
        _boxa::stop_force_note UNVERIFIED \
            "$force_container is not verified as the Container of the Project $force_project: $force_reason." \
            "No stop was sent." "$force_container"
        return 1
    fi
    if [ "$force_id" != "$stop_id" ] || [ "$force_started" != "$stop_started" ]; then
        _BOXA_STOP_SEEN_ID="$force_id"
        _boxa::stop_note_changed
        return 1
    fi
}

# Before the window: the same run, and the full evidence of the emergency stop.
# Then say what a person has to know.
# Usage: _boxa::recover_check <target record> <stall> <seconds of the window>
_boxa::recover_check() {
    local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why stop_clean=false
    local force_project force_container force_answer force_reason force_id force_started
    local force_state force_path force_alias force_look
    local stall_label stall_text stall_undone stall_check stall_next
    local reason number rest rc=0 done_before wait_text="$3 s"
    _boxa::stop_load_target "$1"
    read -r reason number rest _ <<< "$2"

    _boxa::stop_recheck "The Container was not stopped or removed." || rc=$?
    [ "$rc" -ne "$BOXA_STOP_GONE" ] || return "$rc"
    if [ "$rc" -eq 0 ] && _boxa::stop_seen_ended; then
        _boxa::stop_report "$stop_id" recheck ended
        return 0
    fi
    if [ "$rc" -ne 0 ] || ! _boxa::recover_identify; then
        _boxa::recover_note "$1" "$2"
        echo "  No emergency stop is offered for it, the reason is above." >&2
        return 1
    fi

    _boxa::stop_stall_text "$reason" "$number"
    case "$reason" in
        probe-*|grace-*) done_before="nothing inside was started" ;;
        helper-failed) done_before="the inner Docker answered, the helper did not start" ;;
        helper-*) done_before="the inner Docker answered, no cleanup was started" ;;
        *) done_before="the inner cleanup was started, its end is not confirmed" ;;
    esac
    [ "$rest" -eq 0 ] || wait_text+=" ($rest s of it are left of the time limit of the cleanup)"
    cat >&2 <<EOT

STALLED: $stall_text
  Container:    $stop_name
  Full ID:      $stop_id
  Started:      $stop_started
  Project path: $force_path
  So far:       $done_before. No outer stop was sent.
  Next:         $stall_next
Boxa looks again every $((BOXA_STOP_RECOVERY_RECHECK_MS / 1000)) s and goes on with the ordinary stop as soon as it can.
Without an answer in $wait_text it stops this Container by force: one
docker stop with a grace of $BOXA_STOP_FORCE_GRACE_S s. All agents and terminals in it end. Services end
without their Compose shutdown and without their own stop grace. Writes in
progress and unsaved work can be lost. The Container and all volumes are kept.
  r = check again now, s = emergency stop now, c or Ctrl-C = cancel the command
EOT
    _boxa::stop_report "$stop_id" eligible "${force_look/ //}"
}

# In the window: is there a trustworthy end by now? Only reads, and starts no
# cleanup. That a Container answers does not say that a lost cleanup has finished:
# only the result that the cleanup itself left does.
# Usage: _boxa::recover_recheck <target record> <stall> <by hand>
_boxa::recover_recheck() {
    local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why stop_clean=false
    local inner_errors='' inner_step='' inner_nonce='' inner_rest=0 inner_grace='' inner_stdin=''
    local reason nonce rc=0 state=same why="It does not answer yet."
    local -a inner_helper=()
    _boxa::stop_load_target "$1"
    read -r reason _ _ nonce <<< "$2"
    _BOXA_STOP_STALLS=quiet

    _boxa::stop_inspect "$stop_name" || rc=$?
    if [ "$rc" -eq 0 ] && ! _boxa::stop_seen_same_run; then rc="$BOXA_STOP_CHANGED"; fi
    case "$rc" in
        0) ;;
        "$BOXA_STOP_CHANGED") _boxa::stop_note_changed; return "$rc" ;;
        "$BOXA_STOP_GONE") _boxa::stop_note_gone; return "$rc" ;;
        *) why="Docker gives no usable answer about it." ;;
    esac
    if [ "$rc" -eq 0 ] && _boxa::stop_seen_ended; then
        state=ended
    elif [ "$rc" -eq 0 ]; then
        case "$reason" in
            cleanup-*)
                why="Its inner cleanup has not reported an end."
                inner_nonce="$BASHPID$RANDOM$RANDOM$RANDOM"
                # shellcheck disable=SC2016 # Expanded by the bash in the Container.
                _boxa::stop_inner_step late 'none|done-(0|[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])' \
                    "$BOXA_DOCKER_PROBE_LIMIT_MS" /dev/null '
                    line=""
                    if [ -f "$1" ]; then read -r line < "$1"; fi
                    case "$line" in "done "[0-9]*) ack "done-${line#done }" ;; *) ack none ;; esac' \
                    "$(_boxa::stop_late_file "$nonce")" > /dev/null || rc=$?
                case "$rc:$_BOXA_STOP_ACK" in
                    0:none|0:done-126|0:done-127) ;;
                    0:*) state="$_BOXA_STOP_ACK" ;;
                esac
                ;;
            helper-failed)
                # Nothing shows from outside that it would start now.
                why="Its shutdown helper did not start."
                [ "$3" = false ] || state=ready
                ;;
            *)
                _boxa::stop_inner_ready || rc=$?
                case "$rc" in
                    0|"$BOXA_STOP_FAILED") state=ready ;;
                    "$BOXA_STOP_NO_GRACE") why="The stop grace of its Inner containers is still not known." ;;
                    "$BOXA_STOP_NO_HELPER") why="There is still no usable shutdown helper." ;;
                esac
                ;;
        esac
    fi
    if [ "$state" = same ] && [ "$3" = true ]; then
        # On a line of its own, the countdown is on this one.
        printf '\n%s: no change. %s\n' "$stop_name" "$why" >&2
    fi
    _boxa::stop_report "$stop_id" recheck "$state"
}

# The rest of the ordinary stop after the window.
# Usage: _boxa::recover_resume <target record> <ready|ended|done-<status>>
_boxa::recover_resume() {
    local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why
    local stop_clean=false stop_failed=false stop_stalled=false
    _boxa::stop_load_target "$1"
    case "$2" in
        ready) _boxa::stop_phase _boxa::stop_prepare_inner ;;
        ended|done-0) ;;
        *)
            _boxa::stop_note_failed_cleanup
            stop_failed=true
            ;;
    esac
    [ "$stop_outcome" -ne "$BOXA_STOP_STALLED" ] || return "$BOXA_STOP_STALLED"
    _boxa::stop_phase stop_outer_container single
    _boxa::stop_phase remove_outer_container
    _boxa::stop_owner_runs "$stop_name" || return 1
    if [ "$stop_outcome" -eq 0 ]; then
        echo "Stopped:$stop_name"
        _boxa::stop_note_browser_left "$stop_name"
    fi
    _boxa::stop_report_result
    if [ "$stop_failed" = true ] && [ "$stop_outcome" -eq 0 ]; then
        echo "ERROR: $stop_name had shutdown or inner cleanup errors." >&2
    fi
    [ "$stop_failed" = false ]
}

# The emergency stop after the window: all of the evidence again, the same run and
# the same directory as before, and then exactly what `--force` does after its
# confirmation.
# Usage: _boxa::recover_act <target record> <directory of the first look>
_boxa::recover_act() {
    local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why stop_clean=false
    local force_project force_container force_answer force_reason force_id force_started
    local force_state force_path force_alias force_look
    local force_skipped="  Not done or not confirmed: the inner cleanup. Skipped: the archive of OOM events,
  the removal, and the cleanup of routes and of idle Traefik and DNS."
    _boxa::stop_load_target "$1"
    # One that ended by itself since the last look needs no force.
    if _boxa::stop_inspect "$stop_name" && _boxa::stop_seen_same_run && _boxa::stop_seen_ended; then
        _boxa::stop_report "$stop_id" recheck ended
        return 0
    fi
    _boxa::recover_identify || return 1
    if [ "${force_look/ //}" != "$2" ]; then
        _boxa::stop_force_note UNVERIFIED \
            "The Project path of $force_container is not the directory of the first look any more." \
            "No stop was sent."
        return 1
    fi
    _boxa::stop_force_confirmed
}

# After a cancel: what became of a stop that may have reached Docker?
# Usage: _boxa::recover_observe <target record>
_boxa::recover_observe() {
    local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why
    local rc=0 now="Its state is not known, Docker gave no usable answer."
    _boxa::stop_load_target "$1"
    _boxa::stop_inspect "$stop_id" || rc=$?
    if [ "$rc" -eq 0 ] && ! _boxa::stop_seen_same_run; then rc="$BOXA_STOP_CHANGED"; fi
    case "$rc" in
        0)
            now="It has not ended yet, its state is $_BOXA_STOP_SEEN_STATUS. The stop can still be pending."
            ! _boxa::stop_seen_ended || now="It has ended and was not removed by this command."
            ;;
        "$BOXA_STOP_GONE") now="It is gone." ;;
        "$BOXA_STOP_CHANGED") now="It was started again or replaced meanwhile." ;;
    esac
    printf '  %s: one outer stop was already sent, or may have been. It is not taken back. %s\n    Check: %s\n' \
        "$stop_name" "$now" "docker inspect -f '{{.State.Status}}' $stop_id" >&2
}

# --- One step for T3 Lab -----------------------------------------------------

# T3 Lab has the window, the clock and the consent of its user. Here is only what is
# done to the Container, and the proof that it is the one of the caller. The last
# line of the report says how it ended:
#   check      eligible <directory>, recheck ended, or blocked <why>:
#              docker  no usable answer of Docker
#              state   it does not run, for example it is paused
#              owner   it is not verified as the Container of the Project
#   look       recheck <state>
#   resume     result <word>, as every verified stop
#   emergency  recheck ended, or emergency <word> after `emergency sent`. Without
#              `sent` no stop was sent.
# All of them say `result changed` or `result gone` for another run or none.
# Usage: _boxa::recover_step <project> <full ID> <start time> <step> [values]...
_boxa::recover_step() {
    local stop_name="boxa-$1" stop_id="$2" stop_started="$3" step="$4" record
    local stop_outcome=0 stop_failed=false stop_clean=false stop_timeout='' stop_state='' stop_why=''
    local force_project force_container force_answer force_reason force_id force_started
    local force_state force_path force_alias force_look
    shift 4
    _boxa::stop_inspect "$stop_name" || stop_outcome=$?
    if [ "$stop_outcome" -eq 0 ] && ! _boxa::stop_seen_same_run; then
        stop_outcome="$BOXA_STOP_CHANGED"
    fi
    case "$stop_outcome" in
        0) ;;
        "$BOXA_STOP_CHANGED"|"$BOXA_STOP_GONE")
            _boxa::stop_report_result
            return 1
            ;;
        *)
            _boxa::stop_report "$stop_id" blocked docker
            return 1
            ;;
    esac
    stop_timeout="$_BOXA_STOP_SEEN_TIMEOUT"
    record="$(_boxa::stop_target_record)"
    case "$step" in
        look) _boxa::recover_recheck "$record" "$1 0 0 $2" "$3" ;;
        resume) _boxa::recover_resume "$record" "$1" ;;
        emergency) _boxa::recover_act "$record" "$1" ;;
        check)
            if _boxa::stop_seen_ended; then
                _boxa::stop_report "$stop_id" recheck ended
            elif [ "$_BOXA_STOP_SEEN_STATUS" != running ]; then
                _boxa::stop_report "$stop_id" blocked state
                return 1
            elif _boxa::recover_identify; then
                _boxa::stop_report "$stop_id" eligible "${force_look/ //}"
            else
                _boxa::stop_report "$stop_id" blocked owner
                return 1
            fi
            ;;
        *) return 1 ;;
    esac
}
