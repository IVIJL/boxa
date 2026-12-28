#!/bin/bash
# Runs one part of the issue 07 trial in a disposable offline container.
# Start it in the Boxa Container of this repo, from any directory.
#
# usage: run.sh replay | cost | live | pid1 <idle|sample> <TERM|INT>
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../../.." && pwd)
part=${1:?usage: run.sh replay | cost | live | pid1 <variant> <signal>}
name="memp0-07-$part-$$"

prepare='if command -v docker >/dev/null || [ -S /var/run/docker.sock ]; then echo ABORT; exit 9; fi
mkdir -p /tmp/home /tmp/w && cd /tmp/w && tar -x
export TRIAL_HOOK=/tmp/w/hooks/boxa-memory-context.sh PYTHONPATH=/tmp/w PYTHONDONTWRITEBYTECODE=1'
limit=(timeout -k 5 180)
outer=190
case $part in
    replay) run='bash trial-07/replay.sh' ;;
    cost | live) run="python3 -B trial-07/rt.py $part" ;;
    pid1)
        variant=${2:?variant}
        signal=${3:?signal}
        [[ $variant =~ ^(idle|sample)$ && $signal =~ ^(TERM|INT)$ ]]
        # The loop copy itself is PID 1, so nothing may stand in front of it.
        run="python3 -B trial-07/rt.py pid1 $signal & exec bash trial-07/loop.sh $variant"
        limit=()
        outer=20
        ;;
    *) echo "unknown part: $part" >&2; exit 2 ;;
esac

started=$(date +%s.%N)
rc=0
tar -c --exclude=__pycache__ -C "$here/.." trial-07 \
    -C "$repo/scripts" hooks/boxa-memory-context.sh jobs mcp \
    | timeout -k 10 "$outer" docker run -i --rm --pull never --name "$name" \
        --network none --read-only --cap-drop ALL \
        --security-opt no-new-privileges -u 65534:65534 \
        --tmpfs /tmp:exec,mode=1777 -e HOME=/tmp/home -e TMPDIR=/tmp -w /tmp \
        golang:1.22 taskset -c 0-1 "${limit[@]}" bash -c "$prepare
$run" || rc=$?
ended=$(date +%s.%N)
if [ -n "$(docker ps -aq --filter "name=^$name\$")" ]; then
    docker rm -f "$name" >/dev/null
fi
awk -v a="$started" -v b="$ended" -v rc="$rc" -v n="$*" \
    'BEGIN { printf "RUN %s: exit %d, wall %.1f s\n", n, rc, b - a }'
exit "$rc"
