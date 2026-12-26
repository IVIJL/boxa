# shellcheck shell=bash
# =============================================================================
# Reader and printer for `scripts/dns-install.sh drift`
# =============================================================================
# Sourced by scripts/dns-install.sh (`dns-status`) and by docker-run.sh
# (`boxa doctor`), so both show the same items with the same words.
#
# Items: windows-dns, windows-ca, windows-firewall, wsl-libc.
# States: ok | missing | conflict | unknown | n/a. An optional `<item>-detail`
# line explains the state to a person; code decides by the state only.
# =============================================================================

_WINDOWS_HOST_STATE_REPORT=""

# Load a drift report from stdin.
windows_host_state::read() {
    _WINDOWS_HOST_STATE_REPORT="$(cat)"
}

# Print the value of one report key, or nothing.
windows_host_state::get() {
    local wanted="$1" key value
    while IFS='=' read -r key value; do
        if [ "$key" = "$wanted" ]; then
            printf '%s' "$value"
            return 0
        fi
    done <<< "$_WINDOWS_HOST_STATE_REPORT"
}

# True for confirmed drift. `unknown` is no evidence, and a failing libc lookup
# counts only with a healthy rule: without one it is a consequence.
windows_host_state::drifted() {
    local dns
    dns="$(windows_host_state::get windows-dns)"
    case "$dns" in missing|conflict) return 0 ;; esac
    [ "$(windows_host_state::get windows-ca)" != missing ] || return 0
    [ "$(windows_host_state::get windows-firewall)" != missing ] || return 0
    [ "$dns" = ok ] && [ "$(windows_host_state::get wsl-libc)" = missing ]
}

windows_host_state::print() {
    local item state detail
    # Nothing to show outside WSL2.
    [ -n "$(windows_host_state::get windows-dns)" ] || return 0
    echo
    echo "Windows host state:"
    for item in windows-dns windows-ca windows-firewall wsl-libc; do
        state="$(windows_host_state::get "$item")"
        detail="$(windows_host_state::get "$item-detail")"
        printf '  %-18s %s%s\n' "$item:" "$state" "${detail:+ - $detail}"
        if [ "$state" = missing ] && [ "$item" != wsl-libc ]; then
            printf '  %-18s Repair: boxa doctor --fix %s\n' "" "$item"
        fi
    done
}
