#!/bin/bash
set -eu
[[ -f /etc/boxa/identity.json && -f /tmp/t3port/e2e/init.sh && $# == 1 ]] || exit 64
CX=/run/boxa-codex-host-pkg/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl
docker run -d --name "$1" --network none --memory 4g --cpus 2 --pids-limit 900 --init --shm-size 512m --cap-drop NET_RAW --security-opt seccomp=unconfined --security-opt apparmor=unconfined -v /tmp/t3port:/w:ro -v /usr/local/bin/node:/usr/local/bin/node:ro -v "$HOME"/.local/share/claude/versions/2.1.357:/opt/claude:ro -v "$CX":/opt/codex:ro t3port-img sleep infinity >/dev/null
docker exec "$1" bash /w/e2e/init.sh
