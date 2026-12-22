#!/bin/bash
set -euo pipefail

# =============================================================================
# boxa-review — Container-side proposal command (ADR 0040, issue 03)
# =============================================================================
# Agents call this to propose a Protected change for host review:
#
#   boxa-review submit --target ID --new FILE (--base FILE | --base-absent)
#   boxa-review status REQUEST_ID
#   boxa-review git status|config|hook|helper|set-upstream ...  (issue 04)
#
# The request goes into this Container's outbox (BOXA_REVIEW_OUTBOX, default
# /run/boxa-review/outbox). The host derives the Project from that channel
# and approves only in its own browser session. Thin wrapper over
# scripts/review/submit.py; the in-image share dir is preferred, the repo
# checkout is the fallback (same shape as scripts/job.sh).
# =============================================================================

_REVIEW_SHARE_DIR="/usr/local/share/boxa"

if [ -d "$_REVIEW_SHARE_DIR/review" ]; then
    REVIEW_PY_DIR="$_REVIEW_SHARE_DIR"
else
    REVIEW_PY_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
fi

exec python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.submit import main; sys.exit(main(sys.argv[2:]))' \
    "$REVIEW_PY_DIR" "$@"
