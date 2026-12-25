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
# isolated (-I) like scripts/review.sh. This is the host's chosen Python
# (lib/host-python.sh); which one runs the guard itself is decided in
# guardhost.py, and only root can write that one.
# =============================================================================

BOXA_SCRIPTS_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
GUARD_LIB=/usr/local/lib/boxa-git-guard
# shellcheck source=../lib/host-python.sh disable=SC1091
source "$BOXA_SCRIPTS_DIR/../lib/host-python.sh"

python=("$GUARD_LIB/python/bin/python3" -B)
if host_python::resolve; then
    python=("$HOST_PYTHON" -B)
elif [ ! -x "${python[0]}" ]; then
    # Nothing here can run Python. Say it only when the guard matters.
    if [ ! -e "$GUARD_LIB" ]; then
        case "${1:-}" in
            probe) echo declined; exit 0 ;;
            doctor|remove) exit 0 ;;
        esac
    elif [ "${1:-}" = probe ]; then
        echo missing
        exit 0
    fi
    host_python::require "the installation of the Git guard" || true
    [ ! -e "$GUARD_LIB" ] ||
        echo "      Without Python remove the guard with: sudo rm -r /usr/local/bin/git $GUARD_LIB" >&2
    exit 1
fi
exec "${python[@]}" -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.guardhost import main; sys.exit(main(sys.argv[2:]))' \
    "$BOXA_SCRIPTS_DIR" "$@"
