#!/usr/bin/env bash
# Builds and tests the T3 Lab web client in a disposable Inner container. Run it inside a Boxa:
#
#   ./build.sh all RESULTS            up, every step, the package in RESULTS/release, down
#   ./build.sh up                     only the container with T3's source and its packages
#   ./build.sh step RESULTS NAME...   steps of steps.sh on the files as they are now
#   ./build.sh release RESULTS        copies the package out
#   ./build.sh down                   removes the container
#
# RESULTS keeps a log per step and summary.txt. Downloads are kept in $T3_CLIENT_CACHE.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
name=${T3_CLIENT_BUILDER:-t3-client-build}
cache=${T3_CLIENT_CACHE:-/tmp/t3-client-cache}
steps=(extend types lint build pack warm test-logic test-send test-context test-projects test-terminal)
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
# shellcheck source=guard.sh
source "$here/guard.sh"

copy_in() { # the current files, so an edit counts without a new container
  local stage
  stage=$(mktemp -d)
  cp -r "$here"/{modules,patches,pins.env,steps.sh,pack.py,NOTICE.md,README.md} "$stage/"
  cp "$here/../t3-host-lab/"{bridge,wake,boxa-lab}.js "$stage/"
  python3 -I "$here/meta.py" >"$stage/meta.json"
  chmod -R a+rX "$stage"
  docker exec "$name" rm -rf /in
  docker cp -q "$stage" "$name:/in"
  rm -r "$stage"
}

run() { # STEP SECONDS
  guard_step "$name" "$1" "$2" bash /in/steps.sh "$1" || { tail -n 40 "$results/$1.log" >&2; return 1; }
}

up() {
  results=$1
  mkdir -p "$results" "$cache"
  docker run -d --name "$name" --init --pids-limit 2000 --shm-size 512m debian:bookworm-slim \
    sleep infinity >/dev/null
  docker exec "$name" sh -c 'apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    build-essential ca-certificates chromium cpio curl fonts-liberation git procps python3 xz-utils \
    >/dev/null 2>&1 && useradd -m tester && mkdir /w /cache && chown tester /w'
  local file missing=()
  # shellcheck source=pins.env
  source "$here/pins.env"
  for file in "node-v$NODE_VERSION-linux-x64.tar.xz" "source-$T3_VERSION.tar.gz" pnpm-store.tar; do
    if [[ -f $cache/$file ]]; then docker cp -q "$cache/$file" "$name:/cache/"; else missing+=("$file"); fi
  done
  docker exec "$name" chmod -R a+rX /cache
  copy_in
  docker exec "$name" bash /in/steps.sh node
  run prepare 500
  docker network disconnect bridge "$name" # nothing after the install has a network
  for file in "${missing[@]}"; do
    case $file in
      node-*) docker cp -q "$name:/root/$file" "$cache/" ;;
      source-*) docker cp -q "$name:/w/$file" "$cache/" ;;
      pnpm-*) docker exec "$name" tar cf - -C /w pnpm-store >"$cache/$file" ;;
    esac
  done
}

step() {
  results=$1
  shift
  mkdir -p "$results"
  copy_in
  local each
  for each; do run "$each" 500; done
}

release() {
  mkdir -p "$1"
  rm -rf "$1/release"
  docker cp -q "$name:/w/release" "$1/release"
  cat "$1/release/trust.json"
}

case ${1:-} in
  up) up "$(realpath -m "${2:-$here/../../.scratch/tmp/t3-client}")" ;;
  step) step "$(realpath -m "${2:?results directory}")" "${@:3}" ;;
  release) release "$(realpath -m "${2:?results directory}")" ;;
  down) docker rm -f "$name" >/dev/null ;;
  all)
    results=$(realpath -m "${2:?results directory}")
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo "$name exists. Remove it with: $0 down" >&2
      exit 2
    fi
    trap 'docker rm -f "$name" >/dev/null' EXIT
    up "$results"
    step "$results" "${steps[@]}"
    release "$results"
    ;;
  *) sed -n '2,11p' "$0"; exit 64 ;;
esac
