#!/bin/bash
set -euo pipefail

# =============================================================================
# Python of the host commands: provisioning step `host-python` (ADR 0017, 0041)
# =============================================================================
# probe     print ok, missing or declined (registry, category B)
# offer     install.sh and `boxa update`: ask once per build; silent when done.
#           --yes takes the offer, --non-interactive only says how to do it
# enable    `boxa doctor --fix host-python`: ask, also after a decline
# doctor    one line: which Python Boxa uses
# fetch F   put the verified archive of the current build into F
# remove    remove everything this script installed, and nothing else
#
# The choice itself is lib/host-python.sh. This script only ever writes below
# ~/.local/lib/boxa/python: no system package, no PATH, no other Python. The
# root-owned copies are made by their users: the Git guard
# (scripts/review/guardhost.py) and Agent-browser
# (scripts/ensure-agent-browser-helpers.sh).
#
# Works in bash 3.2: install.sh calls it on macOS.
# =============================================================================

BOXA_DIR="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=../lib/host-python.sh disable=SC1091
source "$BOXA_DIR/lib/host-python.sh"

DECLINED="${XDG_CONFIG_HOME:-$HOME/.config}/boxa/host-python-declined"
# Root-owned copy for boxa-agent, see ensure-agent-browser-helpers.sh.
AGENT_COPY=/usr/local/lib/boxa/agent-browser/python
NEEDS_IT="the review and the Git guard, MCP servers, T3 and Agent-browser"

ID="$(host_python::build_id)"
CURRENT="$HOST_PYTHON_ROOT/$ID"

say() { printf 'boxa: %s\n' "$*" >&2; }

state() {
    if host_python::resolve \
            && { [ "$HOST_PYTHON" = "$HOST_PYTHON_SYSTEM" ] \
                 || [ "$HOST_PYTHON" = "$CURRENT/bin/python3" ]; }; then
        echo ok
    elif [ "$(cat "$DECLINED" 2>/dev/null)" = "$ID" ]; then
        echo declined
    else
        echo missing
    fi
}

describe() {
    host_python::pin || {
        say "there is no Python build for this machine ($(uname -s) $(uname -m)). Install the python3 package of the system, $(host_python::conf min) or newer."
        return 1
    }
    echo ""
    echo "Boxa needs Python $(host_python::conf min) or newer on this machine for $NEEDS_IT."
    if [ -n "$HOST_PYTHON" ]; then
        echo "  It uses its own older build, $HOST_PYTHON. A newer one, $ID, is ready."
    else
        echo "  $HOST_PYTHON_WHY."
    fi
    cat <<EOF
Boxa can bring its own CPython $(host_python::conf version) (python-build-standalone, the builds uv uses):
  from:  $PIN_URL
  size:  $((PIN_BYTES / 1000000)) MB to download, checked against the SHA-256 written in Boxa; $PIN_MB MB unpacked
  to:    $CURRENT
No system package is installed, PATH and your python3 stay as they are, and
\`boxa uninstall\` removes it.
EOF
    if [ "$(uname -s)" = Linux ]; then
        echo "Agent-browser runs as another user, who cannot read your home. It gets a copy that"
        echo "belongs to root, in $AGENT_COPY."
    fi
}

work=""
cleanup() { [ -z "$work" ] || rm -rf "$work"; }

# Everything happens in a directory with another name. The last step is one
# rename, so a build with its final name is complete.
install_own() {
    local dir pid old="$HOST_PYTHON"
    umask 022
    mkdir -p "$HOST_PYTHON_ROOT" || return 1
    for dir in "$HOST_PYTHON_ROOT"/.new.*; do   # left by an interrupted run
        pid="${dir##*.}"
        [ ! -d "$dir" ] || kill -0 "$pid" 2>/dev/null || rm -rf "$dir"
    done
    work="$HOST_PYTHON_ROOT/.new.$$"
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM HUP
    rm -rf "$work"
    mkdir "$work" || return 1
    host_python::fetch "$work/archive.tar.gz" || return 1
    # The checksum already says that this is the pinned archive. A wrong pin
    # must not write outside either; tar itself refuses to go through a link.
    if tar -tzf "$work/archive.tar.gz" | grep -qvE '^python(/|$)' \
            || tar -tzf "$work/archive.tar.gz" | grep -qE '(^|/)\.\.(/|$)'; then
        say "the archive has files outside its directory; it was not unpacked."
        return 1
    fi
    if ! tar -xzof "$work/archive.tar.gz" -C "$work"; then
        say "the archive could not be unpacked; nothing was installed."
        return 1
    fi
    chmod -R go-w "$work/python" || return 1
    mv "$work/archive.tar.gz" "$work/python/archive.tar.gz" || return 1
    if ! host_python::fits "$work/python/bin/python3"; then
        say "the new Python does not run on this machine ($HOST_PYTHON_WHY); nothing was installed."
        return 1
    fi
    sync
    if [ -e "$CURRENT" ] && ! host_python::fits "$CURRENT/bin/python3"; then
        mv "$CURRENT" "$work/damaged"
    fi
    # rename(2) through Python: `mv` would move into a directory that a second
    # installation has put there meanwhile.
    if ! "$work/python/bin/python3" -I -S -B -c \
            'import os, sys; os.rename(sys.argv[1], sys.argv[2])' "$work/python" "$CURRENT" 2>/dev/null \
            && ! host_python::fits "$CURRENT/bin/python3"; then
        say "$CURRENT could not be created; nothing was installed."
        return 1
    fi
    touch "$CURRENT"
    # The build used until now stays: a running server or an open Lab may still
    # start programs with it. The next update removes it.
    for dir in "$HOST_PYTHON_ROOT"/[0-9]*; do
        case "$dir" in
            "$CURRENT"|"${old%/bin/python3}") ;;
            *) rm -rf "$dir" ;;
        esac
    done
    rm -f "$DECLINED"
    HOST_PYTHON=""
    host_python::resolve
    echo "Installed. Boxa uses $HOST_PYTHON."
}

ask_and_install() {
    local yes="$1" answer=""
    describe || return 1
    if ! $yes; then
        printf 'Download and install it now? [y/N] '
        read -r answer || answer=""
        case "$answer" in
            y|Y|yes|YES) ;;
            *)
                mkdir -p "$(dirname "$DECLINED")"
                printf '%s\n' "$ID" > "$DECLINED"
                echo ""
                if [ -n "$HOST_PYTHON" ]; then
                    echo "Nothing was changed. Boxa keeps using $HOST_PYTHON."
                else
                    echo "Nothing was changed. Off without Python: $NEEDS_IT."
                fi
                echo "The rest of Boxa works. Later: boxa doctor --fix host-python"
                return 1 ;;
        esac
    fi
    install_own
}

offer() {
    local how=ask
    case "${1:-}" in
        --yes) how=yes ;;
        --non-interactive) how=say ;;
        "") { [ -t 0 ] && [ -t 1 ]; } || how=say ;;
        *) say "offer: unknown option $1"; return 2 ;;
    esac
    [ "$(state)" = missing ] || return 0
    host_python::resolve || true
    case "$how" in
        yes) ask_and_install true ;;
        # A decline is an answer, not a failure of install.sh or the update.
        ask) ask_and_install false || [ "$(state)" = declined ] ;;
        say)
            if [ -n "$HOST_PYTHON" ]; then
                echo "A newer build of Boxa's own Python is ready ($ID). Install it with: boxa doctor --fix host-python"
            else
                say "no fitting Python on this machine: $HOST_PYTHON_WHY. Off without it: $NEEDS_IT."
                say "Boxa can bring its own and asks first: boxa doctor --fix host-python"
            fi ;;
    esac
}

enable() {
    if [ "$(state)" = ok ]; then
        doctor
        return 0
    fi
    host_python::resolve || true
    if ! { [ -t 0 ] && [ -t 1 ]; }; then
        describe || return 1
        echo "Not a terminal, so nothing was changed. Run it in one: boxa doctor --fix host-python"
        return 1
    fi
    ask_and_install false
}

doctor() {
    if ! host_python::resolve; then
        echo "Python of the host commands: none; $HOST_PYTHON_WHY. Off: $NEEDS_IT."
        return 0
    fi
    local origin="Boxa's own; $HOST_PYTHON_WHY"
    [ "$HOST_PYTHON" != "$HOST_PYTHON_SYSTEM" ] || origin="the system's"
    echo "Python of the host commands: $HOST_PYTHON ($(host_python -I -S -c \
        'import platform; print(platform.python_version())'), $origin)"
}

remove() {
    rm -f "$DECLINED"
    if [ -d "$HOST_PYTHON_ROOT" ]; then
        rm -rf "$HOST_PYTHON_ROOT"
        rmdir "$(dirname "$HOST_PYTHON_ROOT")" 2>/dev/null || true
        echo "Removed Boxa's own Python: $HOST_PYTHON_ROOT"
    fi
    if [ -d "$AGENT_COPY" ]; then
        sudo rm -rf "$AGENT_COPY"
        echo "Removed its copy for Agent-browser: $AGENT_COPY"
    fi
}

case "${1:-}" in
    probe)  state ;;
    offer)  shift; offer "$@" ;;
    enable) enable ;;
    doctor) doctor ;;
    fetch)  [ -n "${2:-}" ] || { say "fetch needs a file"; exit 2; }; host_python::fetch "$2" ;;
    remove) remove ;;
    *) echo "usage: ensure-host-python.sh probe|offer [--yes|--non-interactive]|enable|doctor|fetch FILE|remove" >&2
       exit 2 ;;
esac
