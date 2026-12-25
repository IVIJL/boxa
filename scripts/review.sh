#!/bin/bash
set -euo pipefail

# =============================================================================
# boxa review — host review of Protected changes (ADR 0040, issue 03)
# =============================================================================
# Host-only front-end for the unit-tested Python core in scripts/review/.
# `boxa review serve` runs the loopback review service; `open` authorizes a
# fresh browser session; `list` shows pending proposals. Nothing is created
# until one of these commands runs. See docs/review.md.
#
# Python runs isolated (-I): neither the current directory nor PYTHONPATH can
# put a module in front of the review package, so running this from inside a
# Project checkout cannot load Project code on the host.
# =============================================================================

REVIEW_PY_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

# Its result must not depend on the python3 in PATH.
if [ "${1:-}" = git-guard ]; then
    shift
    exec "$REVIEW_PY_DIR/ensure-git-guard.sh" "$@"
fi

exec python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.cli import main; sys.exit(main(sys.argv[2:]))' \
    "$REVIEW_PY_DIR" "$@"
