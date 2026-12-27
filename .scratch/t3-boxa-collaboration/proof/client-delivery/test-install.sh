#!/usr/bin/env bash
# Runs test_install.py in a disposable container that has Python and no build tools.
# Usage: ./test-install.sh [arguments of test_install.py]
#        ./test-install.sh real OFFICIAL.tar.gz PACKAGE.tar.gz TRUST.json   see real_install.py
# KEEP=1 leaves the container. It is called t3-client-install.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
name=t3-client-install
[[ -f /etc/boxa/identity.json ]] || { echo "Run this inside the Boxa." >&2; exit 2; }

# In the Project Container itself the installer must refuse, whatever the directory.
refused=$(python3 -IB "$here/install.py" --root /tmp/t3-client-install-refused status 2>&1) &&
  { echo "install.py ran outside a disposable container" >&2; exit 1; }
[[ $refused == *"only in a disposable Inner container"* ]]
echo "refused in the Project Container"

docker run -d --name "$name" --init --tmpfs /mounted:mode=1777 debian:bookworm-slim sleep infinity >/dev/null
[[ -n ${KEEP:-} ]] || trap 'docker rm -f "$name" >/dev/null' EXIT
docker exec "$name" sh -c 'apt-get update -qq && apt-get install -y -qq --no-install-recommends python3 \
  >/dev/null 2>&1 && useradd -m tester && mkdir /proof
  install -d -o tester /mounted/lab'
docker network disconnect bridge "$name"
docker cp "$here/." "$name:/proof/"
for user in tester root; do # first without the marker, then as root
  if docker exec -u "$user" "$name" python3 -IB /proof/install.py --root /tmp/lab install \
    --archive x --trust x --server x --settings x 2>&1; then exit 1; fi
  docker exec "$name" touch /etc/t3-client-delivery-disposable
done
docker exec "$name" test ! -e /tmp/lab
docker exec -u tester "$name" sh -c 'python3 --version
  for tool in node npm npx pnpm yarn corepack bun deno gcc cc g++ clang make git curl wget; do
    if command -v "$tool"; then exit 1; fi
  done
  echo "no node, npm, pnpm, bun, compiler, make, git, curl or wget"'
run=(docker exec -u tester -w /tmp "$name" taskset -c 0-1 python3 -B)
if (($#)) && [[ $1 != real ]]; then
  "${run[@]}" /proof/test_install.py "$@"
  exit
fi
if ((!$#)); then
  # Every test has its own directory, so the slow kill tests run beside the rest.
  groups=("Install Refusals Damage Guard Kill.test_every_change_of_a_rollback" Kill.test_every_change_of_an_install_over_the_compiled_lab
    Kill.test_every_change_of_an_update Kill.test_random_moments)
  logs=$(mktemp -d)
  jobs=() code=0
  for i in "${!groups[@]}"; do
    read -ra tests <<<"${groups[i]}"
    docker exec -u tester -w /tmp "$name" taskset -c 0-3 python3 -B /proof/test_install.py "${tests[@]}" >"$logs/$i" 2>&1 &
    jobs+=($!)
  done
  for job in "${jobs[@]}"; do wait "$job" || code=1; done
  cat "$logs"/*
  rm -r "$logs"
  all=$(docker exec -u tester "$name" python3 -B -c 'import sys, unittest; sys.path.insert(0, "/proof")
print(unittest.defaultTestLoader.loadTestsFromName("test_install").countTestCases())')
  echo "$all tests exist"
  exit "$code"
fi
# This unpacks 0.5 GB several times, so it takes turns with the heavy steps of the other scripts.
exec 9>/tmp/t3-fork-send.lock
flock -w 3000 9
docker cp "$here/../../../../scripts/t3-host-lab" "$name:/lab-scripts"
docker exec "$name" install -d -o tester /work
docker cp "$2" "$name:/work/official.tar.gz"
docker cp "$3" "$name:/work/"
docker cp "$4" "$name:/work/trust.json"
"${run[@]}" /proof/real_install.py /work/official.tar.gz "/work/$(basename "$3")" /work/trust.json /lab-scripts /work
