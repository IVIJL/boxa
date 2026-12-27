#!/bin/bash
# Prepares the container as root, once: users, stand-ins, two synthetic Projects, the Lab's own code.
set -euo pipefail
[[ -f /.dockerenv && ! -e /etc/boxa/identity.json && ! -e /home/tester && -d /w/lab-scripts ]] || exit 64
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends chromium python3 git procps ca-certificates fonts-dejavu-core >/dev/null

useradd -m -u 1000 tester
H=/home/tester
BOXA=$H/.local/share/boxa
touch /etc/t3-client-delivery-disposable
ln -s /usr/bin/bash /usr/bin/zsh
mkdir -p /home/node/.local/bin /home/node/.codex "$H"/{fake/stdin,Projekty/sample,Projekty/second,.local/bin,.codex,out} "$BOXA"

# Node drives the tests from here. Neither the installer nor the server gets this directory in PATH.
# The Lab's own picker needs Node too and looks in NVM's directory.
chmod 755 /opt/driver/node
mkdir -p "$H/.nvm/versions/node/v22.24.0/bin"
ln /opt/driver/node "$H/.nvm/versions/node/v22.24.0/bin/node"

for name in sample second; do
  (cd "$H/Projekty/$name" && git init -q && echo synthetic >README.md && git add . &&
    git -c user.name=t -c user.email=t@t commit -qm init)
done
install -m 755 /w/e2e/bin/docker /w/e2e/bin/curl /usr/local/bin/
for bin in "$H/.local/bin" /home/node/.local/bin; do
  install -m 755 /w/e2e/bin/claude /w/e2e/bin/codex "$bin/"
done
# The unmodified Lab. Only docker-run.sh is a stand-in, because the real one starts containers.
cp -a /w/lab-scripts "$BOXA/scripts"
cp -a /w/lib "$BOXA/lib"
install -m 755 /w/e2e/bin/docker-run.sh "$BOXA/docker-run.sh"
# Python loads this in every process. It does something only in the picker.
echo 'import sys; sys.path.insert(0, "/w/e2e"); import audit; sys.path.remove("/w/e2e")' \
  >/usr/local/lib/python3.11/dist-packages/e2e-audit.pth
python3 - "$H" <<'PY'
import json, sys
home = sys.argv[1]
box = lambda name, digit, running: {"id": digit * 64, "root": f"{home}/Projekty/{name}", "running": running}
json.dump({"boxa-sample": box("sample", "a", True), "boxa-second": box("second", "b", False)},
          open(f"{home}/fake/boxes.json", "w"))
PY
chown -R tester:tester "$H" /home/node
chmod -R go-w "$H" /home/node
