# shellcheck shell=bash
# Source this for any step that needs much memory. The Boxa has 10 GiB without swap and its Inner
# Docker does not enforce --memory (ADR 0020), so only one such step may run in the whole Boxa.
#
#   guard_step CONTAINER LABEL SECONDS COMMAND...
#
# It waits for the lock shared with proof/fork-send, runs COMMAND in CONTAINER as the user "tester"
# on two CPUs with a timeout, kills it when the Boxa passes GUARD_CAP MiB or the usage cannot be read,
# and makes sure nothing of that user survives. The log goes to $results/LABEL.log, one line with exit
# code, time and memory peak to $results/summary.txt. The return value is the exit code of COMMAND,
# 75 when the lock was not free in time.
GUARD_CAP=${GUARD_CAP:-8192}
GUARD_LOCK=${GUARD_LOCK:-/tmp/t3-fork-send.lock}
GUARD_LOCK_WAIT=${GUARD_LOCK_WAIT:-3000}

guard_used() { # MiB of the whole Boxa the kernel cannot drop on demand
  awk -v now="$(</sys/fs/cgroup/memory.current)" \
    '$1 ~ /^(active_file|inactive_file|slab_reclaimable)$/ { now -= $2; seen++ }
     END { if (now <= 0 || seen != 3) exit 1; print int(now / 1048576) }' /sys/fs/cgroup/memory.stat
}

guard_clear() { # CONTAINER
  docker exec "$1" pkill -KILL -u tester || true
  sleep 0.3
  if [[ -n $(docker exec "$1" pgrep -u tester -l || true) ]]; then
    echo "Processes survived in $1" >&2
    return 3
  fi
}

guard_step() {
  local container=$1 label=$2 limit=$3 code=0 peak=0 before now started note='' job
  shift 3
  exec 9>"$GUARD_LOCK"
  flock -w "$GUARD_LOCK_WAIT" 9 || { echo "$label: the memory lock is taken" >&2; exec 9>&-; return 75; }
  before=$(guard_used) || { echo "$label: memory usage is not readable" >&2; exec 9>&-; return 74; }
  started=$SECONDS
  trap 'guard_clear "$container"; exit 130' INT TERM HUP
  docker exec -u tester "$container" taskset -c 0-1 timeout -k 5 "$limit" "$@" \
    >"${results:?}/$label.log" 2>&1 9>&- &
  job=$!
  while kill -0 "$job" 2>/dev/null; do
    if ! now=$(guard_used); then
      note=' stopped, memory usage not readable'
    elif ((now > GUARD_CAP)); then
      note=" stopped over $GUARD_CAP MiB"
    fi
    ((${now:-0} > peak)) && peak=$now
    if [[ -n $note ]]; then
      docker exec "$container" pkill -KILL -u tester || true
      break
    fi
    sleep 0.5
  done
  wait "$job" || code=$?
  guard_clear "$container" || code=3
  trap - INT TERM HUP
  exec 9>&-
  sed -i 's/\x1b\[[0-9;]*m//g' "$results/$label.log"
  echo "$label rc=$code seconds=$((SECONDS - started)) before=${before}MiB peak=${peak}MiB$note" |
    tee -a "$results/summary.txt"
  return "$code"
}
