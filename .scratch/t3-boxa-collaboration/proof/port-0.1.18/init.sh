#!/bin/bash
[[ -f /.dockerenv && -f /w/e2e/init.sh && ! -e /etc/boxa/identity.json && ! -e /home/tester ]] || exit 64
set -eu
useradd -m -u 1000 tester; mkdir -p /home/node/.local/bin /home/node/.codex
ln -s /usr/bin/bash /usr/bin/zsh 2>/dev/null || true
H=/home/tester; mkdir -p $H/fake $H/Projekty/sample $H/Projekty/second $H/.local/bin $H/.local/share/boxa $H/.codex
printf '#!/bin/sh\nexit 0\n' >/dev/null
for d in sample second; do (cd "$H/Projekty/$d"; git init -q; echo hi>README.md; git -c user.name=t -c user.email=t@t add .; git -c user.name=t -c user.email=t@t commit -qm init); done
cp /w/e2e/bin/docker /usr/local/bin/docker; cp /w/e2e/bin/curl /usr/local/bin/curl
for d in $H/.local/bin /home/node/.local/bin; do cp /w/e2e/bin/claude /w/e2e/bin/codex "$d/"; done
cp -a /w/base/. $H/.local/share/boxa/; cp /w/e2e/bin/docker-run.sh $H/.local/share/boxa/docker-run.sh
a=$(printf 'a%.0s' $(seq 64)); b=$(printf 'b%.0s' $(seq 64))
echo "{\"boxa-sample\":{\"id\":\"$a\",\"root\":\"$H/Projekty/sample\",\"running\":true},\"boxa-second\":{\"id\":\"$b\",\"root\":\"$H/Projekty/second\",\"running\":false}}" > $H/fake/boxes.json
chmod 755 /usr/local/bin/docker /usr/local/bin/curl $H/.local/bin/* /home/node/.local/bin/*
chown -R tester:tester $H /home/node
chmod -R go-w /home/tester
