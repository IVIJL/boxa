#!/bin/bash
# These fixtures replace a disposable installation and change its history.
[[ -f /.dockerenv && -f /w/e2e/init.sh && "$HOME" == /home/tester &&
   "$(id -un)" == tester && -f /home/tester/fake/boxes.json ]] || exit 64
cd "$HOME" || exit 1; LAB=.local/state/boxa/t3-host-lab; S=.local/share/boxa/scripts/t3-host-lab; L="python3 -IB $S/launch.py"
echo "### 6 restore the backup with the original release"; $L --stop; mv $LAB/data $LAB/data-migrated; cp -a $LAB/data-before-* $LAB/data
bash /w/e2e/install.sh base; $L --json; cat $LAB/host.pid | xargs -I{} sh -c 'tr "\0" " " < /proc/{}/cmdline'; echo
python3 /w/e2e/snap.py $LAB/data restored.json; python3 /w/e2e/cmp.py old.json restored.json
python3 /w/e2e/pick.py sample; node --no-warnings /w/e2e/turn.cjs three | tail -4
echo "### 7 upgrade the restored data again"; $L --stop; bash /w/e2e/install.sh new; $L --json; ls -d $LAB/data-before-*; cat $LAB/data/boxa-t3-version
python3 /w/e2e/snap.py $LAB/data again.json; $L --stop; echo "stop $?"
