#!/bin/bash
set -euo pipefail
# Idempotent host-side staging for the agent-browser Python helpers (ADR 0010).
#
# The proxy daemon and summary generator run as the `boxa-agent` OS user
# (ADR 0010 § Actor 1, Actor 3). On hosts where the developer's $HOME is
# 0700/0750, boxa-agent cannot traverse into the repo checkout to exec
# scripts under `$BOXA_DIR/scripts/`. The broker therefore expects these
# helpers at a root-owned, world-traversable location:
#
#   /usr/local/lib/boxa/agent-browser/
#       agent-browser-proxy.py
#       agent-browser-summarize.py
#       python/        only while Boxa uses its own Python (lib/host-python.sh):
#                      a copy that boxa-agent can read and only root can write
#
# Re-runs are no-ops when both files already match the in-tree sources.
# Called from install.sh during fresh install (sole creator path) and from
# `boxa update` as a self-heal for existing installs that predate this
# staging requirement.

STAGE_DIR="/usr/local/lib/boxa/agent-browser"
# install.sh and docker-run.sh both invoke this script with an absolute
# path, so a plain dirname is reliable. `readlink -f` is GNU-only and
# breaks on macOS/BSD where readlink lacks -f.
BOXA_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SRC_PROXY="$BOXA_DIR/scripts/agent-browser-proxy.py"
SRC_SUMMARIZE="$BOXA_DIR/scripts/agent-browser-summarize.py"

# shellcheck source=../lib/host-python.sh disable=SC1091
source "$BOXA_DIR/lib/host-python.sh"
# shellcheck source=../lib/system-file.sh disable=SC1091
source "$BOXA_DIR/lib/system-file.sh"

QUIET_IF_NOOP=false
for arg in "$@"; do
    case "$arg" in
        --quiet-if-noop) QUIET_IF_NOOP=true ;;
        -h|--help)
            cat <<EOF
Usage: ensure-agent-browser-helpers.sh [--quiet-if-noop]

Stages the agent-browser Python helpers to $STAGE_DIR so the boxa-agent
OS user can exec them regardless of \$HOME perms.

Options:
  --quiet-if-noop   Suppress output when nothing needed to be done.
EOF
            exit 0 ;;
        *)
            echo "ensure-agent-browser-helpers.sh: unknown arg '$arg'" >&2
            exit 2 ;;
    esac
done

log() { $QUIET_IF_NOOP || printf '%s\n' "$*"; }
loud() { printf '%s\n' "$*"; }
warn() { printf '%s\n' "$*" >&2; }

if [ ! -r "$SRC_PROXY" ] || [ ! -r "$SRC_SUMMARIZE" ]; then
    warn "Agent-browser helper sources missing in checkout ($BOXA_DIR/scripts/); cannot stage."
    exit 1
fi

actions=0

# Directory: root:root 0755 so boxa-agent can traverse + read but not write.
if [ ! -d "$STAGE_DIR" ]; then
    boxa::sudo_022 install -d -m 0755 -o 0 -g 0 "$STAGE_DIR"
    loud "Created $STAGE_DIR (root:root 0755)"
    actions=$((actions + 1))
fi

# Compare-and-copy. `cmp -s` is a no-op probe; if the staged file already
# matches, skip the sudo install (avoids unnecessary inode churn + sudo
# prompt). Staged files are mode 0755 root:root world-readable, so the
# comparison itself doesn't need sudo — keeping the no-op path
# prompt-free for `boxa update`.
stage_one() {
    local src="$1" name="$2"
    local dst="$STAGE_DIR/$name"
    if [ -r "$dst" ] && cmp -s "$src" "$dst"; then
        return 0
    fi
    sudo install -m 0755 -o 0 -g 0 "$src" "$dst"
    loud "Staged $name -> $dst"
    actions=$((actions + 1))
}

stage_one "$SRC_PROXY" "agent-browser-proxy.py"
stage_one "$SRC_SUMMARIZE" "agent-browser-summarize.py"

# macOS runs the helpers as the developer, who can read the original.
stage_python() {
    local id tmp rc=0
    [ "$(uname -s)" = Linux ] || return 0
    host_python::resolve || return 0        # the broker says why it is off
    [ "$HOST_PYTHON" != "$HOST_PYTHON_SYSTEM" ] || return 0
    id="${HOST_PYTHON%/bin/python3}"
    id="${id##*/}"
    [ "$(cat "$STAGE_DIR/python/.boxa-build" 2>/dev/null)" != "$id" ] || return 0
    if [ "$id" != "$(host_python::build_id)" ]; then
        # Its checksum went away with the update of Boxa.
        warn "Agent-browser needs a copy of Boxa's current Python. Install it: boxa doctor --fix host-python"
        return 1
    fi
    tmp="$(mktemp -d)"
    if ! host_python::fetch "$tmp/archive"; then
        rm -rf "$tmp"
        return 1
    fi
    host_python::pin
    loud "Copying Boxa's own Python for boxa-agent, owned by root -> $STAGE_DIR/python"
    # shellcheck disable=SC2016,SC2024 # expands as root; the archive is ours
    sudo /bin/sh -c "$HOST_PYTHON_ROOT_UNPACK"'
        printf "%s\n" "$4" > "$1/python/.boxa-build"
        rm -rf "$5.old"
        [ ! -e "$5" ] || mv "$5" "$5.old"
        mv "$1/python" "$5"
        rm -rf "$1" "$5.old"
    ' sh "$STAGE_DIR/python.new" "$PIN_SHA" "$PIN_BYTES" "$id" "$STAGE_DIR/python" \
        < "$tmp/archive" || rc=1
    rm -rf "$tmp"
    [ "$rc" -eq 0 ] || return 1
    actions=$((actions + 1))
}
stage_python

if [ "$actions" -eq 0 ]; then
    log "Agent-browser helpers already staged at $STAGE_DIR (no changes)."
fi
