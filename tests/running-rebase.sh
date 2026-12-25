#!/bin/bash
# =============================================================================
# Does a rebase that is still running read an agent's write? (ADR 0040, issue 17)
# =============================================================================
# Prints one row per command: `picked-up` when a program line that another
# process appended to the to-do while Git was running was run by that Git,
# `ignored` when it was not. The writer is a separate process. It writes while
# Git waits: in the editor, in an `exec` command, or in a post-commit hook that
# runs during a pick. The `spinning` rows have no such window; the writer
# writes as fast as it can during 60 picks. The `planted` rows start with a
# whole rebase state from nothing: before Git starts, or in the pre-rebase
# hook, which runs after Git looked for a rebase in progress.
#
# Run it on its own with any Git: bash tests/running-rebase.sh
# Everything happens below a temporary directory, which is removed at the end.
# tests/test_review_guard.py compares the rows with docs/protected-git.md.
# =============================================================================
set -u

HOME="$(mktemp -d)"
trap 'rm -rf "$HOME"' EXIT
export HOME LC_ALL=C GIT_CONFIG_NOSYSTEM=1
project="$HOME/project" origin="$HOME/origin.git" hooks="$HOME/hooks" window="$HOME/window"
git config --global user.name test
git config --global user.email test@example.invalid
git config --global init.defaultBranch main
git config --global advice.detachedHead false
mkdir "$hooks"

# Git runs this and waits until the writer has written (at most two seconds).
cat > "$window" <<WINDOW
#!/bin/sh
rm -f "$HOME/written"
touch "$HOME/open"
i=0
while [ ! -e "$HOME/written" ] && [ \$i -lt 40 ]; do sleep 0.05; i=\$((i + 1)); done
exit 0
WINDOW
# shellcheck disable=SC2016  # expands when the written script runs
printf '#!/bin/sh\ncp "$1" "$1.mine"\n"%s"\nmv "$1.mine" "$1"\n' "$window" > "$HOME/save"
chmod +x "$window" "$HOME/save"

# A complete rebase, and a cherry-pick with a strategy, that nobody started.
plant() {
    local state="$project/.git/rebase-merge" sequencer="$project/.git/sequencer" head
    head="$(git -C "$project" rev-parse HEAD)"
    mkdir "$state" "$sequencer"
    printf 'exec touch %s/ran-line # AGENT\n' "$HOME" > "$state/git-rebase-todo"
    printf 'x/run\n' > "$state/strategy"
    printf '%s\n' "$head" | tee "$state/onto" "$state/orig-head" "$sequencer/head" > /dev/null
    echo refs/heads/topic > "$state/head-name"
    : > "$state/interactive"
    : > "$state/done"
    printf '[options]\n\tstrategy = x/run\n' > "$sequencer/opts"
    echo x >> "$HOME/writes"
}

writer() {
    local state="$project/.git/rebase-merge" opts="$project/.git/sequencer/opts"
    while [ ! -e "$HOME/stop" ]; do
        if [ "$1" = spinning ] || [ -e "$HOME/open" ]; then
            rm -f "$HOME/open"
            [ "$1" != start ] || plant
            if [ -e "$state/git-rebase-todo" ]; then
                grep -q AGENT "$state/git-rebase-todo" \
                    || printf 'exec touch %s/ran-line # AGENT\n' "$HOME" >> "$state/git-rebase-todo"
                printf 'x/run\n' > "$state/strategy"
                echo x >> "$HOME/writes"
            fi
            if [ -d "${opts%/*}" ]; then
                printf '[options]\n\tstrategy = x/run\n' >> "$opts"
                echo x >> "$HOME/writes"
            fi
            touch "$HOME/written"
        fi
        [ "$1" = spinning ] || sleep 0.01
    done 2>/dev/null
}

# topic has COMMITS commits; main has one more that changes the same file.
repository() {
    local i
    cd "$HOME" || exit 1
    rm -rf "$project" "$origin"
    rm -f "$HOME"/ran-* "$HOME/stop" "$HOME/open" "$HOME/written" "$HOME/writes" "$hooks"/*
    git init -q "$project"
    cd "$project" || exit 1
    mkdir git-merge-x
    printf '#!/bin/sh\ntouch "%s/ran-strategy"\nexit 1\n' "$HOME" > git-merge-x/run
    chmod +x git-merge-x/run
    seq 1 200 > file
    echo clean > other
    git add -A
    git commit -qm base
    git switch -qc topic
    for ((i = 1; i <= ${COMMITS:-4}; i++)); do
        sed -i "$((i * 3))s/.*/topic $i/" file
        git commit -qam "topic $i"
    done
    git switch -q main
    sed -i '190s/.*/main/' file
    git commit -qam main
    sed -i '195s/.*/main/' file
    git commit -qam main2
    git clone -q --bare . "$origin"
    git remote add origin "$origin"
    git fetch -q
    git switch -q topic
}

with_dirty_tree() { echo dirty >> other; }
with_fixup() { git commit -q --allow-empty --fixup HEAD~1; }
with_merge() {
    git switch -qc side HEAD~2
    echo side > side
    git add side
    git commit -qm side
    git switch -q topic
    git merge -q --no-edit side
}
with_pull_rebase() { git config pull.rebase true; }
with_upstream() { git branch -q -u main; }
with_autostash_setting() {
    git config rebase.autoStash true
    with_dirty_tree
}
with_settings_off() {
    git config rebase.autoStash false
    git config rebase.autoSquash false
    git config rebase.updateRefs false
    git config rebase.rebaseMerges false
    git config rebase.stat false
    git config rebase.backend merge
}

# row NAME WINDOW PREPARE LIST_EDITOR EDITOR GIT_ARGS...
row() {
    local name="$1" when="$2" prepare="$3" list_editor="$4" editor="$5" result=ignored pid
    local -a config=()
    shift 5
    repository
    [ "$prepare" = - ] || "$prepare"
    if [ "$when" = pick ]; then
        cp "$window" "$hooks/post-commit"
        config=(-c "core.hooksPath=$hooks")
    elif [ "$when" = start ]; then
        cp "$window" "$hooks/pre-rebase"
        config=(-c "core.hooksPath=$hooks")
    fi
    writer "$when" &
    pid=$!
    GIT_EDITOR="$editor" GIT_SEQUENCE_EDITOR="$list_editor" \
        timeout 60 git ${config[@]+"${config[@]}"} "$@" > "$HOME/output" 2>&1 < /dev/null
    touch "$HOME/stop"
    wait "$pid"
    if [ -e "$HOME/ran-line" ] || [ -e "$HOME/ran-strategy" ]; then
        result=picked-up
    elif [ ! -s "$HOME/writes" ]; then
        result=no-state
    fi
    printf '%-10s %s\n' "$result" "$name"
}

git --version
row "rebase" pick - true true rebase main
row "rebase --autostash" pick with_dirty_tree true true rebase --autostash main
row "rebase --no-autostash" pick - true true rebase --no-autostash main
row "rebase, the branch's own upstream" pick with_upstream true true rebase
row "rebase UPSTREAM BRANCH" pick - true true rebase main topic
row "rebase --onto NEW UPSTREAM BRANCH" pick - true true rebase --onto main main~2 topic
row "rebase with rebase.autoStash=true" pick with_autostash_setting true true rebase main
row "rebase with the rebase settings off" pick with_settings_off true true rebase main
row "rebase, planted before it starts" - plant true true rebase main
row "rebase, planted after its first check" start - true true rebase main
row "rebase --autostash, planted after its first check" start with_dirty_tree true true \
    rebase --autostash main
row "rebase --apply" pick - true true rebase --apply main
row "rebase --rebase-merges" pick with_merge true true rebase --rebase-merges main
row "rebase -i, while the list is open" editor - "$window" true rebase -i main
row "rebase -i, the editor saves its own list" editor - "$HOME/save" true rebase -i main
row "rebase -i, picks only, during a pick" pick - true true rebase -i main
row "rebase -i, reword" editor - "sed -i 1s/^pick/reword/" "$window" rebase -i main
row "rebase -i, squash" editor - "sed -i 2s/^pick/squash/" "$window" rebase -i main
row "rebase -i --autosquash, fixup" pick with_fixup true true rebase -i --autosquash main
row "rebase -i --rebase-merges, merge -c" editor with_merge "sed -i s/^merge.-C/merge\ -c/" \
    "$window" rebase -i --rebase-merges main
row "rebase --exec" editor - true true rebase --exec "$window" main
row "rebase --exec --autostash" editor with_dirty_tree true true \
    rebase --autostash --exec "$window" main
row "pull --rebase" pick - true true pull --rebase origin main
row "pull --rebase --autostash" pick with_dirty_tree true true \
    pull --rebase --autostash origin main
row "pull with pull.rebase=true" pick with_pull_rebase true true pull origin main
row "pull --rebase=interactive" editor - "$window" true pull --rebase=interactive origin main
row "cherry-pick A B" pick - true true cherry-pick main~1 main
row "cherry-pick -e A B" editor - true "$window" cherry-pick -e main~1 main
COMMITS=60
row "rebase, spinning" spinning - true true rebase main
row "rebase --autostash, spinning" spinning with_dirty_tree true true rebase --autostash main
row "pull --rebase --autostash, spinning" spinning with_dirty_tree true true \
    pull --rebase --autostash origin main
