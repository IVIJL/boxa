#!/bin/bash
# The steps of the proof, run by e2e.sh as the user "tester". Every step starts what it needs and stops
# it again. The Lab, its data and the browser profile stay between steps.
set -euo pipefail
[[ -f /etc/t3-client-delivery-disposable && $(id -un) == tester ]] || exit 64
e2e=/w/e2e
fake=/home/tester/fake
out=/home/tester/out
umask 022

lab() { echo "$HOME/.local/state/boxa/t3-host-lab"; }
node() { /opt/driver/node --no-warnings "$@"; }
# What the installer and a server started without launch.py get: no Node, no stand-ins.
bare() { env -i HOME="$HOME" LANG=C.UTF-8 PATH=/usr/bin:/bin "$@"; }
installer() { bare python3 -IB /w/install.py --root "$(lab)" "$@"; }
install_package() {
  installer install --archive /w/t3-lab-client-*.tar.gz --trust /w/trust.json \
    --server /w/t3-0.1.18-linux-x64.tar.gz --settings "$HOME/settings.json"
}
settings() { # hostComposerMode
  printf '{"picker": "http://127.0.0.1:39831", "boxaRuntimeMode": "full-access",
 "hostComposerMode": "%s", "claudeContextDisplayLimit": 400000}\n' "$1" >"$HOME/settings.json"
}

browser() {
  chromium --headless=new --no-sandbox --remote-debugging-port=9222 --user-data-dir="$HOME/profile" \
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

# --- The Lab with its real launcher and picker ---
launcher=/home/tester/.local/share/boxa/scripts/t3-host-lab/launch.py
api() { python3 -IB "$e2e/api.py" >>"$fake/api.err" 2>&1 & }
start_compiled() { python3 -IB "$launcher" --json; }
start_candidate() { python3 -IB "$e2e/start.py" --json; }
stop_lab() { python3 -IB "$launcher" --stop; }
running() {
  local proc
  proc=/proc/$(<"$(lab)/host.pid")
  echo "server: $(tr '\0' ' ' <"$proc/cmdline")"
  echo "directories with Node in its PATH: $(tr '\0' '\n' <"$proc/environ" | grep '^PATH=' | tr ':' '\n' | grep -c nvm || true)"
}

# with_lab compiled|candidate SCRIPT ARGUMENTS...: the Lab, the browser and one test script
with_lab() {
  local kind=$1 script=$2 code=0
  shift 2
  api
  "start_$kind"
  running
  browser
  node "$e2e/$script" "$@" || code=$?
  browser_stop
  stop_lab
  return "$code"
}

step_seed() {
  api
  python3 -IB "$launcher" --prepare
  python3 - "$(lab)" <<'PY'
import json, sys
from pathlib import Path
lab = Path(sys.argv[1])
for name, change in (("preferences.json", {"offerHost": True}), ("desktop.json", {"hostComposerMode": "auto"})):
    file = lab / name
    file.write_text(json.dumps({**json.loads(file.read_text()), **change}, indent=2))
PY
  start_compiled
  running
  python3 -IB "$e2e/pick.py" sample second
  node "$e2e/seed.cjs"
  stop_lab
}

step_fill() {
  with_lab compiled fill.cjs
  with_lab compiled look.cjs 0-compiled compiled
  snap 0-compiled
}

# --- Transition ---
snap() { python3 -IB "$e2e/snap.py" "$(lab)" "$out/$1.snap.json"; }
compare() { # the name of a snapshot, against the one from before the first switch
  python3 -IB "$e2e/same.py" "$out/0-compiled.snap.json" "$out/$1.snap.json" || differs=1
  # Known: the candidate does not know a lower choice made in today's Lab, see e2e-notes.md.
  python3 -IB "$e2e/same.py" "$out/0-compiled.view.json" "$out/$1.view.json" /lowerMode || differs=1
}
look() { # name, kind
  with_lab "$2" look.cjs "$1" "$2"
  snap "$1"
  local differs=0
  compare "$1"
  sha256sum "$(lab)"/runtime-0.1.18/t3 "$(lab)"/pairs/0*/t3
  return "$differs"
}
step_switch1() {
  settings auto
  install_package
  look 1-candidate candidate
}
step_switch2() {
  installer rollback
  installer binary
  look 2-compiled compiled
}
step_switch3() {
  installer rollback
  installer binary
  look 3-candidate candidate
  installer check
}

# The browser stays open while the client changes: today's Lab, candidate, and back.
step_stale() {
  local code=0
  installer rollback
  api
  start_compiled
  browser
  node "$e2e/stale.cjs" before compiled || code=1
  stop_lab
  installer rollback
  python3 -IB "$e2e/missing.py" "$(lab)"
  start_candidate
  sleep 8
  node "$e2e/stale.cjs" after compiled candidate || code=1
  browser_stop
  browser
  node "$e2e/stale.cjs" before candidate || code=1
  stop_lab
  installer rollback
  start_compiled
  sleep 8
  node "$e2e/stale.cjs" after candidate compiled || code=1
  browser_stop
  stop_lab
  installer rollback
  return "$code"
}

# --- The candidate's modules. Needs the candidate selected ---
step_panel() { with_lab candidate send.cjs panel; }
step_wake() { with_lab candidate send.cjs wake leave refuse; }
step_host() { with_lab candidate send.cjs host; }
step_downgrade() { with_lab candidate send.cjs downgrade; }

# --- Both clients side by side ---
step_pending() {
  local code=0
  with_lab compiled pending.cjs compiled || code=1
  with_lab candidate pending.cjs candidate || code=1
  return "$code"
}

step_page() {
  with_lab compiled differ.cjs compiled sidebar appearance mode first preheat
  with_lab candidate differ.cjs candidate sidebar appearance mode first preheat
}
step_terminal() {
  with_lab compiled differ.cjs compiled sleeping command
  with_lab candidate differ.cjs candidate sleeping command
}
step_outage() { # A restart gives the picker a new session, so reconnect runs on its own
  with_lab compiled differ.cjs compiled outage
  with_lab compiled differ.cjs compiled reconnect
  with_lab candidate differ.cjs candidate outage
  with_lab candidate differ.cjs candidate reconnect
}

# After everything: the same server, whole pairs, no migration.
step_end() {
  installer check
  installer status
  echo "official t3: $(tar -xzOf /w/t3-0.1.18-linux-x64.tar.gz --wildcards '*/t3' | sha256sum)"
  sha256sum "$(lab)"/runtime-0.1.18/t3 "$(lab)"/pairs/0*/t3
  snap end
  python3 - "$out" <<'PY'
import json, sys
first, last = (json.load(open(f"{sys.argv[1]}/{name}.snap.json")) for name in ("0-compiled", "end"))
for key in ("schema", "userVersion", "migrations", "dataVersion", "environment", "projects", "routes", "preferences", "settings"):
    print(key, "unchanged" if first[key] == last[key] else "CHANGED")
sys.exit(any(first[key] != last[key] for key in ("schema", "migrations", "dataVersion", "environment")))
PY
}

step_cold() {
  export HOME=/home/tester/cold
  rm -rf "$HOME"
  mkdir -p "$(dirname "$(lab)")"
  settings approval-required
  echo "HOME before: $(find "$HOME" -type f | wc -l) file besides the settings: $(find "$HOME" -type f ! -name settings.json)"
  if bare sh -c 'command -v node npm pnpm bun curl gcc make'; then exit 1; fi
  install_package
  installer status
  local server started data token pid
  data=$(lab)/data
  for started in first second; do
    server=$(installer binary)
    mkdir -p "$data"
    echo 0.1.18 >"$data/boxa-t3-version" # launch.py does this
    env -i HOME="$HOME" LANG=C.UTF-8 PATH=/usr/bin:/bin T3CODE_AUTO_BOOTSTRAP_PROJECT_FROM_CWD=false "$server" --base-dir "$data" --host 127.0.0.1 \
      --port 39830 --no-browser >>"$out/cold-server.log" 2>&1 &
    pid=$!
    for _ in {1..120}; do
      python3 -c 'import urllib.request as r; r.urlopen("http://127.0.0.1:39830/.well-known/t3/environment")' 2>/dev/null && break
      sleep 0.25
    done
    echo "$started start: $(tr '\0' ' ' <"/proc/$pid/cmdline")"
    python3 -IB "$e2e/served.py" "$(lab)" "$HOME/settings.json"
    if [[ $started == first ]]; then
      token=$(bare "$server" auth pairing create --ttl 2m --base-dir "$data" --json |
        python3 -c 'import json, sys; print(json.load(sys.stdin)["credential"])')
      browser
      node "$e2e/cold.cjs" "$token"
      browser_stop
    fi
    kill "$pid"
    wait "$pid" || true
    installer check
  done
  echo "official t3:  $(tar -xzOf /w/t3-0.1.18-linux-x64.tar.gz --wildcards '*/t3' | sha256sum)"
  echo "installed t3: $(sha256sum "$server")"
  du -sm "$(lab)/pairs"
}

steps=(cold seed fill switch1 switch2 switch3 stale panel wake host downgrade pending page terminal outage end)
if [[ ${1:-} == list ]]; then
  echo "${steps[@]}"
  exit
fi
"step_$1"
