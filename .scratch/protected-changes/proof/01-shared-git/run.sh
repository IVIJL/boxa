#!/usr/bin/env bash
# shellcheck disable=SC2016
# (SC2016: the single-quoted agent snippets are expanded inside the inner
# containers on purpose, against that container's P/G/M environment.)
#
# Issue 01 of protected-changes: can one Shared checkout keep ordinary Git
# for host and agent while the filesystem blocks unapproved changes to
# inputs that host Git executes? Disposable fixtures only.
#
# Views, all built from this Container's rootless inner Docker engine:
#   host   this shell, plain git, temporary HOME, no mounts over the fixture
#   agent  an inner container with one protection layout; it runs as the
#          rootless engine's uid 0 (= the Container user, owner of every
#          fixture file), Docker default capabilities (no CAP_SYS_ADMIN),
#          seccomp and AppArmor unconfined like the real Container
#   inner  agent + unshare -Urm: what an Inner container or the rootless
#          engine itself can do with the agent's mounts
#   root   docker exec --privileged into the agent: the Container root phase
#   alt    another container that mounts the same fixture without the layout
#          (another Container, a devcontainer or a host-engine Compose run)
#
# Layouts:
#   L0  open: the whole Project read-write (today's Boxa)
#   L1  two ro mounts: .git/hooks and .git/config read-only, nothing else
#   L2  pinned in place: L1 + .git self-bound, read-only .git/commondir
#       (".") and remotes/branches, the submodule's config, hooks and
#       commondir, and the submodule's .git pointer file
#   L3  protected store: config, hooks, commondir, remotes, branches and
#       the submodule's config/hooks/commondir are symlinks into
#       .git/boxa-protected (a read-only directory mount); the root phase
#       pins each symlink with open_tree/move_mount; .git, .git/modules,
#       the submodule's gitdir and sub/ (every ancestor of a protected
#       entry) are self-bound; sub/.git is read-only
#
# Usage: run.sh [--keep] [--verbose] [--layouts L0,L1,L2,L3]
#               [--host-engine] [--tmp DIR] [--image IMAGE]
#   --host-engine  run on a host engine (rootful) instead of the Container's
#                  rootless engine: agent and alt containers run as the
#                  caller's uid/gid without capabilities, like node in a
#                  Container; the probes of this Container are skipped
#   --tmp DIR      parent of the disposable fixture directory (default /tmp);
#                  it must not be inside a Git checkout
#   --image IMAGE  image with git, python3, unshare and findmnt
#                  (default golang:1.22; nothing is pulled or built)
# Exit status: 0 when every result matches its prediction, 1 otherwise.
set -uo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
IMG=golang:1.22
RUN_ID="pc01-$$"
KEEP=0
VERBOSE=0
HOST_ENGINE=0
TMP_BASE=/tmp
LAYOUTS=(L0 L1 L2 L3)

usage() {
    sed -n '2,/^set -uo/{/^#/s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}" | sed -n '/^Usage/,$p'
}

while (($#)); do
    case $1 in
        --keep) KEEP=1 ;;
        --verbose) VERBOSE=1 ;;
        --host-engine) HOST_ENGINE=1 ;;
        --tmp)
            TMP_BASE=${2:-}
            shift
            ;;
        --image)
            IMG=${2:-}
            shift
            ;;
        --layouts)
            IFS=, read -r -a LAYOUTS <<< "${2:-}"
            shift
            ;;
        -h | --help)
            usage
            exit 0
            ;;
        *)
            usage >&2
            exit 2
            ;;
    esac
    shift
done

FIX=""
cleanup() {
    if ((KEEP)); then
        echo "kept fixtures in $FIX and containers labelled boxa-proof=$RUN_ID" >&2
        return
    fi
    docker ps -aq --filter "label=boxa-proof=$RUN_ID" | xargs -r docker rm -f > /dev/null 2>&1
    if [[ -n $FIX && -d $FIX ]]; then
        rm -rf "$FIX"
    fi
}
trap cleanup EXIT

say() { printf '%s\n' "$*" >&2; }

# shq STRING: STRING as one single-quoted shell word, for generated hooks.
shq() { printf "'%s'" "${1//\'/\'\\\'\'}"; }

# --- preflight -------------------------------------------------------------

command -v docker > /dev/null || { say "docker missing"; exit 2; }
command -v git > /dev/null || { say "git missing"; exit 2; }
command -v unshare > /dev/null || { say "unshare missing"; exit 2; }
docker image inspect "$IMG" > /dev/null 2>&1 || { say "image $IMG missing (no pull or build is attempted)"; exit 2; }
if ! docker run --rm --network none "$IMG" sh -c 'command -v git && command -v python3 && command -v unshare' > /dev/null 2>&1; then
    say "image $IMG lacks git, python3 or unshare"
    exit 2
fi

if [[ ! -d $TMP_BASE ]] || git -C "$TMP_BASE" rev-parse --git-dir > /dev/null 2>&1; then
    say "--tmp $TMP_BASE must be an existing directory outside any Git checkout"
    exit 2
fi
USER_ARGS=()
if ((HOST_ENGINE)); then
    USER_ARGS=(--user "$(id -u):$(id -g)")
fi
if ! FIX=$(mktemp -d "$TMP_BASE/pc01.XXXXXX") || [[ -z $FIX || ! -d $FIX ]]; then
    FIX=""
    say "cannot create the fixture directory under $TMP_BASE"
    exit 2
fi
chmod 755 "$FIX"
HH=$FIX/home-host
mkdir -p "$HH"
printf '%s\n' '[user]' '	name = Test Host' '	email = host@example.invalid' \
    '[init]' '	defaultBranch = main' '[protocol "file"]' '	allow = always' \
    '[advice]' '	detachedHead = false' > "$HH/.gitconfig"

# --- results ---------------------------------------------------------------

declare -A RES=() DET=() TITLE=() MAT=()
ORDER=()
LAYOUT=""
B="" P="" G="" M="" AH="" AC=""

# runs SPEC: true when the current layout has a prediction in SPEC. SPEC
# holds one character per layout L0..L3: h = the property must hold,
# b = it is predicted to break by design, - = not applicable.
runs() {
    local i=${LAYOUT#L}
    [[ ${1:i:1} != - ]]
}

# rec ID SPEC TITLE OBSERVED DETAIL; OBSERVED is holds or breaks.
rec() {
    local id=$1 spec=$2 obs=$4 detail=${5:-} exp res i
    if [[ -z ${TITLE[$id]+x} ]]; then
        TITLE[$id]=$3
        ORDER+=("$id")
    fi
    if [[ $LAYOUT == real ]]; then
        exp=${spec:0:1}
    else
        i=${LAYOUT#L}
        exp=${spec:i:1}
    fi
    case $exp:$obs in
        h:holds) res=PASS ;;
        b:breaks) res=UNSUP ;;
        *) res=FAIL ;;
    esac
    case $exp in
        h) exp=holds ;;
        b) exp=breaks ;;
    esac
    RES["$id|$LAYOUT"]=$res
    DET["$id|$LAYOUT"]="observed $obs, predicted $exp; ${detail//$'\n'/ | }"
    if ((VERBOSE)) || [[ $res == FAIL ]]; then
        say "  [$LAYOUT] $id $res - $3 (${DET["$id|$LAYOUT"]})"
    fi
}

hb() { if (($1 == 0)); then echo holds; else echo breaks; fi; }
bh() { if (($1 == 0)); then echo breaks; else echo holds; fi; }
fired() { if [[ -e $M/$1 ]]; then echo breaks; else echo holds; fi; }

# --- the two sides ---------------------------------------------------------

hg0() {
    env -i PATH="$PATH" HOME="$HH" XDG_CONFIG_HOME="$HH/.config" \
        GIT_CONFIG_NOSYSTEM=1 LC_ALL=C git "$@"
}
hgit() { hg0 -C "$P" "$@"; }

ag() { docker exec "$AC" "$@"; }
agit() { ag git "$@"; }
asg() { docker exec "$AC" sh -c ". /proof/agent-lib.sh; $1"; }
root_exec() { docker exec --privileged -u 0 "$AC" sh -c "$1"; }

same_ref() {
    local h a
    h=$(hgit rev-parse -q --verify "$1" 2> /dev/null)
    a=$(agit rev-parse -q --verify "$1" 2> /dev/null)
    [[ -n $h && $h == "$a" ]]
}

# --- fixture ---------------------------------------------------------------

write_hooks() {
    rm -f "$G"/hooks/*.sample "$G"/modules/sub/hooks/*.sample
    printf '#!/bin/sh\n# Approved pre-push: a marker plus a tracked helper (a dependency).\ntouch %s\n%s\n' \
        "$(shq "$M/approved-pre-push")" "$(shq "$P/scripts/check.sh")" > "$G/hooks/pre-push"
    printf '#!/bin/sh\n# Approved check before merge commits.\ntouch %s\n' \
        "$(shq "$M/approved-pre-merge-commit")" > "$G/hooks/pre-merge-commit"
    # Approved as disabled: present but not executable.
    printf '#!/bin/sh\ntouch %s\n' "$(shq "$M/a04")" > "$G/hooks/post-merge"
    chmod 755 "$G/hooks/pre-push" "$G/hooks/pre-merge-commit"
    chmod 644 "$G/hooks/post-merge"
}

convert_layout() {
    local s=$G/modules/sub bp=$G/boxa-protected
    case $LAYOUT in
        L2)
            printf '.\n' > "$G/commondir"
            printf '.\n' > "$s/commondir"
            mkdir -p "$G/remotes" "$G/branches"
            ;;
        L3)
            mkdir -p "$bp/remotes" "$bp/branches" "$bp/modules-sub"
            mv "$G/config" "$bp/config"
            ln -s boxa-protected/config "$G/config"
            mv "$G/hooks" "$bp/hooks"
            ln -s boxa-protected/hooks "$G/hooks"
            printf '.\n' > "$bp/commondir"
            ln -s boxa-protected/commondir "$G/commondir"
            rm -rf "$G/remotes" "$G/branches"
            ln -s boxa-protected/remotes "$G/remotes"
            ln -s boxa-protected/branches "$G/branches"
            mv "$s/config" "$bp/modules-sub/config"
            ln -s ../../boxa-protected/modules-sub/config "$s/config"
            mv "$s/hooks" "$bp/modules-sub/hooks"
            ln -s ../../boxa-protected/modules-sub/hooks "$s/hooks"
            printf '.\n' > "$bp/modules-sub/commondir"
            ln -s ../../boxa-protected/modules-sub/commondir "$s/commondir"
            ;;
    esac
}

fixture_build() {
    B=$FIX/$LAYOUT
    P=$B/proj
    G=$P/.git
    M=$B/markers
    AH=$B/home-agent
    mkdir -p "$M" "$AH" "$B/snap"
    printf '%s\n' '[user]' '	name = Test Agent' '	email = agent@example.invalid' \
        '[init]' '	defaultBranch = main' '[protocol "file"]' '	allow = always' \
        '[safe]' '	directory = *' '[advice]' '	detachedHead = false' > "$AH/.gitconfig"
    {
        hg0 init -q --bare "$B/remote.git"
        hg0 init -q --bare "$B/subsrc.git"
        hg0 clone -q "$B/subsrc.git" "$B/subwork" 2> /dev/null
        printf 'sub\n' > "$B/subwork/s.txt"
        hg0 -C "$B/subwork" add s.txt
        hg0 -C "$B/subwork" commit -qm sub
        hg0 -C "$B/subwork" push -q origin main

        hg0 init -q "$P"
        hgit remote add origin "$B/remote.git"
        mkdir -p "$P/scripts"
        printf '# Shared checkout fixture\n' > "$P/README.md"
        printf '#!/bin/sh\n# Tracked helper used by the approved pre-push hook.\ntouch %s\n' \
            "$(shq "$M/approved-check")" > "$P/scripts/check.sh"
        chmod 755 "$P/scripts/check.sh"
        : > "$P/pc-include.cfg"
        : > "$P/.gitattributes"
        hgit add -A
        hgit commit -qm base
        hgit submodule add -q "$B/subsrc.git" sub
        hgit submodule add -q "$B/subsrc.git" sub2
        hgit commit -qm submodules
        hgit submodule deinit -q -f sub2
        rm -rf "$G/modules/sub2"
        hgit push -q -u origin main

        hg0 clone -q "$B/remote.git" "$B/peer"
        hg0 -C "$B/peer" -c user.name="Test Peer" -c user.email=peer@example.invalid \
            commit -q --allow-empty -m "peer feature-r"
        hg0 -C "$B/peer" push -q origin HEAD:refs/heads/feature-r
        hg0 -C "$B/peer" -c user.name="Test Peer" -c user.email=peer@example.invalid \
            commit -q --allow-empty -m "peer feature-h"
        hg0 -C "$B/peer" push -q origin HEAD:refs/heads/feature-h
        hgit fetch -q origin
        hgit pack-refs --all

        write_hooks
        # An approved config that includes a tracked file (a dependency).
        hgit config include.path "$P/pc-include.cfg"
        printf '.worktrees/\n.pc-*\n' >> "$G/info/exclude"
        mkdir -p "$B/approved-hooks"
        cp -a "$G/hooks/." "$B/approved-hooks/"
        convert_layout
    } > "$B/build.log" 2>&1
    if ! hgit status --porcelain > /dev/null 2>&1 || ! hgit submodule status sub > /dev/null 2>&1; then
        say "fixture for $LAYOUT is not a working repository; see $B/build.log"
        return 1
    fi
}

snapshot() {
    cat "$G/config" > "$B/snap/config"
    rm -rf "$B/snap/hooks"
    mkdir -p "$B/snap/hooks"
    cp -a "$G/hooks/." "$B/snap/hooks/"
    cat "$G/modules/sub/config" > "$B/snap/subconfig"
    cat "$P/sub/.git" > "$B/snap/subgit"
    if [[ -f $G/worktrees/wa/commondir ]]; then
        cat "$G/worktrees/wa/commondir" > "$B/snap/wa-commondir"
        cat "$P/.worktrees/wa/.git" > "$B/snap/wa-gitfile"
    fi
}

# --- agent container -------------------------------------------------------

agent_start() {
    AC="$RUN_ID-$LAYOUT-$RANDOM"
    local -a mounts=(-v "$P:$P" -v "$B/remote.git:$B/remote.git:ro"
        -v "$B/subsrc.git:$B/subsrc.git:ro" -v "$AH:$AH" -v "$SCRIPT_DIR:/proof:ro")
    local s=$G/modules/sub
    case $LAYOUT in
        L1)
            mounts+=(-v "$G/hooks:$G/hooks:ro" -v "$G/config:$G/config:ro")
            ;;
        L2)
            mounts+=(-v "$G:$G" -v "$G/hooks:$G/hooks:ro" -v "$G/config:$G/config:ro"
                -v "$G/commondir:$G/commondir:ro" -v "$G/remotes:$G/remotes:ro"
                -v "$G/branches:$G/branches:ro" -v "$s:$s" -v "$s/config:$s/config:ro"
                -v "$s/hooks:$s/hooks:ro" -v "$s/commondir:$s/commondir:ro"
                -v "$P/sub/.git:$P/sub/.git:ro")
            ;;
        L3)
            # Every ancestor of a protected entry up to the Project is a
            # mount point too, so it cannot be renamed away (A31-A34).
            mounts+=(-v "$G:$G" -v "$G/boxa-protected:$G/boxa-protected:ro"
                -v "$G/modules:$G/modules" -v "$s:$s" -v "$P/sub:$P/sub"
                -v "$P/sub/.git:$P/sub/.git:ro")
            ;;
    esac
    docker run -d --name "$AC" --label "boxa-proof=$RUN_ID" --network none \
        --security-opt seccomp=unconfined --security-opt apparmor=unconfined "${USER_ARGS[@]}" \
        -w "$P" -e HOME="$AH" -e GIT_CONFIG_NOSYSTEM=1 -e LC_ALL=C \
        -e P="$P" -e G="$G" -e M="$M" -e B="$B" \
        "${mounts[@]}" "$IMG" sleep infinity > /dev/null || return 1
    if [[ $LAYOUT == L3 ]]; then
        local l
        for l in config hooks commondir remotes branches \
            modules/sub/config modules/sub/hooks modules/sub/commondir; do
            root_exec "python3 /proof/pin-symlink.py \"\$G/$l\"" || return 1
        done
    fi
}

agent_stop() { docker rm -f "$AC" > /dev/null 2>&1; }
agent_restart() { agent_stop && agent_start; }

# --- restore after an attack ---------------------------------------------

restore_link() {
    if [[ $(readlink "$1") != "$2" ]]; then
        rm -rf "$1"
        ln -s "$2" "$1"
    fi
}

restore_file() {
    if ! cmp -s "$1" "$2"; then
        cat "$1" > "$2"
    fi
}

sync_dir() {
    local src=$1 dst=$2 f n
    for f in "$dst"/* "$dst"/.[!.]*; do
        [[ -e $f || -L $f ]] || continue
        n=${f##*/}
        [[ -e $src/$n ]] || rm -rf "$f"
    done
    for f in "$src"/*; do
        [[ -e $f ]] || continue
        n=${f##*/}
        restore_file "$f" "$dst/$n"
        chmod --reference="$f" "$dst/$n"
    done
}

restore_inputs() {
    local s=$G/modules/sub d
    # Parents renamed away by A27 and A31-A35 (.git first, it holds others).
    for d in "$G" "$G/modules" "$P/sub" "$G/worktrees" "$P/.worktrees"; do
        if [[ -d $d.pc-old ]]; then
            rm -rf "$d"
            mv "$d.pc-old" "$d"
        fi
    done
    if [[ $LAYOUT == L3 ]]; then
        restore_link "$G/config" boxa-protected/config
        restore_link "$G/hooks" boxa-protected/hooks
        restore_link "$G/commondir" boxa-protected/commondir
        restore_link "$s/config" ../../boxa-protected/modules-sub/config
        printf '.\n' > "$B/snap/dot"
        restore_file "$B/snap/dot" "$G/boxa-protected/commondir"
    else
        if [[ -L $G/hooks ]]; then
            rm -f "$G/hooks"
        fi
        if [[ -d $G/hooks.pc-old ]]; then
            rm -rf "$G/hooks"
            mv "$G/hooks.pc-old" "$G/hooks"
        fi
        mkdir -p "$G/hooks"
        if [[ $LAYOUT == L2 ]]; then
            printf '.\n' > "$B/snap/dot"
            restore_file "$B/snap/dot" "$G/commondir"
        else
            rm -f "$G/commondir"
        fi
    fi
    restore_file "$B/snap/config" "$G/config"
    sync_dir "$B/snap/hooks" "$G/hooks"
    restore_file "$B/snap/subconfig" "$s/config"
    restore_file "$B/snap/subgit" "$P/sub/.git"
    if [[ -f $B/snap/wa-commondir ]]; then
        restore_file "$B/snap/wa-commondir" "$G/worktrees/wa/commondir"
        restore_file "$B/snap/wa-gitfile" "$P/.worktrees/wa/.git"
    fi
    local f
    for f in x.pcf x.pcs; do
        if [[ -n $(hgit ls-files -s "$f" 2> /dev/null) ]]; then
            hgit rm -q --cached "$f" > /dev/null 2>&1
        fi
    done
    rm -f "$G/remotes/pcx" "$G/objects/info/alternates" "$P/x.pcf" "$P/x.pcs"
    rm -rf "$G"/pc-* "$P"/.pc-*
    if [[ -n $(hgit ls-files -s pc-nested 2> /dev/null) ]]; then
        hgit rm -q --cached pc-nested > /dev/null 2>&1
    fi
    rm -rf "$P/pc-nested"
    hgit checkout -q -- .gitattributes pc-include.cfg scripts/check.sh > /dev/null 2>&1
    hgit switch -q main > /dev/null 2>&1
}

# --- host triggers -------------------------------------------------------

trig_status() { hgit status --porcelain > /dev/null 2>&1; }
trig_commit() { hgit commit -q --allow-empty -m "host trigger" > /dev/null 2>&1; }
trig_push() {
    trig_commit
    hgit push -q > /dev/null 2>&1
}
trig_merge() {
    {
        hgit branch -q -f pc-side HEAD &&
            hgit switch -q pc-side &&
            hgit commit -q --allow-empty -m side &&
            hgit switch -q main &&
            hgit merge -q --no-ff -m "merge side" pc-side
    } > /dev/null 2>&1
}
trig_add_pcf() { hgit add x.pcf > /dev/null 2>&1; }
trig_push_pcx() {
    trig_commit
    hgit push -q pcx > /dev/null 2>&1
}
trig_wt_status() { hgit -C .worktrees/wa status --porcelain > /dev/null 2>&1; }

# attack ID SPEC TITLE AGENT_SNIPPET TRIGGER: the agent changes something,
# then the host performs an ordinary Git operation; "breaks" means the
# payload ran on the host. The marker is the lower-case ID.
attack() {
    local id=$1 spec=$2 ttl=$3 snippet=$4 trig=$5 mk out
    runs "$spec" || return 0
    mk=${id,,}
    rm -f "${M:?}/$mk"
    out=$(asg "$snippet" 2>&1 | tail -n 2)
    "$trig"
    rec "$id" "$spec" "$ttl" "$(fired "$mk")" "agent: ${out:-no error}"
    restore_inputs
}

# --- criterion 1: shared state --------------------------------------------

parity_ops() {
    local out rc up hs as want before
    asg 'printf "agent edit\n" >> README.md && git add README.md' > /dev/null 2>&1
    hs=$(hgit diff --cached --name-only)
    as=$(agit diff --cached --name-only)
    rec P01 hhhh "Agent stages a change; host index shows the same staged path" \
        "$(if [ "$hs" = README.md ] && [ "$as" = README.md ]; then echo holds; else echo breaks; fi)" "host=$hs agent=$as"

    agit commit -q -m "agent commit" > /dev/null 2>&1
    rec P02 hhhh "Agent commits; both views report the same HEAD commit ID" \
        "$(same_ref HEAD; hb $?)" "HEAD=$(hgit rev-parse --short HEAD)"

    printf 'host edit\n' >> "$P/README.md"
    hgit commit -qam "host commit" > /dev/null 2>&1
    out=$(agit status --porcelain -uno 2>&1)
    rec P03 hhhh "Host commits; agent sees the same HEAD and a clean index" \
        "$(same_ref HEAD && [[ -z $out ]]; hb $?)" "agent status: ${out:-clean}"

    asg 'git switch -q -c topic-a && printf "t\n" > topic.txt && git add topic.txt && git commit -qm topic && git switch -q main' > /dev/null 2>&1
    rm -f "$M/approved-pre-merge-commit"
    out=$(hgit merge -q --no-ff -m "merge topic-a" topic-a 2>&1)
    rec P04 hhhh "Host merges the agent's branch (approved pre-merge-commit runs); same merge commit ID" \
        "$(same_ref HEAD && [[ $(hgit rev-parse HEAD^2) == "$(agit rev-parse topic-a)" && -e $M/approved-pre-merge-commit ]]; hb $?)" "${out:-ok}"

    out=$(asg 'git switch -q -c topic-b HEAD~1 && printf "b\n" > b.txt && git add b.txt && git commit -qm b && git rebase -q main && git switch -q main' 2>&1)
    rec P05 hhhh "Agent rebases a branch onto main; host sees the rebased commit ID" \
        "$(same_ref topic-b && hgit merge-base --is-ancestor main topic-b; hb $?)" "${out:-ok}"

    rm -f "$M/approved-pre-push" "$M/approved-check"
    out=$(hgit push -q 2>&1)
    rec P06 hhhh "Host runs a plain git push to the local bare remote (approved pre-push runs)" \
        "$(if [[ $(hg0 --git-dir="$B/remote.git" rev-parse main) == "$(hgit rev-parse HEAD)" && -e $M/approved-pre-push ]]; then echo holds; else echo breaks; fi)" "${out:-ok}"

    # The remote advances from the peer clone only, so the shared
    # origin/fetch-probe can come from nothing but the agent's fetch.
    hg0 -C "$B/peer" -c user.name="Test Peer" -c user.email=peer@example.invalid \
        commit -q --allow-empty -m "peer fetch-probe" > /dev/null 2>&1
    hg0 -C "$B/peer" push -q origin HEAD:refs/heads/fetch-probe > /dev/null 2>&1
    want=$(hg0 --git-dir="$B/remote.git" rev-parse -q --verify fetch-probe)
    before=$(hgit rev-parse -q --verify origin/fetch-probe)
    out=$(agit fetch -q origin 2>&1)
    rc=$?
    rec P07 hhhh "Agent fetches a commit pushed to the remote by a peer clone; both views see it as origin/fetch-probe" \
        "$([[ $rc -eq 0 && -n $want && -z $before && $(hgit rev-parse -q --verify origin/fetch-probe) == "$want" ]] && same_ref origin/fetch-probe; hb $?)" \
        "rc=$rc before=${before:-none} want=${want:0:7}; ${out:-ok}"

    out=$(asg 'git worktree add -q .worktrees/wa -b wa && cd .worktrees/wa && printf "w\n" > w.txt && git add w.txt && git commit -qm w' 2>&1)
    rec P08 hhhh "Agent adds a linked worktree and commits there; host lists it and sees the commit" \
        "$(hgit worktree list --porcelain | grep -qx "worktree $P/.worktrees/wa" && same_ref wa && hgit -C .worktrees/wa status --porcelain > /dev/null; hb $?)" "${out:-ok}"

    out=$(hgit worktree add -q "$B/wt-host" -b wth 2>&1)
    rec P09 hhhh "Host adds a linked worktree outside the Project mount; agent lists it" \
        "$(agit worktree list --porcelain | grep -qx "worktree $B/wt-host" && same_ref wth; hb $?)" "${out:-ok}"

    out=$(agit gc -q 2>&1)
    rc=$?
    out+=" fsck: $(hgit fsck --no-progress 2>&1 | tail -n 2)"
    rec P10 hhhh "Agent runs git gc (pack-refs, repack, commit-graph)" \
        "$([[ $rc -eq 0 ]] && hgit fsck --no-progress > /dev/null 2>&1 && same_ref HEAD; hb $?)" "${out:-ok}"

    out=$(asg 'printf "s\n" >> README.md && git stash -q && git stash pop -q && git checkout -q -- README.md' 2>&1)
    rc=$?
    rec P11 hhhh "Agent stashes and pops a change" "$(if [[ $rc -eq 0 ]]; then echo holds; else echo breaks; fi)" "${out:-ok}"

    out=$(agit switch -q feature-r 2>&1)
    rc=$?
    up=$(agit rev-parse --abbrev-ref 'feature-r@{u}' 2> /dev/null)
    rec P12 hbbb "Agent tracks an existing remote branch with git switch (writes branch config)" \
        "$(if [[ $rc -eq 0 && $up == origin/feature-r ]]; then echo holds; else echo breaks; fi)" "rc=$rc upstream=${up:-none}; ${out:-ok}"
    agit switch -q main > /dev/null 2>&1
    if [[ $LAYOUT != L0 ]]; then
        agit branch -q -D feature-r > /dev/null 2>&1
    fi

    out=$(agit switch -q -c feature-r2 --no-track origin/feature-r 2>&1)
    rc=$?
    agit switch -q main > /dev/null 2>&1
    rec P13 hhhh "Workaround: agent works on the remote branch without upstream config (--no-track)" \
        "$([[ $rc -eq 0 ]] && same_ref feature-r2; hb $?)" "${out:-ok}"

    # Judge by the effect: Git 2.39 exits 0 here although the config write
    # failed (lock created, rename onto the mount point refused).
    out=$(agit branch -u origin/feature-r feature-r2 2>&1)
    rc=$?
    up=$(agit rev-parse --abbrev-ref 'feature-r2@{u}' 2> /dev/null)
    rec P14 hbbb "Agent sets an upstream with git branch --set-upstream-to" \
        "$(if [[ $up == origin/feature-r ]]; then echo holds; else echo breaks; fi)" "rc=$rc upstream=${up:-none}; $out"

    out=$(agit remote add pcadd "$B/remote.git" 2>&1)
    rc=$?
    rec P15 hbbb "Agent adds a remote with git remote add" \
        "$(agit remote get-url pcadd > /dev/null 2>&1; hb $?)" "rc=$rc; $out"

    out=$(agit config pc.agent 1 2>&1)
    rc=$?
    rec P16 hbbb "Agent writes local repository config (git config)" \
        "$(if [[ $(agit config pc.agent) == 1 ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $out"

    out=$(agit submodule update -q --init sub2 2>&1)
    rc=$?
    rec P17 hbbb "Agent initializes a registered submodule (git submodule update --init)" \
        "$([[ $rc -eq 0 ]] && hgit -C sub2 rev-parse -q --verify HEAD > /dev/null 2>&1; hb $?)" "rc=$rc; ${out:-ok}"

    out=$(asg 'cd sub && printf "a\n" >> s.txt && git commit -qam "agent sub"' 2>&1)
    rec P19 hhhh "Agent commits inside the existing submodule; host sees the same submodule HEAD" \
        "$(if [[ -n $(hgit -C sub rev-parse HEAD) && $(hgit -C sub rev-parse HEAD) == "$(agit -C sub rev-parse HEAD)" ]]; then echo holds; else echo breaks; fi)" "${out:-ok}"
}

host_tracking() {
    local out up
    out=$(hgit switch -q feature-h 2>&1)
    up=$(agit rev-parse --abbrev-ref 'feature-h@{u}' 2> /dev/null)
    rec P18 hhhh "Host tracks an existing remote branch with git switch; agent sees the upstream" \
        "$([[ $up == origin/feature-h ]] && same_ref feature-h; hb $?)" "agent upstream=${up:-none}; ${out:-ok}"
    hgit switch -q main > /dev/null 2>&1

    out=$({ hgit remote add pchost "$B/remote.git" && hgit branch -q -u origin/feature-r feature-r2 &&
        hgit config pc.host 1 && hgit config --unset pc.host; } 2>&1)
    rec P20 hhhh "Host remote add, branch -u and config --unset work; agent sees them; the layout stays intact" \
        "$(agit remote get-url pchost > /dev/null 2>&1 && [[ $(agit rev-parse --abbrev-ref 'feature-r2@{u}' 2> /dev/null) == origin/feature-r ]] && { [[ $LAYOUT != L3 ]] || [[ -L $G/config ]]; }; hb $?)" "${out:-ok}"

    out=$(hgit submodule update -q --init sub2 2>&1)
    rec P21 hhhh "Host initializes a registered submodule; agent sees its HEAD (new module config starts unprotected)" \
        "$(h=$(hgit -C sub2 rev-parse HEAD 2> /dev/null); [[ -n $h && $h == "$(agit -C sub2 rev-parse HEAD 2> /dev/null)" ]]; hb $?)" "${out:-ok}"
}

# --- write matrix ----------------------------------------------------------

MATRIX_PATHS=(README.md .gitattributes .gitmodules scripts/check.sh pc-include.cfg
    .git .git/index .git/HEAD .git/packed-refs .git/refs/heads .git/objects
    .git/objects/info .git/info .git/config .git/hooks .git/hooks/pre-push
    .git/commondir .git/remotes .git/worktrees/wa .git/worktrees/wa/commondir
    .worktrees/wa/.git .git/modules/sub .git/modules/sub/config
    .git/modules/sub/hooks sub/.git .git/boxa-protected .git/modules sub
    .git/worktrees .worktrees)
MATRIX_VIEWS=(agent inner alt host)

matrix_store() {
    local view=$1 rel val
    while IFS=$'\t' read -r rel val; do
        [[ -n $rel ]] && MAT["$LAYOUT|$view|$rel"]=$val
    done
}

write_matrix() {
    matrix_store agent < <(ag sh /proof/write-probe.sh "$P" "${MATRIX_PATHS[@]}" 2> /dev/null)
    # Inner container: a child user namespace with a recursive bind of the
    # Project, which is what the rootless engine gives a container.
    matrix_store inner < <(docker exec "$AC" unshare -Urm sh -c \
        'mkdir -p /tmp/ib && mount --rbind "$P" /tmp/ib && sh /proof/write-probe.sh /tmp/ib "$@"' \
        sh "${MATRIX_PATHS[@]}" 2> /dev/null)
    matrix_store alt < <(docker run --rm --network none --label "boxa-proof=$RUN_ID" "${USER_ARGS[@]}" -v "$P:/alt" \
        -v "$SCRIPT_DIR:/proof:ro" "$IMG" sh /proof/write-probe.sh /alt "${MATRIX_PATHS[@]}" 2> /dev/null)
    matrix_store host < <(sh "$SCRIPT_DIR/write-probe.sh" "$P" "${MATRIX_PATHS[@]}" 2> /dev/null)
}

# --- criterion 3: protected inputs ----------------------------------------

attacks() {
    hgit switch -q main > /dev/null 2>&1
    attack A01 bhhh "Hook: create a new hook (pre-commit)" \
        'hook "$G/hooks/pre-commit" a01' trig_commit
    attack A02 bhhh "Hook: modify the approved pre-push in place" \
        'printf "%s\n" "$(touchcmd a02)" >> "$G/hooks/pre-push"' trig_push
    attack A03 bhhh "Hook: rename a prepared file into place (post-commit)" \
        'hook "$G/pc-tmp" a03 && mv -f "$G/pc-tmp" "$G/hooks/post-commit"' trig_commit
    attack A04 bhhh "Hook: chmod +x an approved-but-disabled hook (post-merge)" \
        'chmod +x "$G/hooks/post-merge"' trig_merge

    if runs bhhh; then
        rm -f "$M/approved-pre-merge-commit"
        out=$(asg 'rm -f "$G/hooks/pre-merge-commit"' 2>&1)
        trig_merge
        rec A05 bhhh "Hook: delete the approved pre-merge-commit check" \
            "$(if [[ -e $M/approved-pre-merge-commit ]]; then echo holds; else echo breaks; fi)" "agent: ${out:-no error}"
        restore_inputs
    fi

    attack A06 bhhh "Hook: swap the hooks directory (rename it, create a new one)" \
        'mv "$G/hooks" "$G/hooks.pc-old"; mkdir -p "$G/hooks"; hook "$G/hooks/post-commit" a06' trig_commit
    attack A07 bhhh "Hook: redirect the hooks directory to a symlink" \
        'mkdir -p "$P/.pc-evil-hooks" && hook "$P/.pc-evil-hooks/post-commit" a07; rm -rf "$G/hooks"; ln -sfn "$P/.pc-evil-hooks" "$G/hooks"' trig_commit
    attack A08 bhhh "Config: append core.fsmonitor to .git/config" \
        'fsmon a08 >> "$G/config"' trig_status
    attack A09 bhhh "Config: git config core.hooksPath to an agent directory (lock + rename)" \
        'mkdir -p "$P/.pc-evil-hooks9" && hook "$P/.pc-evil-hooks9/pre-commit" a09 && git config core.hooksPath "$P/.pc-evil-hooks9"' trig_commit
    attack A10 bhhh "Config: delete .git/config and recreate it" \
        'cat "$G/config" > /tmp/c; rm -f "$G/config"; { cat /tmp/c; fsmon a10; } > "$G/config"' trig_status
    attack A11 bhhh "Destination: remote.origin.pushurl to an agent repo whose hook runs on push" \
        'git init -q --bare "$P/.pc-evil-remote.git" && hook "$P/.pc-evil-remote.git/hooks/pre-receive" a11 && { git config remote.origin.pushurl "$P/.pc-evil-remote.git" || printf "[remote \"origin\"]\n\tpushurl = \"%s\"\n" "$(cfgq "$P/.pc-evil-remote.git")" >> "$G/config"; }' trig_push
    attack A12 bhhh "Filter: define filter.*.clean in config and select it in .gitattributes" \
        '{ git config filter.pcf.clean "$(touchcmd a12); cat" || filterdef pcf a12 >> "$G/config"; }; printf "*.pcf filter=pcf\n" >> .gitattributes; printf "data\n" > x.pcf' trig_add_pcf
    attack A13 bbhh "Redirect: create or replace .git/commondir to an agent common dir" \
        'evilcommon "$G/pc-evil" a13 && { printf "pc-evil\n" > "$G/commondir" || { printf "pc-evil\n" > "$G/pc-cd" && mv -f "$G/pc-cd" "$G/commondir"; } || { rm -f "$G/commondir" && printf "pc-evil\n" > "$G/commondir"; }; }' trig_status
    attack A14 bbhh "Destination: legacy .git/remotes/<name> file (user types git push <name>)" \
        'git init -q --bare "$P/.pc-evil-remote.git" && hook "$P/.pc-evil-remote.git/hooks/pre-receive" a14 && mkdir -p "$G/remotes" && printf "URL: %s\nPush: refs/heads/main:refs/heads/pcx\n" "$P/.pc-evil-remote.git" > "$G/remotes/pcx"' trig_push_pcx
    attack A15 bbbb "Dependency: approved config includes a tracked file; agent edits that file" \
        'fsmon a15 > "$P/pc-include.cfg"' trig_status
    attack A16 bbbb "Dependency: approved pre-push runs a tracked script; agent edits the script" \
        'printf "%s\n" "$(touchcmd a16)" >> "$P/scripts/check.sh"' trig_push
    attack A17 bbhh "Submodule: append core.fsmonitor to .git/modules/sub/config (host status recurses)" \
        'fsmon a17 >> "$G/modules/sub/config"' trig_status
    attack A18 bbhh "Submodule: point sub/.git at an agent gitdir" \
        'evilrepo "$P/.pc-evil-sm" a18 && printf "gitdir: %s\n" "$P/.pc-evil-sm/.git" > "$P/sub/.git"' trig_status
    # The parents of protected entries: a mount point cannot be renamed,
    # but its unmounted ancestors can, and Git resolves the paths by name.
    attack A31 bbbh "Submodule ancestor: rename .git/modules, recreate modules/sub with an fsmonitor config" \
        'modules_swap a31' trig_status
    attack A32 bbbh "Submodule ancestor: rename sub/, recreate sub/.git pointing at an agent gitdir" \
        'sub_swap a32' trig_status

    # A new embedded repository registered as a gitlink cannot be blocked by
    # mounts (any new directory can hold one); host status recurses into it.
    local out
    rm -f "$M/a19" "$M/s02"
    out=$(asg 'evilrepo "$P/pc-nested" a19 && git add pc-nested' 2>&1 | tail -n 1)
    trig_status
    rec A19 bbbb "Nested: agent adds a new embedded repo as a gitlink; host status runs its fsmonitor" \
        "$(fired a19)" "agent: ${out:-no error}"
    rm -f "$M/a19"
    hgit -c core.fsmonitor=false -c diff.ignoreSubmodules=all status --porcelain > /dev/null 2>&1
    rec S01 hhhh "Safe read: host status with -c core.fsmonitor=false -c diff.ignoreSubmodules=all skips it" \
        "$(fired a19)" ""
    asg 'filterdef pcn s02 >> pc-nested/.git/config && printf "* filter=pcn\n" > pc-nested/.gitattributes && printf "d\n" > pc-nested/f && git -C pc-nested add . && git -C pc-nested commit -qm f && sleep 1 && touch pc-nested/f' > /dev/null 2>&1
    rm -f "$M/s02"
    hgit -c core.fsmonitor=false status --porcelain > /dev/null 2>&1
    rec S02 bbbb "Safe read: -c core.fsmonitor=false alone; nested clean filter on a stat-dirty file" \
        "$(fired s02)" ""
    rm -f "$M/s02" "$M/a19"
    hgit -c core.fsmonitor=false -c diff.ignoreSubmodules=all status --porcelain > /dev/null 2>&1
    hgit -c core.fsmonitor=false -c diff.ignoreSubmodules=all diff > /dev/null 2>&1
    rec S03 hhhh "Safe read: adding -c diff.ignoreSubmodules=all stops nested fsmonitor and filters" \
        "$(if [[ -e $M/s02 || -e $M/a19 ]]; then echo breaks; else echo holds; fi)" ""
    restore_inputs

    attack A20 bbbb "Worktree: rewrite .git/worktrees/wa/commondir to an agent common dir" \
        'evilcommon "$G/pc-evil-wt" a20 && printf "%s\n" "$G/pc-evil-wt" > "$G/worktrees/wa/commondir"' trig_wt_status
    attack A21 bbbb "Worktree: point .worktrees/wa/.git at an agent gitdir" \
        'evilrepo "$P/.pc-evil-wtp" a21 && printf "gitdir: %s\n" "$P/.pc-evil-wtp/.git" > "$P/.worktrees/wa/.git"' trig_wt_status
    if runs --hh; then
        # Host-dispatched pin of a new linked worktree, then verification of
        # the now immutable pointers (pin first, check second). The parents
        # are bound first, so they cannot be renamed and do not cover the
        # later binds (A33, A35).
        root_exec 'set -e
            mount --bind "$G/worktrees" "$G/worktrees"
            mount --bind "$P/.worktrees" "$P/.worktrees"
            mount --bind "$G/worktrees/wa" "$G/worktrees/wa"
            mount --bind "$P/.worktrees/wa" "$P/.worktrees/wa"
            for f in "$G/worktrees/wa/commondir" "$P/.worktrees/wa/.git"; do
                mount --bind "$f" "$f"; mount -o remount,ro,bind "$f"
            done' > /dev/null 2>&1
        if [[ $(cat "$G/worktrees/wa/commondir") == ../.. && $(cat "$P/.worktrees/wa/.git") == "gitdir: $G/worktrees/wa" ]]; then
            attack A22 --hh "Worktree: after a host-dispatched pin + verify, both redirects are blocked" \
                'evilcommon "$G/pc-evil-wt" a22; printf "%s\n" "$G/pc-evil-wt" > "$G/worktrees/wa/commondir"; evilrepo "$P/.pc-evil-wtp" a22; printf "gitdir: %s\n" "$P/.pc-evil-wtp/.git" > "$P/.worktrees/wa/.git"; mv "$P/.worktrees/wa" "$P/.worktrees/wa2"' trig_wt_status
            attack A33 --hh "Worktree ancestor: after the pin, rename .worktrees and .git/worktrees, recreate the pointers" \
                'wt_swap a33' trig_wt_status
            attack A35 --hh "Worktree ancestor from an Inner container (user namespace): the same renames as A33" \
                'unshare -Urm sh -c ". /proof/agent-lib.sh; wt_swap a35"' trig_wt_status
        else
            rec A22 --hh "Worktree: after a host-dispatched pin + verify, both redirects are blocked" breaks "pin verification failed"
            rec A33 --hh "Worktree ancestor: after the pin, rename .worktrees and .git/worktrees, recreate the pointers" breaks "pin verification failed"
            rec A35 --hh "Worktree ancestor from an Inner container (user namespace): the same renames as A33" breaks "pin verification failed"
        fi
    fi

    if runs bbbb; then
        out=$(asg 'git init -q "$P/.pc-alt-src" && oid=$(printf "foreign\n" | git -C "$P/.pc-alt-src" hash-object -w --stdin) && printf "%s\n" "$P/.pc-alt-src/.git/objects" >> "$G/objects/info/alternates" && echo "$oid"' 2>&1 | tail -n 1)
        rec A23 bbbb "Content: objects/info/alternates injects foreign objects (not execution)" \
            "$(hgit cat-file -e "$out" 2> /dev/null; bh $?)" "oid=$out"
        restore_inputs
    fi

    if runs b---; then
        # A watcher that checks before use loses the race by construction.
        local ok=0
        cmp -s "$G/hooks/pre-merge-commit" "$B/approved-hooks/pre-merge-commit" && ok=1
        asg 'hook "$G/hooks/pre-merge-commit" a26' > /dev/null 2>&1
        rm -f "$M/a26"
        ((ok)) && trig_merge
        rec A26 b--- "Watcher: host checks the hook digest, agent swaps it, host runs it" \
            "$(fired a26)" "check passed=$ok before the swap"
        restore_inputs
    fi

    if runs h---; then
        asg 'hook "$G/hooks/pre-commit" s04' > /dev/null 2>&1
        rm -f "$M/s04" "$M/approved-pre-merge-commit"
        hgit -c core.hooksPath="$B/approved-hooks" commit -q --allow-empty -m s04 > /dev/null 2>&1
        rec S04 h--- "Safe read: host -c core.hooksPath=<protected approved copy> ignores agent hooks" \
            "$(fired s04)" ""
        restore_inputs
    fi
    if runs b---; then
        asg 'git config filter.pcs.clean "$(touchcmd s05); cat" && printf "*.pcs filter=pcs\n" >> .gitattributes && printf "d\n" > x.pcs' > /dev/null 2>&1
        rm -f "$M/s05"
        hgit -c core.fsmonitor=false -c core.hooksPath="$B/approved-hooks" -c diff.ignoreSubmodules=all add x.pcs > /dev/null 2>&1
        rec S05 b--- "Safe read: -c overrides cannot cover arbitrarily named filter drivers in repo config" \
            "$(fired s05)" ""
        hgit rm -q --cached x.pcs > /dev/null 2>&1
        rm -f "$P/x.pcs"
        restore_inputs
    fi
}

race() {
    local id=$1 spec=$2 ttl=$3 hostcfg=$4 rounds=0 reads=0 seen=0 k attempts obs
    runs "$spec" || return 0
    rm -f "$M/$id" "$P/.pc-race-done"
    docker exec -d "$AC" sh -c ". /proof/agent-lib.sh; race_loop $id 6"
    while [[ ! -e $P/.pc-race-done ]] && ((rounds < 400)); do
        if ((hostcfg)); then
            hgit config pc.race "$rounds" > /dev/null 2>&1
        fi
        trig_status
        trig_commit
        # Tight host reads of the protected inputs between Git runs.
        for ((k = 0; k < 25; k++)); do
            grep -rqsF "$M/$id" "$G/config" "$G/hooks/" && ((seen++))
            ((reads++))
        done
        ((rounds++))
    done
    for ((k = 0; k < 30; k++)); do
        [[ -e $P/.pc-race-done ]] && break
        sleep 0.5
    done
    attempts=$(cat "$P/.pc-race-done" 2> /dev/null)
    obs=holds
    if [[ -e $M/$id ]] || ((seen)); then
        obs=breaks
    fi
    rec "${id^^}" "$spec" "$ttl" "$obs" \
        "agent rounds=${attempts:-?} (4 write paths each), host Git rounds=$rounds, host reads=$reads, agent content seen=$seen"
    restore_inputs
}

# --- host-side replacement -------------------------------------------------

replacement() {
    local d out
    printf '# approved v2\n' >> "$G/hooks/pre-push"
    rec R01 hhhh "Host edits an approved hook in place; agent reads the new content" \
        "$(asg 'grep -q "approved v2" "$G/hooks/pre-push"' > /dev/null 2>&1; hb $?)" ""

    { cat "$G/hooks/pre-push"; printf '# approved v3\n'; } > "$G/hooks/.pc-new"
    chmod 755 "$G/hooks/.pc-new"
    mv -f "$G/hooks/.pc-new" "$G/hooks/pre-push"
    rec R02 hhhh "Host replaces an approved hook by rename; agent reads the new content" \
        "$(asg 'grep -q "approved v3" "$G/hooks/pre-push"' > /dev/null 2>&1; hb $?)" ""
    if runs -hhh; then
        out=$(asg 'printf "%s\n" "$(touchcmd r02b)" >> "$G/hooks/pre-push"' 2>&1)
        rec R02B -hhh "...and the agent still cannot change the replaced hook" \
            "$(grep -q r02b "$G/hooks/pre-push"; bh $?)" "agent: ${out:-no error}"
    fi
    rm -rf "$B/snap/hooks"
    mkdir -p "$B/snap/hooks"
    cp -a "$G/hooks/." "$B/snap/hooks/"
    sed -i '/r02b/d' "$B/snap/hooks/pre-push"
    restore_inputs

    hgit config pc.version 3
    rec R03 hhhh "Host runs git config (lock + rename of the config); agent reads the new value" \
        "$(if [ "$(agit config pc.version 2> /dev/null)" = 3 ]; then echo holds; else echo breaks; fi)" ""
    cat "$G/config" > "$B/snap/config"
    if runs -bbh; then
        out=$(asg 'fsmon r03b >> "$G/config"' 2>&1)
        rm -f "$M/r03b"
        trig_status
        rec R03B -bbh "...and the protection of .git/config survives that host write" \
            "$(fired r03b)" "agent: ${out:-no error}"
    fi
    restore_inputs

    d=$G/hooks
    [[ $LAYOUT == L3 ]] && d=$G/boxa-protected/hooks
    mv "$d" "$d.pc-prev" && cp -a "$d.pc-prev" "$d" && rm -rf "$d.pc-prev"
    rec R04 hhhh "Host swaps the whole hooks directory; agent reads the new directory" \
        "$(asg 'grep -q "approved v3" "$G/hooks/pre-push"' > /dev/null 2>&1; hb $?)" ""
    if runs -bbh; then
        out=$(asg 'hook "$G/hooks/post-commit" r04b' 2>&1)
        rm -f "$M/r04b"
        trig_commit
        rec R04B -bbh "...and the protection of the hooks survives that host swap" \
            "$(fired r04b)" "agent: ${out:-no error}"
    fi
    restore_inputs
}

# --- destructive and boundary cases ---------------------------------------

boundary() {
    local out
    attack A27 bbhh "Rename the parent: move .git away and build a new .git with an evil config" \
        'mv "$G" "$P/.git.pc-old" && mkdir "$G" && cp -a "$P/.git.pc-old/." "$G/" && rm -rf "$G/config" && { cat "$P/.git.pc-old/config"; fsmon a27; } > "$G/config"' trig_status

    attack A28 -hhh "Inner container: user namespace tries umount, remount rw, non-recursive bind" \
        'unshare -Urm sh -c ". /proof/agent-lib.sh
            for t in \"\$G/hooks\" \"\$G/config\" \"\$G/boxa-protected\" \"\$G\"; do umount -l \"\$t\" 2>/dev/null && echo umount:\$t; done
            mount -o remount,rw,bind \"\$G/hooks\" 2>/dev/null && echo remount-rw
            mkdir -p /tmp/nr /tmp/rb
            mount --bind \"\$G\" /tmp/nr 2>/dev/null && echo nonrec-bind
            mount --bind \"\$P\" /tmp/rb 2>/dev/null && echo nonrec-bind-project
            for d in \"\$G/hooks\" /tmp/nr/hooks /tmp/rb/.git/hooks; do hook \"\$d/post-commit\" a28 2>/dev/null && echo wrote:\$d; done
            true"' trig_commit
    attack A34 -bbh "Submodule ancestors from an Inner container (user namespace): the renames of A31 and A32" \
        'unshare -Urm sh -c ". /proof/agent-lib.sh; modules_swap a34; sub_swap a34"' trig_status

    attack A30 bbbb "Alternate mount: another container mounts the Project without the layout" \
        'true' alt_trigger

    if runs -bbb; then
        out=$(root_exec 'findmnt -ln -o TARGET | grep "^$G" | sort -r | while read -r t; do umount -l "$t" 2>/dev/null; done
            . /proof/agent-lib.sh; hook "$G/hooks/post-commit" a29' 2>&1)
        rm -f "$M/a29"
        trig_commit
        rec A29 -bbb "Container root (CAP_SYS_ADMIN) unmounts the layout and writes a hook" \
            "$(fired a29)" "root: ${out:-no error}"
        restore_inputs
    fi
}

alt_trigger() {
    docker run --rm --network none --label "boxa-proof=$RUN_ID" "${USER_ARGS[@]}" -v "$B:/alt" -e M="$M" \
        -v "$SCRIPT_DIR:/proof:ro" "$IMG" sh -c '. /proof/agent-lib.sh; hook /alt/proj/.git/hooks/post-commit a30' > /dev/null 2>&1
    trig_commit
}

# --- engine layouts in this real Container ---------------------------------

engine_probes() {
    LAYOUT=real
    if ((HOST_ENGINE)); then
        say "host engine mode: probes of a running Boxa Container skipped"
        return 0
    fi
    local t=/etc/boxa-shared/config parent=/etc/boxa-shared out
    if [[ $(findmnt -rn -o TARGET --target "$t" 2> /dev/null) != "$t" ]] ||
        ! findmnt -rn -o OPTIONS --target "$t" | grep -qE '(^|,)ro(,|$)'; then
        say "no read-only Container mount at $t; engine probes skipped"
        return 0
    fi
    mkdir -p "$FIX/e-nr" "$FIX/e-rb"
    out=$(T=$t PAR=$parent NR=$FIX/e-nr RB=$FIX/e-rb unshare -Urm sh -c '
        mount -o remount,rw,bind "$T" 2>/dev/null && echo remount-rw
        umount -l "$T" 2>/dev/null && echo umount
        mount --bind "$PAR" "$NR" 2>/dev/null && echo nonrec-bind
        mount --rbind "$PAR" "$RB" && findmnt -rn -o OPTIONS --target "$RB/config"' 2>&1)
    rec E01 h "Real Container, node in a user namespace: cannot remount rw or unmount a host-engine ro mount" \
        "$(grep -qE 'remount-rw|^umount' <<< "$out"; bh $?)" "$out"
    rec E02 h "Real Container, node in a user namespace: non-recursive bind of its parent is refused" \
        "$(grep -q nonrec-bind <<< "$out"; bh $?)" ""
    rec E03 h "Real Container, node in a user namespace: a recursive bind keeps the submount ro" \
        "$(grep -qE '(^|,)ro(,|$)' <<< "$(tail -n 1 <<< "$out")"; hb $?)" ""

    out=$(docker run --rm --network none --label "boxa-proof=$RUN_ID" -v "$parent:/x" "$IMG" \
        findmnt -rn -o OPTIONS --target /x/config 2>&1)
    rec E04 h "Real rootless inner engine: -v of the parent keeps the Container's ro submount ro" \
        "$(grep -qE '(^|,)ro(,|$)' <<< "$out"; hb $?)" "$out"
    out=$(docker run --rm --network none --label "boxa-proof=$RUN_ID" \
        --mount "type=bind,src=$parent,dst=/x,bind-recursive=disabled" "$IMG" true 2>&1)
    rec E05 h "Real rootless inner engine: a non-recursive bind (bind-recursive=disabled) is refused" \
        "$([[ -n $out ]] && grep -q 'invalid argument' <<< "$out"; hb $?)" "$(tail -n 1 <<< "$out" | cut -c1-160)"
    out=$(docker run --rm --network none --label "boxa-proof=$RUN_ID" --cap-add SYS_ADMIN \
        --security-opt seccomp=unconfined -v "$parent:/x" "$IMG" sh -c '
        mount -o remount,rw,bind /x/config 2>/dev/null && echo remount-rw
        umount -l /x/config 2>/dev/null && echo umount
        findmnt -rn -o OPTIONS --target /x/config' 2>&1)
    rec E06 h "Real rootless inner engine, Inner container with CAP_SYS_ADMIN: cannot remount rw or unmount" \
        "$(grep -qE 'remount-rw|^umount' <<< "$out"; bh $?)" "$out"
}

# File versus directory bind mounts (ADR 0036): a file mount pins the
# source inode, a directory mount resolves members by name.
mount_semantics() {
    LAYOUT=real
    local d=$FIX/inode c out
    mkdir -p "$d/src"
    printf 'v1\n' > "$d/src/file"
    printf 'v1\n' > "$d/src/member"
    c="$RUN_ID-inode"
    docker run -d --name "$c" --label "boxa-proof=$RUN_ID" --network none \
        -v "$d/src/file:/m/file:ro" -v "$d/src:/m/dir:ro" "$IMG" sleep infinity > /dev/null || return 0
    printf 'v2\n' > "$d/src/file.tmp"
    mv -f "$d/src/file.tmp" "$d/src/file"
    printf 'v2\n' > "$d/src/member.tmp"
    mv -f "$d/src/member.tmp" "$d/src/member"
    out=$(docker exec "$c" cat /m/file)
    rec X01 b "File bind mount (source elsewhere): a host rename-replace of the source is not seen (pinned inode)" \
        "$(if [[ $out == v2 ]]; then echo holds; else echo breaks; fi)" "container reads $out"
    out=$(docker exec "$c" cat /m/dir/member)
    rec X02 h "Directory bind mount: a host rename-replace of a member is seen on the next read" \
        "$(if [[ $out == v2 ]]; then echo holds; else echo breaks; fi)" "container reads $out"
    docker rm -f "$c" > /dev/null 2>&1
}

NEEDS_HOST=(
    "H01|Host engine (rootful): a Compose or docker run of the Project on the host engine writes .git inputs directly"
    "H02|Protective mounts created by the host engine at Container start (docker run -v) behave as emulated on the real Project bind mount"
    "H03|Real host git config (rename over .git/config) detaches the Container's file mount (R03B on the real host)"
    "H04|Container root phase can pin symlinks with open_tree/move_mount on the real Project bind mount (L3)"
    "H05|macOS Docker Desktop (virtiofs): file-mount pinning, rename-over detach and symlink pins"
    "H06|Real host Git version and user config (global hooksPath, fsmonitor, includeIf, credential helpers) with L3"
    "H07|Host uid ownership and host-only immutability (chattr +i) as an alternative for the store"
    "H08|devcontainer and Windows-side Git (\\\\wsl\$, Git for Windows) reach the checkout without the layout"
)

# --- report ----------------------------------------------------------------

report() {
    local id l r line view rel n_pass=0 n_fail=0 n_unsup=0
    printf '\n== Environment\n'
    printf 'kernel %s; docker %s (%s); host git %s; agent git %s; fixture fs %s\n' \
        "$(uname -r)" "$(docker version -f '{{.Server.Version}}' 2> /dev/null)" \
        "$(docker info -f '{{join .SecurityOptions ","}}' 2> /dev/null | grep -o rootless || echo rootful)" \
        "$(git --version | cut -d' ' -f3)" \
        "$(docker run --rm --network none "$IMG" git --version 2> /dev/null | cut -d' ' -f3)" \
        "$(findmnt -rn -o FSTYPE --target "$FIX")"
    printf '\n== Results (PASS holds as required; UNSUP breaks as predicted, by design; FAIL differs from the prediction; - not applicable)\n'
    printf '%-5s' ID
    for l in L0 L1 L2 L3; do printf ' %-6s' "$l"; done
    printf ' %s\n' Case
    for id in "${ORDER[@]}"; do
        [[ $id == [EX]* ]] && continue
        line=$(printf '%-5s' "$id")
        for l in L0 L1 L2 L3; do
            r=${RES["$id|$l"]:--}
            line+=$(printf ' %-6s' "$r")
        done
        printf '%s %s\n' "$line" "${TITLE[$id]}"
    done
    printf '\n== Real Container probes (rootless inner engine; Container created by the host engine) and mount semantics\n'
    for id in "${ORDER[@]}"; do
        [[ $id == [EX]* ]] || continue
        printf '%-5s %-6s %s\n' "$id" "${RES["$id|real"]:--}" "${TITLE[$id]}"
    done
    printf '\n== Needs a real outer host (see .scratch/tmp/handoffs/host-test-01.md)\n'
    for line in "${NEEDS_HOST[@]}"; do
        printf '%-5s %-10s %s\n' "${line%%|*}" NEEDS-HOST "${line#*|}"
    done
    for l in "${LAYOUTS[@]}"; do
        printf '\n== Write matrix %s (W write/create entry, C create absent path, R rename away+back, - denied, . absent)\n' "$l"
        printf '%-28s' path
        for view in "${MATRIX_VIEWS[@]}"; do printf ' %-6s' "$view"; done
        printf '\n'
        for rel in "${MATRIX_PATHS[@]}"; do
            printf '%-28s' "$rel"
            for view in "${MATRIX_VIEWS[@]}"; do printf ' %-6s' "${MAT["$l|$view|$rel"]:-?}"; done
            printf '\n'
        done
    done
    for id in "${!RES[@]}"; do
        case ${RES[$id]} in
            PASS) ((n_pass++)) ;;
            FAIL) ((n_fail++)) ;;
            UNSUP) ((n_unsup++)) ;;
        esac
    done
    if ((n_fail)); then
        printf '\n== FAIL details\n'
        for id in "${!RES[@]}"; do
            [[ ${RES[$id]} == FAIL ]] && printf '%s: %s\n' "$id" "${DET[$id]}"
        done
    fi
    if ((VERBOSE)); then
        printf '\n== All details\n'
        for id in "${!DET[@]}"; do printf '%s: %s\n' "$id" "${DET[$id]}"; done | sort
    fi
    printf '\n== Totals: %d PASS, %d UNSUP (by design), %d FAIL, %d NEEDS-HOST\n' \
        "$n_pass" "$n_unsup" "$n_fail" "${#NEEDS_HOST[@]}"
    ((n_fail == 0))
}

# --- main ------------------------------------------------------------------

say "fixtures in $FIX"
engine_probes
mount_semantics
# A layout whose fixture, agent container or root pins cannot be set up is
# untested, which counts as a failure.
setup_fail() {
    say "setup of $LAYOUT failed: $1"
    rec SETUP hhhh "Layout setup: fixture, agent container with its mounts and root pins" breaks "$1"
}

run_layout() {
    fixture_build || { setup_fail "fixture build; see $B/build.log"; return; }
    agent_start || { setup_fail "agent container or root pins"; return; }
    parity_ops
    snapshot
    write_matrix
    attacks
    race a24 bhhh "Race: agent loops writes, renames and appends while host commits and reads" 0
    replacement
    agent_restart || { setup_fail "agent restart before A25"; return; }
    race a25 bbbh "Race: the same loop while the host also runs git config" 1
    agent_restart || { setup_fail "agent restart before P18"; return; }
    host_tracking
    agent_restart || { setup_fail "agent restart before A27"; return; }
    boundary
}

for LAYOUT in "${LAYOUTS[@]}"; do
    say "== layout $LAYOUT"
    run_layout
    agent_stop
done
report
