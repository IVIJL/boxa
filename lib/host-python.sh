# shellcheck shell=bash
# =============================================================================
# The one Python of Boxa's host commands (issue 21, ADR 0041)
# =============================================================================
# Every host script gets its interpreter here and never calls `python3` from
# PATH, which can be old, a stub, or somebody's `uv` build:
#
#   1. The system Python, /usr/bin/python3, when it is new enough and complete.
#      On macOS that file is a stub that opens a dialog while Apple's command
#      line tools are missing, so it counts only when the tools have a python3.
#   2. Boxa's own in ~/.local/lib/boxa/python/<version>+<build>/. It gets there
#      only through scripts/ensure-host-python.sh, with the owner's consent. An
#      older build of Boxa stays in use until the current one is installed.
#   3. None. The feature is off and host_python::require says why.
#
#   host_python ARGS...           run it; 127 without a message when there is none
#   host_python::exec ARGS...     the same through `exec`, after a require
#   host_python::mcp DIR ARGS...  the MCP core (mcp.cli) of the scripts/ in DIR
#   host_python::resolve          find it once; sets HOST_PYTHON, HOST_PYTHON_WHY
#   host_python::require FEATURE  resolve, or say on stderr why FEATURE is off
#
# Always isolated (-I): commands run in a Project, where a Container can write,
# and without it `-m`, `-c`, `-` and an empty entry in PYTHONPATH import from
# there. So `-m` finds no module of Boxa, and PYTHONPATH and the other PYTHON*
# variables of the user do not count for Boxa. They stay in the environment for
# the programs Boxa starts.
#
# In the Container the image's own /usr/bin/python3 is used and this file is
# not. Works in bash 3.2 (install.sh on macOS). The versions and checksums are
# in lib/host-python.conf.
# =============================================================================

[ -n "${_BOXA_HOST_PYTHON_SH:-}" ] && return 0
_BOXA_HOST_PYTHON_SH=1

_HOST_PYTHON_CONF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/host-python.conf"
HOST_PYTHON_SYSTEM=/usr/bin/python3
# A tilde also works for the review server, which starts without HOME.
_host_python_home=~
HOST_PYTHON_ROOT="$_host_python_home/.local/lib/boxa/python"
HOST_PYTHON=""        # the interpreter, after host_python::resolve
HOST_PYTHON_WHY=""    # why the system Python is not it
_HOST_PYTHON_CMD=()

# One value of lib/host-python.conf.
host_python::conf() {
    local key value
    while IFS='=' read -r key value; do
        if [ "$key" = "$1" ]; then
            printf '%s\n' "$value"
            return 0
        fi
    done < "$_HOST_PYTHON_CONF"
    return 1
}

# Name of the build this version of Boxa brings.
host_python::build_id() {
    printf '%s+%s\n' "$(host_python::conf version)" "$(host_python::conf build)"
}

# True when PYTHON runs the host commands. Otherwise HOST_PYTHON_WHY says why.
# -S and -B: the question writes nothing and loads nobody's packages. The
# modules are the ones a distribution puts into a separate package, or that a
# build leaves out without a library. Of those with a C part it is loaded, not
# only looked for; the rest of the module would triple the time.
host_python::fits() {
    local min out rc=0
    min="$(host_python::conf min)"
    # shellcheck disable=SC2016 # Python, not shell
    out="$("$1" -I -S -B -c '
import sys
print("%d.%d.%d" % sys.version_info[:3])
if list(sys.version_info[:2]) < [int(n) for n in sys.argv[1].split(".")]:
    sys.exit(3)
from importlib.util import find_spec
lost = []
for name in ("ctypes", "http", "json", "sqlite3", "ssl", "tomllib"):
    try:
        if not find_spec(name):
            raise ImportError
        if name in ("ctypes", "sqlite3", "ssl"):
            __import__("_" + name)
    except ImportError:
        lost.append(name)
if lost:
    print(" ".join(lost))
    sys.exit(4)
' "$min" 2>/dev/null </dev/null)" || rc=$?
    case "$rc" in
        0) return 0 ;;
        3) HOST_PYTHON_WHY="$1 is Python $out" ;;
        4) HOST_PYTHON_WHY="$1 is Python ${out%%$'\n'*} without the modules ${out#*$'\n'}" ;;
        *) HOST_PYTHON_WHY="$1 does not work" ;;
    esac
    return 1
}

# True when the system Python can be asked at all, without a dialog.
_host_python::system_present() {
    local tools
    if [ ! -x "$HOST_PYTHON_SYSTEM" ]; then
        HOST_PYTHON_WHY="$HOST_PYTHON_SYSTEM is missing"
        return 1
    fi
    if [ "$(uname -s 2>/dev/null)" = Darwin ]; then
        tools="$(/usr/bin/xcode-select -p 2>/dev/null)" || tools=""
        if [ -z "$tools" ] || [ ! -x "$tools/usr/bin/python3" ]; then
            HOST_PYTHON_WHY="$HOST_PYTHON_SYSTEM only offers to install Apple's command line tools"
            return 1
        fi
    fi
}

# Boxa's own interpreter: the current build, else the newest older one. A
# directory with a final name is always complete (ensure-host-python.sh).
host_python::own() {
    local dir found=""
    dir="$HOST_PYTHON_ROOT/$(host_python::build_id)"
    if [ -x "$dir/bin/python3" ]; then
        printf '%s\n' "$dir/bin/python3"
        return 0
    fi
    for dir in "$HOST_PYTHON_ROOT"/[0-9]*; do
        [ -x "$dir/bin/python3" ] || continue
        if [ -z "$found" ] || [ "$dir" -nt "$found" ]; then found="$dir"; fi
    done
    [ -n "$found" ] || return 1
    printf '%s\n' "$found/bin/python3"
}

host_python::resolve() {
    [ -z "$HOST_PYTHON" ] || return 0
    local own why
    if _host_python::system_present && host_python::fits "$HOST_PYTHON_SYSTEM"; then
        HOST_PYTHON="$HOST_PYTHON_SYSTEM"
        _HOST_PYTHON_CMD=("$HOST_PYTHON" -I)
        # Only root could leave bytecode in the system Python.
        [ "$(id -u)" != 0 ] || _HOST_PYTHON_CMD=("$HOST_PYTHON" -IB)
        return 0
    fi
    why="$HOST_PYTHON_WHY"
    if own="$(host_python::own)" && host_python::fits "$own"; then
        HOST_PYTHON="$own"
        _HOST_PYTHON_CMD=("$HOST_PYTHON" -I)
        HOST_PYTHON_WHY="$why"
        return 0
    fi
    HOST_PYTHON_WHY="$why"
    return 1
}

host_python::require() {
    host_python::resolve && return 0
    printf 'boxa: %s is off: it needs Python %s or newer on this machine, and %s.\n' \
        "$1" "$(host_python::conf min)" "$HOST_PYTHON_WHY" >&2
    printf '      Boxa can bring its own and asks first: boxa doctor --fix host-python\n' >&2
    return 1
}

host_python() {
    host_python::resolve || return 127
    "${_HOST_PYTHON_CMD[@]}" "$@"
}

host_python::exec() {
    host_python::resolve || return 127
    exec "${_HOST_PYTHON_CMD[@]}" "$@"
}

host_python::mcp() {
    host_python -c 'import sys; sys.path.insert(0, sys.argv[1]); from mcp.cli import main; sys.exit(main(sys.argv[2:]))' "$@"
}

# --- Boxa's own build ----------------------------------------------------------

# Name of this machine in the release files; fails when there is no build for
# it. The Linux builds need glibc, so musl and NixOS have none.
host_python::platform() {
    case "$(uname -s 2>/dev/null)/$(uname -m 2>/dev/null)" in
        Linux/x86_64|Linux/amd64)
            [ -e /lib64/ld-linux-x86-64.so.2 ] && printf 'x86_64-unknown-linux-gnu\n' ;;
        Linux/aarch64|Linux/arm64)
            [ -e /lib/ld-linux-aarch64.so.1 ] && printf 'aarch64-unknown-linux-gnu\n' ;;
        Darwin/x86_64)  printf 'x86_64-apple-darwin\n' ;;
        Darwin/arm64)   printf 'aarch64-apple-darwin\n' ;;
        *) return 1 ;;
    esac
}

# Sets PIN_SHA, PIN_BYTES, PIN_MB and PIN_URL for this machine.
# shellcheck disable=SC2034 # read by the scripts that source this file
host_python::pin() {
    local platform row id version build
    platform="$(host_python::platform)" && row="$(host_python::conf "$platform")" || return 1
    read -r PIN_SHA PIN_BYTES PIN_MB <<< "$row"
    version="$(host_python::conf version)"
    build="$(host_python::conf build)"
    PIN_URL="$(host_python::conf url)/$build/cpython-$version%2B$build-$platform-install_only_stripped.tar.gz"
}

# macOS has `shasum`, Linux has `sha256sum`.
host_python::sha256() {
    local sum
    if command -v sha256sum >/dev/null 2>&1; then
        sum="$(sha256sum < "$1")" || return 1
    else
        sum="$(shasum -a 256 < "$1")" || return 1
    fi
    printf '%s\n' "${sum%% *}"
}

# Put the verified archive of the current build into FILE: the one kept with
# the installed build, or a download. Nothing with another checksum gets there.
host_python::fetch() {
    local file="$1" kept
    host_python::pin || return 1
    kept="$HOST_PYTHON_ROOT/$(host_python::build_id)/archive.tar.gz"
    if [ -f "$kept" ] && cp "$kept" "$file.part" \
            && [ "$(host_python::sha256 "$file.part")" = "$PIN_SHA" ]; then
        mv -f "$file.part" "$file"
        return 0
    fi
    printf 'Downloading %s\n' "$PIN_URL" >&2
    if ! curl --proto '=https' --tlsv1.2 -fsSL --retry 2 -o "$file.part" "$PIN_URL"; then
        rm -f "$file.part"
        echo "boxa: the download failed; nothing was installed." >&2
        return 1
    fi
    if [ "$(host_python::sha256 "$file.part")" != "$PIN_SHA" ]; then
        rm -f "$file.part"
        echo "boxa: the download does not have the SHA-256 written in Boxa. It was deleted and not unpacked." >&2
        return 1
    fi
    mv -f "$file.part" "$file"
}

# Program for a root shell (`sudo /bin/sh -c`). Its text is read before the
# question and handed over as an argument, so root reads nothing the user can
# change: the archive comes on standard input, and its checksum counts only
# after the bytes lie in a directory of root. No Python is needed for it.
#   $1 new directory   $2 SHA-256   $3 size of the archive
# What follows the archive on standard input ends up in $1/rest.
# shellcheck disable=SC2016,SC2034 # expands in that shell; read by other files
HOST_PYTHON_ROOT_UNPACK='
set -eu
umask 022
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
rm -rf "$1"
mkdir "$1"
cat > "$1/all"
head -c "$3" "$1/all" > "$1/archive"
tail -c "+$(($3 + 1))" "$1/all" > "$1/rest"
rm "$1/all"
sum=$(sha256sum < "$1/archive")
if [ "${sum%% *}" != "$2" ]; then
    rm -rf "$1"
    echo "boxa: the archive of the Python build has another checksum; it was not unpacked." >&2
    exit 1
fi
tar -xzof "$1/archive" -C "$1"
rm "$1/archive"
chmod -R go-w "$1/python"
'
