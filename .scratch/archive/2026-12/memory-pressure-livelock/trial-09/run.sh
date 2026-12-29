#!/bin/bash
# Runs the tests of issue 09 in a disposable offline container without Docker.
# Start it in the Boxa Container of this repo, from any directory.
#
# usage: run.sh [CASE...]     all cases without an argument
#
# The container ends by its own time limit and --rm removes it. This launcher
# removes nothing itself. After a failed run it only names the container.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../../.." && pwd)
name="memp0-09-$(od -An -v -N8 -tx1 /dev/urandom | tr -d ' \n')"
prepare='if command -v docker >/dev/null || [ -S /var/run/docker.sock ]; then echo ABORT; exit 9; fi
mkdir -p /tmp/home /tmp/w && cd /tmp/w && tar -x
exec python3 -B .scratch/memory-pressure-livelock/trial-09/enrolled_test.py "$@"'

# A number of CPUs, never particular ones. The rootless engine of a Boxa Container
# can report that it has no CPU quota, then the option is left out. The tests also
# limit themselves to four cases at a time.
cpus=()
if [ "$(docker info --format '{{.CPUCfsQuota}}')" = true ]; then
    cpus=(--cpus 2)
else
    echo 'run.sh: this engine has no CPU quota, --cpus 2 is left out' >&2
fi

started=$(date +%s.%N)
rc=0
tar -c --exclude=__pycache__ -C "$repo" .scratch/memory-pressure-livelock/trial-08 \
    .scratch/memory-pressure-livelock/trial-09 scripts/jobs scripts/mcp \
    | timeout -k 10 190 docker run -i --rm --pull never --name "$name" \
        --network none --read-only --cap-drop ALL \
        --security-opt no-new-privileges -u 65534:65534 \
        "${cpus[@]}" --tmpfs /tmp:exec,mode=1777 -e HOME=/tmp/home -e TMPDIR=/tmp \
        -e PYTHONDONTWRITEBYTECODE=1 -w /tmp \
        golang:1.22 timeout -k 5 180 bash -c "$prepare" run "$@" || rc=$?
ended=$(date +%s.%N)
awk -v a="$started" -v b="$ended" -v rc="$rc" -v n="${*:-all}" \
    'BEGIN { printf "RUN %s: exit %d, wall %.1f s\n", n, rc, b - a }'
if [ "$rc" -ne 0 ]; then
    printf 'run.sh: nothing was removed. A leftover would have the name %s\n' "$name" >&2
fi
exit "$rc"
