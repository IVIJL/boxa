#!/usr/bin/env bash
# Runs the packaged client with the official server, the Lab's real launcher and picker, both real CLIs
# and a browser, all in one disposable container without a network. Run it inside a Boxa:
#
#   ./e2e.sh all RELEASE_DIR RESULTS [NAME...]   up, these or every step, down
#   ./e2e.sh up RELEASE_DIR                      create the container and cut its network
#   ./e2e.sh step RESULTS NAME...                steps of e2e/steps.sh, one after another
#   ./e2e.sh down                                remove the container
#
# RELEASE_DIR is what build.sh wrote. The CLIs of this Boxa run without any login, against e2e/api.py.
# Boxes and their start are stand-ins (e2e/bin), everything else is real. A failed expectation is a
# line with FAIL and makes the step fail.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
name=${T3_CLIENT_E2E:-t3-client-e2e}
cache=${T3_CLIENT_CACHE:-/tmp/t3-client-cache}
claude=${CLAUDE_BINARY:-$(find "$HOME/.local/share/claude/versions" -maxdepth 1 -type f | sort -V | tail -n 1)}
codex=${CODEX_PACKAGE:-/run/boxa-codex-host-pkg/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl}
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
# shellcheck source=guard.sh
source "$here/guard.sh"
# shellcheck source=pins.env
source "$here/pins.env"
server=t3-$T3_VERSION-linux-x64.tar.gz

copy_in() { # an edited script counts without a new container
  docker exec "$name" rm -rf /w/e2e
  docker cp -q "$here/e2e" "$name:/w/e2e"
}

up() {
  local release=$1
  cmp "$release/trust.json" "$here/trust.json" || { echo "trust.json here names another package." >&2; exit 2; }
  mkdir -p "$cache"
  if [[ ! -f $cache/$server ]]; then
    curl -fsSL --proto =https -o "$cache/$server" \
      "https://github.com/pingdotgg/t3code/releases/download/v$T3_VERSION/$server"
  fi
  # Codex and Chromium make their own sandbox, which the default seccomp profile refuses.
  docker run -d --name "$name" --init --shm-size 512m --cap-drop NET_RAW \
    --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
    debian:bookworm-slim sleep infinity >/dev/null
  docker exec "$name" mkdir -p /w /opt/driver
  copy_in
  docker cp -q "$repo/scripts" "$name:/w/lab-scripts"
  docker cp -q "$repo/lib" "$name:/w/lib"
  docker cp -q "$release" "$name:/w/release"
  docker cp -q "$cache/$server" "$name:/w/" # the Lab checks its digest
  docker cp -q "$(readlink -f "$(command -v node)")" "$name:/opt/driver/node"
  docker cp -q "$claude" "$name:/opt/claude"
  docker cp -q "$codex" "$name:/opt/codex"
  docker exec "$name" bash /w/e2e/init.sh
  docker network disconnect bridge "$name"
  docker exec "$name" sh -c 'chmod -R a+rX /w /opt; sha256sum /opt/claude /opt/codex/bin/codex'
}

step() {
  results=$1
  shift
  mkdir -p "$results"
  local each code=0
  copy_in
  for each; do
    guard_step "$name" "$each" 560 bash /w/e2e/steps.sh "$each" || code=$?
    docker cp -q "$name:/home/tester/out/." "$results/"
    if ((code)); then grep -E 'FAIL|rror' "$results/$each.log" >&2 || tail -n 20 "$results/$each.log" >&2; return "$code"; fi
  done
}

case ${1:-} in
  up) up "$(realpath "${2:?directory of the release}")" ;;
  step) step "$(realpath -m "${2:?results directory}")" "${@:3}" ;;
  down) docker rm -f "$name" >/dev/null ;;
  all)
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo "$name exists. Remove it with: $0 down" >&2
      exit 2
    fi
    trap 'docker rm -f "$name" >/dev/null' EXIT
    up "$(realpath "${2:?directory of the release}")"
    steps=("${@:4}")
    if ((${#steps[@]} == 0)); then
      read -ra steps < <(docker exec -u tester "$name" bash /w/e2e/steps.sh list)
    fi
    ((${#steps[@]})) || { echo "No steps to run" >&2; exit 2; }
    step "$(realpath -m "${3:?results directory}")" "${steps[@]}"
    ;;
  *) sed -n '2,13p' "$0"; exit 64 ;;
esac
