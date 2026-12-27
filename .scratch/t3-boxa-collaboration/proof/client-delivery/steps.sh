#!/bin/bash
# Runs one step inside a disposable container that build.sh made. Usage: steps.sh STEP [ARGUMENT]
# /proof has read-only copies of the three proof directories, /proof/root the path to build under.
set -euo pipefail
version=0.1.18
context=/proof/fork-context
send=/proof/fork-send
root=$(</proof/root)
src=$root/src
web=$src/apps/web

environment=(HOME="$root/home" CI=1 LANG="${LANG:-C}" TZ="${TZ:-UTC}"
  PATH="$src/node_modules/.bin:$root/tools/bin:/usr/local/bin:/usr/bin:/bin"
  GOMAXPROCS=2 GOGC=20 GOMEMLIMIT=2500MiB RAYON_NUM_THREADS=2 NODE_OPTIONS=--max-old-space-size=3000)

clean() { env -i "${environment[@]}" "$@"; } # nothing from the container's own environment
vitest() { (cd "$web" && clean vp test run --maxWorkers=1 --no-file-parallelism "$@"); }

# build TARGET [NAME=VALUE...]: one client from the current tree, without any cache of an earlier build.
# What follows vp build is what T3's release does before it packs the client: production icons, no
# source maps, no .well-known (GitHub's artifact upload skips hidden files).
build() {
  local dist=$web/dist target=$root/$1
  shift
  rm -rf "$dist" "$web/node_modules/.vite" "$src/node_modules/.vite"
  (cd "$web" && clean "$@" vp build)
  test -s "$dist/index.html"
  (cd "$src" && clean node scripts/apply-web-brand-assets.ts production "$dist")
  find "$dist" -name '*.map' -delete
  rm -r "$dist/.well-known"
  mv "$dist" "$target"
}
# release_client TARGET: a build with our settings. Vite bundles the web workers side by side and lists
# them in .vite/manifest.json as they finish, so the order of its keys is another one every time. T3's
# server only collects the file names. Sorted keys make the file reproducible.
release_client() {
  local values
  mapfile -t values < <(grep -E '^[A-Z]' /proof/client-delivery/release.env)
  build "$1" "${values[@]}"
  cp "$root/$1/.vite/manifest.json" "$root/$1.vite-manifest.json"
  clean node -e 'const fs = require("node:fs"), file = process.argv[1];
    const byName = ([a], [b]) => (a < b ? -1 : 1);
    const entries = Object.entries(JSON.parse(fs.readFileSync(file, "utf8"))).sort(byName);
    fs.writeFileSync(file, JSON.stringify(Object.fromEntries(entries), null, 2));' "$root/$1/.vite/manifest.json"
}

install_modules() {
  mkdir "$web/src/boxa"
  cp -r "$context/0.1.16/module/threadContext" "$send/0.1.16/module/send" "$web/src/boxa/"
  (cd "$web/src/boxa" && patch -p1 --fuzz=0 <"$context/$version/module.patch" &&
    patch -p1 --fuzz=0 <"$send/$version/module.patch")
}
remove_tests() {
  rm -r "$web"/src/boxa/*/testing
  find "$web/src/boxa" -name '*.test.*' -delete
}

case $1 in
  verify)
    # Frozen inputs first. Nothing is built from a bundle that does not match its own list.
    for dir in "$context"/0.1.1{6,8} "$send"/0.1.1{6,8}; do (cd "$dir" && sha256sum -c SHA256SUMS); done
    ;;
  prepare)
    # Pins, lockfile check and locked install are issue 10's, only the directory differs.
    sed "s#/w\b#$root#g" "$context/steps.sh" >/tmp/prepare.sh
    sh /tmp/prepare.sh prepare "$version"
    cd "$src"
    cp .env.example .env
    clean node scripts/update-release-package-versions.ts "$version"
    ;;
  environment)
    cd "$src"
    echo "directory $src"
    echo "hostname $(hostname), TZ=${TZ:-UTC}, LANG=${LANG:-C}, $(date --iso-8601=seconds)"
    clean node -p '["node", process.version, "zlib", process.versions.zlib, "icu", process.versions.icu].join(" ")'
    echo "pnpm $(clean pnpm --version), installed files $(cd "$root/tools/lib/node_modules/pnpm" &&
      find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)"
    for package in vite-plus vite rolldown @vitejs/plugin-react tailwindcss; do
      find node_modules/.pnpm -maxdepth 1 -name "${package/\//+}@*" -printf '%f\n' | cut -c1-90 | sort
    done
    python3 -c 'import sys, zlib; print("python", sys.version.split()[0], "zlib", zlib.ZLIB_RUNTIME_VERSION)'
    grep PRETTY /etc/os-release
    uname -r
    ;;
  extend)
    # Order: the context patch, then the send patch, both strictly. The modules' tests stay out.
    install_modules
    remove_tests
    cd "$src"
    git apply --verbose "$context/$version/integration.patch"
    git apply --verbose "$send/$version/integration.patch"
    find apps/web/src/boxa -type f | sort | xargs sha256sum
    ;;
  build) release_client client ;;
  stock-issue10)
    # What issue 10 built: T3 Connect on, no source maps, and the version still 0.1.17.
    build "$1" APP_VERSION=0.1.17 T3CODE_WEB_SOURCEMAP=0
    ;;
  stock-release)
    # T3's release workflow as far as its source tells.
    build "$1" GITHUB_REPOSITORY=pingdotgg/t3code
    ;;
  stock-exact)
    # The same with the telemetry values that build.sh read from the official client.
    mapfile -t values </proof/telemetry.env
    build "$1" GITHUB_REPOSITORY=pingdotgg/t3code "${values[@]}"
    ;;
  pack)
    # Same bytes from another Python: the archive is written here as well as in the Boxa.
    python3 -I /proof/client-delivery/pack.py pack "$root/client" --meta /proof/meta.json \
      --license "$src/LICENSE" --notice /proof/client-delivery/NOTICE.md \
      --build /proof/client-delivery/BUILD.md --out "$root"
    ;;
  with-tests)
    # The same tree with the modules' tests in place, to see whether they reach the bundle.
    rm -r "$web/src/boxa"
    install_modules
    cp "$send/together.browser.test.tsx" "$web/src/boxa/"
    (cd "$web/src/boxa" && patch -p1 --fuzz=0 <"$send/$version/together.patch")
    release_client with-tests
    ;;
  types) cd "$src" && clean effect-tsgo vp check --no-fmt --no-lint apps/web packages/client-runtime ;;
  warm)
    # Vite finds the app's dependencies layer by layer and reloads the page each time, which breaks the
    # test on screen. T3's own test runs until nothing new turns up, as in proof/fork-send.
    for _ in 1 2 3 4 5; do
      code=0
      vitest src/components/ChatView.previewAttach >/tmp/warm.log 2>&1 || code=$?
      cat /tmp/warm.log
      if [ "$code" -eq 0 ] && ! grep -q "optimized dependencies changed" /tmp/warm.log; then exit 0; fi
    done
    echo "Vite still finds new dependencies" >&2
    exit 1
    ;;
  tests-send) vitest src/boxa/together src/boxa/send ;;
  tests-context) vitest src/boxa/threadContext ;;
  *) echo "Unknown step $1" >&2; exit 2 ;;
esac
