#!/bin/bash
# These fixtures replace a disposable installation and change its history.
[[ -f /.dockerenv && -f /w/e2e/init.sh && "$HOME" == /home/tester &&
   "$(id -un)" == tester && -f /home/tester/fake/boxes.json ]] || exit 64
cd "$HOME" || exit 1; umask 022; LAB=.local/state/boxa/t3-host-lab; S=.local/share/boxa/scripts/t3-host-lab; L="python3 -IB $S/launch.py"
say(){ echo; echo "### $*"; }
bash /w/e2e/api.sh
say "1 old install 0.1.16, empty cache"; $L --json
$L --stop; sed -i 's/"offerHost": false/"offerHost": true/' $LAB/preferences.json; $L --json >/dev/null
python3 /w/e2e/pick.py sample second; node --no-warnings /w/e2e/turn.cjs one | tail -4
sleep 2; python3 /w/e2e/snap.py $LAB/data old.json
say "2 install new code while the old server runs"; bash /w/e2e/install.sh new
$L --json; echo "exit $?"
echo '{"recoveryOnly":true}' | node $S/register.cjs; echo "register exit $?"
ls .cache/boxa/t3; python3 /w/e2e/snap.py $LAB/data /tmp/x.json
say "3 stop, original copy, start new"; $L --stop; cp -a $LAB/data orig-data
time $L --json; ls .cache/boxa/t3 $LAB; cat $LAB/data/boxa-t3-version
python3 /w/e2e/snap.py $LAB/data new.json; python3 /w/e2e/cmp.py old.json new.json
diff -r --no-dereference orig-data $LAB/data-before-* && echo "backup identical to the stopped data"
say "4 turns on 0.1.18"; : > fake/api.log; python3 /w/e2e/pick.py sample second; node --no-warnings /w/e2e/turn.cjs two
python3 - <<'P'
import json
for l in open("fake/api.log"):
    r=json.loads(l)
    if r.get("call") or r.get("result","[]")!="[]": print(r["api"],r["box"],"t3 tools:",[t for t in r["tools"] if "t3" in t.lower()][:4],"call" if r["call"] else "result "+("OK boxa-proof" if "boxa-proof-"+("" if r["box"]=="HOST" else r["box"]) in r["result"] else r["result"][:200]))
P
say "5 second start makes no backup"; $L --stop; $L --json; ls -d $LAB/data-before-*
tail -n 8 $LAB/picker.log $LAB/exports.log 2>&1
