#!/usr/bin/env -S -u _BOXA_GG_LC_ALL _BOXA_GG_LC_ALL=${LC_ALL} LC_ALL=C /bin/bash -p
# boxa-git-guard: installed by `boxa review git-guard install` as /usr/local/bin/git
# shellcheck shell=bash
# =============================================================================
# Git guard of the host (ADR 0040, issues 17 and 22)
# =============================================================================
# Stands in front of the host's Git. Every command but a few becomes the real
# Git through `exec`, so no extra process exists. A command that can run a
# program from rebase or cherry-pick state in a protected Project goes to
# review/guard.py (also through `exec`), which pauses the Containers, reads
# the state and asks. See docs/protected-git.md, "The Git guard".
#
# This file, everything below $_boxa_gg_lib and the programs named here belong
# to root. `-p` makes bash ignore BASH_ENV, SHELLOPTS and functions from the
# environment. Every variable has a prefix, because assigning to a name the
# caller exported would change the environment of the real Git.
#
# bash warns on stderr about an LC_ALL that is not installed before it runs the
# first line, and an editor shows that instead of Git's error. So `env` starts
# bash (through `exec`, no process) with LC_ALL=C and the caller's value aside.
# =============================================================================

# Put LC_ALL back before anything else. Empty stands for "empty" and for "not
# set": `env` changes a variable in its place and adds a new one at the end, so
# LC_ALL is the last one only when the caller had none.
if [ -n "${_BOXA_GG_LC_ALL+x}" ]; then
    _boxa_gg_env=()
    [ -n "$_BOXA_GG_LC_ALL" ] || mapfile -d '' -t _boxa_gg_env < /proc/self/environ
    {
        if [ "${_boxa_gg_env[*]: -1}" = LC_ALL=C ]; then
            unset LC_ALL
        else
            LC_ALL="$_BOXA_GG_LC_ALL"
        fi
    } 2>/dev/null   # the same warning again
    unset _BOXA_GG_LC_ALL _boxa_gg_env
fi

_boxa_gg_lib=/usr/local/lib/boxa-git-guard
_boxa_gg_real=/usr/bin/git
_boxa_gg_policy=
_boxa_gg_python=/usr/bin/python3
if [ -r "$_boxa_gg_lib/config" ]; then
    while IFS='=' read -r _boxa_gg_k _boxa_gg_v; do
        case "$_boxa_gg_k" in
            real_git) _boxa_gg_real="$_boxa_gg_v" ;;
            policy)   _boxa_gg_policy="$_boxa_gg_v" ;;
            python)   _boxa_gg_python="$_boxa_gg_v" ;;
        esac
    done < "$_boxa_gg_lib/config"
fi

_boxa_gg_args=("$@")

_boxa_gg_pass() { exec "$_boxa_gg_real" "${_boxa_gg_args[@]}"; }

_boxa_gg_guard() {
    if [ ! -r "$_boxa_gg_lib/config" ] || [ ! -r "$_boxa_gg_lib/review/guard.py" ] \
            || [ ! -x "$_boxa_gg_python" ]; then
        echo "boxa: the Git guard is incomplete, so this command was not run." >&2
        echo "      Repair it: boxa review git-guard install" >&2
        exit 1
    fi
    exec "$_boxa_gg_python" -I -S -B -c \
        'import sys; sys.path.insert(0, sys.argv[1]); from review.guard import main; sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))' \
        "$_boxa_gg_lib" "${LC_CTYPE+x$LC_CTYPE}" "${_boxa_gg_args[@]}"
}

# Commands that run nothing from rebase or cherry-pick state (docs/protected-git.md,
# R5, R6, R11, R12, R16, R17). Git never lets an alias replace one of them.
_boxa_gg_safe() {
    case "$1" in
        status|diff|log|show|commit|add|push|fetch|branch|checkout|switch|restore|reset|merge) ;;
        stash|tag|remote|config|rev-parse|rev-list|ls-files|ls-tree|ls-remote|cat-file) ;;
        for-each-ref|symbolic-ref|update-ref|show-ref|show-branch|merge-base|describe|blame) ;;
        grep|reflog|shortlog|name-rev|worktree|clone|init|clean|mv|rm|apply|am|revert|bisect) ;;
        notes|archive|bundle|format-patch|range-diff|cherry|gc|maintenance|fsck|prune|repack) ;;
        hash-object|check-ignore|check-attr|check-ref-format|diff-tree|diff-index|diff-files) ;;
        update-index|write-tree|read-tree|commit-tree|merge-tree|merge-file|var|credential) ;;
        count-objects|verify-commit|verify-tag|sparse-checkout|interpret-trailers|patch-id) ;;
        stripspace|difftool|mergetool|help|version|rerere|pack-refs|index-pack|unpack-objects) ;;
        *) return 1 ;;
    esac
}

# True when this directory is certainly in no protected Project. Works on
# builtins only. A policy with an escape, a pointer file or a link means
# "maybe", and guard.py decides.
_boxa_gg_outside() {
    local policy='' dir logical="$PWD" old="${OLDPWD-}" had="${OLDPWD+x}" found=
    [ -z "$_boxa_gg_moved" ] || return 1
    { IFS= read -r -d '' policy < "$_boxa_gg_policy"; } 2>/dev/null
    [ -n "$policy" ] || return 1
    case "$policy" in *\\*) return 1 ;; esac
    # Resolve the directory without a process, then put the variables back.
    CDPATH='' cd -P . 2>/dev/null || return 1
    dir="$PWD"
    PWD="$logical"
    if [ -n "$had" ]; then OLDPWD="$old"; else unset OLDPWD; fi
    while :; do
        [[ "$policy" != *"\"${dir:-/}\""* ]] || return 1
        if [ -z "$found" ]; then
            [ ! -L "$dir/.git" ] || return 1
            if [ -d "$dir/.git" ]; then
                found=1
            elif [ -e "$dir/.git" ]; then
                return 1
            fi
        fi
        [ -n "$dir" ] && [ "$dir" != / ] || return 0
        dir="${dir%/*}"
    done
}

# No policy file: nothing on this host is protected.
[ -e "$_boxa_gg_policy" ] || [ -L "$_boxa_gg_policy" ] || [ ! -r "$_boxa_gg_lib/config" ] \
    || _boxa_gg_pass

# --- Global options, up to the command ----------------------------------------
_boxa_gg_moved="${GIT_DIR+x}${GIT_WORK_TREE+x}${GIT_COMMON_DIR+x}"
_boxa_gg_i=0
_boxa_gg_cmd=
while [ "$_boxa_gg_i" -lt "$#" ]; do
    _boxa_gg_a="${_boxa_gg_args[_boxa_gg_i]}"
    case "$_boxa_gg_a" in
        -C|--git-dir|--work-tree)
            _boxa_gg_moved=x; _boxa_gg_i=$((_boxa_gg_i + 2)) ;;
        -c|--namespace|--config-env|--attr-source|--super-prefix)
            _boxa_gg_i=$((_boxa_gg_i + 2)) ;;
        --git-dir=*|--work-tree=*|--bare)
            _boxa_gg_moved=x; _boxa_gg_i=$((_boxa_gg_i + 1)) ;;
        -h|-v|--help|--version|--exec-path|--html-path|--man-path|--info-path|--list-cmds=*)
            _boxa_gg_pass ;;
        --*=*|-p|-P|--paginate|--no-pager|--no-replace-objects|--no-lazy-fetch|--no-optional-locks|\
        --no-advice|--literal-pathspecs|--no-literal-pathspecs|--glob-pathspecs|\
        --noglob-pathspecs|--icase-pathspecs)
            _boxa_gg_i=$((_boxa_gg_i + 1)) ;;
        -*) _boxa_gg_guard ;;   # unknown to this version: guard.py looks at the rest
        *)  _boxa_gg_cmd="$_boxa_gg_a"; break ;;
    esac
done
[ -n "$_boxa_gg_cmd" ] || _boxa_gg_pass
! _boxa_gg_safe "$_boxa_gg_cmd" || _boxa_gg_pass
_boxa_gg_rest="${_boxa_gg_args[*]:_boxa_gg_i + 1}"

case "$_boxa_gg_cmd" in
    submodule)
        case "$_boxa_gg_rest" in
            *foreach*) ;;
            *) _boxa_gg_pass ;;
        esac ;;
esac
! _boxa_gg_outside || _boxa_gg_pass
case "$_boxa_gg_cmd" in
    rebase|cherry-pick|pull|submodule) _boxa_gg_guard ;;
esac

# --- An alias or an external command, maybe in a protected Project -------------
# Only Git knows the aliases, so this is the one spelling that costs a process
# (one `git config`). Most aliases are settled here; the rest go to guard.py.
mapfile -d '' -t _boxa_gg_conf < <("$_boxa_gg_real" "${_boxa_gg_args[@]:0:_boxa_gg_i}" \
    config --null --get-regexp '^(alias\.|help\.autocorrect$)' 2>/dev/null)
_boxa_gg_value=
_boxa_gg_known=
_boxa_gg_text=" $_boxa_gg_rest "
for _boxa_gg_a in "${_boxa_gg_conf[@]}"; do
    _boxa_gg_k="${_boxa_gg_a%%$'\n'*}"
    _boxa_gg_k="${_boxa_gg_k,,}"
    _boxa_gg_v="${_boxa_gg_a#*$'\n'}"
    case "$_boxa_gg_k" in
        help.autocorrect) _boxa_gg_text+=" cherry-pick " ;;
        "alias.${_boxa_gg_cmd,,}"|"alias.${_boxa_gg_cmd,,}.command")
            _boxa_gg_value="$_boxa_gg_v"; _boxa_gg_known=1 ;;
    esac
    _boxa_gg_text+=" $_boxa_gg_v "
done
if [ -n "$_boxa_gg_known" ] && _boxa_gg_safe "${_boxa_gg_value%%[[:space:]]*}"; then
    _boxa_gg_pass
fi
case "$_boxa_gg_text" in
    *rebase*|*cherry-pick*|*pull*) _boxa_gg_guard ;;
esac
_boxa_gg_pass
