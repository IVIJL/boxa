#!/bin/bash
# Runs one part of the issue 07 trial in a disposable offline container.
# Start it in the Boxa Container of this repo, from any directory.
#
# usage: run.sh replay | cost | live | pid1 <idle|sample> <TERM|INT>
#
# The container is started with --rm and normally removes itself. The launcher
# removes a container only after proof that this run created it: the full ID
# from a private cidfile, and the random label of this run read back for that
# ID. A name is never proof. Without proof it only reports.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../../.." && pwd)
part=${1:?usage: run.sh replay | cost | live | pid1 <variant> <signal>}
label=memp0-07.run
query_s=5
remove_s=15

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
        # rt.py checks this command line, its parent and the run token before
        # it sends the signal.
        run="python3 -B trial-07/rt.py pid1 $signal & exec bash trial-07/loop.sh $variant"
        limit=()
        outer=20
        ;;
    *) echo "unknown part: $part" >&2; exit 2 ;;
esac

say() { printf 'run.sh: %s\n' "$*" >&2; }

token=$(od -An -v -N16 -tx1 /dev/urandom | tr -d ' \n')
[[ $token =~ ^[0-9a-f]{32}$ ]] || { say 'no random run token'; exit 2; }
name="memp0-07-$part-${token:0:12}"
private=$(mktemp -d)
cidfile=$private/cid
trap 'rm -f -- "$cidfile" || true; rmdir -- "$private" || true' EXIT
case $(cd "$private" && pwd -P)/ in
    "$(cd "$repo" && pwd -P)"/*) say 'the temporary directory is inside the checkout'; exit 2 ;;
esac

# Only after a failed run: a container of this run may be left over. Reports
# on stderr and never changes the exit status of the run.
rescue() {
    local id='' answer
    if [ -s "$cidfile" ]; then id=$(< "$cidfile") || id=; fi
    if ! [[ $id =~ ^[0-9a-f]{64}$ ]]; then
        say "UNVERIFIED: no full container ID was recorded, so nothing proves that" \
            "this run created a container. Nothing was queried or removed." \
            "Label of this run: $label=$token"
        return
    fi
    if ! answer=$(timeout -k 2 "$query_s" docker container ls -a --no-trunc \
        --filter "id=$id" --format "{{.ID}} {{.Label \"$label\"}}"); then
        say "UNVERIFIED: the query for container $id failed or did not end in" \
            "$query_s s. Nothing was removed. Label of this run: $label=$token"
        return
    fi
    if [ -z "$answer" ]; then
        say "container $id of this run is already gone"
        return
    fi
    if [ "$answer" != "$id $token" ]; then
        say "UNVERIFIED: the answer for container $id does not have the same full" \
            "ID and the label $label=$token. Nothing was removed." \
            "Answer: $(printf '%.200q' "$answer")"
        return
    fi
    if timeout -k 2 "$remove_s" docker rm -f "$id" >/dev/null; then
        say "removed the leftover container $id of this run"
    else
        say "container $id belongs to this run, but its removal failed or did not" \
            "end in $remove_s s. It may still exist."
    fi
}

started=$(date +%s.%N)
rc=0
tar -c --exclude=__pycache__ -C "$here/.." trial-07 \
    -C "$repo/scripts" hooks/boxa-memory-context.sh jobs mcp \
    | timeout -k 10 "$outer" docker run -i --rm --pull never --name "$name" \
        --label "$label=$token" --cidfile "$cidfile" \
        --network none --read-only --cap-drop ALL \
        --security-opt no-new-privileges -u 65534:65534 \
        --tmpfs /tmp:exec,mode=1777 -e HOME=/tmp/home -e TMPDIR=/tmp \
        -e "TRIAL_RUN_TOKEN=$token" -w /tmp \
        golang:1.22 taskset -c 0-1 "${limit[@]}" bash -c "$prepare
$run" || rc=$?
ended=$(date +%s.%N)
awk -v a="$started" -v b="$ended" -v rc="$rc" -v n="$*" \
    'BEGIN { printf "RUN %s: exit %d, wall %.1f s\n", n, rc, b - a }'
[ "$rc" -eq 0 ] || rescue || true
exit "$rc"
