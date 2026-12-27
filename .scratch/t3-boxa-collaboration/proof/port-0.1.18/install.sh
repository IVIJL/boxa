#!/bin/bash
# These fixtures replace a disposable installation and change its history.
[[ -f /.dockerenv && -f /w/e2e/init.sh && "$HOME" == /home/tester &&
   "$(id -un)" == tester && -f /home/tester/fake/boxes.json ]] || exit 64
# install.sh base|new : replace the installed clone like boxa update does
set -eu
[[ $# == 1 && ( "$1" == base || "$1" == new ) && -d "/w/$1/scripts" ]] || exit 64
D=/home/tester/.local/share/boxa
[[ "$(realpath -e "$D")" == "$D" ]] || exit 64
mv -- "$D" "$(mktemp -d)/previous"
mkdir "$D"
cp -a "/w/$1/." "$D/"
cp /w/e2e/bin/docker-run.sh "$D/docker-run.sh"
chmod -R go-w "$D"
