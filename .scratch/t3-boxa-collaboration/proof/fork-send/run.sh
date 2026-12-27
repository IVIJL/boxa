#!/usr/bin/env bash
# Replays the send prototype for one T3 release in a disposable Inner container.
# Usage: ./run.sh 0.1.16|0.1.18 <new results directory> [step ...]
# Run it inside the Boxa. It needs the default network policy and about 8 GB of disk.
#
# The Boxa has 10 GiB without swap and its Inner Docker does not enforce --memory (ADR 0020).
# So one step runs at a time, on two CPUs, with a timeout inside the container. A step that
# takes the whole Boxa over 8 GiB is killed, and nothing may be left running after any step.
set -euo pipefail

version=${1:?release, 0.1.16 or 0.1.18}
results=${2:?new results directory}
shift 2
here=$(cd "$(dirname "$0")" && pwd)
name=${CONTAINER:-t3-fork-send-$version}
cap=8192
[[ -d "$here/$version" ]] || { echo "No recipe for $version" >&2; exit 2; }
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
mkdir "$results"
exec 9>/tmp/t3-fork-send.lock
flock -n 9 || { echo "Another replay is running." >&2; exit 2; }

used() { # MiB of the whole Boxa the kernel cannot drop on demand
  awk -v now="$(</sys/fs/cgroup/memory.current)" \
    '$1 ~ /^(active_file|inactive_file|slab_reclaimable)$/ { now -= $2 } END { print int(now / 1048576) }' \
    /sys/fs/cgroup/memory.stat
}
clear_tester() {
  docker exec "$name" pkill -KILL -u tester || true
  sleep 0.3
  [[ -z $(docker exec "$name" pgrep -u tester -l || true) ]] ||
    { echo "Processes survived in $name" >&2; exit 3; }
}

declare -A codes=()
# The outcome of a finished test run without its times: exit code, totals, errors outside tests
# and every failed test or file. A run that was killed or crashed before its totals has none.
outcome() {
  local log=$results/$1.log
  if [[ ${codes[$1]} != [01] ]] || ! grep -qE '^ +Test Files .*[0-9]' "$log" ||
    ! grep -qE '^ +Tests .*[0-9]' "$log"; then
    echo "$1 did not finish" >&2
    return 1
  fi
  echo "exit ${codes[$1]}"
  sed -nE -e 's/^ +(× .*) [0-9]+ms$/\1/p' -e 's/^ +((Test Files|Tests|Errors) +[0-9].*)$/\1/p' \
    -e 's/^ *(FAIL .*)$/\1/p' "$log" | sort
}

failures=0
# step LABEL TIMEOUT: runs it under guard, logs it and never stops the script by itself.
step() {
  local label=$1 limit=$2 code=0 peak=0 now started=$SECONDS note=''
  docker exec -u tester "$name" taskset -c 0-1 timeout -k 5 "$limit" \
    bash /proof/fork-send/steps.sh "$label" "$version" >"$results/$label.log" 2>&1 9>&- &
  local job=$!
  while kill -0 "$job" 2>/dev/null; do
    now=$(used)
    ((now > peak)) && peak=$now
    if ((now > cap)); then
      note=" stopped over ${cap} MiB"
      docker exec "$name" pkill -KILL -u tester || true
      break
    fi
    sleep 0.5
  done
  wait "$job" || code=$?
  codes[$label]=$code
  clear_tester
  sed -i 's/\x1b\[[0-9;]*m//g' "$results/$label.log"
  echo "$label rc=$code seconds=$((SECONDS - started)) peak=${peak}MiB$note" | tee -a "$results/summary.txt"
  grep -E '^ *(✓|×) |^ +Tests |^(pass|error):|^Found ' "$results/$label.log" >>"$results/summary.txt" || true
  ((code == 0)) || failures=$((failures + 1))
}

if [[ -z ${CONTAINER:-} ]]; then
  docker run -d --name "$name" --init --pids-limit 2000 --shm-size 512m \
    debian:bookworm-slim sleep infinity >/dev/null
  trap 'docker rm -f "$name" >/dev/null' EXIT
  docker exec "$name" sh -c 'apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    build-essential ca-certificates chromium curl fonts-liberation git procps python3 xz-utils \
    >/dev/null 2>&1 && useradd -m tester && mkdir /w && chown tester /w && mkdir /proof'
  docker cp "$here/../fork-context" "$name:/proof/"
  # Release pins, Node and the locked install are issue 10's.
  docker exec "$name" sh /proof/fork-context/steps.sh node "$version"
  docker exec -u tester "$name" taskset -c 0-1 sh /proof/fork-context/steps.sh prepare "$version"
  if [[ $version != 0.1.16 ]]; then
    # The stock files the frozen patch was made from, for the three-way merge.
    docker exec -u tester "$name" sh -c 'set -e; mkdir /w/base; cd /w/base
      curl -fsSL -o t3.tar.gz https://codeload.github.com/pingdotgg/t3code/tar.gz/refs/tags/v0.1.16
      gzip -dc t3.tar.gz >t3.tar; rm t3.tar.gz
      [ "$(git get-tar-commit-id <t3.tar)" = 64fe9a63cd58b36bf61ef950796c1a2f7fcfcbff ]
      tar xf t3.tar --strip-components=1 --wildcards "*/apps/web/src/components/ChatView.tsx" \
        "*/apps/web/src/components/chat/useComposerSend.ts"
      rm t3.tar'
  fi
  # Everything under test runs without a network.
  docker network disconnect bridge "$name"
fi
docker exec "$name" rm -rf /proof/fork-send
docker cp "$here" "$name:/proof/fork-send"

if (($#)); then
  for label in "$@"; do step "$label" 400; done
  exit "$((failures > 0))"
fi

step snapshot 60
step warm 300
step stock-types 120
step stock-check 120
before=$failures
step stock-t3-tests 400
failures=$before
step stock-build 300
step stock-native 200
if [[ $version != 0.1.16 ]]; then
  # Recorded, not required: they show what the untouched 0.1.16 patch does here.
  before=$failures
  step frozen 60
  step three-way 60
  failures=$before
fi
step extend 60
step types 120
step check 200
step module-tests 400
before=$failures
step t3-tests 400
failures=$before
# A T3 test may fail here on the stock source already. The extension must not change the outcome.
if outcome stock-t3-tests >"$results/stock-t3-tests.txt" &&
  outcome t3-tests >"$results/t3-tests.txt" &&
  cmp "$results/stock-t3-tests.txt" "$results/t3-tests.txt"; then
  echo "T3's own tests end the same as on the stock source" | tee -a "$results/summary.txt"
else
  failures=$((failures + 1))
fi
step build 300
grep '^NATIVE ' "$results/stock-native.log" | sort >"$results/stock-native.txt"
grep '^NATIVE ' "$results/module-tests.log" | sort >"$results/module-native.txt"
cmp "$results/stock-native.txt" "$results/module-native.txt"
[[ $(wc -l <"$results/stock-native.txt") == 4 ]]
echo "T3 sends the same without the tag" | tee -a "$results/summary.txt"
step restore 60
step together 60
step together-types 120
step together-check 200
step together-send-tests 400
step together-context-tests 400
step together-build 300
exit "$((failures > 0))"
