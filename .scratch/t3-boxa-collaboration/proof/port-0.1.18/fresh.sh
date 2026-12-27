#!/bin/bash
# These fixtures replace a disposable installation and change its history.
[[ -f /.dockerenv && -f /w/e2e/init.sh && "$HOME" == /home/tester &&
   "$(id -un)" == tester && -f /home/tester/fake/boxes.json ]] || exit 64
cd "$HOME" || exit 1; umask 022; LAB=.local/state/boxa/t3-host-lab; S=.local/share/boxa/scripts/t3-host-lab; L="python3 -IB $S/launch.py"
bash /w/e2e/api.sh; bash /w/e2e/install.sh new
echo "### fresh 0.1.18, empty cache"; time $L --prepare; ls .cache/boxa/t3 $LAB $LAB/data; $L --check-install; echo "check $?"
$L --json; ls -d $LAB/data-before-* 2>&1; cat $LAB/data/boxa-t3-version; cat fake/curl.log
sed -i "s/\"offerHost\": false/\"offerHost\": true/" $LAB/preferences.json; $L --stop; $L --json >/dev/null; python3 /w/e2e/pick.py sample second; node --no-warnings /w/e2e/turn.cjs fresh
python3 -c "
import json;s=json.load(open('$LAB/data/userdata/settings.json'));print({k:v for k,v in s.items() if k not in('providerInstances','projectSettingsOverrides')})"
