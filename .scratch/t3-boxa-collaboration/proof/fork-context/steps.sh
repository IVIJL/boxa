#!/bin/sh
# Runs inside the disposable container that run.sh creates. Each result lands in /w/results.
set -eu
step=$1
version=$2
case $version in
  0.1.16)
    commit=64fe9a63cd58b36bf61ef950796c1a2f7fcfcbff
    lock=0452ab4286670a116abb1e5351e68c05d12d10e184afec89a8d68678e0ff5ec2
    node=26.14.0
    node_sha=9d71dc178e15eb59247e7acfc863b1ad501d0c8feffbec81ff775d43cfb0e8f1
    ;;
  0.1.18)
    commit=54edf6af83e72fefa86c2977afdd762b9075101c
    lock=dc75af18ece29f52e6525701804bebfeb90b233c0fafeaa4fa31bd8f23edefe4
    node=26.15.1
    node_sha=382e7f8a496c242fcfa2063d23d7904cb5b0629a6cb059e26548f047511e41ae
    ;;
  *) echo "Unknown release $version" >&2; exit 2 ;;
esac
src=/w/src
web=$src/apps/web
out=/w/results
touched="apps/web/src/components/ChatView.tsx
apps/web/src/components/chat/ThreadDetailsPanel.tsx
apps/web/src/components/chat/ThreadDetailsUsage.tsx"

environment() {
  export HOME=/w/home CI=1 NODE_OPTIONS=--max-old-space-size=5000
  export PATH="$src/node_modules/.bin:/w/tools/bin:/usr/local/bin:/usr/bin:/bin"
}

install_node() {
  cd /root
  curl -fsSO "https://nodejs.org/dist/v$node/node-v$node-linux-x64.tar.xz"
  echo "$node_sha  node-v$node-linux-x64.tar.xz" | sha256sum -c -
  tar xJf "node-v$node-linux-x64.tar.xz" -C /usr/local --strip-components=1
}

prepare() {
  mkdir -p /w/home /w/tools "$out" "$src"
  environment
  cd /w
  curl -fsSL -o source.tar.gz "https://codeload.github.com/pingdotgg/t3code/tar.gz/refs/tags/v$version"
  gzip -dc source.tar.gz >source.tar
  # GitHub writes the tagged commit into the archive.
  [ "$(git get-tar-commit-id <source.tar)" = "$commit" ]
  tar xf source.tar -C "$src" --strip-components=1
  rm source.tar source.tar.gz
  echo "$lock  $src/pnpm-lock.yaml" | sha256sum -c -
  npm install -g --prefix /w/tools pnpm@12.26.0 >/dev/null
  cd "$src"
  pnpm install --frozen-lockfile >"$out/install.log" 2>&1
  # Playwright's own download host is not on the allowlist. Debian ships the same major version.
  revision=$(node -p "require('$(ls -d "$src"/node_modules/.pnpm/playwright-core@*/node_modules/playwright-core)/browsers.json').browsers.find((b) => b.name === 'chromium-headless-shell').revision")
  shell=$HOME/.cache/ms-playwright/chromium_headless_shell-$revision/chrome-headless-shell-linux64
  mkdir -p "$shell"
  ln -s /usr/bin/chromium "$shell/chrome-headless-shell"
}

# run LABEL COMMAND...: logs the command and its exit code, never stops the script.
failures=0
run() {
  label=$1
  shift
  started=$(date +%s)
  code=0
  "$@" >"$out/$label.log" 2>&1 || code=$?
  sed -i 's/\x1b\[[0-9;]*m//g' "$out/$label.log"
  echo "$label rc=$code seconds=$(($(date +%s) - started))" | tee -a "$out/summary.txt"
  grep -E '^ *(✓|×) |^ +Tests |^(pass|error):|^Found ' "$out/$label.log" >>"$out/summary.txt" || true
  [ "$code" -eq 0 ] || failures=$((failures + 1))
}

check() { cd "$src" && vp run check apps/web packages/client-runtime; }
build() { cd "$web" && rm -rf dist && vp build; }
test_paths() { cd "$web" && vp test run "$@"; }

upstream_tests="src/components/chat/ThreadDetailsPanel.browser.test.tsx
src/components/chat/ThreadDetailsUsage.logic.test.ts
src/lib/contextWindow.test.ts"

native_html() { grep '^NATIVE ' "$out/$1.log" >"$out/$1.html" || true; }

install_module() {
  cp -r /proof/0.1.16/module "$web/src/boxa"
  if [ -f "/proof/$version/module.patch" ]; then
    (cd "$web/src/boxa" && patch -p1 --fuzz=0) <"/proof/$version/module.patch"
  fi
}

verify() {
  environment
  cp -r "$web/src" /w/pristine

  run stock-check check
  # shellcheck disable=SC2086
  run stock-test test_paths $upstream_tests
  run stock-build build
  install_module >"$out/module.txt"
  mv "$web/src/boxa" /w/module
  # The native test and its fixture import only T3 code, so they run on the stock tree too.
  mkdir -p "$web/src/boxa/threadContext"
  cp -r /w/module/threadContext/testing "$web/src/boxa/threadContext/"
  run stock-native test_paths src/boxa
  native_html stock-native

  rm -rf "$web/src/boxa"
  mv /w/module "$web/src/boxa"
  cd "$src"
  if [ "$version" != 0.1.16 ]; then
    # Records what the untouched 0.1.16 patch does here. It is expected to fail.
    code=0
    git apply --check --verbose /proof/0.1.16/integration.patch >"$out/frozen-apply.txt" 2>&1 || code=$?
    echo "frozen 0.1.16 patch rc=$code" | tee -a "$out/frozen-apply.txt" "$out/summary.txt"
  fi
  git apply --verbose "/proof/$version/integration.patch" >"$out/apply.txt" 2>&1
  # shellcheck disable=SC2086
  sha256sum $touched >"$out/patched.sha256"
  run boxa-check check
  # shellcheck disable=SC2086
  run boxa-test test_paths src/boxa $upstream_tests
  run boxa-build build
  native_html boxa-test
  cmp "$out/stock-native.html" "$out/boxa-test.html"
  [ -s "$out/stock-native.html" ]
  echo "native row identical without the meta tag" | tee -a "$out/summary.txt"

  cd "$src"
  git apply -R "/proof/$version/integration.patch"
  rm -r "$web/src/boxa"
  diff -r /w/pristine "$web/src"
  echo "removing the extension restores the stock source" | tee -a "$out/summary.txt"
  [ "$failures" -eq 0 ]
}

case $step in
  node) install_node ;;
  prepare) prepare ;;
  verify) verify ;;
  *) echo "Unknown step $step" >&2; exit 2 ;;
esac
