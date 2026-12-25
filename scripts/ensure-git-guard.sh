#!/bin/bash
set -euo pipefail

# =============================================================================
# Git guard of the host: provisioning step `git-guard` (ADR 0017, ADR 0040)
# =============================================================================
# probe    print ok, missing or declined (registry, category B)
# enable   show what will be installed, ask, then install as root (one sudo)
# doctor   print what keeps plain `git` from being guarded; silent when nothing
# remove   ask, then remove it; --if-installed is silent when there is nothing
#
# The logic is the unit-tested scripts/review/guardhost.py. Python runs
# isolated (-I) like scripts/review.sh. It is the system's Python, as for the
# guard itself: the first python3 in PATH can be old or broken.
# =============================================================================

BOXA_SCRIPTS_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

if [ ! -x /usr/bin/python3 ]; then
    if [ ! -e /usr/local/lib/boxa-git-guard ] && [[ "${1:-}" =~ ^(probe|doctor|remove)$ ]]; then
        [ "$1" != probe ] || echo declined
        exit 0
    fi
    echo "boxa: /usr/bin/python3 is missing, and the Git guard runs with it. Install the python3 package of the system (3.9 or newer)." >&2
    exit 1
fi
exec /usr/bin/python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.guardhost import main; sys.exit(main(sys.argv[2:]))' \
    "$BOXA_SCRIPTS_DIR" "$@"
