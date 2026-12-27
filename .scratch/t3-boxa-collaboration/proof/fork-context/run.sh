#!/usr/bin/env bash
# Replays the prototype for one T3 release in a disposable Inner container.
# Usage: ./run.sh 0.1.16|0.1.18 <new results directory> [container name]
# Run it inside the Boxa. It needs the default network policy and about 8 GB of disk.
set -euo pipefail

version=${1:?release, 0.1.16 or 0.1.18}
results=${2:?new results directory}
name=${3:-t3-fork-context}
here=$(cd "$(dirname "$0")" && pwd)
[[ -f "$here/$version/integration.patch" ]] || { echo "No patch for $version" >&2; exit 2; }
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
mkdir "$results"

cid=$(docker run -d --name "$name" --init --cpus 4 --memory 9g --pids-limit 2000 \
  --shm-size 512m debian:bookworm-slim sleep infinity)
trap 'docker rm -f "$cid" >/dev/null' EXIT

docker exec "$cid" sh -c 'apt-get update -qq && apt-get install -y -qq --no-install-recommends \
  build-essential ca-certificates chromium curl fonts-liberation git python3 xz-utils \
  >/dev/null 2>&1 && useradd -m tester && mkdir /w && chown tester /w'
docker cp "$here/." "$cid:/proof"
docker exec "$cid" sh /proof/steps.sh node "$version"
docker exec -u tester "$cid" sh /proof/steps.sh prepare "$version"

# Everything under test runs without a network.
docker network disconnect bridge "$cid"
status=0
docker exec -u tester "$cid" sh /proof/steps.sh verify "$version" || status=$?
docker cp "$cid:/w/results/." "$results/"
exit "$status"
