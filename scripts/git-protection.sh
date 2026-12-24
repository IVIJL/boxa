#!/bin/bash
set -euo pipefail

# =============================================================================
# boxa-git-protection — Container root phase of the Git protection (ADR 0040)
# =============================================================================
# The entrypoint runs this as root, before the drop to node, when the launcher
# created the Container with BOXA_GIT_PROTECTION=1 (issue 13). It pins every
# link of the Project's Protected store with open_tree/move_mount and then
# verifies the whole view against the mount table. Any failure exits non-zero
# with the reason, and the entrypoint stops the Container.
#
# `boxa-git-protection protect` is the same step for the MCP broker's own mount
# namespace (issue 16): mcp-broker-namespace mounts the Project there again,
# which covers the launcher's mounts, so this first makes the missing ones from
# the same plan.
#
# Python runs isolated (-I), like scripts/review.sh. The in-image share dir is
# preferred, the repo checkout is the fallback (same shape as
# scripts/review-submit.sh).
# =============================================================================

_REVIEW_SHARE_DIR="/usr/local/share/boxa"

action="${1:-pin}"
if [ "$action" != pin ] && [ "$action" != protect ]; then
    echo "usage: boxa-git-protection [pin|protect]" >&2
    exit 2
fi
if [ "$(id -u)" != 0 ]; then
    echo "boxa: Git protection: the pin needs the Container root phase." >&2
    exit 1
fi
project="${BOXA_PROJECT_HOST_PATH:-}"
if [ -z "$project" ]; then
    echo "boxa: Git protection: BOXA_PROJECT_HOST_PATH is not set; nothing to protect." >&2
    exit 1
fi

if [ -d "$_REVIEW_SHARE_DIR/review" ]; then
    REVIEW_PY_DIR="$_REVIEW_SHARE_DIR"
else
    REVIEW_PY_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
fi
if [ ! -d "$REVIEW_PY_DIR/review" ]; then
    echo "boxa: Git protection: the review package is missing from this image." >&2
    exit 1
fi

exec python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.gitlayout import main; sys.exit(main(sys.argv[2:]))' \
    "$REVIEW_PY_DIR" "$action" "$project"
