# shellcheck shell=bash
# =============================================================================
# Boxa interactive picker — single + multi select with consistent UX
# =============================================================================
# Sourced by docker-run.sh (host). Reads items from stdin (one per line),
# prints the selection on stdout. fzf is preferred when available; a numbered
# fallback handles the no-fzf case with `a` (first-option) and `q` (cancel)
# shortcuts and comma-separated multi-select (`1,3,5`).
#
# Public API:
#   picker::one  --prompt "<p>" [--header "<h>"] [--first-option "<s>"]...
#                [--last-option "<s>"]...
#   picker::many (the same)
#   picker::confirm --prompt "<p>" --expect "<answer>" --refusal "<text>"
#                   [--header "<h>"]
#   picker::has_terminal
#
# --first-option may be passed multiple times. Each option string is prepended
# to the list in order; the fallback assigns letter shortcuts `a)`, `b)`, ...
# Caller string-compares each returned line against its known sentinels to
# detect "expand all"-style routing.
#
# --last-option is the same at the end of the list, with the next letters. Use
# it for an option that must not be preselected, such as "* Stop all": in fzf
# Enter alone takes the first line. It stays last while a filter is typed. Up
# from the first line goes to the last.
#
# When --header is set, the text is shown above the choices: fzf renders it
# via its --header option; the numbered fallback prints it to stderr just above
# the option list. Use it for context the user needs to see while picking.
#
# --accept-query makes a free-text entry that matches no item a valid answer:
# the picker prints the raw text on stdout and returns 0 instead of failing.
# Use it only for prompts where a user may paste a value into the picker (a
# token menu, for example) so the paste is not lost; the caller decides what
# the text means. Esc/q/empty input still cancel with return 1. The picker
# never echoes the accepted text to stderr because it may be a secret.
#
# picker::confirm asks before something is deleted. It returns 0 only when a
# person types exactly the --expect text on the terminal. Anything else, also an
# empty answer, Ctrl-C and the end of input, prints --refusal and returns 1.
# There is no second try. Only the terminal answers it: no variable or flag may
# do that, also not for tests, because it would delete data without a person.
#
# picker::has_terminal tells whether a person can be asked: input and messages
# are a terminal, and /dev/tty opens.
#
# Override fzf detection (for tests): export BOXA_PICKER_FZF=0
# See docs/adr/0006-interactive-picker-conventions.md.
# =============================================================================

# --- Public API --------------------------------------------------------------

# Pick a single item. See header comment for arguments.
picker::one() {
    _picker::run one "$@"
}

# Pick one or more items. See header comment for arguments.
picker::many() {
    _picker::run many "$@"
}

# True when a person can be asked. See header comment.
picker::has_terminal() {
    [ -t 0 ] && [ -t 2 ] && { : </dev/tty; } 2>/dev/null
}

# Ask for an exact text. See header comment for arguments.
#
# The body is a subshell, so the INT trap ends only the question and the
# caller's own trap stays. Ctrl-C is then a refusal like the others: the caller
# gets 1 and is not ended by the signal.
picker::confirm() (
    prompt="" header="" expect="" refusal="" answer="" part="" status=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --prompt)  prompt="$2"; shift 2 ;;
            --header)  header="$2"; shift 2 ;;
            --expect)  expect="$2"; shift 2 ;;
            --refusal) refusal="$2"; shift 2 ;;
            *) echo "picker: unknown arg: $1" >&2; exit 1 ;;
        esac
    done
    trap 'printf "\n%s\n" "$refusal" >&2; exit 1' INT

    if [ -n "$expect" ] && picker::has_terminal; then
        [ -n "$header" ] && printf '\n%s\n' "$header" >&2
        printf '\n%s ' "$prompt" >&2
        # A Ctrl-C that comes just before read blocks does not wake it, so read
        # wakes up by itself (status over 128) and the trap runs then.
        while :; do
            status=0
            IFS= read -r -t 1 part </dev/tty || status=$?
            answer+="$part"
            [ "$status" -gt 128 ] || break
        done
        if [ "$status" -eq 0 ]; then
            [ "$answer" = "$expect" ] && exit 0
        else
            echo "" >&2
        fi
    fi
    printf '%s\n' "$refusal" >&2
    exit 1
)

# --- Private -----------------------------------------------------------------

_picker::run() {
    local mode="$1"; shift
    local prompt="" header="" accept_query=0
    local -a first_options=() last_options=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --prompt)       prompt="$2"; shift 2 ;;
            --header)       header="$2"; shift 2 ;;
            --first-option) first_options+=("$2"); shift 2 ;;
            --last-option)  last_options+=("$2"); shift 2 ;;
            --accept-query) accept_query=1; shift ;;
            *) echo "picker: unknown arg: $1" >&2; return 1 ;;
        esac
    done

    local raw_items
    raw_items=$(cat)
    [ -z "$raw_items" ] && [ "${#first_options[@]}" -eq 0 ] \
        && [ "${#last_options[@]}" -eq 0 ] && return 1

    local -a items=()
    local opt
    # ${arr[@]+...} guards: macOS ships bash 3.2, where expanding an empty
    # array under `set -u` is an unbound-variable error (fixed in bash 4.4).
    for opt in ${first_options[@]+"${first_options[@]}"}; do
        items+=("$opt")
    done
    # The fallback numbers the items after all options, wherever it prints them.
    local fzf_available=false
    _picker::fzf_available && fzf_available=true
    if [ "$fzf_available" = false ]; then
        items+=(${last_options[@]+"${last_options[@]}"})
    fi
    while IFS= read -r line; do
        [ -z "$line" ] && continue
        items+=("$line")
    done <<< "$raw_items"

    if [ "$fzf_available" = true ]; then
        items+=(${last_options[@]+"${last_options[@]}"})
        _picker::fzf "$mode" "$prompt" "$header" "$accept_query" "${#last_options[@]}" ${items[@]+"${items[@]}"}
    else
        _picker::fallback "$mode" "$prompt" "$header" "${#first_options[@]}" \
            "${#last_options[@]}" "$accept_query" ${items[@]+"${items[@]}"}
    fi
}

_picker::fzf_available() {
    [ "${BOXA_PICKER_FZF:-1}" != "0" ] && command -v fzf &>/dev/null
}

_picker::fzf() {
    local mode="$1" prompt="$2" header="$3" accept_query="$4" trailing="$5"; shift 5
    local height='40%'
    if fzf --height='~40%' --version >/dev/null 2>&1; then
        height='~40%'
    fi
    # --cycle: up from the first line goes to the last one.
    # --no-select-1: a user's FZF_DEFAULT_OPTS must not choose a lone item.
    local args=(--prompt="$prompt" --height="$height" --min-height=10 --layout=reverse --cycle --no-select-1)
    if [ "$mode" = many ]; then
        [ -n "$header" ] && header+=$'\n'
        header+="Tab selects multiple"
    fi
    [ -n "$header" ] && args+=(--header="$header")
    [ "$mode" = many ] && args+=(--multi)
    # fzf puts the best match first, so "al" + Enter took "* Stop all" and not
    # "boxa-alpha". Without sorting a last-option stays last while typing.
    # --no-tac: a user's FZF_DEFAULT_OPTS must not turn the list around.
    [ "$trailing" -gt 0 ] && args+=(--no-sort --no-tac)
    # --print-query puts the typed filter on the first output line so a
    # no-match Enter (exit 1) can still hand the text back under
    # --accept-query. Esc/Ctrl-C exit 130 and always cancel.
    local output status=0 query selection
    output="$(printf '%s\n' "$@" | fzf "${args[@]}" --print-query)" || status=$?
    query="${output%%$'\n'*}"
    if [ "$status" -ne 0 ]; then
        if [ "$status" -eq 1 ] && [ "$accept_query" = 1 ] && [ -n "$query" ]; then
            _picker::echo_selection "$prompt" '(typed value accepted)'
            printf '%s\n' "$query"
            return 0
        fi
        return 1
    fi
    case "$output" in
        *$'\n'*) selection="${output#*$'\n'}" ;;
        *) return 1 ;;
    esac
    _picker::echo_selection "$prompt" "$selection"
    printf '%s\n' "$selection"
}

_picker::fallback() {
    local mode="$1" prompt="$2" header="$3" leading="$4" trailing="$5" accept_query="$6"; shift 6
    local first_count=$((leading + trailing))
    [ -n "$header" ] && printf '%s\n' "$header" >&2
    local -a items=("$@")

    echo "" >&2
    local i
    # Letter shortcuts (a, b, c, ...) cover the first-options and then the
    # last-options, both at the start of `items`; real items are 1-based
    # numerals starting after them. The last-options are printed at the end.
    local letters="abcdefghijklmnopqrstuvwxyz"
    local letter_hint
    for ((i = 0; i < leading; i++)); do
        printf "  %s) %s\n" "${letters:$i:1}" "${items[$i]}" >&2
    done
    for ((i = first_count; i < ${#items[@]}; i++)); do
        printf "  %d) %s\n" "$((i - first_count + 1))" "${items[$i]}" >&2
    done
    for ((i = leading; i < first_count; i++)); do
        printf "  %s) %s\n" "${letters:$i:1}" "${items[$i]}" >&2
    done
    letter_hint="${letters:0:$first_count}"
    echo "  q) Cancel" >&2
    echo "" >&2

    local hint letter_part=""
    if [ "$first_count" -gt 0 ]; then
        local j sep=""
        for ((j = 0; j < first_count; j++)); do
            letter_part+="${sep}${letter_hint:$j:1}"
            sep=","
        done
    fi
    if [ "$mode" = many ]; then
        hint="(comma-separated: numbers$([ -n "$letter_part" ] && echo " and $letter_part")/q)"
    else
        hint="(number$([ -n "$letter_part" ] && echo "/$letter_part")/q)"
    fi
    printf "%s %s: " "$prompt" "$hint" >&2

    local choice
    choice=$(_picker::read_choice) || return 1
    if [ "$accept_query" = 1 ] && _picker::is_free_text "$mode" "$choice"; then
        _picker::echo_selection "$prompt" '(typed value accepted)'
        printf '%s\n' "$choice"
        return 0
    fi
    local selection
    selection="$(_picker::select "$mode" "$first_count" "$choice" "${items[@]}")" \
        || return 1
    _picker::echo_selection "$prompt" "$selection"
    printf '%s\n' "$selection"
}

# True when the fallback input cannot be a menu answer (letter, number, q,
# or a comma list in many-mode). Checked before _picker::select so the raw
# text never reaches its "Invalid choice" message on stderr.
_picker::is_free_text() {
    local mode="$1" choice="$2"
    choice="${choice#"${choice%%[![:space:]]*}"}"
    choice="${choice%"${choice##*[![:space:]]}"}"
    [ -n "$choice" ] || return 1
    if [ "$mode" = many ]; then
        ! [[ "$choice" =~ ^[a-z0-9,[:space:]]+$ ]]
    else
        ! [[ "$choice" =~ ^([a-z]|[0-9]+)$ ]]
    fi
}

_picker::echo_selection() {
    local prompt="$1" selection="$2"
    prompt="${prompt%"${prompt##*[![:space:]]}"}"
    selection="${selection//$'\n'/, }"
    printf '%s %s\n' "$prompt" "$selection" >&2
}

# Read a single line from the controlling terminal.
#
# The caller pipes items into picker via stdin, so by the time the fallback
# prompt runs, the function's stdin is at EOF. We redirect `read` from
# /dev/tty to break that coupling. Tests stub this by exporting
# BOXA_PICKER_TEST_CHOICE (set-but-empty = simulated Enter = cancel).
_picker::read_choice() {
    if [ -n "${BOXA_PICKER_TEST_CHOICE+x}" ]; then
        printf '%s' "$BOXA_PICKER_TEST_CHOICE"
        return 0
    fi
    local choice
    IFS= read -r choice </dev/tty || return 1
    printf '%s' "$choice"
}

# Pure selection logic. Inputs: mode (one|many), first_count (number of
# leading first-option and last-option sentinels in `items`), choice string,
# items (with any sentinels at positions [0..first_count-1]). Item indices
# in $choice are 1-based over the **non-sentinel** items (i.e. the user
# types `1` for the first real item). Letter shortcuts `a`, `b`, ... map
# to sentinels 0, 1, ...
#
# Stdout: selected item(s), newline-separated. Returns 1 on cancel/invalid.
_picker::select() {
    local mode="$1" first_count="$2" choice="$3"; shift 3
    local -a items=("$@")

    # Trim whitespace
    choice="${choice#"${choice%%[![:space:]]*}"}"
    choice="${choice%"${choice##*[![:space:]]}"}"

    case "$choice" in
        q|"") return 1 ;;
    esac

    local letters="abcdefghijklmnopqrstuvwxyz"
    local max=$((${#items[@]} - first_count))

    # Letter shortcuts map to sentinels in declaration order. Many-mode parses
    # letters together with numbered choices below so inputs such as a,2 work.
    if [ "$mode" != many ] && [[ "$choice" =~ ^[a-z]$ ]]; then
        local prefix="${letters%%"$choice"*}"
        local idx=${#prefix}
        if [ "$idx" -lt "$first_count" ]; then
            printf '%s\n' "${items[$idx]}"
            return 0
        fi
        echo "Invalid choice: $choice" >&2
        return 1
    fi

    if [ "$mode" = many ]; then
        local -a raw=()
        IFS=',' read -ra raw <<< "$choice"
        local idx resolved prefix seen_index
        local -a picked=() selected_indices=()
        for idx in ${raw[@]+"${raw[@]}"}; do
            idx="${idx// /}"
            if [[ "$idx" =~ ^[a-z]$ ]]; then
                prefix="${letters%%"$idx"*}"
                resolved=${#prefix}
                if [ "$resolved" -ge "$first_count" ]; then
                    echo "Invalid choice: $idx" >&2
                    return 1
                fi
            elif [[ "$idx" =~ ^[0-9]+$ ]] \
                && [ "$idx" -ge 1 ] && [ "$idx" -le "$max" ]; then
                resolved=$((first_count + idx - 1))
            else
                echo "Invalid choice: $idx" >&2
                return 1
            fi
            for seen_index in ${selected_indices[@]+"${selected_indices[@]}"}; do
                if [ "$seen_index" -eq "$resolved" ]; then
                    echo "Duplicate choice: $idx" >&2
                    return 1
                fi
            done
            selected_indices+=("$resolved")
            picked+=("${items[$resolved]}")
        done
        printf '%s\n' "${picked[@]}"
    else
        if ! [[ "$choice" =~ ^[0-9]+$ ]] || [ "$choice" -lt 1 ] || [ "$choice" -gt "$max" ]; then
            echo "Invalid choice." >&2
            return 1
        fi
        printf '%s\n' "${items[$((first_count + choice - 1))]}"
    fi
}
