#!/bin/bash
# Runs one step inside the disposable container that build.sh made. Usage: steps.sh STEP
# /in is a read-only copy of this directory, /cache may have downloads of an earlier run.
set -euo pipefail
root=/w
src=$root/src
web=$src/apps/web
# shellcheck source=pins.env
source /in/pins.env

environment=(HOME="$root/home" CI=1 LANG=C TZ=UTC
  PATH="$src/node_modules/.bin:$root/tools/bin:/usr/local/bin:/usr/bin:/bin"
  GOMAXPROCS=2 GOGC=20 GOMEMLIMIT=2500MiB RAYON_NUM_THREADS=2 NODE_OPTIONS=--max-old-space-size=3000)

clean() { env -i "${environment[@]}" "$@"; } # nothing from the container's own environment
vitest() { (cd "$web" && clean vp test run --maxWorkers=1 --no-file-parallelism "$@"); }

fetch() { # URL FILE: from the cache if it is there. The caller checks what it got.
  if [[ -f /cache/$2 ]]; then cp "/cache/$2" "$2"; else curl -fsSL --proto =https -o "$2" "$1"; fi
}

case $1 in
  node) # as root
    cd /root
    archive=node-v$NODE_VERSION-linux-x64.tar.xz
    fetch "https://nodejs.org/dist/v$NODE_VERSION/$archive" "$archive"
    echo "$NODE_SHA256  $archive" | sha256sum -c -
    tar xJf "$archive" -C /usr/local --strip-components=1
    ;;
  prepare)
    mkdir -p "$root/home" "$root/tools" "$src"
    cd "$root"
    fetch "https://codeload.github.com/pingdotgg/t3code/tar.gz/refs/tags/v$T3_VERSION" "source-$T3_VERSION.tar.gz"
    gzip -dc "source-$T3_VERSION.tar.gz" >source.tar
    # GitHub writes the tagged commit into the archive.
    [[ $(git get-tar-commit-id <source.tar) == "$T3_COMMIT" ]]
    tar xf source.tar -C "$src" --strip-components=1
    rm source.tar
    echo "$T3_LOCKFILE_SHA256  $src/pnpm-lock.yaml" | sha256sum -c -
    clean npm install -g --prefix "$root/tools" "pnpm@$PNPM_VERSION" >/dev/null
    # pnpm checks every package against the lockfile, also those from the cache.
    if [[ -f /cache/pnpm-store.tar ]]; then tar xf /cache/pnpm-store.tar -C "$root"; fi
    cd "$src"
    clean pnpm install --frozen-lockfile --prefer-offline --store-dir "$root/pnpm-store"
    cp .env.example .env
    clean node scripts/update-release-package-versions.ts "$T3_VERSION"
    # Playwright's own download host is not on the Allowlist. Debian ships the same major version.
    core=$(find node_modules/.pnpm -maxdepth 1 -name 'playwright-core@*' | head -n 1)
    revision=$(clean node -p "require('./$core/node_modules/playwright-core/browsers.json').browsers.find((b) => b.name === 'chromium-headless-shell').revision")
    shell=$root/home/.cache/ms-playwright/chromium_headless_shell-$revision/chrome-headless-shell-linux64
    mkdir -p "$shell"
    ln -s /usr/bin/chromium "$shell/chrome-headless-shell"
    # What the patches start from, so extend can be repeated on a changed module.
    mkdir "$root/stock"
    sed -n 's#^+++ b/##p' /in/patches/*.patch | sort -u | cpio -pdm --quiet "$root/stock"
    ;;
  extend)
    rm -rf "$web/src/boxa"
    cp -r "$root/stock/." "$src/"
    cp -r /in/modules "$web/src/boxa"
    # The module tests run the Lab's real bridge and compare with its compiled client.
    cp /in/bridge.js "$web/src/boxa/send/testing/bridge.js.txt"
    mkdir "$web/src/boxa/testing"
    cat /in/wake.js /in/boxa-lab.js >"$web/src/boxa/testing/compiled.js.txt"
    cd "$src"
    for patch in /in/patches/*.patch; do
      git apply --verbose "$patch" # strict: any other context is an error
    done
    ;;
  types) cd "$src" && clean effect-tsgo vp check --no-fmt --no-lint apps/web packages/client-runtime ;;
  lint)
    # Format and T3's lint rules of all we touch except ChatView.tsx, which alone takes up to 8 GiB.
    cd "$src"
    mapfile -t files < <(sed -n 's#^+++ b/##p' /in/patches/*.patch | sort -u)
    clean effect-tsgo vp check --no-lint apps/web/src/boxa "${files[@]}"
    kept=()
    for file in "${files[@]}"; do [[ $file == */ChatView.tsx ]] || kept+=("$file"); done
    clean effect-tsgo vp lint --threads=1 apps/web/src/boxa "${kept[@]}"
    ;;
  warm)
    # Vite finds the app's dependencies layer by layer and reloads the page each time, which breaks the
    # test on screen. T3's own test runs until nothing new turns up.
    for _ in 1 2 3 4 5; do
      code=0
      vitest src/components/ChatView.previewAttach >/tmp/warm.log 2>&1 || code=$?
      cat /tmp/warm.log
      if [[ $code == 0 ]] && ! grep -q "optimized dependencies changed" /tmp/warm.log; then exit 0; fi
    done
    echo "Vite still finds new dependencies" >&2
    exit 1
    ;;
  test-logic) vitest src/boxa/send/policy.logic src/boxa/threadContext/threadContext.logic src/boxa/look src/boxa/texts ;;
  test-send) vitest src/boxa/send/{commands,picker,scope,send}.browser src/boxa/send/testing ;;
  test-context) vitest src/boxa/threadContext/threadContext.browser src/boxa/threadContext/testing src/boxa/together ;;
  test-projects) vitest src/boxa/projects ;;
  test-terminal) vitest src/boxa/terminal src/boxa/texts ;;
  build)
    # Without any cache of an earlier build, then what T3's release does before it packs the client:
    # production icons, no source maps, no .well-known (GitHub's artifact upload skips hidden files).
    rm -rf "$web/dist" "$root/client" "$web/node_modules/.vite" "$src/node_modules/.vite"
    mapfile -t settings < <(sed -n 's/^BUILD_//p' /in/pins.env)
    (cd "$web" && clean "${settings[@]}" vp build)
    (cd "$src" && clean node scripts/apply-web-brand-assets.ts production "$web/dist")
    find "$web/dist" -name '*.map' -delete
    rm -r "$web/dist/.well-known"
    # Vite lists the web workers as they finish, so the order of the keys is another one every time.
    clean node -e 'const fs = require("node:fs"), file = process.argv[1];
      const byName = ([a], [b]) => (a < b ? -1 : 1);
      const entries = Object.entries(JSON.parse(fs.readFileSync(file, "utf8"))).sort(byName);
      fs.writeFileSync(file, JSON.stringify(Object.fromEntries(entries), null, 2));' "$web/dist/.vite/manifest.json"
    mv "$web/dist" "$root/client"
    ;;
  pack)
    # What the package says about a Boxa has to be Czech. The module test compares all the other texts.
    # shellcheck disable=SC2016 # backticks of JavaScript
    grep -rhoP --include='*.js' '["`][^"`]{0,300}\bBox(a|u|y|ou)\b[^"`]{0,300}["`]' "$root/client" | sort -u >/tmp/texts
    cat /tmp/texts
    (($(wc -l </tmp/texts) >= 16))
    if grep -wiE 'the|is|was|were|not|your|this|and|has|with|before' /tmp/texts; then exit 1; fi
    mkdir -p "$root/release"
    rm -f "$root/release/"*
    python3 -I /in/pack.py pack "$root/client" --meta /in/meta.json --license "$src/LICENSE" \
      --notice /in/NOTICE.md --build /in/README.md --out "$root/release" >"$root/release/trust.json"
    cat "$root/release/trust.json"
    ;;
  *) echo "Unknown step $1" >&2; exit 2 ;;
esac
