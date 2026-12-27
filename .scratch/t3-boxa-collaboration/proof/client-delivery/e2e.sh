#!/usr/bin/env bash
# Proves the packaged client with the official server, real picker and a browser, all in one
# disposable container without a network. Usage, inside the Boxa:
#
#   ./e2e.sh all RELEASE_DIR RESULTS      up, every step, down
#   ./e2e.sh up RELEASE_DIR               create the container and cut its network
#   ./e2e.sh step RESULTS NAME...         run steps of e2e/steps.sh, one after another, under the guard
#   ./e2e.sh down                         remove the container
#
# RELEASE_DIR has the official server archive, the package and trust.json. e2e-notes.md has the rest.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../../.." && pwd)
name=issue12-e2e
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
# The CLIs of this Boxa, without any login or settings. Their digests are in the results.
claude=${CLAUDE_BINARY:-$HOME/.local/share/claude/versions/2.1.357}
codex=${CODEX_PACKAGE:-/run/boxa-codex-host-pkg/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl}
# shellcheck source=guard.sh
. "$here/guard.sh"

up() {
  local release=$1
  # Codex and Chromium make their own sandbox, which the default seccomp profile refuses.
  docker run -d --name "$name" --init --shm-size 512m --cap-drop NET_RAW \
    --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
    debian:bookworm-slim sleep infinity >/dev/null
  docker exec "$name" mkdir -p /w /opt/driver
  docker cp "$here/e2e" "$name:/w/e2e"
  docker cp "$here/install.py" "$name:/w/install.py"
  docker cp "$repo/scripts" "$name:/w/lab-scripts"
  docker cp "$repo/lib" "$name:/w/lib"
  local file
  for file in "$release"/*; do docker cp "$file" "$name:/w/"; done
  docker cp "$(readlink -f "$(command -v node)")" "$name:/opt/driver/node"
  docker cp "$claude" "$name:/opt/claude"
  docker cp "$codex" "$name:/opt/codex"
  docker exec "$name" bash /w/e2e/init.sh
  docker network disconnect bridge "$name"
  docker exec "$name" sh -c 'chmod -R a+rX /w /opt; cat /proc/net/dev | tail -n +3; sha256sum /opt/claude /opt/codex/bin/codex'
}

step() {
  results=$1
  shift
  mkdir -p "$results"
  local name_of code=0
  for name_of; do
    docker cp "$here/e2e" "$name:/w/" # an edited script counts without a new container
    docker cp "$here/install.py" "$name:/w/install.py"
    guard_step "$name" "$name_of" "${STEP_LIMIT:-540}" bash /w/e2e/steps.sh "$name_of" || code=$?
    docker cp "$name:/home/tester/out/." "$results/" >/dev/null
    ((code == 0)) || { tail -n 30 "$results/$name_of.log"; return "$code"; }
  done
}

case ${1:-} in
  up) up "$2" ;;
  step) step "${@:2}" ;;
  down) docker rm -f "$name" >/dev/null ;;
  all)
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo "$name exists. Remove it with: $0 down" >&2
      exit 2
    fi
    trap 'docker rm -f "$name" >/dev/null' EXIT
    up "$2"
    listed=$(docker exec -u tester "$name" bash /w/e2e/steps.sh list)
    read -ra steps <<<"$listed"
    ((${#steps[@]})) || { echo "No steps to run" >&2; exit 2; }
    step "$3" "${steps[@]}"
    ;;
  *) sed -n '2,11p' "$0"; exit 64 ;;
esac
