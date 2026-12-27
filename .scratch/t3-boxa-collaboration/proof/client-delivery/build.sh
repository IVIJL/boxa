#!/usr/bin/env bash
# Builds the T3 Lab web client for 0.1.18 in disposable Inner containers.
# Usage: ./build.sh PHASE RESULTS     Run it inside the Boxa, one phase after the other:
#   one      first clean build, packed
#   two      second clean build in another container, directory, host name, locale and time zone, packed
#   compare  file lists, digests and archive bytes of both, writes the release to RESULTS/release
#   checks   in the container of "two": build with the modules' tests in place, types, module tests
#   stock    clean unmodified source with T3's own release settings, against the official client in
#            $OFFICIAL, by default /tmp/issue12-release/t3-0.1.18-linux-x64.tar.gz
#   clean    removes the containers
# A phase fits into ten minutes. RESULTS keeps logs, the clients and summary.txt.
set -euo pipefail

phase=${1:?phase}
results=$(realpath -m "${2:?results directory}")
here=$(cd "$(dirname "$0")" && pwd)
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
mkdir -p "$results"
# shellcheck source=guard.sh
source "$here/guard.sh"

run() { # NAME LABEL SECONDS STEP
  guard_step "issue12-$1" "$1-$2" "$3" bash /proof/client-delivery/steps.sh "$2" ||
    { tail -n 30 "$results/$1-$2.log" >&2; exit 1; }
}

start() { # NAME ROOT [docker run option...]
  local container=issue12-$1 root=$2
  shift 2
  docker run -d --name "$container" --init --pids-limit 2000 --shm-size 512m "$@" \
    debian:bookworm-slim sleep infinity >/dev/null
  docker exec "$container" sh -c 'apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    build-essential ca-certificates chromium curl fonts-liberation git procps python3 xz-utils \
    >/dev/null 2>&1 && useradd -m tester && mkdir -p "$1" /proof && chown tester "$1" && echo "$1" >/proof/root' \
    - "$root"
  docker cp -q "$here/../fork-context" "$container:/proof/"
  docker cp -q "$here/../fork-send" "$container:/proof/"
  docker cp -q "$here" "$container:/proof/client-delivery"
  python3 -I "$here/meta.py" "$here/.." >"$results/meta.json"
  docker cp -q "$results/meta.json" "$container:/proof/meta.json"
  docker exec "$container" sh /proof/fork-context/steps.sh node 0.1.18
}

release_build() { # NAME
  run "$1" verify 30
  run "$1" prepare 400
  docker network disconnect bridge "issue12-$1" # nothing after the install has a network
  run "$1" environment 30
  run "$1" extend 60
  run "$1" build 400
  run "$1" pack 200
  mkdir "$results/$1"
  docker cp -q "issue12-$1:$(docker exec "issue12-$1" cat /proof/root)/client" "$results/$1/client"
  docker cp -q "issue12-$1:$(docker exec "issue12-$1" cat /proof/root)/client.vite-manifest.json" "$results/$1/"
  docker cp -q "issue12-$1:$(docker exec "issue12-$1" sh -c 'ls "$(cat /proof/root)"/t3-lab-client-*')" "$results/$1/"
}

case $phase in
  one)
    start one /w --hostname builder-one
    release_build one
    docker rm -f issue12-one >/dev/null
    ;;
  two)
    start two /home/tester/other/checkout-2 --hostname second.example -e TZ=Asia/Tokyo -e LANG=C.UTF-8
    release_build two
    ;;
  compare)
    python3 -I "$here/compare.py" "$results/one/client" "$results/two/client" | tee "$results/one-two.txt"
    cmp "$results"/{one,two}/client.vite-manifest.json || echo "Vite's own manifest differs before its keys are sorted"
    mkdir "$results/release"
    src=$results/release/LICENSE
    tar xOzf "$results"/one/t3-lab-client-*.tar.gz LICENSE >"$src"
    python3 -I "$here/pack.py" pack "$results/one/client" --meta "$results/meta.json" --license "$src" \
      --notice "$here/NOTICE.md" --build "$here/BUILD.md" --out "$results/release" >"$results/release/trust.json"
    rm "$src"
    sha256sum "$results"/{one,two,release}/t3-lab-client-*.tar.gz | tee "$results/archives.txt"
    [[ $(cut -d' ' -f1 "$results/archives.txt" | sort -u | wc -l) == 1 ]]
    ;;
  checks)
    run two with-tests 400
    docker cp -q "issue12-two:$(docker exec issue12-two cat /proof/root)/with-tests" "$results/with-tests"
    python3 -I "$here/compare.py" "$results/two/client" "$results/with-tests" | tee "$results/with-tests.txt"
    run two types 150
    run two warm 300
    run two tests-send 400
    run two tests-context 200
    ;;
  stock)
    official=${OFFICIAL:-/tmp/issue12-release/t3-0.1.18-linux-x64.tar.gz}
    server=$(python3 -I "$here/meta.py" "$here/.." | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["t3"]["serverSha256"])')
    echo "$server  $official" | sha256sum -c -
    mkdir "$results/official"
    tar xzf "$official" --no-same-owner --strip-components=2 -C "$results/official" t3-linux-x64/client
    start stock /w
    run stock prepare 400
    docker network disconnect bridge issue12-stock
    # T3 ships these three values to every user, but masks the token in its logs. They stay in RESULTS.
    # shellcheck disable=SC2016 # the backquotes are JavaScript
    cat "$results"/official/assets/main-*.js | grep -oE 'VITE_RELAY_OTLP_TRACES_(URL|DATASET|TOKEN):`[^`]+`' |
      sort -u | sed -E 's/:`(.*)`/=\1/' >"$results/telemetry.env"
    [[ $(wc -l <"$results/telemetry.env") == 3 ]]
    docker cp -q "$results/telemetry.env" issue12-stock:/proof/telemetry.env
    for step in stock-issue10 stock-release stock-exact; do
      run stock "$step" 400
      docker cp -q "issue12-stock:/w/$step" "$results/$step"
      python3 -I "$here/compare.py" "$results/official" "$results/$step" | tee "$results/$step.txt" || true
    done
    ;;
  clean) docker rm -f issue12-one issue12-two issue12-stock 2>/dev/null || true ;;
  *) echo "Unknown phase $phase" >&2; exit 2 ;;
esac
