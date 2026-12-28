#!/bin/bash
# The steps of the browser run, called by e2e.sh as the user "tester". Every step starts what it needs and
# stops it again. The Lab, its data and the browser's profile stay between steps, so they run in order.
set -euo pipefail
[[ -f /etc/t3-client-disposable && $(id -un) == tester ]] || exit 64
e2e=/w/e2e
fake=/home/tester/fake
out=/home/tester/out
lab=$HOME/.local/state/boxa/t3-host-lab
boxa=$HOME/.local/share/boxa/scripts
launcher=$boxa/t3-host-lab/launch.py
umask 022

node() { /opt/driver/node --no-warnings "$@"; }
api() { python3 -IB "$e2e/api.py" >>"$fake/api.err" 2>&1 & }
start() { # compiled|candidate, chosen and started with the owner's commands
  python3 -IB "$boxa/t3.py" --lab-client "$([[ $1 == compiled ]] && echo compiled || echo new)"
  python3 -IB "$boxa/t3.py" --lab --json
  echo "$1 server: $(tr '\0' ' ' <"/proc/$(<"$lab/host.pid")/cmdline")"
}
stop() { python3 -IB "$launcher" --stop; }
host_default() { # auto|approval-required, for the next start
  python3 - "$lab/desktop.json" "$1" <<'PY'
import json, sys
from pathlib import Path
file = Path(sys.argv[1])
file.write_text(json.dumps({**json.loads(file.read_text()), "hostComposerMode": sys.argv[2]}, indent=2))
PY
}

browser() { # [PROFILE]
  chromium --headless=new --no-sandbox --remote-debugging-port=9222 --user-data-dir="$HOME/${1:-profile}" \
    --window-size=1600,1000 --password-store=basic --no-first-run --disable-background-networking \
    about:blank >"$fake/chromium.log" 2>&1 &
  for _ in {1..100}; do
    if (exec 3<>/dev/tcp/127.0.0.1/9222) 2>/dev/null; then return; fi
    sleep 0.1
  done
  tail "$fake/chromium.log"
  return 1
}
browser_stop() { # A signal would lose what the page stored in the last seconds
  node -e 'fetch("http://127.0.0.1:9222/json/version").then((r) => r.json()).then(({ webSocketDebuggerUrl }) => {
    const socket = new WebSocket(webSocketDebuggerUrl);
    socket.onopen = () => socket.send(JSON.stringify({ id: 1, method: "Browser.close" }));
    socket.onclose = () => process.exit(0);
  })'
  for _ in {1..100}; do pgrep -x chromium >/dev/null || return 0; sleep 0.1; done
  echo "Chromium did not stop"
  return 1
}

failed=0
run() { node "$e2e/$1" "${@:2}" || failed=1; } # the rest of a step still tells more
candidate() { # SCRIPT ARGUMENTS...: the Lab with the package, the browser and one test
  api
  start candidate
  browser
  run "$@"
  browser_stop
  stop
}

step_seed() {
  api
  python3 -IB "$launcher" --prepare
  python3 - "$lab/preferences.json" <<'PY'
import json, sys
from pathlib import Path
file = Path(sys.argv[1])
file.write_text(json.dumps({**json.loads(file.read_text()), "offerHost": True}, indent=2))
PY
  host_default auto
  start compiled
  python3 -IB "$e2e/pick.py" sample second
  node "$e2e/seed.cjs"
  stop
}
step_install() { # the package, its refusals and the return. Every later step needs it.
  api
  python3 -IB "$e2e/install.py"
}

# --- Permission choices ---
step_modes() { candidate modes.cjs candidate boxa raise first; }
# The page stays open while the server restarts, and the browser restarts while the server runs.
step_restarts() {
  api
  start candidate
  browser
  run modes.cjs candidate holds
  browser_stop
  browser
  run modes.cjs candidate holds
  stop
  start candidate
  sleep 8
  run modes.cjs candidate --attached stays holds
  browser_stop
  stop
}
step_host() { candidate modes.cjs candidate host; }
# One browser, never closed, and the client changes under it: package, compiled, package.
step_switch() {
  candidate modes.cjs candidate hostChosen
  start candidate
  browser
  run modes.cjs candidate hostSwitched
  stop
  start compiled
  run modes.cjs compiled lower holds hostSwitched
  stop
  start candidate
  run modes.cjs candidate lowered holds hostSwitched
  browser_stop
  stop
}
# Then the other way round on HOST: Supervised is chosen in the compiled Lab over an Auto in the draft.
step_hostswitch() {
  api
  start candidate
  browser
  run modes.cjs candidate hostSwitched hostRaise
  stop
  start compiled
  run modes.cjs compiled hostLower
  stop
  start candidate
  run modes.cjs candidate hostSwitched
  browser_stop
  stop
}
step_careful() {
  host_default approval-required
  api
  start candidate
  browser
  run modes.cjs candidate careful
  stop
  start compiled
  run modes.cjs compiled carefulSwitched
  stop
  start candidate
  run modes.cjs candidate carefulSwitched
  browser_stop
  stop
  host_default auto
}

# --- Sends ---
step_wake() { candidate send.cjs wake failed; }
step_refused() { candidate send.cjs refused leave; }
step_lowered() { candidate send.cjs lowered; }
step_upload() { candidate send.cjs upload; }
step_outage() { candidate send.cjs outage; }
step_down() { candidate send.cjs restart; }
step_pending() { candidate pending.cjs Claude-on-HOST Codex-on-HOST; }
# The queue, Resume, /compact and a side chat, which do not go through the composer's check.
step_paths() { candidate paths.cjs; }
# How often the page asks the picker to prepare the models, and what that never does.
step_preheat() { candidate preheat.cjs asleep tabs replaced; }
step_opening() { candidate preheat.cjs opening; } # the short part of preheat, not in the list
step_pending_boxa() { candidate pending.cjs Claude-in-Boxa Codex-in-Boxa; }

# --- What must be as before ---
step_panel() { candidate send.cjs panel; }
step_offers() {
  local kind
  api
  for kind in compiled candidate; do
    start "$kind"
    browser
    run offers.cjs "$kind"
    browser_stop
    stop
  done
  diff "$out/offers-compiled.json" "$out/offers-candidate.json" && echo "both clients offer the same"
}
step_server() { # the same official server behind both clients
  tar -xzOf /w/t3-*-linux-x64.tar.gz t3-linux-x64/t3 >"$fake/official"
  sha256sum "$fake/official" "$lab"/runtime-*/t3 "$lab"/web-client/*/t3
  cmp "$fake/official" "$lab"/runtime-*/t3
  cmp "$fake/official" "$lab"/web-client/*/t3
}

# --- Projekty and the look ---
# In a browser that never saw the Lab. The test ends the server through the panel, so it comes last.
step_projects() {
  api
  start candidate
  browser fresh
  run projects.cjs look panel stranger send control thread quit
  browser_stop
  stop
}

# --- Terminal ---
step_terminal() { candidate terminal.cjs refused failed moved drawer running arrow wezterm; }

# --- Times ---
# One round of the comparison, after seed. The order of the clients is another one in every round. Each gets
# the server and the browser started anew. Not in the list, because times depend on what else is running.
measure() { # VARIANT...
  local each
  api
  for each; do
    rm -f "$fake/no-preheat"
    if [[ $each == without ]]; then touch "$fake/no-preheat"; fi
    start "$([[ $each == compiled ]] && echo compiled || echo candidate)"
    browser
    run measure.cjs "$each"
    browser_stop
    stop
  done
  rm -f "$fake/no-preheat"
}
step_measure1() { measure compiled without with; }
step_measure2() { measure with compiled without; }
step_measure3() { measure without with compiled; }
step_measure4() { measure with without compiled; }
step_measure5() { measure compiled with without; }
step_measure6() { measure without compiled with; }
step_measured() { run measured.cjs; }

steps=(seed install modes restarts host switch hostswitch careful wake refused lowered upload outage down
  pending pending_boxa paths preheat panel offers server terminal projects)
if [[ ${1:-} == list ]]; then
  echo "${steps[@]}"
  exit
fi
"step_$1"
((failed == 0))
