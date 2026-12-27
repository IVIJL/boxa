#!/bin/bash
# These fixtures replace a disposable installation and change its history.
[[ -f /.dockerenv && -f /w/e2e/init.sh && "$HOME" == /home/tester &&
   "$(id -un)" == tester && -f /home/tester/fake/boxes.json ]] || exit 64
pkill -f '^python3 /w/e2e/api' ; sleep .3; (nohup python3 /w/e2e/api.py >~/fake/api.err 2>&1 &); sleep .6; : > ~/fake/api.log
