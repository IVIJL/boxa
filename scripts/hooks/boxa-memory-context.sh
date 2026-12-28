#!/bin/sh
# Boxa in-container Memory warning + OOM detection hook (ADR 0020).
#
# Fires as a SessionStart baseline hook and a PostToolUse observation hook
# (any tool) from BOTH Claude Code and Codex, so the agent learns *at the
# moment it matters* that a process in this project was OOM-killed or that
# memory is running out — before it retries the thing that just got killed.
#
# Registration (delivery per ADR 0011, baked into the image):
#   - Claude Code: /etc/claude-code/managed-settings.d/51-boxa-memory.json
#     (SessionStart plus PostToolUse, matcher "*").
#   - Codex CLI: /etc/codex/managed_config.toml [hooks] SessionStart and
#     PostToolUse.
#     VERIFIED on codex-cli 0.144.5: the managed-config hook schema accepts
#     PostToolUse entries (same HookHandlerConfig shape as the SessionStart
#     identity hook), so the SessionStart "N processes were OOM-killed since
#     your last session" fallback contemplated in the design was NOT needed;
#     both agents receive the same per-tool-call signal. If a future Codex
#     version drops PostToolUse, reintroduce that fallback here and document
#     the asymmetry in this header.
#
# At SessionStart, the hook only snapshots the current counter and usage band
# into state, silently. This establishes the baseline before the first tool
# call without adding any external process to the silent path.
#
# Per tool call:
#   Silent path (budget ~1.4 ms): read this Container's cgroup
#   memory.events / memory.current / memory.stat / memory.max (readable
#   despite the ro cgroupfs mount; verified), compute the effective usage
#   (memory.current minus reclaimable cache — see memhook_read_usage),
#   compare the oom_kill counter and the usage band against a state file,
#   and exit 0 with empty stdout when nothing changed. Empty stdout means "no additional context" to both agents.
#   This path spawns no external process (no command substitution either —
#   helper functions return via MEMHOOK_* globals to avoid subshell forks).
#   It also samples the memory stall counters (memory.pressure,
#   /proc/pressure/memory, the `max` event) and rewrites the small state file
#   in place, so the next run compares against this one. /proc/meminfo is read
#   only for a baseline or a report.
#
#   Speak-up paths (JSON additionalContext, same schema as the ADR 0011
#   identity hook):
#     1. oom_kill counter delta -> one message per kill batch with the
#        victim's name/RSS pulled from the kernel log. The counter delta is
#        the dedup key: each kill is reported exactly once. dmesg is the
#        WSL-VM-shared ring buffer, so the newest matching record is a
#        best-effort attribution and the wording hedges accordingly; the
#        kernel picks the victim by its oom_score heuristic (observed:
#        largest process), never guaranteed — wording per ADR 0020.
#     2. Memory warning bands (CONTEXT.md `### Memory`): warn once on
#        entering the 80 % band and once on entering the 90 % band; re-arm
#        only after usage falls back below 75 %, so hovering at a threshold
#        does not warn continuously. Bands are computed from EFFECTIVE
#        usage (cache excluded), so a warm page cache never trips them.
#     3. Memory stall report: the kernel can freeze this project in reclaim
#        for minutes without killing anything and below the 80 % band. Two
#        samples (previous run, this run) show how much stalled time was
#        added; see the MEMHOOK_STALL_* rules below. One report per incident,
#        re-armed by a healthy stretch. Two samples prove neither one
#        continuous stall nor who caused it, and the wording says so.
#        A hung tool cannot receive this: the hook runs when it returns.
#
# State: /tmp/boxa-memory-hook.<user>.<session>.state on the
# container-private rootfs (NOT a bind mount), so concurrent agent sessions
# keep independent baselines and warning bands. A counter
# regression (cgroup recreated, stale /tmp) reseeds silently. If PostToolUse
# finds no valid state and oom_kill is already positive, it reports that
# count once: the first tool call may itself have been killed. This whole
# layer is best-effort observability; only the cgroup enforces (ADR 0020).
# State without a valid stall sample (an older hook wrote it) gets a silent new
# stall baseline; its oom_kill and band stay in force.
# An oom_kill counter that is missing or malformed is not a zero: the state
# keeps the last valid value and marks the gap (oom_gap=1), or says
# oom_kill=unknown when there was none. The first valid reading is compared with
# the kept value; without one it only becomes the baseline.
# The stall sample carries its own oom_kill (sample_oom). The two can differ: a
# run without a usable clock or PSI keeps the sample but still reports kills. The
# stall report says "no process was killed" from sample_oom only, so the claim
# covers the same interval as the stalled time.
#
# Host no-op: guards on /etc/boxa/identity.json like the identity hook —
# empty stdout + exit 0 on host is the intended branch, not an error.
#
# Test seams (tests/memory-context.sh sources with BOXA_MEMHOOK_NO_MAIN=1):
#   BOXA_MEMHOOK_IDENTITY_FILE  identity guard file (default /etc/boxa/...)
#   BOXA_MEMHOOK_CGROUP_DIR     dir with memory.events(.local)/current/stat/
#                               max/pressure
#   BOXA_MEMHOOK_STATE          exact state file path (unit-test override)
#   BOXA_MEMHOOK_STATE_DIR      state directory (default /tmp)
#   BOXA_MEMHOOK_DMESG_FILE     read kernel log from file instead of dmesg
#   BOXA_MEMHOOK_UPTIME_FILE    /proc/uptime override for the "when" field
#                               and for the stall interval
#   BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE  /proc/pressure/memory override
#   BOXA_MEMHOOK_MEMINFO_FILE   /proc/meminfo override

# ---------------------------------------------------------------------------
# Memory stall rules (documented in docs/memory.md; times in microseconds).
# "Stalled" is the PSI `full` total: time in which every non-idle task waited
# for memory. All rules apply to its growth between two samples, never to a
# total itself.
# ---------------------------------------------------------------------------

# Less accumulated stall than this never reports, whatever its share.
MEMHOOK_STALL_MIN_US=3000000
# From the minimum up, a stall reports when it fills at least this share (%).
MEMHOOK_STALL_SHARE_PCT=20
# This much accumulated stall reports at any share: an incident in a long tool.
MEMHOOK_STALL_LONG_US=30000000
# A longer interval is discarded: the machine may have been suspended.
MEMHOOK_STALL_MAX_INTERVAL_US=7200000000
# A stall may exceed the interval by this much, because the kernel publishes
# PSI totals about every 2 s; it is cut to the interval. A larger excess is
# impossible, so the interval is discarded.
MEMHOOK_STALL_SLACK_US=3000000
# After a report, stay quiet until stalls keep below this share (%) ...
MEMHOOK_STALL_HEALTHY_PCT=5
# ... for this long in total, over one or more consecutive intervals.
MEMHOOK_STALL_REARM_US=15000000

# ---------------------------------------------------------------------------
# Pure helpers (unit-tested; return via MEMHOOK_* globals — no subshells)
# ---------------------------------------------------------------------------

# memhook_read_session_id
# Reads the one-line hook JSON from stdin and sets MEMHOOK_SESSION_ID. Both
# Claude Code and Codex provide the top-level `session_id` string. This uses
# shell builtins only because it runs before every silent PostToolUse path.
memhook_read_session_id() {
    MEMHOOK_SESSION_ID=
    mrsi_input=
    IFS= read -r mrsi_input || :
    case $mrsi_input in
        *'"session_id"'*) ;;
        *) return 0 ;;
    esac
    mrsi_value=${mrsi_input#*'"session_id"'}
    mrsi_value=${mrsi_value#*:}
    mrsi_tab='	'
    while :; do
        case $mrsi_value in
            ' '* | "$mrsi_tab"*) mrsi_value=${mrsi_value#?} ;;
            *) break ;;
        esac
    done
    case $mrsi_value in
        '"'*)
            mrsi_value=${mrsi_value#?}
            MEMHOOK_SESSION_ID=${mrsi_value%%\"*}
            ;;
    esac
}

# memhook_sanitize_key <value>
# Sets MEMHOOK_SAFE_KEY to a filename-safe, bounded key. Unsupported bytes
# become underscores; the caller supplies a non-empty fallback first.
memhook_sanitize_key() {
    MEMHOOK_SAFE_KEY=
    msk_rest=$1
    msk_len=0
    while [ -n "$msk_rest" ] && [ "$msk_len" -lt 96 ]; do
        msk_char=${msk_rest%"${msk_rest#?}"}
        msk_rest=${msk_rest#?}
        case $msk_char in
            [abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-])
                MEMHOOK_SAFE_KEY=$MEMHOOK_SAFE_KEY$msk_char
                ;;
            *) MEMHOOK_SAFE_KEY=${MEMHOOK_SAFE_KEY}_ ;;
        esac
        msk_len=$(( msk_len + 1 ))
    done
}

# memhook_read_oom_kill <memory.events path>
# Sets MEMHOOK_OOM_KILL to the oom_kill counter, empty when it was not measured
# (file unreadable, key absent, value malformed): that is not a zero.
memhook_read_oom_kill() {
    MEMHOOK_OOM_KILL=
    [ -r "$1" ] || return 0
    while IFS=' ' read -r rok_key rok_val; do
        if [ "$rok_key" = "oom_kill" ] && memhook_is_uint "$rok_val"; then
            MEMHOOK_OOM_KILL=$rok_val
        fi
    done < "$1"
}

# memhook_read_usage <cgroup dir>
# Sets MEMHOOK_USAGE to the effective usage in bytes: memory.current minus
# the reclaimable portion the kernel evicts before an OOM kill
# (inactive_file + active_file + slab_reclaimable from memory.stat), clamped
# at zero. Raw memory.current counts a warm page cache as usage, so bands
# computed from it warn on cache-heavy but healthy Projects; effective usage
# only grows with real demand (anon + unreclaimable kernel memory). A
# missing/unreadable memory.stat degrades to raw memory.current; an
# unreadable memory.current leaves MEMHOOK_USAGE empty (no band logic then).
# Builtin-only: this runs on the silent per-tool-call path.
memhook_read_usage() {
    MEMHOOK_USAGE=
    mru_current=
    read -r mru_current 2>/dev/null < "$1/memory.current" || mru_current=
    case $mru_current in *[!0-9]* | '') return 0 ;; esac
    mru_reclaimable=0
    if [ -r "$1/memory.stat" ]; then
        while IFS=' ' read -r mru_key mru_val; do
            case $mru_key in
                inactive_file | active_file | slab_reclaimable)
                    case $mru_val in
                        *[!0-9]* | '') ;;
                        *) mru_reclaimable=$(( mru_reclaimable + mru_val )) ;;
                    esac
                    ;;
            esac
        done < "$1/memory.stat"
    fi
    if [ "$mru_reclaimable" -ge "$mru_current" ]; then
        MEMHOOK_USAGE=0
    else
        MEMHOOK_USAGE=$(( mru_current - mru_reclaimable ))
    fi
}

# memhook_pct <usage_bytes> <limit_bytes>
# Sets MEMHOOK_PCT to the integer usage percentage; empty when the limit is
# unset ("max"), zero, or either value is non-numeric (no band logic then).
memhook_pct() {
    MEMHOOK_PCT=
    case $1 in *[!0-9]* | '') return 0 ;; esac
    case $2 in *[!0-9]* | '' | 0) return 0 ;; esac
    MEMHOOK_PCT=$(( $1 * 100 / $2 ))
}

# memhook_band_transition <old_band> <pct>
# Bands: 0 (disarmed), 80, 90. Sets MEMHOOK_NEW_BAND and MEMHOOK_WARN_BAND
# (0 = stay silent). Entering a higher band warns once; hovering inside or
# just below a band keeps the current band; re-arm only below 75 %.
memhook_band_transition() {
    MEMHOOK_NEW_BAND=$1
    MEMHOOK_WARN_BAND=0
    if [ "$2" -ge 90 ]; then
        if [ "$1" -lt 90 ]; then MEMHOOK_WARN_BAND=90; fi
        MEMHOOK_NEW_BAND=90
    elif [ "$2" -ge 80 ]; then
        if [ "$1" -lt 80 ]; then
            MEMHOOK_WARN_BAND=80
            MEMHOOK_NEW_BAND=80
        fi
    elif [ "$2" -lt 75 ]; then
        MEMHOOK_NEW_BAND=0
    fi
}

# memhook_oom_action <stored_counter> <current_counter>
# Sets MEMHOOK_OOM_ACTION to "report" (MEMHOOK_OOM_DELTA = new kills),
# "seed" (counter regressed — cgroup recreated, reseed silently), "unknown"
# (either value is empty, so nothing can be said about kills), or "none".
memhook_oom_action() {
    MEMHOOK_OOM_DELTA=0
    if [ -z "$1" ] || [ -z "$2" ]; then
        MEMHOOK_OOM_ACTION=unknown
    elif [ "$2" -gt "$1" ]; then
        MEMHOOK_OOM_ACTION=report
        MEMHOOK_OOM_DELTA=$(( $2 - $1 ))
    elif [ "$2" -lt "$1" ]; then
        MEMHOOK_OOM_ACTION=seed
    else
        MEMHOOK_OOM_ACTION=none
    fi
}

# memhook_is_uint <value>
# True for a plain decimal that shell arithmetic can hold: at most 18 digits,
# no leading zero (which would read as octal).
memhook_is_uint() {
    case $1 in
        '' | *[!0-9]* | 0?* | ???????????????????*) return 1 ;;
    esac
    return 0
}

# memhook_read_uptime <uptime file>
# Sets MEMHOOK_UP to the monotonic uptime in microseconds, empty if invalid.
memhook_read_uptime() {
    MEMHOOK_UP=
    [ -r "$1" ] || return 0
    IFS=' .' read -r rup_sec rup_cs _ 2>/dev/null < "$1" || return 0
    case $rup_cs in [0-9][0-9]) ;; *) return 0 ;; esac
    case $rup_sec in ?????????????*) return 0 ;; esac
    memhook_is_uint "$rup_sec" || return 0
    MEMHOOK_UP=$(( rup_sec * 1000000 + ${rup_cs#0} * 10000 ))
}

# memhook_read_psi_full <pressure file>
# Sets MEMHOOK_PSI_FULL to the total of the `full` line in microseconds, empty
# when PSI is unavailable or malformed.
memhook_read_psi_full() {
    MEMHOOK_PSI_FULL=
    [ -r "$1" ] || return 0
    while IFS=' ' read -r rpf_kind _ _ _ rpf_total; do
        case "$rpf_kind $rpf_total" in
            "full total="*)
                rpf_total=${rpf_total#total=}
                if memhook_is_uint "$rpf_total"; then
                    MEMHOOK_PSI_FULL=$rpf_total
                fi
                ;;
        esac
    done 2>/dev/null < "$1"
}

# memhook_read_max_events <cgroup dir>
# Sets MEMHOOK_MAX to the count of hits on the Memory limit and MEMHOOK_MAX_SRC
# to "l" (memory.events.local) or "h" (memory.events, which also counts child
# cgroups). Both are empty when the counter is unavailable.
memhook_read_max_events() {
    MEMHOOK_MAX=
    MEMHOOK_MAX_SRC=
    rme_file=$1/memory.events.local
    rme_src=l
    if [ ! -r "$rme_file" ]; then
        rme_file=$1/memory.events
        rme_src=h
    fi
    [ -r "$rme_file" ] || return 0
    while IFS=' ' read -r rme_key rme_val; do
        if [ "$rme_key" = "max" ] && memhook_is_uint "$rme_val"; then
            MEMHOOK_MAX=$rme_val
            MEMHOOK_MAX_SRC=$rme_src
        fi
    done < "$rme_file"
}

# memhook_read_stall_sample <cgroup dir>
# Reads the cheap signals for this run: MEMHOOK_UP, MEMHOOK_LOCAL_FULL,
# MEMHOOK_SYSTEM_FULL, MEMHOOK_MAX and MEMHOOK_MAX_SRC. MEMHOOK_STALL_DATA is 1
# when there is a clock and at least one PSI total; otherwise stalls cannot be
# observed and the hook behaves as if this feature did not exist.
memhook_read_stall_sample() {
    MEMHOOK_STALL_DATA=0
    memhook_read_uptime "${BOXA_MEMHOOK_UPTIME_FILE:-/proc/uptime}"
    memhook_read_psi_full "$1/memory.pressure"
    MEMHOOK_LOCAL_FULL=$MEMHOOK_PSI_FULL
    memhook_read_psi_full \
        "${BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE:-/proc/pressure/memory}"
    MEMHOOK_SYSTEM_FULL=$MEMHOOK_PSI_FULL
    memhook_read_max_events "$1"
    if [ -n "$MEMHOOK_UP" ] \
        && [ -n "$MEMHOOK_LOCAL_FULL$MEMHOOK_SYSTEM_FULL" ]; then
        MEMHOOK_STALL_DATA=1
    fi
}

# memhook_read_meminfo <meminfo file>
# Sets MEMHOOK_MEM_AVAIL / _SWAP_TOTAL / _SWAP_FREE in kB, empty
# when unavailable.
memhook_read_meminfo() {
    MEMHOOK_MEM_AVAIL=
    MEMHOOK_SWAP_TOTAL=
    MEMHOOK_SWAP_FREE=
    [ -r "$1" ] || return 0
    while IFS=' ' read -r rmi_key rmi_val _; do
        memhook_is_uint "$rmi_val" || continue
        case $rmi_key in
            MemAvailable:) MEMHOOK_MEM_AVAIL=$rmi_val ;;
            SwapTotal:) MEMHOOK_SWAP_TOTAL=$rmi_val ;;
            SwapFree:) MEMHOOK_SWAP_FREE=$rmi_val; break ;;
        esac
    done < "$1"
}

# memhook_stall_severe <stalled_us> <elapsed_us>
# True when the stall is worth a report: at least the minimum, and either the
# share or the long-stall rule. An empty (unknown) stall is never severe.
memhook_stall_severe() {
    [ -n "$1" ] || return 1
    [ "$1" -ge "$MEMHOOK_STALL_MIN_US" ] || return 1
    [ "$1" -ge "$MEMHOOK_STALL_LONG_US" ] \
        || [ $(( $1 * 100 )) -ge $(( $2 * MEMHOOK_STALL_SHARE_PCT )) ]
}

# memhook_counter_delta <previous> <current>
# Sets MEMHOOK_DELTA, empty when either side is missing. Returns 1 when the
# counter went backwards (cgroup or VM recreated).
memhook_counter_delta() {
    MEMHOOK_DELTA=
    if [ -z "$1" ] || [ -z "$2" ]; then return 0; fi
    [ "$2" -ge "$1" ] || return 1
    MEMHOOK_DELTA=$(( $2 - $1 ))
}

# memhook_stall_compare <up> <local> <system> <max> <max_src>   (previous)
#                       <up> <local> <system> <max> <max_src>   (current)
# Pure comparison of two samples; an empty argument is missing data. Sets
#   MEMHOOK_STALL_INTERVAL  valid | hold (no time passed, keep the previous
#                           sample) | reset (unusable, start a new baseline)
#   MEMHOOK_STALL_ELAPSED / _LOCAL / _SYSTEM  microseconds, empty if unknown
#   MEMHOOK_STALL_MAX       new hits on the Memory limit, empty if unknown
#   MEMHOOK_STALL_CLASS     none | local | wider | mixed | unknown
# The system-wide total contains the local stall when this project is what
# keeps the VM busy, so only its excess over the local one is evidence of
# pressure from elsewhere.
memhook_stall_compare() {
    MEMHOOK_STALL_INTERVAL=reset
    MEMHOOK_STALL_CLASS=none
    MEMHOOK_STALL_ELAPSED=
    MEMHOOK_STALL_LOCAL=
    MEMHOOK_STALL_SYSTEM=
    MEMHOOK_STALL_MAX=
    if [ -z "$1" ] || [ -z "$6" ]; then return 0; fi
    sc_elapsed=$(( $6 - $1 ))
    if [ "$sc_elapsed" -eq 0 ]; then
        MEMHOOK_STALL_INTERVAL=hold
        return 0
    fi
    if [ "$sc_elapsed" -lt 0 ] \
        || [ "$sc_elapsed" -gt "$MEMHOOK_STALL_MAX_INTERVAL_US" ]; then
        return 0
    fi

    memhook_counter_delta "$2" "$7" || return 0
    sc_local=$MEMHOOK_DELTA
    memhook_counter_delta "$3" "$8" || return 0
    sc_system=$MEMHOOK_DELTA
    sc_max=
    if [ "$5" = "${10}" ]; then
        memhook_counter_delta "$4" "$9" || return 0
        sc_max=$MEMHOOK_DELTA
    fi
    sc_ceiling=$(( sc_elapsed + MEMHOOK_STALL_SLACK_US ))
    if [ "${sc_local:-0}" -gt "$sc_ceiling" ] \
        || [ "${sc_system:-0}" -gt "$sc_ceiling" ]; then
        return 0
    fi
    if [ "${sc_local:-0}" -gt "$sc_elapsed" ]; then sc_local=$sc_elapsed; fi
    if [ "${sc_system:-0}" -gt "$sc_elapsed" ]; then sc_system=$sc_elapsed; fi

    MEMHOOK_STALL_INTERVAL=valid
    MEMHOOK_STALL_ELAPSED=$sc_elapsed
    MEMHOOK_STALL_LOCAL=$sc_local
    MEMHOOK_STALL_SYSTEM=$sc_system
    MEMHOOK_STALL_MAX=$sc_max

    sc_excess=
    if [ -n "$sc_local" ] && [ -n "$sc_system" ]; then
        sc_excess=$(( sc_system - sc_local ))
    fi
    if memhook_stall_severe "$sc_local" "$sc_elapsed"; then
        if [ -z "$sc_max" ]; then
            MEMHOOK_STALL_CLASS=unknown
        elif [ "$sc_max" -gt 0 ]; then
            MEMHOOK_STALL_CLASS=local
            if memhook_stall_severe "$sc_excess" "$sc_elapsed"; then
                MEMHOOK_STALL_CLASS=mixed
            fi
        elif [ -z "$sc_system" ]; then
            MEMHOOK_STALL_CLASS=unknown
        elif memhook_stall_severe "$sc_system" "$sc_elapsed"; then
            MEMHOOK_STALL_CLASS=wider
        else
            MEMHOOK_STALL_CLASS=mixed
        fi
    elif memhook_stall_severe "$sc_system" "$sc_elapsed"; then
        if [ -z "$sc_local" ]; then
            MEMHOOK_STALL_CLASS=unknown
        elif [ "${sc_max:-0}" -gt 0 ] \
            && ! memhook_stall_severe "$sc_excess" "$sc_elapsed"; then
            MEMHOOK_STALL_CLASS=mixed
        else
            MEMHOOK_STALL_CLASS=wider
        fi
    fi
}

# memhook_stall_incident <open 0|1> <healthy_us>
# Deduplicates over the last comparison (valid interval). Sets
# MEMHOOK_STALL_REPORT (1 = report now), MEMHOOK_STALL_OPEN and
# MEMHOOK_STALL_HEALTHY. An open incident closes only after enough healthy
# time; `max` is ignored here because cheap cache reclaim keeps raising it.
memhook_stall_incident() {
    MEMHOOK_STALL_REPORT=0
    MEMHOOK_STALL_OPEN=$1
    MEMHOOK_STALL_HEALTHY=0
    if [ "$MEMHOOK_STALL_CLASS" != none ]; then
        if [ "$1" -eq 0 ]; then MEMHOOK_STALL_REPORT=1; fi
        MEMHOOK_STALL_OPEN=1
        return 0
    fi
    [ "$1" -eq 1 ] || return 0
    # No PSI delta at all proves nothing about recovery.
    [ -n "$MEMHOOK_STALL_LOCAL$MEMHOOK_STALL_SYSTEM" ] || return 0
    si_limit=$(( MEMHOOK_STALL_ELAPSED * MEMHOOK_STALL_HEALTHY_PCT ))
    if [ $(( ${MEMHOOK_STALL_LOCAL:-0} * 100 )) -ge "$si_limit" ] \
        || [ $(( ${MEMHOOK_STALL_SYSTEM:-0} * 100 )) -ge "$si_limit" ]; then
        return 0
    fi
    MEMHOOK_STALL_HEALTHY=$(( $2 + MEMHOOK_STALL_ELAPSED ))
    if [ "$MEMHOOK_STALL_HEALTHY" -ge "$MEMHOOK_STALL_REARM_US" ]; then
        MEMHOOK_STALL_OPEN=0
        MEMHOOK_STALL_HEALTHY=0
    fi
}

# memhook_parse_kill_line <kernel log line>
# Parses "... Killed process <pid> (<name>) ... anon-rss:<n>kB ..." into
# MEMHOOK_VICTIM_PID / MEMHOOK_VICTIM_NAME / MEMHOOK_VICTIM_RSS_KB and the
# leading "[ 123.456]" timestamp into MEMHOOK_VICTIM_TS (whole seconds,
# empty if absent). Returns 1 when the line is not a kill record.
memhook_parse_kill_line() {
    MEMHOOK_VICTIM_PID=
    MEMHOOK_VICTIM_NAME=
    MEMHOOK_VICTIM_RSS_KB=
    MEMHOOK_VICTIM_TS=
    case $1 in
        *"Killed process "*) ;;
        *) return 1 ;;
    esac
    pkl_rest=${1#*"Killed process "}
    MEMHOOK_VICTIM_PID=${pkl_rest%% *}
    case $pkl_rest in
        *"("*")"*)
            MEMHOOK_VICTIM_NAME=${pkl_rest#*\(}
            MEMHOOK_VICTIM_NAME=${MEMHOOK_VICTIM_NAME%%\)*}
            ;;
    esac
    case $pkl_rest in
        *anon-rss:*kB*)
            MEMHOOK_VICTIM_RSS_KB=${pkl_rest#*anon-rss:}
            MEMHOOK_VICTIM_RSS_KB=${MEMHOOK_VICTIM_RSS_KB%%kB*}
            ;;
    esac
    case $1 in
        \[*.*\]*)
            MEMHOOK_VICTIM_TS=${1#\[}
            MEMHOOK_VICTIM_TS=${MEMHOOK_VICTIM_TS%%.*}
            MEMHOOK_VICTIM_TS=${MEMHOOK_VICTIM_TS# }
            MEMHOOK_VICTIM_TS=${MEMHOOK_VICTIM_TS##* }
            case $MEMHOOK_VICTIM_TS in
                *[!0-9]* | '') MEMHOOK_VICTIM_TS= ;;
            esac
            ;;
    esac
    return 0
}

# memhook_human_bytes <bytes>
# Sets MEMHOOK_HUMAN ("512 MiB" / "7.6 GiB"); echoes the input verbatim into
# MEMHOOK_HUMAN when non-numeric (e.g. the literal "max").
memhook_human_bytes() {
    case $1 in
        *[!0-9]* | '') MEMHOOK_HUMAN=$1; return 0 ;;
    esac
    if [ "$1" -ge 1073741824 ]; then
        MEMHOOK_HUMAN="$(( $1 / 1073741824 )).$(( $1 % 1073741824 * 10 / 1073741824 )) GiB"
    else
        MEMHOOK_HUMAN="$(( $1 / 1048576 )) MiB"
    fi
}

# memhook_format_ago <seconds>
# Sets MEMHOOK_AGO to "~42 s ago" / "~7 min ago" / "~3 h ago".
memhook_format_ago() {
    case $1 in *[!0-9]* | '') MEMHOOK_AGO=; return 0 ;; esac
    if [ "$1" -lt 120 ]; then
        MEMHOOK_AGO="~$1 s ago"
    elif [ "$1" -lt 7200 ]; then
        MEMHOOK_AGO="~$(( $1 / 60 )) min ago"
    else
        MEMHOOK_AGO="~$(( $1 / 3600 )) h ago"
    fi
}

# memhook_format_span <microseconds>
# Sets MEMHOOK_SPAN to "4.2 s" / "42 s" / "7 min 5 s" / "2 h 3 min".
memhook_format_span() {
    fs_sec=$(( $1 / 1000000 ))
    if [ "$fs_sec" -lt 10 ]; then
        MEMHOOK_SPAN="$fs_sec.$(( $1 % 1000000 / 100000 )) s"
    elif [ "$fs_sec" -lt 120 ]; then
        MEMHOOK_SPAN="$fs_sec s"
    elif [ "$fs_sec" -lt 7200 ]; then
        MEMHOOK_SPAN="$(( fs_sec / 60 )) min $(( fs_sec % 60 )) s"
    else
        MEMHOOK_SPAN="$(( fs_sec / 3600 )) h $(( fs_sec % 3600 / 60 )) min"
    fi
}

# memhook_clear_sample
# Empties the stored stall sample (MEMHOOK_STATE_UP empty = no sample).
memhook_clear_sample() {
    MEMHOOK_STATE_UP=
    MEMHOOK_STATE_LOCAL_FULL=
    MEMHOOK_STATE_SYSTEM_FULL=
    MEMHOOK_STATE_MAX=
    MEMHOOK_STATE_MAX_SRC=
    MEMHOOK_STATE_SAMPLE_OOM=
    MEMHOOK_STATE_MEM_AVAIL=
    MEMHOOK_STATE_SWAP_FREE=
    MEMHOOK_STATE_HEALTHY=0
    MEMHOOK_STATE_STALL=0
}
memhook_clear_sample

# memhook_sample_valid
# True when the loaded stall sample is complete and numeric. Individual
# signals may be empty (missing data); the clock and dedup fields may not.
memhook_sample_valid() {
    memhook_is_uint "$MEMHOOK_STATE_UP" || return 1
    memhook_is_uint "$MEMHOOK_STATE_HEALTHY" || return 1
    case $MEMHOOK_STATE_STALL in 0 | 1) ;; *) return 1 ;; esac
    case $MEMHOOK_STATE_MAX_SRC in l | h | '') ;; *) return 1 ;; esac
    for sv_value in "$MEMHOOK_STATE_LOCAL_FULL" "$MEMHOOK_STATE_SYSTEM_FULL" \
        "$MEMHOOK_STATE_MAX" "$MEMHOOK_STATE_SAMPLE_OOM" \
        "$MEMHOOK_STATE_MEM_AVAIL" "$MEMHOOK_STATE_SWAP_FREE"; do
        [ -z "$sv_value" ] || memhook_is_uint "$sv_value" || return 1
    done
    return 0
}

# memhook_load_state <state file>
# Sets MEMHOOK_STATE_OOM / MEMHOOK_STATE_BAND. Returns 1 when the file is
# missing or malformed (caller reseeds). Strict key=value, never sourced.
# MEMHOOK_STATE_OOM is the last valid counter, empty if there was none yet;
# MEMHOOK_STATE_OOM_GAP is 1 when later runs could not read the counter.
# MEMHOOK_STATE_SAMPLE_OOM is empty in state from a hook that did not store it.
# Also loads the stall sample; a missing or malformed one is cleared without
# affecting the return code, so state from an older hook stays usable.
memhook_load_state() {
    MEMHOOK_STATE_OOM=
    MEMHOOK_STATE_OOM_GAP=0
    MEMHOOK_STATE_BAND=
    memhook_clear_sample
    [ -r "$1" ] || return 1
    MEMHOOK_STATE_STALL=
    while IFS='=' read -r ls_key ls_val; do
        case $ls_key in
            oom_kill) MEMHOOK_STATE_OOM=$ls_val ;;
            oom_gap) MEMHOOK_STATE_OOM_GAP=1 ;;
            band) MEMHOOK_STATE_BAND=$ls_val ;;
            up) MEMHOOK_STATE_UP=$ls_val ;;
            local_full) MEMHOOK_STATE_LOCAL_FULL=$ls_val ;;
            system_full) MEMHOOK_STATE_SYSTEM_FULL=$ls_val ;;
            max) MEMHOOK_STATE_MAX=$ls_val ;;
            max_src) MEMHOOK_STATE_MAX_SRC=$ls_val ;;
            sample_oom) MEMHOOK_STATE_SAMPLE_OOM=$ls_val ;;
            mem_avail) MEMHOOK_STATE_MEM_AVAIL=$ls_val ;;
            swap_free) MEMHOOK_STATE_SWAP_FREE=$ls_val ;;
            healthy) MEMHOOK_STATE_HEALTHY=$ls_val ;;
            stall) MEMHOOK_STATE_STALL=$ls_val ;;
        esac
    done < "$1"
    memhook_sample_valid || memhook_clear_sample
    if [ "$MEMHOOK_STATE_OOM" = unknown ]; then
        MEMHOOK_STATE_OOM=
    elif ! memhook_is_uint "$MEMHOOK_STATE_OOM"; then
        memhook_clear_sample
        return 1
    fi
    case $MEMHOOK_STATE_BAND in
        0 | 80 | 90) ;;
        *) memhook_clear_sample; return 1 ;;
    esac
    return 0
}

# memhook_state_record <oom_kill> <band> [oom_gap]
# Sets MEMHOOK_RECORD to the state file content: these values plus the
# MEMHOOK_STATE_* stall sample, if there is one. An empty <oom_kill> means no
# valid reading yet; oom_gap is written only when 1. Always written padded to 320
# bytes, more than the longest record, so that a rewrite in place leaves no
# remains of the previous one. `stall` stays last: a cut-off record is invalid.
memhook_state_record() {
    MEMHOOK_RECORD="oom_kill=${1:-unknown}
band=$2
"
    if [ "${3:-0}" -eq 1 ]; then
        MEMHOOK_RECORD="${MEMHOOK_RECORD}oom_gap=1
"
    fi
    [ -n "$MEMHOOK_STATE_UP" ] || return 0
    MEMHOOK_RECORD="${MEMHOOK_RECORD}up=$MEMHOOK_STATE_UP
local_full=$MEMHOOK_STATE_LOCAL_FULL
system_full=$MEMHOOK_STATE_SYSTEM_FULL
max=$MEMHOOK_STATE_MAX
max_src=$MEMHOOK_STATE_MAX_SRC
sample_oom=$MEMHOOK_STATE_SAMPLE_OOM
mem_avail=$MEMHOOK_STATE_MEM_AVAIL
swap_free=$MEMHOOK_STATE_SWAP_FREE
healthy=$MEMHOOK_STATE_HEALTHY
stall=$MEMHOOK_STATE_STALL
"
}

# memhook_save_state <state file> <oom_kill> <band> [oom_gap]
# Best-effort atomic write; a failure (perms, full /tmp) must never break
# the tool call — the hook observes, it does not enforce.
memhook_save_state() {
    memhook_state_record "$2" "$3" "${4:-0}"
    if { printf '%-320s\n' "$MEMHOOK_RECORD" > "$1.tmp.$$"; } 2>/dev/null; then
        mv -f "$1.tmp.$$" "$1" 2>/dev/null || rm -f "$1.tmp.$$" 2>/dev/null || :
    fi
}

# memhook_update_state <state file> <oom_kill> <band> [oom_gap]
# Rewrites existing state for the silent path, builtin-only: `mv` would be a
# fork on every tool call. Opening with <> does not truncate, so a parallel
# hook of the same session never finds the file empty.
memhook_update_state() {
    if [ -f "$1" ] && [ ! -L "$1" ]; then
        memhook_state_record "$2" "$3" "${4:-0}"
        if { printf '%-320s\n' "$MEMHOOK_RECORD" 1<> "$1"; } 2>/dev/null; then
            return 0
        fi
    fi
    memhook_save_state "$1" "$2" "$3" "${4:-0}"
}

# memhook_new_sample <oom_kill>
# Makes the current sample the stored baseline, with no incident open. Never
# on the steady silent path, so it can afford the /proc/meminfo reference.
memhook_new_sample() {
    memhook_clear_sample
    [ "$MEMHOOK_STALL_DATA" -eq 1 ] || return 0
    memhook_read_meminfo "${BOXA_MEMHOOK_MEMINFO_FILE:-/proc/meminfo}"
    MEMHOOK_STATE_MEM_AVAIL=$MEMHOOK_MEM_AVAIL
    MEMHOOK_STATE_SWAP_FREE=$MEMHOOK_SWAP_FREE
    memhook_advance_sample "$1"
}

# memhook_advance_sample <oom_kill>
# Copies the current counters into the stored sample. <oom_kill> is the last
# valid counter up to now, empty if there was none: an older one is still sound,
# because no growth since then means no growth since this sample.
memhook_advance_sample() {
    MEMHOOK_STATE_UP=$MEMHOOK_UP
    MEMHOOK_STATE_LOCAL_FULL=$MEMHOOK_LOCAL_FULL
    MEMHOOK_STATE_SYSTEM_FULL=$MEMHOOK_SYSTEM_FULL
    MEMHOOK_STATE_MAX=$MEMHOOK_MAX
    MEMHOOK_STATE_MAX_SRC=$MEMHOOK_MAX_SRC
    MEMHOOK_STATE_SAMPLE_OOM=$1
}

# memhook_stall_step <oom_kill to store>
# Compares the current sample with the loaded one and moves the stored sample
# forward. Sets MEMHOOK_STALL_REPORT, MEMHOOK_STALL_OOM (kills over the compared
# interval, empty if unknown) and MEMHOOK_SAMPLE_SAVE: none | update
# (in place) | replace (new baseline). Needs memhook_oom_action first: a
# regressed oom_kill counter means a new cgroup.
memhook_stall_step() {
    MEMHOOK_STALL_REPORT=0
    MEMHOOK_STALL_OOM=
    MEMHOOK_SAMPLE_SAVE=none
    if [ "$MEMHOOK_STALL_DATA" -ne 1 ]; then
        # The kept sample cannot be compared with the counter of a new cgroup.
        if [ "$MEMHOOK_OOM_ACTION" = seed ]; then MEMHOOK_STATE_SAMPLE_OOM=; fi
        return 0
    fi
    memhook_stall_compare \
        "$MEMHOOK_STATE_UP" "$MEMHOOK_STATE_LOCAL_FULL" \
        "$MEMHOOK_STATE_SYSTEM_FULL" "$MEMHOOK_STATE_MAX" \
        "$MEMHOOK_STATE_MAX_SRC" \
        "$MEMHOOK_UP" "$MEMHOOK_LOCAL_FULL" "$MEMHOOK_SYSTEM_FULL" \
        "$MEMHOOK_MAX" "$MEMHOOK_MAX_SRC"
    if [ "$MEMHOOK_OOM_ACTION" = seed ]; then MEMHOOK_STALL_INTERVAL=reset; fi
    case $MEMHOOK_STALL_INTERVAL in
        hold) return 0 ;;
        reset)
            memhook_new_sample "$1"
            MEMHOOK_SAMPLE_SAVE=replace
            return 0
            ;;
    esac
    memhook_counter_delta "$MEMHOOK_STATE_SAMPLE_OOM" "$MEMHOOK_OOM_KILL" || :
    MEMHOOK_STALL_OOM=$MEMHOOK_DELTA
    memhook_stall_incident "$MEMHOOK_STATE_STALL" "$MEMHOOK_STATE_HEALTHY"
    memhook_advance_sample "$1"
    MEMHOOK_STATE_STALL=$MEMHOOK_STALL_OPEN
    MEMHOOK_STATE_HEALTHY=$MEMHOOK_STALL_HEALTHY
    MEMHOOK_SAMPLE_SAVE=update
}

# ---------------------------------------------------------------------------
# Speak-up message assembly (forks allowed here — rare path)
# ---------------------------------------------------------------------------

# memhook_raise_guidance <identity file>
# Sets MEMHOOK_RAISE — how to raise the Memory limit, keyed to this project.
memhook_raise_guidance() {
    rg_key=$(jq -r '.projectKey // empty' "$1" 2>/dev/null) || rg_key=
    [ -n "$rg_key" ] || rg_key="<absolute host project path>"
    MEMHOOK_RAISE="To raise it, ask the user to edit ~/.config/boxa/resources.conf ON THE HOST — section [${rg_key}], key 'memory = <size>' (e.g. memory = 12g) — any following 'boxa' invocation converges the running Container live (no restart)."
}

# memhook_oom_message <delta> <limit_h> <usage_h> <oom_gap>
# Sets MEMHOOK_MSG_OOM. After a gap in the counter the kills may be older than
# the last tool call, and the text says so. Victim details come from the newest matching kernel
# log record (VM-shared ring buffer — attribution hedged, per header).
memhook_oom_message() {
    om_line=
    if [ -n "${BOXA_MEMHOOK_DMESG_FILE:-}" ]; then
        om_line=$(grep -iE 'out of memory: Killed process' \
            "$BOXA_MEMHOOK_DMESG_FILE" 2>/dev/null | tail -n 1)
    else
        om_line=$(dmesg 2>/dev/null \
            | grep -iE 'out of memory: Killed process' | tail -n 1)
    fi

    om_victim="victim details unavailable (kernel log unreadable or already rotated)"
    if [ -n "$om_line" ] && memhook_parse_kill_line "$om_line"; then
        if [ -n "$MEMHOOK_VICTIM_RSS_KB" ]; then
            memhook_human_bytes "$(( MEMHOOK_VICTIM_RSS_KB * 1024 ))"
        else
            MEMHOOK_HUMAN="unknown"
        fi
        om_when=
        om_now=
        if IFS=' .' read -r om_now _ 2>/dev/null \
            < "${BOXA_MEMHOOK_UPTIME_FILE:-/proc/uptime}" \
            && [ -n "$MEMHOOK_VICTIM_TS" ]; then
            case $om_now in
                *[!0-9]*) ;;
                *)
                    if [ "$om_now" -ge "$MEMHOOK_VICTIM_TS" ]; then
                        memhook_format_ago "$(( om_now - MEMHOOK_VICTIM_TS ))"
                        om_when=", $MEMHOOK_AGO"
                    fi
                    ;;
            esac
        fi
        om_victim="most recent kernel record: process '$MEMHOOK_VICTIM_NAME' (PID $MEMHOOK_VICTIM_PID), anon RSS $MEMHOOK_HUMAN$om_when. The WSL VM shares one kernel log, so if another project OOM-killed at the same moment this record could be its; the counter above is authoritative for THIS project."
    fi

    om_count="A process in this project was OOM-killed"
    if [ "$1" -gt 1 ]; then
        om_count="$1 processes in this project were OOM-killed"
    fi
    om_since="since the last tool call"
    if [ "$4" -eq 1 ]; then
        om_since="since the kill counter was last readable, possibly before the last tool call"
    fi

    MEMHOOK_MSG_OOM="[boxa memory] $om_count by the kernel $om_since (Memory limit: $2, effective usage now: $3); $om_victim
- The kernel selected the victim by its oom_score heuristic (observed to favor the largest process) — it is NOT necessarily the command you just ran; the victim may be a background process or a nested Docker workload.
- The Container keeps running; only the victim died. Do not retry the killed work as-is — at the same Memory limit it will likely be killed again. $MEMHOOK_RAISE"
}

# memhook_band_message <band> <pct> <usage_h> <limit_h>
# Sets MEMHOOK_MSG_BAND.
memhook_band_message() {
    if [ "$1" -eq 90 ]; then
        MEMHOOK_MSG_BAND="[boxa memory] Memory warning: this project is at ${2}% of its Memory limit ($3 of $4, reclaimable file cache excluded — this is real demand). An OOM kill is imminent if usage keeps growing — the kernel will pick a victim by heuristic. Avoid starting new memory-heavy processes and free memory now (the limit covers everything in the Container, nested Docker workloads included). $MEMHOOK_RAISE"
    else
        MEMHOOK_MSG_BAND="[boxa memory] Memory warning: this project is at ${2}% of its Memory limit ($3 of $4, reclaimable file cache excluded — this is real demand). The limit counts everything in the Container — your processes plus nested Docker workloads. Past 90% an OOM kill becomes likely; consider bounding memory-heavy work. $MEMHOOK_RAISE"
    fi
}

# memhook_stall_amount <stalled_us> <elapsed_us>
# Sets MEMHOOK_AMOUNT to "9 min 0 s (90%)", or "not measurable" when unknown.
memhook_stall_amount() {
    MEMHOOK_AMOUNT="not measurable"
    [ -n "$1" ] || return 0
    memhook_format_span "$1"
    MEMHOOK_AMOUNT="$MEMHOOK_SPAN ($(( $1 * 100 / $2 ))%)"
}

# memhook_vm_message
# Sets MEMHOOK_VM to the system-wide MemAvailable and SwapFree now against the
# stall baseline; empty when /proc/meminfo has neither. Context only: it never
# decides the classification, and swap is not required to exist.
memhook_vm_message() {
    MEMHOOK_VM=
    if [ -n "$MEMHOOK_MEM_AVAIL" ]; then
        memhook_human_bytes "$(( MEMHOOK_MEM_AVAIL * 1024 ))"
        MEMHOOK_VM=" System-wide RAM available now: $MEMHOOK_HUMAN"
        if [ -n "$MEMHOOK_STATE_MEM_AVAIL" ]; then
            memhook_human_bytes "$(( MEMHOOK_STATE_MEM_AVAIL * 1024 ))"
            MEMHOOK_VM="$MEMHOOK_VM ($MEMHOOK_HUMAN at the session baseline)"
        fi
        MEMHOOK_VM="$MEMHOOK_VM."
    fi
    if [ "$MEMHOOK_SWAP_TOTAL" = 0 ]; then
        MEMHOOK_VM="$MEMHOOK_VM No system swap."
    elif [ -n "$MEMHOOK_SWAP_FREE" ]; then
        memhook_human_bytes "$(( MEMHOOK_SWAP_FREE * 1024 ))"
        MEMHOOK_VM="$MEMHOOK_VM System swap free now: $MEMHOOK_HUMAN"
        if [ -n "$MEMHOOK_STATE_SWAP_FREE" ]; then
            memhook_human_bytes "$(( MEMHOOK_STATE_SWAP_FREE * 1024 ))"
            MEMHOOK_VM="$MEMHOOK_VM ($MEMHOOK_HUMAN at the session baseline)"
        fi
        MEMHOOK_VM="$MEMHOOK_VM."
    fi
}

# memhook_stall_message <pct> <usage_h> <limit_h>
# Sets MEMHOOK_MSG_STALL from the last comparison. Empty pct = no limit set.
memhook_stall_message() {
    memhook_stall_amount "$MEMHOOK_STALL_LOCAL" "$MEMHOOK_STALL_ELAPSED"
    sm_local=$MEMHOOK_AMOUNT
    memhook_stall_amount "$MEMHOOK_STALL_SYSTEM" "$MEMHOOK_STALL_ELAPSED"
    sm_system=$MEMHOOK_AMOUNT
    memhook_format_span "$MEMHOOK_STALL_ELAPSED"
    sm_elapsed=$MEMHOOK_SPAN

    sm_hits="hits on this project's Memory limit: not measurable"
    if [ -n "$MEMHOOK_STALL_MAX" ]; then
        sm_hits="hits on this project's Memory limit: $MEMHOOK_STALL_MAX"
        if [ "$MEMHOOK_MAX_SRC" = h ]; then
            sm_hits="$sm_hits (hierarchical count, memory.events.local unavailable)"
        fi
    fi
    # Kills in the interval have their own report, now or at an earlier run.
    sm_oom=
    if [ "$MEMHOOK_STALL_OOM" = 0 ]; then
        sm_oom=" No process in this project was OOM-killed in that time."
    elif [ -z "$MEMHOOK_STALL_OOM" ] && [ "$MEMHOOK_OOM_ACTION" != report ]; then
        sm_oom=" OOM kills in this project in that time: not measurable."
    fi

    sm_next="Before repeating or starting heavy work (tests, lint, builds, browsers), check what is still running and run one heavy step at a time. If this recurs, tell the user."
    case $MEMHOOK_STALL_CLASS in
        local)
            sm_verdict="Probable local contention: the project was working against its own Memory limit."
            ;;
        wider)
            sm_verdict="Wider pressure: the signs point beyond this project's own Memory limit."
            sm_next="Hold back heavy work, and tell the user if tools stay slow. Raising this project's Memory limit is unlikely to help."
            ;;
        mixed)
            sm_verdict="Mixed evidence: the signals do not agree on this project's own Memory limit or on wider pressure alone."
            ;;
        *)
            sm_verdict="Cause unknown: a signal needed to tell local from wider pressure is missing."
            ;;
    esac

    memhook_vm_message
    MEMHOOK_MSG_STALL="[boxa memory] Memory stall: in the $sm_elapsed since this session's previous memory check, all active tasks were stuck waiting for memory for, in total, $sm_local in this project and $sm_system system-wide; $sm_hits.$sm_oom $sm_verdict Effective usage now: $2 of $3${1:+ (${1}%)}.$MEMHOOK_VM
- These are totals between two samples. It may have been one stall or several, it may be over already, and it does not show which command caused it.
- $sm_next Do not kill processes you did not start."
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

# memhook_append_context <message>
# Appends a paragraph to MEMHOOK_CONTEXT.
memhook_append_context() {
    MEMHOOK_CONTEXT="${MEMHOOK_CONTEXT:+$MEMHOOK_CONTEXT

}$1"
}

# memhook_observe [session-start]
# Everything but the JSON envelope: reads the hook input and the counters,
# updates the state and sets MEMHOOK_CONTEXT to the text for the agent, empty
# when there is nothing to say.
memhook_observe() {
    MEMHOOK_CONTEXT=
    # Host no-op branch (same managed settings are inert without identity).
    mh_identity=${BOXA_MEMHOOK_IDENTITY_FILE:-/etc/boxa/identity.json}
    [ -f "$mh_identity" ] || return 0
    umask 077

    memhook_read_session_id
    mh_session_id=${MEMHOOK_SESSION_ID:-ppid-${PPID:-$$}}
    memhook_sanitize_key "$mh_session_id"
    mh_session_key=$MEMHOOK_SAFE_KEY

    mh_cgdir=${BOXA_MEMHOOK_CGROUP_DIR:-/sys/fs/cgroup}
    if [ -n "${BOXA_MEMHOOK_STATE:-}" ]; then
        mh_state=$BOXA_MEMHOOK_STATE
    else
        mh_state_dir=${BOXA_MEMHOOK_STATE_DIR:-/tmp}
        memhook_sanitize_key "${USER:-agent}"
        mh_user_key=$MEMHOOK_SAFE_KEY
        mh_state=$mh_state_dir/boxa-memory-hook.$mh_user_key.$mh_session_key.state
    fi

    memhook_read_oom_kill "$mh_cgdir/memory.events"

    memhook_read_usage "$mh_cgdir"
    mh_usage=$MEMHOOK_USAGE
    mh_limit=
    read -r mh_limit 2>/dev/null < "$mh_cgdir/memory.max" || mh_limit=
    memhook_pct "$mh_usage" "$mh_limit"
    memhook_read_stall_sample "$mh_cgdir"

    if [ "${1:-}" = "session-start" ]; then
        if [ -z "${BOXA_MEMHOOK_STATE:-}" ]; then
            # SessionStart is already the non-steady path: prune abandoned
            # session state with one best-effort external call.
            find "$mh_state_dir" -maxdepth 1 -type f \
                -name "boxa-memory-hook.$mh_user_key.*.state" \
                -mtime +7 -delete 2>/dev/null || :
        fi
        # Establish the baseline before the first tool call. SessionStart is
        # deliberately seed-only and silent, even with a positive counter.
        mh_band=0
        if [ -n "$MEMHOOK_PCT" ]; then
            memhook_band_transition 0 "$MEMHOOK_PCT"
            mh_band=$MEMHOOK_NEW_BAND
        fi
        memhook_new_sample "$MEMHOOK_OOM_KILL"
        memhook_save_state "$mh_state" "$MEMHOOK_OOM_KILL" "$mh_band"
        return 0
    fi

    if ! memhook_load_state "$mh_state"; then
        if [ "${MEMHOOK_OOM_KILL:-0}" -eq 0 ]; then
            # No baseline and no known kills: initialize silently. A positive
            # counter instead remains reportable because the first tool call
            # may have incremented it before this PostToolUse hook ran.
            mh_band=0
            if [ -n "$MEMHOOK_PCT" ]; then
                memhook_band_transition 0 "$MEMHOOK_PCT"
                mh_band=$MEMHOOK_NEW_BAND
            fi
            memhook_new_sample "$MEMHOOK_OOM_KILL"
            memhook_save_state "$mh_state" "$MEMHOOK_OOM_KILL" "$mh_band"
            return 0
        fi
        MEMHOOK_STATE_OOM=0
        MEMHOOK_STATE_OOM_GAP=0
        MEMHOOK_STATE_BAND=0
    fi

    memhook_oom_action "$MEMHOOK_STATE_OOM" "$MEMHOOK_OOM_KILL"
    # What to store: this reading, or across a gap the last valid one.
    mh_oom=$MEMHOOK_OOM_KILL
    mh_oom_gap=0
    if [ -z "$mh_oom" ] && [ -n "$MEMHOOK_STATE_OOM" ]; then
        mh_oom=$MEMHOOK_STATE_OOM
        mh_oom_gap=1
    fi
    memhook_stall_step "$mh_oom"

    MEMHOOK_WARN_BAND=0
    MEMHOOK_NEW_BAND=$MEMHOOK_STATE_BAND
    if [ -n "$MEMHOOK_PCT" ]; then
        memhook_band_transition "$MEMHOOK_STATE_BAND" "$MEMHOOK_PCT"
    else
        # No limit set ("max") — bands are meaningless; disarm.
        MEMHOOK_NEW_BAND=0
    fi

    # Silent path: nothing to say, persist only what changed. A regressed
    # counter (cgroup recreated) reseeds silently.
    if [ "$MEMHOOK_OOM_ACTION" != report ] && [ "$MEMHOOK_WARN_BAND" -eq 0 ] \
        && [ "$MEMHOOK_STALL_REPORT" -eq 0 ]; then
        if [ "$MEMHOOK_OOM_ACTION" = seed ] \
            || [ "$MEMHOOK_SAMPLE_SAVE" = replace ]; then
            memhook_save_state "$mh_state" "$mh_oom" "$MEMHOOK_NEW_BAND" "$mh_oom_gap"
        elif [ "$MEMHOOK_SAMPLE_SAVE" = update ] \
            || [ "$MEMHOOK_NEW_BAND" -ne "$MEMHOOK_STATE_BAND" ] \
            || [ "$mh_oom" != "$MEMHOOK_STATE_OOM" ] \
            || [ "$mh_oom_gap" -ne "$MEMHOOK_STATE_OOM_GAP" ]; then
            memhook_update_state "$mh_state" "$mh_oom" "$MEMHOOK_NEW_BAND" "$mh_oom_gap"
        fi
        return 0
    fi

    # --- speak-up path (forks are fine from here) ---
    memhook_human_bytes "${mh_usage:-?}"
    mh_usage_h=$MEMHOOK_HUMAN
    memhook_human_bytes "${mh_limit:-?}"
    mh_limit_h=$MEMHOOK_HUMAN

    if [ "$MEMHOOK_OOM_ACTION" = report ] || [ "$MEMHOOK_WARN_BAND" -ne 0 ]; then
        memhook_raise_guidance "$mh_identity"
    fi
    if [ "$MEMHOOK_OOM_ACTION" = report ]; then
        memhook_oom_message "$MEMHOOK_OOM_DELTA" "$mh_limit_h" "$mh_usage_h" \
            "$MEMHOOK_STATE_OOM_GAP"
        memhook_append_context "$MEMHOOK_MSG_OOM"
    fi
    if [ "$MEMHOOK_WARN_BAND" -ne 0 ]; then
        memhook_band_message "$MEMHOOK_WARN_BAND" "$MEMHOOK_PCT" "$mh_usage_h" "$mh_limit_h"
        memhook_append_context "$MEMHOOK_MSG_BAND"
    fi
    if [ "$MEMHOOK_STALL_REPORT" -eq 1 ]; then
        memhook_read_meminfo "${BOXA_MEMHOOK_MEMINFO_FILE:-/proc/meminfo}"
        memhook_stall_message "$MEMHOOK_PCT" "$mh_usage_h" "$mh_limit_h"
        memhook_append_context "$MEMHOOK_MSG_STALL"
    fi

    memhook_save_state "$mh_state" "$mh_oom" "$MEMHOOK_NEW_BAND" "$mh_oom_gap"
}

memhook_main() {
    memhook_observe "$@"
    [ -n "$MEMHOOK_CONTEXT" ] || return 0
    jq -n \
        --arg context "$MEMHOOK_CONTEXT" \
        '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $context}}'
}

if [ -z "${BOXA_MEMHOOK_NO_MAIN:-}" ]; then
    memhook_main "$@"
fi
