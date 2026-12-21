#!/usr/bin/env bash
set -euo pipefail
# Idempotent host-side seed/refresh of the `boxa` agent skill (ADR 0011 § Layer 2).
#
# Source files live at <boxa-repo>/skills/boxa/. This script stages
# SKILL.md and the plain-text SessionStart template in ~/.agents/skills/boxa and
# creates per-agent symlinks at ~/.claude/skills/boxa and
# ~/.codex/skills/boxa so Claude Code, Codex, and any other
# agentskills.io-compatible agent see the same content. All three trees
# are bind-mounted into boxa Containers (ADR 0002), so the skill
# reaches Containers automatically without per-Container provisioning.
#
# Called from install.sh during fresh install and from the
# `boxa update` self-heal chain in docker-run.sh for existing installs.
# Mirrors the shape of ensure-agent-browser-host-state.sh and
# ensure-agent-browser-helpers.sh.

BOXA_DIR="$(cd "$(dirname "$0")/.." && pwd)"
QUIET_IF_NOOP=false

for arg in "$@"; do
    case "$arg" in
        --quiet-if-noop) QUIET_IF_NOOP=true ;;
        -h|--help)
            cat <<EOF
Usage: ensure-boxa-skill.sh [--quiet-if-noop]

Seeds the user-level 'boxa' agent skill from the boxa repo into
~/.agents/skills/boxa/ and creates per-agent symlinks for Claude Code
and Codex. Idempotent: re-runs are no-ops when content already matches.

Options:
  --quiet-if-noop   Suppress output when nothing needed to be done.
EOF
            exit 0 ;;
        *)
            echo "ensure-boxa-skill.sh: unknown arg '$arg'" >&2
            exit 2 ;;
    esac
done

log() { $QUIET_IF_NOOP || printf '%s\n' "$*"; }
loud() { printf '%s\n' "$*"; }
warn() { printf '%s\n' "$*" >&2; }

SRC="$BOXA_DIR/skills/boxa/SKILL.md"
TEXT_SRC="$BOXA_DIR/skills/boxa/session-start.md"
DEST_DIR="$HOME/.agents/skills/boxa"
DEST="$DEST_DIR/SKILL.md"
TEXT_DEST="$DEST_DIR/session-start.md"
LINK_TARGET="../../.agents/skills/boxa"

if [ ! -r "$SRC" ]; then
    warn "Boxa skill source missing in checkout ($SRC); cannot stage."
    exit 1
fi

WARNINGS=()
actions=0

if [[ ! -f "$TEXT_SRC" || -L "$TEXT_SRC" || ! -s "$TEXT_SRC" ]] ||
   (( $(wc -c < "$TEXT_SRC") > 16384 )); then
    warn "Expected a non-empty SessionStart template of at most 16384 bytes: $TEXT_SRC"
    exit 1
fi
for target in "$HOME/.agents" "$HOME/.agents/skills" "$DEST_DIR"; do
    if [ -L "$target" ]; then
        warn "Keeping user-managed skills at $target. Skipping skill links. SessionStart uses its short fallback when the template path is redirected in the Container."
        exit 0
    fi
done
for target in "$DEST" "$TEXT_DEST"; do
    if [ ! -L "$target" ] && [ -e "$target" ] && [ ! -f "$target" ]; then
        warn "Expected a regular file: $target"
        exit 1
    fi
done
mkdir -p "$DEST_DIR"

# The directory is mounted, so replacing a member is atomic for running
# Containers too. A concurrent SessionStart sees either complete version.
if [ -L "$TEXT_DEST" ]; then
    WARNINGS+=("Keeping user-managed $TEXT_DEST. The reader uses its safe fallback for linked text.")
elif ! cmp -s "$TEXT_SRC" "$TEXT_DEST"; then
    tmp=$(mktemp "$DEST_DIR/.session-start.XXXXXXXX")
    trap 'rm -f -- "$tmp"' EXIT
    cp "$TEXT_SRC" "$tmp"
    chmod 0644 "$tmp"
    mv -f -- "$tmp" "$TEXT_DEST"
    trap - EXIT
    loud "Updated $TEXT_DEST"
    actions=$((actions + 1))
fi

# Content-aware sync. cmp -s returns non-zero when files differ OR when
# $DEST is absent; either case means we copy. cp overwrites in place
# rather than unlink-then-recreate so the destination inode is stable
# (consistent with feedback_bindmount_inode, even though $HOME is not
# itself bind-mounted — keeping the habit avoids future regressions if
# the layout ever changes).
if [ -L "$DEST" ]; then
    WARNINGS+=("Keeping user-managed $DEST. Update it through your dotfiles.")
elif ! cmp -s "$SRC" "$DEST" 2>/dev/null; then
    cp "$SRC" "$DEST"
    loud "Updated $DEST"
    actions=$((actions + 1))
fi

# Per-agent symlinks. Relative target so the link survives a $HOME
# rename or a different mount point for the home directory.
for agent_dir in "$HOME/.claude/skills" "$HOME/.codex/skills"; do
    mkdir -p "$agent_dir"
    link="$agent_dir/boxa"

    if [ -L "$link" ]; then
        current="$(readlink "$link")"
        if [ "$current" = "$LINK_TARGET" ]; then
            continue
        fi
        # Existing symlink points elsewhere — could be a user's own
        # boxa skill or a stale link to a previous layout. Do not
        # clobber. Surface via the WARNINGS collector so the install
        # summary highlights it.
        WARNINGS+=("$link is a symlink to '$current' (not our target); leaving it alone")
        continue
    fi

    if [ -e "$link" ]; then
        # Regular file or directory at that path — almost certainly the
        # user's own custom 'boxa' skill. Never overwrite user content.
        WARNINGS+=("$link exists and is not a symlink; leaving it alone (user's own 'boxa' skill?)")
        continue
    fi

    ln -s "$LINK_TARGET" "$link"
    loud "Linked $link -> $LINK_TARGET"
    actions=$((actions + 1))
done

if [ "$actions" -eq 0 ] && [ "${#WARNINGS[@]}" -eq 0 ]; then
    log "Boxa skill already seeded at $DEST_DIR (no changes)."
fi

if [ "${#WARNINGS[@]}" -gt 0 ]; then
    warn "Boxa skill install completed with warnings:"
    for w in "${WARNINGS[@]}"; do
        warn "  - $w"
    done
fi
