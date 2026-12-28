#!/usr/bin/env bash
# Runs test_lab_client.py in a disposable container without a network, which has Python 3.11 and no
# compiler or package manager for JavaScript. Usage inside a Boxa: ./test-install.sh [unittest arguments]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
name=t3-client-install
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }
docker run -d --name "$name" --init debian:bookworm-slim sleep infinity >/dev/null
trap 'docker rm -f "$name" >/dev/null' EXIT
docker exec "$name" sh -c 'apt-get update -qq && apt-get install -y -qq --no-install-recommends python3 \
  >/dev/null 2>&1 && useradd -m tester'
docker network disconnect bridge "$name"
docker cp -q "$here/.." "$name:/scripts"
docker exec "$name" chmod -R a+rX /scripts
docker exec -u tester "$name" sh -c 'python3 --version
  for tool in node npm npx pnpm yarn corepack bun deno gcc cc g++ clang make git curl; do
    if command -v "$tool"; then exit 1; fi
  done'
docker exec -u tester -w /tmp "$name" taskset -c 0-1 timeout 500 python3 -B /scripts/t3-client/test_lab_client.py "$@"
