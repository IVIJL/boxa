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
# isolated (-I) like scripts/review.sh.
# =============================================================================

BOXA_SCRIPTS_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

exec python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.guardhost import main; sys.exit(main(sys.argv[2:]))' \
    "$BOXA_SCRIPTS_DIR" "$@"
