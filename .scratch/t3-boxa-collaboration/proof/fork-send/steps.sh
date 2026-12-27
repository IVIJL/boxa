#!/bin/bash
# Runs one step inside the disposable container that run.sh creates.
# Usage: steps.sh STEP VERSION. Prints its own log; run.sh keeps it.
set -euo pipefail
step=$1
version=$2
proof=/proof
src=/w/src
web=$src/apps/web
components=apps/web/src/components

export HOME=/w/home CI=1 GOMAXPROCS=2 GOGC=20 GOMEMLIMIT=2500MiB RAYON_NUM_THREADS=2
export NODE_OPTIONS=--max-old-space-size=3000
export PATH="$src/node_modules/.bin:/w/tools/bin:/usr/local/bin:/usr/bin:/bin"

send_touched=("$components/ChatView.tsx" "$components/chat/useComposerSend.ts")
context_touched=("$components/ChatView.tsx" "$components/chat/ThreadDetailsPanel.tsx" "$components/chat/ThreadDetailsUsage.tsx")
t3_tests=(src/components/ChatView. src/components/chat/composerSend src/components/chat/composerSubmission
  src/components/chat/composerProviderState src/components/chat/preparingComposerImages
  src/components/chat/runtimeModeConfig src/components/chat/ComposerPermissionsSection
  src/components/chat/ComposerModelEffort src/components/chat/useComposerResume)
context_tests=(src/components/chat/ThreadDetailsPanel.browser.test.tsx
  src/components/chat/ThreadDetailsUsage.logic.test.ts src/lib/contextWindow.test.ts)

vitest() { cd "$web" && vp test run --maxWorkers=1 --no-file-parallelism "$@"; }

# check FILE...: format, types and lint, one after the other. The React Compiler rules take 6 GiB
# for ChatView.tsx, stock or patched, so that file is linted alone.
check() {
  cd "$src"
  effect-tsgo vp check --no-lint "$@"
  local rest=() file
  for file in "$@"; do [ "$file" = "$components/ChatView.tsx" ] || rest+=("$file"); done
  effect-tsgo vp lint --threads=1 "${rest[@]}"
  effect-tsgo vp lint --threads=1 "$components/ChatView.tsx"
}

# types: the whole web app, which any changed signature could break
types() { cd "$src" && effect-tsgo vp check --no-fmt --no-lint apps/web packages/client-runtime; }

build() {
  cd "$web"
  rm -rf dist
  vp build
  test -s dist/index.html
}

install_send() {
  mkdir -p "$web/src/boxa"
  cp -r "$proof/fork-send/0.1.16/module/send" "$web/src/boxa/"
  if [ -f "$proof/fork-send/$version/module.patch" ]; then
    (cd "$web/src/boxa" && patch -p1 --fuzz=0 <"$proof/fork-send/$version/module.patch")
  fi
}
install_context() {
  mkdir -p "$web/src/boxa"
  cp -r "$proof/fork-context/0.1.16/module/threadContext" "$web/src/boxa/"
  if [ -f "$proof/fork-context/$version/module.patch" ]; then
    (cd "$web/src/boxa" && patch -p1 --fuzz=0 <"$proof/fork-context/$version/module.patch")
  fi
}
apply() { cd "$src" && git apply --verbose "$proof/$1/$version/integration.patch"; }

case $step in
  snapshot)
    cd "$src"
    [ -d .git ] || { git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm stock; }
    test -z "$(git status --porcelain)"
    ;;
  warm)
    # In a fresh checkout Vite finds the app's dependencies layer by layer and reloads the page
    # each time, which breaks the test on screen. T3's own test runs until nothing new turns up.
    for _ in 1 2 3 4 5; do
      code=0
      vitest src/components/ChatView.previewAttach >/w/warm.log 2>&1 || code=$?
      cat /w/warm.log
      if [ "$code" -eq 0 ] && ! grep -q "optimized dependencies changed" /w/warm.log; then exit 0; fi
    done
    echo "Vite still finds new dependencies" >&2
    exit 1
    ;;
  stock-types) types ;;
  stock-check) check "${send_touched[@]}" ;;
  stock-t3-tests) vitest "${t3_tests[@]}" ;;
  stock-build) build ;;
  stock-native)
    # The native test and its fixture import only T3 code, so they run on the stock tree too.
    install_send
    find "$web/src/boxa/send" -mindepth 1 -maxdepth 1 ! -name testing -exec rm -r {} +
    code=0
    vitest src/boxa/send/testing/native || code=$?
    rm -r "$web/src/boxa"
    exit "$code"
    ;;
  frozen)
    # What the untouched 0.1.16 patch does on this release when applied strictly.
    cd "$src"
    git apply --check --verbose "$proof/fork-send/0.1.16/integration.patch"
    ;;
  three-way)
    # The same patch merged against the stock 0.1.16 files it was made from, in its own tree.
    cd "$src"
    git worktree add -q --detach /w/merge HEAD
    cd /w/merge
    for file in "${send_touched[@]}"; do git hash-object -w "/w/base/$file"; done
    code=0
    git apply --3way --verbose "$proof/fork-send/0.1.16/integration.patch" || code=$?
    git diff
    cd "$src"
    git worktree remove --force /w/merge
    exit "$code"
    ;;
  extend) install_send && apply fork-send ;;
  types) types ;;
  check) check apps/web/src/boxa "${send_touched[@]}" ;;
  module-tests) vitest src/boxa/send ;;
  t3-tests) vitest "${t3_tests[@]}" ;;
  build) build ;;
  restore)
    # Leaves the stock source behind, byte for byte.
    cd "$src"
    git apply -R "$proof/fork-send/$version/integration.patch"
    rm -r "$web/src/boxa"
    test -z "$(git status --porcelain)"
    ;;
  together)
    # Order: the context patch of issue 10 first, then the send patch, both strictly.
    install_context && install_send
    cp "$proof/fork-send/together.browser.test.tsx" "$web/src/boxa/"
    if [ -f "$proof/fork-send/$version/together.patch" ]; then
      (cd "$web/src/boxa" && patch -p1 --fuzz=0 <"$proof/fork-send/$version/together.patch")
    fi
    apply fork-context && apply fork-send
    cd "$src" && git diff --numstat
    ;;
  together-types) types ;;
  together-check) check apps/web/src/boxa "${send_touched[@]}" "${context_touched[@]:1}" ;;
  together-send-tests) vitest src/boxa/together src/boxa/send ;;
  together-context-tests) vitest src/boxa/threadContext "${context_tests[@]}" ;;
  together-build) build ;;
  *) echo "Unknown step $step" >&2; exit 2 ;;
esac
