#!/bin/bash
set -euo pipefail

# =============================================================================
# boxa review — host review of Protected changes (ADR 0040, issue 03)
# =============================================================================
# Host-only front-end for the unit-tested Python core in scripts/review/.
# `boxa review serve` runs the loopback review service; `open` authorizes a
# fresh browser session; `list`, `show`, `approve`, `reject`, `history` and
# `restore` do the same in a terminal alone. Nothing is created until one of
# these commands runs. See docs/review.md.
#
# Python runs isolated (-I): neither the current directory nor PYTHONPATH can
# put a module in front of the review package, so running this from inside a
# Project checkout cannot load Project code on the host.
# It is the host's chosen Python (lib/host-python.sh), never the one in PATH.
# =============================================================================

REVIEW_PY_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

# The Git guard has its own rule for the Python that runs it.
if [ "${1:-}" = git-guard ]; then
    shift
    exec "$REVIEW_PY_DIR/ensure-git-guard.sh" "$@"
fi

# shellcheck source=../lib/host-python.sh disable=SC1091
source "$REVIEW_PY_DIR/../lib/host-python.sh"
host_python::require "boxa review" || exit 1

host_python::exec -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.cli import main; sys.exit(main(sys.argv[2:], own_process=True))' \
    "$REVIEW_PY_DIR" "$@"
