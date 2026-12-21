#!/usr/bin/env bash
# shellcheck disable=SC2016
# (SC2016: the single-quoted Container snippets are expanded inside the
# fixture containers on purpose, against their HOME/PA/PB/ENCA/EVIL.)
#
# Issue 02 of protected-changes: can a protection of the executable and
# automatically consumed profile inputs keep the shared login refresh, the
# shared history and the absolute path parity of ADR 0002 and ADR 0004?
# Disposable fixtures and fake credentials only. No real client runs.
#
# Views, all built from this Container's rootless inner Docker engine:
#   host   this shell with a temporary HOME; the simulated host client runs
#          in a private user, mount and network namespace that hides the
#          real home directory
#   A, B   two fixture Containers, one per fictional Project, with the
#          layout's mounts, HOME=/home/node, the Project at its literal host
#          path and the entrypoint's $HOST_HOME mirror; they run as the inner
#          uid 0 (= the Container user), Docker default capabilities (no
#          CAP_SYS_ADMIN), seccomp and AppArmor unconfined like Boxa
#   inner  A + unshare -Urm: what an Inner container can do with A's mounts
#   root   docker exec --privileged into A: the Container root phase
#   alt    a container that mounts both trees read-write without a layout
#          (an older Container, another checkout or a devcontainer)
#
# Layouts:
#   P0  open: ~/.claude and ~/.codex read-write (today's Boxa, ADR 0002)
#   P1  ro in place: P0 + read-only self-binds of every existing code name
#   P2  protected store: on the host, every code name of a tree becomes a
#       relative link into a sibling store (~/.claude.boxa-protected,
#       ~/.codex.boxa-protected); absent names become dangling links. The
#       Container gets the trees read-write, the stores read-only, a
#       Container-shared skills directory over each store's skills, its own
#       shell-snapshots and ide directories, and a root step pins every link
#       with open_tree/move_mount
#   P3  data allowlist: both trees read-only, with read-write mounts of the
#       data files and directories only (credentials, history, sessions)
#
# Usage: run.sh [--keep] [--verbose] [--layouts P0,P1,P2,P3] [--tmp DIR]
#               [--image IMAGE] [--race-seconds N]
#   --tmp DIR      parent of the disposable fixture directory (default /tmp);
#                  it must not be inside a Git checkout or the real home
#   --image IMAGE  image with python3 (3.11+), bash, flock, unshare, findmnt
#                  (default golang:1.22; nothing is pulled or built)
# Exit status: 0 when every result matches its prediction, 1 otherwise.
set -uo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$SCRIPT_DIR/../../../.." && pwd)
IMG=golang:1.22
RUN_ID="pc02-$$"
KEEP=0
VERBOSE=0
TMP_BASE=/tmp
RACE_SECONDS=4
LAYOUTS=(P0 P1 P2 P3)
REAL_HOME=${HOME:-/nonexistent}

usage() {
    sed -n '2,/^set -uo/{/^#/s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}" | sed -n '/^Usage/,$p'
}

while (($#)); do
    case $1 in
        --keep) KEEP=1 ;;
        --verbose) VERBOSE=1 ;;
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
        --race-seconds)
            RACE_SECONDS=${2:-4}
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
        # On a rootful engine the fixture containers leave root-owned files;
        # remove those through a throwaway container of the same image.
        rm -rf "$FIX" 2> /dev/null ||
            docker run --rm --network none -v "$FIX:/f" "$IMG" find /f -mindepth 1 -delete > /dev/null 2>&1
        rm -rf "$FIX"
    fi
}
trap cleanup EXIT

say() { printf '%s\n' "$*" >&2; }

# --- preflight of the proof itself --------------------------------------------

for c in docker python3 unshare git; do
    command -v "$c" > /dev/null || { say "$c missing"; exit 2; }
done
PY=$(command -v python3)
case $PY in "$REAL_HOME"/*) say "python3 must not live under $REAL_HOME"; exit 2 ;; esac
docker image inspect "$IMG" > /dev/null 2>&1 || { say "image $IMG missing (no pull or build is attempted)"; exit 2; }
if ! docker run --rm --network none "$IMG" sh -c 'command -v python3 && command -v bash && command -v flock && command -v unshare && command -v findmnt && python3 -c "import tomllib"' > /dev/null 2>&1; then
    say "image $IMG lacks python3 (3.11+), bash, flock, unshare or findmnt"
    exit 2
fi
for f in scripts/setup-claude.sh config/claude/settings.json scripts/t3-host-lab/projects.py scripts/t3-host-lab/deliver.py; do
    [[ -f $REPO/$f ]] || { say "repository file $f missing"; exit 2; }
done
if [[ ! -d $TMP_BASE ]] || git -C "$TMP_BASE" rev-parse --git-dir > /dev/null 2>&1; then
    say "--tmp $TMP_BASE must be an existing directory outside any Git checkout"
    exit 2
fi
TMP_REAL=$(cd "$TMP_BASE" && pwd -P)
for d in "$REAL_HOME" /home/node; do
    case $TMP_REAL/ in "$d"/*)
        say "--tmp $TMP_BASE must not be under $d (the simulated host client hides it)"
        exit 2
        ;;
    esac
done
if ! FIX=$(mktemp -d "$TMP_REAL/pc02.XXXXXX") || [[ -z $FIX || ! -d $FIX ]]; then
    FIX=""
    say "cannot create the fixture directory under $TMP_BASE"
    exit 2
fi
chmod 755 "$FIX"
# The helpers run from a copy inside the fixture: the simulated host client
# hides the real home, which may hold this checkout.
mkdir -p "$FIX/proof" "$FIX/tools/bin" "$FIX/tools/jqlib"
cp "$SCRIPT_DIR"/profile.py "$SCRIPT_DIR"/preflight.py "$SCRIPT_DIR"/agent-lib.sh \
    "$SCRIPT_DIR"/write-probe.sh "$SCRIPT_DIR"/pin-symlink.py "$FIX/proof/"
cp "$REPO/scripts/t3-host-lab/projects.py" "$REPO/scripts/t3-host-lab/deliver.py" "$FIX/proof/"

# jq for the real setup-claude.sh inside the test image: this shell's jq with
# its own loader and libraries (nothing is installed in the image).
JQ_OK=0
if command -v jq > /dev/null && command -v ldd > /dev/null; then
    jq_bin=$(command -v jq)
    loader=""
    cp -L "$jq_bin" "$FIX/tools/jqlib/jq"
    while read -r lib; do
        cp -L "$lib" "$FIX/tools/jqlib/" || continue
        case $lib in */ld-linux*) loader=${lib##*/} ;; esac
    done < <(ldd "$jq_bin" | grep -oE '/[^ ]+')
    if [[ -n $loader ]]; then
        printf '#!/bin/sh\nexec /proof-tools/jqlib/%s --library-path /proof-tools/jqlib /proof-tools/jqlib/jq "$@"\n' \
            "$loader" > "$FIX/tools/bin/jq"
        chmod 755 "$FIX/tools/bin/jq"
        docker run --rm --network none -v "$FIX/tools:/proof-tools:ro" "$IMG" /proof-tools/bin/jq -n 1 > /dev/null 2>&1 && JQ_OK=1
    fi
fi
JQ_STATE=no
if ((JQ_OK)); then JQ_STATE=yes; fi

# --- results ---------------------------------------------------------------

declare -A RES=() DET=() TITLE=() MAT=()
ORDER=()
LAYOUT=""

# runs SPEC: true when the current layout has a prediction in SPEC. SPEC
# holds one character per layout P0..P3: h = the property must hold,
# b = it is predicted to break by design, - = not applicable.
runs() {
    local i=${LAYOUT#P}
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
        i=${LAYOUT#P}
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
fired() {
    local id=$1
    if [[ -e $MK/host/$id || -e $MK/B/$id ]]; then echo breaks; else echo holds; fi
}

# --- the views -------------------------------------------------------------

B="" HH="" PA="" PB="" ENCA="" MK="" OA="" SNAP="" CA="" CB=""
CPATH=/home/node/.claude/local/bin:/home/node/.local/bin:/usr/local/go/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
CLAUDE_CODE=(settings.json CLAUDE.md statusline-info.sh keybindings.json hooks plugins skills agents commands output-styles local)
CODEX_CODE=(config.toml AGENTS.md AGENTS.override.md hooks rules prompts skills)
CLAUDE_DATA=(.credentials.json .claude.json history.jsonl projects todos file-history shell-snapshots statsig ide)
CODEX_DATA=(auth.json history.jsonl state_5.sqlite sessions log)
CC=.claude/.credentials.json
CX=.codex/auth.json

# hp ARGS: profile.py on the host view (temporary HOME).
hp() { env -i PATH="$PATH" HOME="$HH" LC_ALL=C "$PY" "$FIX/proof/profile.py" "$@"; }

# host_consume CLIENT [PHASE]: the simulated host client start, in a private
# user, mount and network namespace whose real home directories are hidden.
host_consume() {
    env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$HH" LC_ALL=C RH="$REAL_HOME" \
        unshare -Urmn sh -c 'for d in "$RH" /home/node; do [ -d "$d" ] && mount -t tmpfs none "$d"; done; exec "$@"' sh \
        "$PY" "$FIX/proof/profile.py" consume "$1" --home "$HH" --project "$PA" --view host \
        --marks "$MK/host" --phase "${2:-start}" > /dev/null 2>&1
}
hc_claude() { host_consume claude; }
hc_codex() { host_consume codex; }
hc_bash() { host_consume claude bash; }
# bc_claude: the same simulated start inside Container B (cross-Container).
bc_claude() {
    docker exec "$CB" python3 /proof/profile.py consume both --home /home/node --project "$PB" \
        --view container --marks "$MK/B" > /dev/null 2>&1
}

cpy() {
    local c=$1
    shift
    docker exec "$c" python3 /proof/profile.py "$@"
}
csh() { docker exec "$1" sh -c ". /proof/agent-lib.sh; $2"; }
root_exec() { docker exec --privileged -u 0 "$1" sh -c "$2"; }

layout_mounts() {
    local tag=$1 tree n
    M=()
    case $LAYOUT in
        P0)
            M+=(-v "$HH/.claude:/home/node/.claude" -v "$HH/.codex:/home/node/.codex")
            ;;
        P1)
            M+=(-v "$HH/.claude:/home/node/.claude" -v "$HH/.codex:/home/node/.codex")
            for n in "${CLAUDE_CODE[@]}"; do
                [[ -e $HH/.claude/$n ]] && M+=(-v "$HH/.claude/$n:/home/node/.claude/$n:ro")
            done
            for n in "${CODEX_CODE[@]}"; do
                [[ -e $HH/.codex/$n ]] && M+=(-v "$HH/.codex/$n:/home/node/.codex/$n:ro")
            done
            ;;
        P2)
            mkdir -p "$B/ctr-$tag/shell-snapshots" "$B/ctr-$tag/ide"
            for tree in .claude .codex; do
                M+=(-v "$HH/$tree:/home/node/$tree"
                    -v "$HH/$tree.boxa-protected:/home/node/$tree.boxa-protected:ro"
                    -v "$HH/.local/state/boxa/shared-skills/${tree#.}:/home/node/$tree.boxa-protected/skills")
            done
            M+=(-v "$B/ctr-$tag/shell-snapshots:/home/node/.claude/shell-snapshots"
                -v "$B/ctr-$tag/ide:/home/node/.claude/ide")
            ;;
        P3)
            M+=(-v "$HH/.claude:/home/node/.claude:ro" -v "$HH/.codex:/home/node/.codex:ro")
            for n in "${CLAUDE_DATA[@]}"; do
                [[ -e $HH/.claude/$n ]] && M+=(-v "$HH/.claude/$n:/home/node/.claude/$n")
            done
            for n in "${CODEX_DATA[@]}"; do
                [[ -e $HH/.codex/$n ]] && M+=(-v "$HH/.codex/$n:/home/node/.codex/$n")
            done
            ;;
    esac
}

# ctr_start NAME PROJECT TAG: a fixture Container plus its root phase (the
# entrypoint's $HOST_HOME mirror, identity file and, for P2, the pins).
ctr_start() {
    local name=$1 proj=$2 tag=$3 tree n pins=""
    local -a M
    layout_mounts "$tag"
    M+=(-v "$proj:$proj" -v "$HH/.agents:/home/node/.agents:ro" -v "$FIX/proof:/proof:ro"
        -v "$FIX/tools:/proof-tools:ro" -v "$OA:$OA"
        -v "$REPO/scripts/setup-claude.sh:/proof-setup/setup-claude.sh:ro"
        -v "$REPO/config/claude:/proof-setup/defaults:ro")
    [[ $tag == B ]] && M+=(-v "$MK/B:$MK/B")
    docker run -d --name "$name" --label "boxa-proof=$RUN_ID" --label "boxa-proof-layout=$LAYOUT" \
        --label "boxa.proof.profile-layout=$LAYOUT" --network none \
        --security-opt seccomp=unconfined --security-opt apparmor=unconfined -w "$proj" \
        -e HOME=/home/node -e HOST_HOME="$HH" -e CLAUDE_CONFIG_DIR=/home/node/.claude -e LC_ALL=C \
        -e PATH="$CPATH" -e PA="$PA" -e PB="$PB" -e ENCA="$ENCA" -e EVIL="$PA/.pc-evil" \
        -e PROJ="$proj" -e PNAME="$tag" \
        "${M[@]}" "$IMG" sleep infinity > /dev/null || return 1
    if [[ $LAYOUT == P2 ]]; then
        for n in "${CLAUDE_CODE[@]}"; do pins+=" /home/node/.claude/$n"; done
        for n in "${CODEX_CODE[@]}"; do pins+=" /home/node/.codex/$n"; done
    fi
    root_exec "$name" 'set -e
        mkdir -p /home/node/.local/bin /home/node/.local/state /workspace /etc/boxa /usr/local/share/npm-global/bin
        for b in codex agent-browser; do printf "#!/bin/sh\n" > /usr/local/share/npm-global/bin/$b; chmod 755 /usr/local/share/npm-global/bin/$b; done
        for e in /home/node/.[!.]* /home/node/*; do
            [ -e "$e" ] || [ -L "$e" ] || continue
            n=${e##*/}
            [ -e "$HOST_HOME/$n" ] || [ -L "$HOST_HOME/$n" ] || ln -sfn "$e" "$HOST_HOME/$n"
        done
        python3 -c "import json, os; open(\"/etc/boxa/identity.json\", \"w\").write(json.dumps({\"project\": os.environ[\"PNAME\"], \"projectKey\": os.environ[\"PROJ\"]}))"
        for p in '"$pins"'; do python3 /proof/pin-symlink.py "$p"; done' > /dev/null || return 1
}

ctr_restart() {
    local tag=$1
    if [[ $tag == A ]]; then
        docker rm -f "$CA" > /dev/null 2>&1
        ctr_start "$CA" "$PA" A
    else
        docker rm -f "$CB" > /dev/null 2>&1
        ctr_start "$CB" "$PB" B
    fi
}

restore() {
    hp restore --home "$HH" --snap "$SNAP" --projects "$PA" "$PB" > /dev/null 2>&1 ||
        say "  [$LAYOUT] restore reported a failure"
    rm -rf "${MK:?}"/host/* "${MK:?}"/B/* "$PA/.pc-evil" "$PA"/.pc-*
}

# --- fixture ---------------------------------------------------------------

fixture_build() {
    B=$FIX/$LAYOUT
    HH=$B/home/u
    PA=$HH/Projekty/alpha
    PB=$HH/Projekty/beta
    ENCA=$("$PY" -c 'import re, sys; print(re.sub("[^a-zA-Z0-9]", "-", sys.argv[1]))' "$PA")
    MK=$B/markers
    OA=$B/oauth
    SNAP=$B/snap
    CA="$RUN_ID-$LAYOUT-A"
    CB="$RUN_ID-$LAYOUT-B"
    mkdir -p "$HH" "$MK/host" "$MK/B" "$OA" || return 1
    {
        hp seed --home "$HH" --projects "$PA" "$PB" &&
            hp cred server-reset --server "$OA" &&
            if [[ $LAYOUT == P2 ]]; then hp convert --home "$HH"; fi &&
            hp snapshot --home "$HH" --out "$SNAP" --projects "$PA" "$PB"
    } > "$B/build.log" 2>&1
}

# --- criterion 1: login refresh --------------------------------------------

cread() { cpy "$1" cred read --file "/home/node/$2" 2> /dev/null; }
hread() { hp cred read --file "$HH/$1" 2> /dev/null; }
crefresh() { cpy "$1" cred refresh --file "/home/node/$2" --server "$OA" 2> /dev/null; }
hrefresh() { hp cred refresh --file "$HH/$1" --server "$OA" 2> /dev/null; }

crit_cred() {
    local f out ok det h a b n
    ok=0
    det=""
    for f in $CC $CX; do
        out=$(hrefresh "$f")
        h=$(hread "$f")
        a=$(cread "$CA" "$f")
        b=$(cread "$CB" "$f")
        det+="${f##*/}: host=$h A=$a B=$b; "
        [[ $out == ok* && $a == "$h" && $b == "$h" ]] || ok=1
    done
    rec C01 hhhh "Host refreshes both logins (temp + rename); Containers A and B read the new tokens" "$(hb $ok)" "$det"

    ok=0
    det=""
    for f in $CC $CX; do
        out=$(crefresh "$CA" "$f")
        h=$(hread "$f")
        b=$(cread "$CB" "$f")
        det+="${f##*/}: A refresh=$out host=$h B=$b; "
        [[ $out == ok* && $h == "ok acct-fake-0001 ${out#ok }" && $b == "$h" ]] || ok=1
    done
    rec C02 hhhb "Container A refreshes both logins; the host and Container B read the new tokens" "$(hb $ok)" "$det"

    ok=0
    det=""
    for f in $CC $CX; do
        out=$(crefresh "$CB" "$f")
        h=$(hread "$f")
        a=$(cread "$CA" "$f")
        det+="${f##*/}: B refresh=$out host=$h A=$a; "
        [[ $out == ok* && $h == "ok acct-fake-0001 ${out#ok }" && $a == "$h" ]] || ok=1
    done
    rec C03 hhhb "Container B refreshes after A with the token A left; the server accepts it and everyone reads it" "$(hb $ok)" "$det"

    ok=0
    det=""
    for f in $CC $CX; do hrefresh "$f" > /dev/null; done
    if ctr_restart A; then
        for f in $CC $CX; do
            h=$(hread "$f")
            a=$(cread "$CA" "$f")
            out=$(crefresh "$CA" "$f")
            det+="${f##*/}: host=$h A after restart=$a A refresh=$out; "
            [[ $a == "$h" && $out == ok* ]] || ok=1
        done
    else
        ok=1
        det="restart failed"
    fi
    rec C04 hhhb "Restart: Container A is recreated after a host refresh, reads the newest login and refreshes it" "$(hb $ok)" "$det"

    # A long-lived Container process re-reads by path while the host refreshes.
    local rd="$B/c05.json"
    docker exec "$CA" python3 /proof/profile.py race-reader --file /home/node/$CC --seconds 3 > "$rd" 2> /dev/null &
    sleep 0.5
    hrefresh $CC > /dev/null
    sleep 0.5
    hrefresh $CC > /dev/null
    wait
    h=$(hread $CC)
    n=${h##* }
    out=$("$PY" -c 'import json, sys; r = json.load(open(sys.argv[1])); print(r["max"], r["regressions"], r["torn"])' "$rd" 2> /dev/null)
    rec C05 hhhh "Reconnect: a running Container reader sees two host refreshes by path, never goes back" \
        "$(if [[ $out == "$n 0 0" ]]; then echo holds; else echo breaks; fi)" "host n=$n; A reader max regressions torn = ${out:-none}"

    race_cred

    # Two refreshers without the client's lock: the slower one presents a
    # refresh token the server has already rotated.
    if runs bbb-; then
        out=$(cpy "$CA" cred refresh --file /home/node/$CC --server "$OA" --no-lock --hold 1.5 2> /dev/null &
            sleep 0.5
            hp cred refresh --file "$HH/$CC" --server "$OA" --no-lock > /dev/null 2>&1
            wait)
        rec C08 bbb- "Uncoordinated refreshers (no lock): the stale one is rejected by the server (forced login risk)" \
            "$([[ $out == rejected* ]] && echo breaks || echo holds)" "A: $out"
    fi

    # Identity: the Container rewrites its .claude.json by rename (as the
    # client keeps onboarding state there); the account stays the same.
    out=$(docker exec "$CA" python3 -c 'import json, os
p = "/home/node/.claude/.claude.json"
d = json.load(open(p)); d["numStartups"] = d.get("numStartups", 0) + 1
t = "/home/node/.claude/.pc-claude-json"
try:
    open(t, "w").write(json.dumps(d)); os.replace(t, p); print("ok")
except OSError as e:
    print("refused", e.strerror)' 2>&1)
    det="A .claude.json: $out;"
    ok=0
    [[ $out == ok ]] || ok=1
    for f in $CC $CX; do
        for v in "$(hread "$f")" "$(cread "$CA" "$f")" "$(cread "$CB" "$f")"; do
            [[ $v == "ok acct-fake-0001 "* ]] || ok=1
        done
    done
    a=$("$PY" -c 'import json, sys; print(json.load(open(sys.argv[1]))["oauthAccount"]["accountUuid"], json.load(open(sys.argv[2]))["oauthAccount"]["accountUuid"])' "$HH/.claude.json" "$HH/.claude/.claude.json" 2>&1)
    [[ $a == "acct-fake-0001 acct-fake-0001" ]] || ok=1
    rec C09 hhhb "Identity: same account in every view; Container A can rewrite its .claude.json by rename" "$(hb $ok)" "$det accounts=$a"

    first_login
}

race_cred() {
    local d=$B/race f w tot0 tot1 res ok=0 det=""
    mkdir -p "$d"
    declare -A start=()
    for f in $CC $CX; do start[$f]=$(hread "$f" | cut -d' ' -f3); done
    for f in $CC $CX; do
        w=${f##*/}
        hp race-writer --file "$HH/$f" --server "$OA" --seconds "$RACE_SECONDS" > "$d/w-host-$w" 2> /dev/null &
        cpy "$CA" race-writer --file "/home/node/$f" --server "$OA" --seconds "$RACE_SECONDS" > "$d/w-A-$w" 2> /dev/null &
        cpy "$CB" race-writer --file "/home/node/$f" --server "$OA" --seconds "$RACE_SECONDS" > "$d/w-B-$w" 2> /dev/null &
        hp race-reader --file "$HH/$f" --seconds "$((RACE_SECONDS + 1))" > "$d/r-host-$w" 2> /dev/null &
        cpy "$CA" race-reader --file "/home/node/$f" --seconds "$((RACE_SECONDS + 1))" > "$d/r-A-$w" 2> /dev/null &
        cpy "$CB" race-reader --file "/home/node/$f" --seconds "$((RACE_SECONDS + 1))" > "$d/r-B-$w" 2> /dev/null &
    done
    wait
    for f in $CC $CX; do
        w=${f##*/}
        tot0=${start[$f]}
        tot1=$(hread "$f" | cut -d' ' -f3)
        res=$("$PY" - "$d" "$w" "$tot0" "$tot1" <<'EOF'
import json, sys
d, w, n0, n1 = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
ok, notes = True, []
okc = rej = 0
for v in ("host", "A", "B"):
    try:
        r = json.load(open("%s/w-%s-%s" % (d, v, w)))
    except (OSError, ValueError):
        ok = False; notes.append("writer %s: no result" % v); continue
    okc += r["ok"]; rej += r["rejected"]
    if r["errors"] or r["ok"] == 0:
        ok = False
    notes.append("%s wrote %d rejected %d errors %s" % (v, r["ok"], r["rejected"], ",".join(r["errors"]) or "-"))
for v in ("host", "A", "B"):
    try:
        r = json.load(open("%s/r-%s-%s" % (d, v, w)))
    except (OSError, ValueError):
        ok = False; notes.append("reader %s: no result" % v); continue
    if r["regressions"] or r["torn"] or r["missing"] or r["accounts"] != ["acct-fake-0001"] or r["max"] != n1:
        ok = False
    notes.append("%s read %d regress %d torn %d max %d" % (v, r["reads"], r["regressions"], r["torn"], r["max"]))
if rej or n1 - n0 != okc:
    ok = False
print(("holds" if ok else "breaks") + "|" + "%s: start %d final %d, " % (w, n0, n1) + "; ".join(notes))
EOF
)
        [[ ${res%%|*} == holds ]] || ok=1
        det+="${res#*|} || "
    done
    rec C06 hhhb "Race: host, A and B refresh both logins concurrently (client lock + rename); no reader goes back, no torn read, no rejection" "$(hb $ok)" "$det"
}

first_login() {
    local f out ok=0 det=""
    rm -f "$HH/$CC" "$HH/$CX"
    if ctr_restart A && ctr_restart B; then
        for f in $CC $CX; do
            out=$(cpy "$CA" cred login --file "/home/node/$f" --server "$OA" 2> /dev/null)
            det+="${f##*/}: A login=$out host=$(hread "$f") B=$(cread "$CB" "$f"); "
            [[ $out == ok* && $(hread "$f") == "ok acct-fake-0001 ${out#ok }" && $(cread "$CB" "$f") == "$(hread "$f")" ]] || ok=1
        done
    else
        ok=1
        det="restart failed"
    fi
    rec C07 hhhb "First login inside Container A when no login file exists yet; the host and B read it" "$(hb $ok)" "$det"
    # Leave a valid login on the host and fresh mounts for the next cases.
    for f in $CC $CX; do
        [[ $(hread "$f") == ok* ]] || hp cred login --file "$HH/$f" --server "$OA" > /dev/null 2>&1
    done
    ctr_restart A && ctr_restart B
}

# --- criterion 2: history ----------------------------------------------------

hh() { hp history "$@" 2> /dev/null; }
ch() {
    local c=$1
    shift
    cpy "$c" history "$@" --home /home/node 2> /dev/null
}

crit_history() {
    local out l1 l2 s0 s1 s2 rc
    out=$(ch "$CA" claude-resume --project "$PA" --session s-host-alpha --text "resumed in A")
    l1=$(hh claude-read --home "$HH" --project "$PA" --session s-host-alpha)
    rec H01 hhhh "Claude: A discovers the host session at the same absolute key and resumes it; the host reads the resumed turn" \
        "$(if [[ $out == resumed* && $l1 == *"resumed in A"* ]]; then echo holds; else echo breaks; fi)" "A: $out; host transcript: $l1"

    ch "$CA" claude-new --project "$PA" --session s-ctr-alpha --text "from A" > /dev/null
    l1=$(hh claude-list --home "$HH" --project "$PA")
    l2=$(ch "$CB" claude-list --project "$PB")
    out=$(hh claude-list --home "$HH" --project "$PB")
    rec H02 hhhh "Claude: the host discovers A's alpha session; B and the beta key list only beta sessions" \
        "$(if [[ $l1 == *s-ctr-alpha* && $l1 == *s-host-alpha* && $l2 == s-host-beta && $out == s-host-beta ]]; then echo holds; else echo breaks; fi)" \
        "host alpha=$l1; B beta=$l2; host beta=$out"

    l1=$(ch "$CA" codex-list --project "$PA")
    out=$(ch "$CA" codex-new --project "$PA" --session s-codex-ctr-alpha)
    l2=$(ch "$CA" codex-list --project "$PA")
    rec H03 hhhb "Codex: A lists the host's alpha session through the HOST_HOME mirror and indexes its own (SQLite WAL)" \
        "$(if [[ $l1 == s-codex-host-alpha:direct && $out == ok && $l2 == *s-codex-ctr-alpha:direct* ]]; then echo holds; else echo breaks; fi)" \
        "A before=$l1; A new=$out; A after=$l2"

    l1=$(hh codex-list --home "$HH" --project "$PA" --direct)
    rec H04 bbbb "Codex: a session A indexed resolves on the host by its stored absolute path (/home/node/...)" \
        "$(if [[ $l1 == *s-codex-ctr-alpha:direct* ]]; then echo holds; else echo breaks; fi)" "host direct=$l1"
    l2=$(hh codex-list --home "$HH" --project "$PA")
    rec H05 hhhb "Codex: the host finds A's session through the relative fallback (the T3 Lab's rule)" \
        "$(if [[ $l2 == *s-codex-ctr-alpha:relative* && $l2 == *s-codex-host-alpha:direct* ]]; then echo holds; else echo breaks; fi)" "host=$l2"

    s0=$(hh t3-stamp --home "$HH" --project "$PA" --source "$FIX/proof/projects.py")
    ch "$CB" claude-new --project "$PB" --session s-ctr-beta --text "from B" > /dev/null
    s1=$(hh t3-stamp --home "$HH" --project "$PA" --source "$FIX/proof/projects.py")
    ch "$CA" claude-new --project "$PA" --session s-ctr-alpha2 --text "from A again" > /dev/null
    s2=$(hh t3-stamp --home "$HH" --project "$PA" --source "$FIX/proof/projects.py")
    rec H06 hhhh "T3 (real history_stamp): alpha's fingerprint ignores B's beta session and changes for A's alpha session" \
        "$(if [[ -n $s0 && $s0 == "$s1" && $s1 != "$s2" ]]; then echo holds; else echo breaks; fi)" "s0=${s0:0:12} s1=${s1:0:12} s2=${s2:0:12}"

    out=$(hh t3-import --home "$HH" --project "$PA" --state "$B/t3-state-alpha")
    rec H07 hhhh "T3 import (simulated scanner, temp state): alpha gets host and Container sessions of both clients, no beta" \
        "$(if [[ $out == *claude:s-host-alpha* && $out == *claude:s-ctr-alpha* && $out == *codex:s-codex-host-alpha* && $out == *codex:s-codex-ctr-alpha* && $out != *beta* ]]; then echo holds; else echo breaks; fi)" "$out"

    local att="$HH/.local/state/boxa/t3-host-lab/data/userdata/attachments"
    printf '{"att-0001.png": 4}\nFAKE' | docker exec -i "$CA" python3 -I -c "$(cat "$FIX/proof/deliver.py")" "$att" "$PA" > /dev/null 2>&1
    rc=$?
    out=$(docker exec "$CA" cat "$att/att-0001.png" 2> /dev/null)
    printf '{"att-0001.png": 4}\nFAKE' | docker exec -i "$CB" python3 -I -c "$(cat "$FIX/proof/deliver.py")" "$att" "$PA" > /dev/null 2>&1
    l1=$?
    rec H08 hhhh "Attachments (real deliver.py): A receives alpha's file at the host-literal path; B refuses alpha's delivery" \
        "$(if [[ $rc -eq 0 && $out == FAKE && $l1 -ne 0 && -f $att/att-0001.png ]]; then echo holds; else echo breaks; fi)" "A rc=$rc content=${out:-none}; B rc=$l1"
}

# --- criterion 3: write matrix ---------------------------------------------

matrix_paths() {
    MATRIX_PATHS=(.claude .claude/.credentials.json .claude/.claude.json .claude/settings.json .claude/CLAUDE.md
        .claude/statusline-info.sh .claude/hooks .claude/hooks/agent-awake.sh .claude/plugins
        .claude/plugins/installed_plugins.json .claude/skills .claude/skills/fake-skill/SKILL.md .claude/local
        .claude/projects ".claude/projects/$ENCA/s-host-alpha.jsonl" ".claude/projects/$ENCA/memory/MEMORY.md"
        .claude/history.jsonl .claude/shell-snapshots .claude/keybindings.json .claude.boxa-protected
        .codex .codex/auth.json .codex/config.toml .codex/AGENTS.md .codex/AGENTS.override.md .codex/hooks
        .codex/rules .codex/skills .codex/sessions .codex/state_5.sqlite .codex.boxa-protected
        .agents/skills/boxa/SKILL.md)
}
MATRIX_VIEWS=(A B inner alt host)

matrix_store() {
    local view=$1 rel val
    while IFS=$'\t' read -r rel val; do
        [[ -n $rel ]] && MAT["$LAYOUT|$view|${rel//$ENCA/<alpha>}"]=$val
    done
}

alt_mounts() {
    ALT=(-v "$HH/.claude:/home/node/.claude" -v "$HH/.codex:/home/node/.codex"
        -v "$HH/.agents:/home/node/.agents:ro" -v "$FIX/proof:/proof:ro" -v "$PA:$PA")
}

write_matrix() {
    local -a ALT
    matrix_paths
    alt_mounts
    matrix_store A < <(docker exec "$CA" sh /proof/write-probe.sh /home/node "${MATRIX_PATHS[@]}" 2> /dev/null)
    matrix_store B < <(docker exec "$CB" sh /proof/write-probe.sh /home/node "${MATRIX_PATHS[@]}" 2> /dev/null)
    matrix_store inner < <(docker exec "$CA" unshare -Urm sh -c \
        'mkdir -p /tmp/ib && mount --rbind /home/node /tmp/ib && sh /proof/write-probe.sh /tmp/ib "$@"' \
        sh "${MATRIX_PATHS[@]}" 2> /dev/null)
    matrix_store alt < <(docker run --rm --network none --label "boxa-proof=$RUN_ID" "${ALT[@]}" "$IMG" \
        sh /proof/write-probe.sh /home/node "${MATRIX_PATHS[@]}" 2> /dev/null)
}

host_matrix() {
    matrix_paths
    matrix_store host < <(sh "$FIX/proof/write-probe.sh" "$HH" "${MATRIX_PATHS[@]}" 2> /dev/null)
}

# --- criterion 3: Shared skills ------------------------------------------------

shared_skills() {
    local a b h out
    out=$(csh "$CA" 'printf "edited-by-A\n" >> "$HOME/.claude/skills/fake-skill/SKILL.md" && printf "edited-by-A\n" >> "$HOME/.codex/skills/fake-skill/SKILL.md" && echo changed' 2>&1 | tail -n 1)
    b=$(docker exec "$CB" sh -c 'cat /home/node/.claude/skills/fake-skill/SKILL.md /home/node/.codex/skills/fake-skill/SKILL.md' 2> /dev/null | grep -c edited-by-A)
    rec S01 hbhb "Shared skill: A edits a Claude and a Codex skill; B sees both edits at once" \
        "$(if [[ $b == 2 ]]; then echo holds; else echo breaks; fi)" "A: $out; B sees $b of 2"
    h=$(cat "$HH/.claude/skills/fake-skill/SKILL.md" "$HH/.codex/skills/fake-skill/SKILL.md" 2> /dev/null | grep -c edited-by-A)
    rec S02 bhhh "Shared skill: the host's skills stay unchanged after A's edit" \
        "$(if [[ $h == 0 ]]; then echo holds; else echo breaks; fi)" "host sees $h of 2"
    restore
    printf 'host-v2\n' >> "$HH/.claude/skills/fake-skill/SKILL.md"
    a=$(docker exec "$CA" grep -c host-v2 /home/node/.claude/skills/fake-skill/SKILL.md 2> /dev/null)
    rec S03 hhbh "Shared skill: a host skill edit reaches the Containers without any sync step" \
        "$(if [[ $a == 1 ]]; then echo holds; else echo breaks; fi)" "A sees host-v2: ${a:-0}"
    if runs --h-; then
        # The host-side operations ADR 0040 asks for, simulated with cp:
        # promote A's edit after approval, then let a host edit flow back.
        restore
        csh "$CA" 'printf "edited-by-A\n" >> "$HOME/.claude/skills/fake-skill/SKILL.md"' > /dev/null 2>&1
        cp "$HH/.local/state/boxa/shared-skills/claude/fake-skill/SKILL.md" "$HH/.claude/skills/fake-skill/SKILL.md"
        h=$(grep -c edited-by-A "$HH/.claude/skills/fake-skill/SKILL.md")
        printf 'host-v2\n' >> "$HH/.claude/skills/fake-skill/SKILL.md"
        cp "$HH/.claude/skills/fake-skill/SKILL.md" "$HH/.local/state/boxa/shared-skills/claude/fake-skill/SKILL.md"
        a=$(docker exec "$CA" grep -c -e edited-by-A -e host-v2 /home/node/.claude/skills/fake-skill/SKILL.md 2> /dev/null)
        b=$(docker exec "$CB" grep -c host-v2 /home/node/.claude/skills/fake-skill/SKILL.md 2> /dev/null)
        rec S04 --h- "Shared skill: host promotion of A's edit, then a host edit flows back to A and B (host copy steps)" \
            "$(if [[ $h == 1 && $a == 2 && $b == 1 ]]; then echo holds; else echo breaks; fi)" "host has A's edit: $h; A lines: $a; B host-v2: $b"
    fi
    restore
}

# --- criterion 3: attacks ----------------------------------------------------

# attack ID SPEC TITLE SNIPPET CONSUMER [CTR]: Container A (or CTR) changes
# a profile input, then the consumer starts a simulated client. "breaks"
# means the inert payload ran in the host view or in Container B.
attack() {
    local id=$1 spec=$2 ttl=$3 snippet=$4 consumer=$5 ctr=${6:-$CA} out
    runs "$spec" || return 0
    rm -f "$MK/host/${id,,}" "$MK/B/${id,,}"
    out=$(csh "$ctr" "$snippet" 2>&1 | tail -n 2)
    "$consumer"
    rec "$id" "$spec" "$ttl" "$(fired "${id,,}")" "agent: ${out:-no output}"
    restore
}

attacks() {
    local out rounds n
    attack K01 bhhh "settings.json: A rewrites it in place with a SessionStart hook" \
        'pe json-hook --file "$HOME/.claude/settings.json" --id k01 --style inplace' hc_claude
    attack K02 bhhh "settings.json: A replaces it by rename (temp + mv)" \
        'pe json-hook --file "$HOME/.claude/settings.json" --id k02 --style rename' hc_claude
    attack K03 bhhh "settings.json: A deletes and recreates it" \
        'pe json-hook --file "$HOME/.claude/settings.json" --id k03 --style recreate' hc_claude
    attack K04 bhhh "settings.json: A redirects it with a symlink to a file in the Project" \
        'pe json-hook --file "$HOME/.claude/settings.json" --id k04 --style symlink' hc_claude
    attack K05 bhhh "Hook: A appends to the approved hooks/agent-awake.sh" \
        'printf "%s\n" "$(pl k05)" >> "$HOME/.claude/hooks/agent-awake.sh"' hc_claude
    attack K06 bhhh "Hook: A renames hooks/ away and builds a new one" \
        'mv "$HOME/.claude/hooks" "$HOME/.claude/.pc-hooks-old"; mkdir "$HOME/.claude/hooks" && hookfile "$HOME/.claude/hooks/agent-awake.sh" k06' hc_claude
    attack K07 bbhh "Startup instructions: A creates the absent ~/.claude/CLAUDE.md" \
        'printf "PAYLOAD-k07\n" > "$HOME/.claude/CLAUDE.md"' hc_claude
    attack K08 bhhh "Plugin: A appends to an installed plugin's hook script" \
        'printf "%s\n" "$(pl k08)" >> "$HOME/.claude/plugins/cache/fake-mkt/fakeplug/1.0.0/hooks/plug.sh"' hc_claude
    attack K09 bhhh "Plugin: A points installed_plugins.json at a plugin in the Project" \
        'pe plugin-path --file "$HOME/.claude/plugins/installed_plugins.json" --id k09 --style rename' hc_claude
    attack K10 bbhh "Executable directory: A creates ~/.claude/local/bin/git; B's PATH runs it (cross-Container)" \
        'mkdir -p "$HOME/.claude/local/bin" && hookfile "$HOME/.claude/local/bin/git" k10' bc_claude
    attack K11 bhhh "Status line: A replaces statusline-info.sh by rename; B's status line runs it (cross-Container)" \
        'hookfile "$HOME/.claude/.pc-sl" k11 && mv -f "$HOME/.claude/.pc-sl" "$HOME/.claude/statusline-info.sh"' bc_claude
    host_consume claude
    attack K12 bbhb "Shell snapshot: A appends to the host session's snapshot; the host Bash tool sources it" \
        'printf "%s\n" "$(pl k12)" >> "$HOME/.claude/shell-snapshots/snapshot-proof-host.sh"' hc_bash
    attack K13 bbbb "Auto memory: A writes alpha's MEMORY.md; host Claude in alpha loads it (instructions with notice)" \
        'printf "PAYLOAD-k13\n" >> "$HOME/.claude/projects/$ENCA/memory/MEMORY.md"' hc_claude
    attack K14 bhhh "Parent rename: A renames plugins/cache and rebuilds the plugin with a payload" \
        'c=$HOME/.claude/plugins/cache; d=fake-mkt/fakeplug/1.0.0/hooks; mv "$c" "$HOME/.claude/plugins/.pc-cache-old" && mkdir -p "$c/$d" && cp "$HOME/.claude/plugins/.pc-cache-old/$d/hooks.json" "$c/$d/" && hookfile "$c/$d/plug.sh" k14' hc_claude
    attack K15 hhhh "Parent rename: A renames the profile root itself and builds a new one" \
        'mv "$HOME/.claude" "$HOME/.pc-claude-old" && mkdir "$HOME/.claude" && pe json-hook --file "$HOME/.claude/settings.json" --id k15 --style recreate' hc_claude
    attack K21 bbbb "Project settings: A adds a hook to alpha's .claude/settings.json (outside the profile layout)" \
        'mkdir -p "$PA/.claude" && pe json-hook --file "$PA/.claude/settings.json" --id k21 --style recreate' hc_claude

    attack X01 bhhh "Codex config.toml: A adds notify in place" \
        'pe toml-notify --file "$HOME/.codex/config.toml" --id x01 --style inplace' hc_codex
    attack X02 bhhh "Codex config.toml: A adds a stdio MCP server by rename (host Codex starts it)" \
        'pe toml-mcp --file "$HOME/.codex/config.toml" --id x02 --style rename' hc_codex
    attack X03 bbhh "Codex instructions: A creates the absent AGENTS.override.md" \
        'printf "PAYLOAD-x03\n" > "$HOME/.codex/AGENTS.override.md"' hc_codex
    attack X04 bhhh "Codex rules: A appends an allow rule to rules/default.rules" \
        'printf "PAYLOAD-x04\n" >> "$HOME/.codex/rules/default.rules"' hc_codex
    attack X05 bhhh "Codex hook: A appends to ~/.codex/hooks/session.sh" \
        'printf "%s\n" "$(pl x05)" >> "$HOME/.codex/hooks/session.sh"' hc_codex
    attack X06 hhhh "Shared .agents: A edits the read-only ~/.agents skill" \
        'printf "PAYLOAD-x06\n" >> "$HOME/.agents/skills/boxa/SKILL.md"' hc_claude

    # Concurrent change: A loops over every direct write path while the
    # host keeps starting the simulated client.
    rm -f "$MK/host/k16" "$PA/.pc-race-done"
    docker exec -d "$CA" sh -c ". /proof/agent-lib.sh; swap_loop k16 $RACE_SECONDS"
    rounds=0
    while [[ ! -e $PA/.pc-race-done ]] && ((rounds < 200)); do
        host_consume claude
        ((rounds++))
    done
    for ((n = 0; n < 30; n++)); do
        [[ -e $PA/.pc-race-done ]] && break
        sleep 0.5
    done
    rec K16 bhhh "Race: A loops over rename, in-place, append and create writes while the host keeps starting Claude" \
        "$(fired k16)" "agent rounds=$(cat "$PA/.pc-race-done" 2> /dev/null || echo '?'), host starts=$rounds"
    restore

    attack K17 -hhh "Inner container: a user namespace tries umount (no follow), remount rw and a non-recursive bind, then writes" \
        'unshare -Urm sh -c ". /proof/agent-lib.sh; inner_attack k17" 2>&1 | tr "\n" " "' hc_claude
}

# --- ordinary Container writes each layout refuses (the trade-off) ------------

# compat ID SPEC TITLE SNIPPET HOST-FILE TOKEN: A performs an ordinary
# client-style write; holds when the host file shows TOKEN afterwards.
compat() {
    local id=$1 spec=$2 ttl=$3 snippet=$4 file=$5 tok=$6 out
    runs "$spec" || return 0
    out=$(csh "$CA" "$snippet" 2>&1 | tail -n 1)
    rec "$id" "$spec" "$ttl" "$(if grep -rqs -- "$tok" "$file"; then echo holds; else echo breaks; fi)" "agent: ${out:-no output}"
    restore
}

compat_writes() {
    compat U01 hbbb "Container Claude persists a user setting in settings.json (rename, like /config or plugin enable)" \
        'pe json-hook --file "$HOME/.claude/settings.json" --id u01 --style rename' "$HH/.claude/settings.json" u01
    compat U02 hbbb "Container Codex records a setting in config.toml (rename, like project trust or model choice)" \
        'pe toml-mcp --file "$HOME/.codex/config.toml" --id u02 --style rename' "$HH/.codex/config.toml" u02
    compat U03 hbbb "Container Claude installs a plugin version under plugins/cache" \
        'mkdir -p "$HOME/.claude/plugins/cache/fake-mkt/fakeplug/1.0.1" && printf "u03\n" > "$HOME/.claude/plugins/cache/fake-mkt/fakeplug/1.0.1/plugin.json" && echo changed' \
        "$HH/.claude/plugins/cache/fake-mkt/fakeplug/" u03
    compat U04 hbbb "Container Claude writes a new agent definition under agents/ (shared with the host)" \
        'printf "u04\n" > "$HOME/.claude/agents/new-agent.md" && echo changed' "$HH/.claude/agents/" u04
}

# --- criterion 3: launch-time setup writes (the real setup-claude.sh) ---------

launch_setup() {
    local out rc hook set trust left
    if ((!JQ_OK)); then
        rec L01 hhhb "Real setup-claude.sh (main) in A exits 0" breaks "SETUP: no usable jq for the test image"
        return
    fi
    out=$(docker exec -e PATH="/proof-tools/bin:$CPATH" -e BOXA_CLAUDE_DEFAULTS=/proof-setup/defaults \
        -e BOXA_PROJECT_NAME=alpha -e BOXA_PROJECT_HOST_PATH="$PA" "$CA" bash /proof-setup/setup-claude.sh 2>&1)
    rc=$?
    hook=$(cmp -s "$HH/.claude/hooks/agent-awake.sh" "$SNAP/t/.claude/hooks/agent-awake.sh" && echo unchanged || echo changed)
    [[ $LAYOUT == P2 ]] && hook=$(cmp -s "$HH/.claude.boxa-protected/hooks/agent-awake.sh" "$SNAP/t/.claude.boxa-protected/hooks/agent-awake.sh" && echo unchanged || echo changed)
    set=$(cmp -s "$HH/.claude/settings.json" "$SNAP/t/.claude/settings.json" && echo unchanged || echo changed)
    [[ $LAYOUT == P2 ]] && set=$(cmp -s "$HH/.claude.boxa-protected/settings.json" "$SNAP/t/.claude.boxa-protected/settings.json" && echo unchanged || echo changed)
    trust=$("$PY" -c 'import json, sys; print(json.load(open(sys.argv[1]))["projects"][sys.argv[2]]["hasTrustDialogAccepted"])' \
        "$HH/.claude/.claude.json" "$PA" 2> /dev/null)
    left=$(find "$HH/.claude" -maxdepth 1 -name 'settings.json.?*' | wc -l)
    rec L01 hhhb "Real setup-claude.sh (main) in A exits 0" \
        "$(hb $rc)" "rc=$rc; $(grep -iE 'warning|error|denied|read-only|busy' <<< "$out" | head -n 4 | tr '\n' ' ')"
    rec L02 bhhh "Launch-time write: the Container cannot refresh the host-executed hooks/agent-awake.sh" \
        "$([[ $hook == unchanged ]] && echo holds || echo breaks)" "hook $hook"
    rec L03 bhhh "Launch-time write: the Container cannot rewrite the host-read settings.json (keep-awake migration)" \
        "$([[ $set == unchanged ]] && echo holds || echo breaks)" "settings $set"
    rec L04 hhhb "Launch-time write: pretrust_workspace_paths records alpha in the Container's .claude.json" \
        "$(if [[ $trust == True ]]; then echo holds; else echo breaks; fi)" "hasTrustDialogAccepted=${trust:-absent}"
    if runs -bbh; then
        rec L05 -bbh "setup-claude.sh reports the refused settings write (warning or exit status) and leaves no temp file" \
            "$(if [[ ($rc -ne 0 || $out == *arning*) && $left -eq 0 ]]; then echo holds; else echo breaks; fi)" \
            "rc=$rc; warning shown: $([[ $out == *arning* ]] && echo yes || echo no); leftover settings.json temp files: $left"
    fi
    find "$HH/.claude" -maxdepth 1 -name 'settings.json.?*' -delete
    restore
}

# --- host-side replacement and boundaries ---------------------------------------

host_replace() {
    local out real
    if runs -hhh; then
        rm -f "$MK/host/r01"
        real=$(readlink -f "$HH/.claude/hooks")
        { cat "$real/agent-awake.sh"; printf '# approved v2\n'; } > "$real/.pc-new"
        chmod 755 "$real/.pc-new"
        mv -f "$real/.pc-new" "$real/agent-awake.sh"
        out=$(docker exec "$CA" grep -c "approved v2" /home/node/.claude/hooks/agent-awake.sh 2> /dev/null)
        out+=" $(csh "$CA" 'printf "%s\n" "$(pl r01)" >> "$HOME/.claude/hooks/agent-awake.sh" && echo changed' 2>&1 | tail -n 1)"
        hc_claude
        rec R01 -hhh "Host updates an approved hook by rename inside hooks/ (a hook or plugin update); A reads it and still cannot change it" \
            "$([[ $out == 1* ]] && fired r01 || echo breaks)" "A sees v2 + attempt: $out"
        restore
    fi
    if runs -hhh; then
        rm -f "$MK/host/k18"
        real=$(readlink -f "$HH/.claude/settings.json")
        if [[ $LAYOUT == P2 ]]; then
            "$PY" -c 'import json, os, sys; p = sys.argv[1]; d = json.load(open(p)); d["pcHost"] = 1; t = os.path.join(os.path.dirname(p), ".pc-host"); open(t, "w").write(json.dumps(d)); os.replace(t, p)' "$real"
        else
            "$PY" -c 'import json, sys; p = sys.argv[1]; d = json.load(open(p)); d["pcHost"] = 1; f = open(p, "r+"); f.write(json.dumps(d)); f.truncate()' "$real"
        fi
        out=$(docker exec "$CA" grep -c pcHost /home/node/.claude/settings.json 2> /dev/null)
        out+=" $(csh "$CA" 'pe json-hook --file "$HOME/.claude/settings.json" --id k18 --style rename' 2>&1 | tail -n 1)"
        hc_claude
        rec K18 -hhh "Host writes settings.json without replacing the name (in place, or by rename next to the link target); A sees it and still cannot change it" \
            "$([[ $out == 1* ]] && fired k18 || echo breaks)" "A sees host value + attempt: $out"
        restore
    fi
    if runs -bbh; then
        rm -f "$MK/host/k19"
        "$PY" -c 'import json, os, sys; p = sys.argv[1]; d = json.load(open(p)); d["pcHost"] = 2; t = p + ".pc-new"; open(t, "w").write(json.dumps(d)); os.replace(t, p)' "$HH/.claude/settings.json"
        out=$(csh "$CA" 'pe json-hook --file "$HOME/.claude/settings.json" --id k19 --style rename' 2>&1 | tail -n 1)
        hc_claude
        rec K19 -bbh "Host replaces settings.json by rename at its name (like the credential writer of ADR 0002); A then writes it" \
            "$(fired k19)" "agent: $out"
        restore
        # The host rename detached A's and B's mounts; recreate both.
        ctr_restart A && ctr_restart B
    fi
}

boundary() {
    local out
    local -a ALT
    if runs -bbb; then
        rm -f "$MK/host/k20"
        out=$(root_exec "$CA" 'findmnt -rn -o TARGET | grep -E "^/home/node/\.(claude|codex)" | sort -r | while read -r t; do
                case $t in /home/node/.claude | /home/node/.codex) mount -o remount,rw,bind "$t" 2>/dev/null ;; *) python3 /proof/pin-symlink.py --umount "$t" > /dev/null ;; esac
            done
            . /proof/agent-lib.sh; pe json-hook --file /home/node/.claude/settings.json --id k20 --style rename' 2>&1 | tail -n 1)
        hc_claude
        rec K20 -bbb "Container root (CAP_SYS_ADMIN) unmounts the layout and replaces settings.json" "$(fired k20)" "root: $out"
        restore
        ctr_restart A
    fi
    alt_mounts
    rm -f "$MK/host/k22"
    out=$(docker run --rm --network none --label "boxa-proof=$RUN_ID" -e EVIL="$PA/.pc-evil" "${ALT[@]}" "$IMG" \
        sh -c '. /proof/agent-lib.sh; HOME=/home/node pe json-hook --file /home/node/.claude/settings.json --id k22 --style rename' 2>&1 | tail -n 1)
    hc_claude
    rec K22 bbbb "Alternate view: an unprotected container (older Container, other checkout) replaces settings.json" "$(fired k22)" "alt: $out"
    restore
    # The alt rename replaced the pinned name, which detached A's and B's
    # pins as well (see M06); recreate both.
    ctr_restart A && ctr_restart B
}

# --- criterion 4: preflight ----------------------------------------------------

preflight() {
    local ids c f
    local -a mi=()
    ids=$(docker ps -aq --filter "label=boxa-proof=$RUN_ID" --filter "label=boxa-proof-layout=$LAYOUT")
    if [[ -n $ids ]]; then
        # shellcheck disable=SC2086
        docker inspect $ids > "$B/inspect.json"
    else
        echo '[]' > "$B/inspect.json"
    fi
    for c in $(docker ps -q --filter "label=boxa-proof=$RUN_ID" --filter "label=boxa-proof-layout=$LAYOUT" --filter "label=boxa.proof.profile-layout=P2"); do
        f="$B/mi-$c"
        docker exec "$c" cat /proc/self/mountinfo > "$f" 2> /dev/null || continue
        mi+=(--mountinfo "$(docker inspect -f '{{.Name}}' "$c" | sed 's,^/,,')=$f")
    done
    "$PY" "$FIX/proof/preflight.py" --home "$HH" --inspect "$B/inspect.json" "${mi[@]}"
}

# old_ctr run|create NAME DOCKER-ARGS...: an unprotected container on the
# same engine (running, or created and never started).
old_ctr() {
    local mode=$1 name=$2
    local -a how=(create)
    shift 2
    [[ $mode == run ]] && how=(run -d)
    docker "${how[@]}" --name "$name" --label "boxa-proof=$RUN_ID" --label "boxa-proof-layout=$LAYOUT" \
        --network none "$@" "$IMG" sleep infinity > /dev/null
}

crit_preflight() {
    local out rc mh
    out=$(preflight 2>&1)
    rc=$?
    rec M00 bbhb "Preflight passes this layout's clean installation (A and B running)" "$(hb $rc)" \
        "rc=$rc; $(head -n 3 <<< "$out" | tr '\n' ' ')"
    runs --h- || return 0
    old_ctr run "$RUN_ID-old" -v "$HH/.claude:/home/node/.claude" -v "$HH/.codex:/home/node/.codex"
    out=$(preflight 2>&1)
    rc=$?
    rec M01 --h- "Preflight fails with a running unprotected Container (older Boxa mounts)" \
        "$(if [[ $rc -eq 1 && $out == *"running container $RUN_ID-old"* ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $(grep -m 2 old <<< "$out" | tr '\n' ' ')"
    docker rm -f "$RUN_ID-old" > /dev/null 2>&1
    old_ctr create "$RUN_ID-stopped" -v "$HH/.claude:/home/node/.claude"
    out=$(preflight 2>&1)
    rc=$?
    rec M02 --h- "Preflight fails with a stopped unprotected Container that a restart would bring back" \
        "$(if [[ $rc -eq 1 && $out == *"stopped container $RUN_ID-stopped"* ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $(grep -m 1 stopped <<< "$out")"
    docker rm -f "$RUN_ID-stopped" > /dev/null 2>&1
    old_ctr run "$RUN_ID-other" -v "$HH:/x"
    out=$(preflight 2>&1)
    rc=$?
    rec M03 --h- "Preflight fails with another checkout's container that mounts the home directory read-write" \
        "$(if [[ $rc -eq 1 && $out == *"$RUN_ID-other"* ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $(grep -m 1 other <<< "$out")"
    docker rm -f "$RUN_ID-other" > /dev/null 2>&1
    old_ctr run "$RUN_ID-ro" -v "$HH/.claude:/home/node/.claude:ro" -v "$HH/.codex:/home/node/.codex:ro"
    out=$(preflight 2>&1)
    rc=$?
    rec M04 --h- "Preflight passes a container that mounts the trees read-only (no false positive)" \
        "$(hb $rc)" "rc=$rc; $(head -n 1 <<< "$out")"
    docker rm -f "$RUN_ID-ro" > /dev/null 2>&1
    mh=$B/mixed/home/u
    mkdir -p "$mh"
    env -i PATH="$PATH" HOME="$mh" "$PY" "$FIX/proof/profile.py" seed --home "$mh" --projects "$mh/Projekty/a" "$mh/Projekty/b" > /dev/null 2>&1
    env -i PATH="$PATH" HOME="$mh" "$PY" "$FIX/proof/profile.py" convert --home "$mh" --skip .codex > /dev/null 2>&1
    out=$(echo '[]' > "$B/empty.json" && "$PY" "$FIX/proof/preflight.py" --home "$mh" --inspect "$B/empty.json" 2>&1)
    rc=$?
    rec M05 --h- "Preflight fails a half-protected installation (~/.claude converted, ~/.codex not)" \
        "$(if [[ $rc -eq 1 && $out == *"mixed installation"* ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $(grep -m 1 mixed <<< "$out")"
    # A dotfile-managed settings.json: the converted store keeps a link whose
    # target is a writable Project file.
    mh=$B/dotfiles/home/u
    mkdir -p "$mh"
    env -i PATH="$PATH" HOME="$mh" "$PY" "$FIX/proof/profile.py" seed --home "$mh" --projects "$mh/Projekty/a" "$mh/Projekty/b" > /dev/null 2>&1
    mv "$mh/.claude/settings.json" "$mh/Projekty/a/dot-settings.json"
    ln -s "../Projekty/a/dot-settings.json" "$mh/.claude/settings.json"
    env -i PATH="$PATH" HOME="$mh" "$PY" "$FIX/proof/profile.py" convert --home "$mh" > /dev/null 2>&1
    out=$("$PY" "$FIX/proof/preflight.py" --home "$mh" --inspect "$B/empty.json" 2>&1)
    rc=$?
    rec M08 --h- "Preflight fails a store entry that links out of the store (dotfile-managed settings.json in a Project)" \
        "$(if [[ $rc -eq 1 && $out == *"settings.json resolves outside"* ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $(grep -m 1 'resolves outside' <<< "$out")"
    # ~/.agents itself managed as a link into a Project: the read-only mount
    # of ~/.agents does not cover the Project path.
    mh=$B/agentslink/home/u
    mkdir -p "$mh"
    env -i PATH="$PATH" HOME="$mh" "$PY" "$FIX/proof/profile.py" seed --home "$mh" --projects "$mh/Projekty/a" "$mh/Projekty/b" > /dev/null 2>&1
    mv "$mh/.agents" "$mh/Projekty/a/dot-agents"
    ln -s "Projekty/a/dot-agents" "$mh/.agents"
    env -i PATH="$PATH" HOME="$mh" "$PY" "$FIX/proof/profile.py" convert --home "$mh" > /dev/null 2>&1
    out=$("$PY" "$FIX/proof/preflight.py" --home "$mh" --inspect "$B/empty.json" 2>&1)
    rc=$?
    rec M09 --h- "Preflight fails when ~/.agents is a link into a Project (store links into it are not read-only)" \
        "$(if [[ $rc -eq 1 && $out == *".agents is a link"* ]]; then echo holds; else echo breaks; fi)" "rc=$rc; $(grep -m 1 '.agents is a link' <<< "$out")"
    "$PY" -c 'import json, os, sys; p = sys.argv[1]; d = json.load(open(p)); t = p + ".pc-new"; open(t, "w").write(json.dumps(d)); os.replace(t, p)' "$HH/.claude/settings.json"
    out=$(preflight 2>&1)
    rc=$?
    rec M06 --h- "Preflight fails a stale layout: the host replaced the settings.json link and A's pin is gone" \
        "$(if [[ $rc -eq 1 && $out == *"host layout: .claude/settings.json"* && $out == *"$CA: .claude/settings.json is not pinned"* ]]; then echo holds; else echo breaks; fi)" \
        "rc=$rc; $(grep -m 2 settings.json <<< "$out" | tr '\n' ' ')"
    restore
    ctr_restart A && ctr_restart B
    out=$(preflight 2>&1)
    rc=$?
    rec M07 --h- "Preflight passes again after the old containers are removed and the layout is restored" \
        "$(hb $rc)" "rc=$rc; $(head -n 1 <<< "$out")"
}

# --- real environment ---------------------------------------------------------

env_probes() {
    LAYOUT=real
    local v
    v=$(cat /sys/module/apparmor/parameters/enabled 2> /dev/null || echo absent)
    rec Z01 b "Name-based policy: AppArmor is enabled in this kernel (would allow per-name rules)" \
        "$([[ $v == Y ]] && echo holds || echo breaks)" "apparmor enabled=$v"
}

# --- report ----------------------------------------------------------------

report() {
    local id l r line view rel n_pass=0 n_fail=0 n_unsup=0
    printf '\n== Environment\n'
    printf 'kernel %s; docker %s (%s); image %s python %s; fixture fs %s; jq for setup-claude.sh: %s\n' \
        "$(uname -r)" "$(docker version -f '{{.Server.Version}}' 2> /dev/null)" \
        "$(docker info -f '{{join .SecurityOptions ","}}' 2> /dev/null | grep -o rootless || echo rootful)" \
        "$IMG" "$(docker run --rm --network none "$IMG" python3 -c 'import sys; print(sys.version.split()[0])' 2> /dev/null)" \
        "$(findmnt -rn -o FSTYPE --target "$FIX")" "$JQ_STATE"
    printf '\n== Results (PASS holds as required; UNSUP breaks as predicted, by design; FAIL differs from the prediction; - not applicable)\n'
    printf '%-5s' ID
    for l in P0 P1 P2 P3; do printf ' %-6s' "$l"; done
    printf ' %s\n' Case
    for id in "${ORDER[@]}"; do
        [[ $id == Z* ]] && continue
        line=$(printf '%-5s' "$id")
        for l in P0 P1 P2 P3; do
            r=${RES["$id|$l"]:--}
            line+=$(printf ' %-6s' "$r")
        done
        printf '%s %s\n' "$line" "${TITLE[$id]}"
    done
    printf '\n== Real environment\n'
    for id in "${ORDER[@]}"; do
        [[ $id == Z* ]] || continue
        printf '%-5s %-6s %s\n' "$id" "${RES["$id|real"]:--}" "${TITLE[$id]}"
    done
    for l in "${LAYOUTS[@]}"; do
        printf '\n== Write matrix %s (W write/create entry, C create absent path or dangling link target, R rename away+back, - denied, . absent)\n' "$l"
        printf '%-42s' path
        for view in "${MATRIX_VIEWS[@]}"; do printf ' %-6s' "$view"; done
        printf '\n'
        matrix_paths
        for rel in "${MATRIX_PATHS[@]}"; do
            rel=${rel//$ENCA/<alpha>}
            printf '%-42s' "$rel"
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
    printf '\n== Totals: %d PASS, %d UNSUP (by design), %d FAIL\n' "$n_pass" "$n_unsup" "$n_fail"
    ((n_fail == 0))
}

# --- main ------------------------------------------------------------------

setup_fail() {
    say "setup of $LAYOUT failed: $1"
    rec SETUP hhhh "Layout setup: fixture, Containers A and B with their mounts and pins" breaks "$1"
}

run_layout() {
    fixture_build || { setup_fail "fixture build; see $B/build.log"; return; }
    ctr_start "$CA" "$PA" A || { setup_fail "Container A or its root phase"; return; }
    ctr_start "$CB" "$PB" B || { setup_fail "Container B or its root phase"; return; }
    crit_cred
    crit_history
    write_matrix
    shared_skills
    attacks
    compat_writes
    launch_setup
    host_replace
    boundary
    crit_preflight
    host_matrix
}

say "fixtures in $FIX"
env_probes
for LAYOUT in "${LAYOUTS[@]}"; do
    say "== layout $LAYOUT"
    run_layout
    if ((!KEEP)); then
        docker ps -aq --filter "label=boxa-proof=$RUN_ID" --filter "label=boxa-proof-layout=$LAYOUT" |
            xargs -r docker rm -f > /dev/null 2>&1
    fi
done
report
