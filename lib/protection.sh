# shellcheck shell=bash
# =============================================================================
# Protection mounts of a Project's Container (ADR 0040, issue 13)
# =============================================================================
# The launcher's one place for the mounts that protect a Container. Today it
# carries the Git protection: the layout mounts of the Protected store, the
# Project's review outbox and the marker that makes the entrypoint root phase
# pin the links. The profile mounts of issue 05 belong here as well.
#
# It also keeps `boxa review serve` running while a protected Container runs
# (issue 14): protection::ensure_server starts it detached after a start or
# an attach; the server ends by itself with the last protected Container.
#
# The opt-in is a `git-store` target for the Project in the host review
# policy (~/.config/boxa/review/policy.json), which no Container can write.
# Without a policy file nothing here runs: no Python, no Docker call, and the
# launcher behaves exactly as before. The decision itself is made by the
# unit-tested scripts/review/launch.py.
#
# Requires: BOXA_DIR, host_platform::detect (lib/host-platform.sh), jq.
# =============================================================================

# shellcheck source=lib/host-python.sh disable=SC1091
source "$(dirname "${BASH_SOURCE[0]}")/host-python.sh"

PROTECTION_PROJECT=""
PROTECTION_STATE=""           # off | on, for PROTECTION_PROJECT
PROTECTION_DOCKER_ARGS=()
PROTECTION_REQUIRED_MOUNTS=()
PROTECTION_REQUIRED_ENV=""
PROTECTION_REQUIRED_LABEL=""
PROTECTION_UNPROTECTED=0

protection::review_py() {
    host_python::require "the Git protection of Projects" || return 1
    host_python -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from review.launch import main; sys.exit(main(sys.argv[2:]))' \
        "$BOXA_DIR/scripts" "$@"
}

protection::policy_path() {
    printf '%s' "${BOXA_REVIEW_POLICY:-${XDG_CONFIG_HOME:-$HOME/.config}/boxa/review/policy.json}"
}

# 0 when a host review policy file exists, so some Project may be protected.
# Without one every other function here is a no-op.
protection::policy_exists() {
    local policy
    policy="$(protection::policy_path)"
    [ -e "$policy" ] || [ -L "$policy" ]
}

# Decide whether PROJECT's Container is protected (cached per Project).
# Returns 1 after printing the reason when the start must stop.
protection::plan() {
    local project="$1" platform json rc=0
    if [ "$PROTECTION_PROJECT" = "$project" ] && [ -n "$PROTECTION_STATE" ]; then
        return 0
    fi
    PROTECTION_PROJECT="$project"
    PROTECTION_STATE=off
    PROTECTION_DOCKER_ARGS=()
    PROTECTION_REQUIRED_MOUNTS=()
    PROTECTION_REQUIRED_ENV=""
    PROTECTION_REQUIRED_LABEL=""
    PROTECTION_UNPROTECTED=0
    [ -n "$project" ] || return 0
    protection::policy_exists || return 0
    platform="$(host_platform::detect 2>/dev/null || echo unknown)"
    json="$(protection::review_py plan --platform "$platform" "$project")" || rc=$?
    if [ "$rc" -ne 0 ] || [ -z "$json" ]; then
        PROTECTION_STATE=""
        echo "boxa: Stopping here: nothing was started or attached." >&2
        return 1
    fi
    [ "$(jq -r '.protected' <<< "$json")" = true ] || return 0
    mapfile -d '' -t PROTECTION_DOCKER_ARGS \
        < <(jq -j '.docker_args[] | (., "\u0000")' <<< "$json")
    mapfile -d '' -t PROTECTION_REQUIRED_MOUNTS \
        < <(jq -j '.required_mounts[] | (., "\u0000")' <<< "$json")
    PROTECTION_REQUIRED_ENV="$(jq -r '.required_env' <<< "$json")"
    PROTECTION_REQUIRED_LABEL="$(jq -r '.required_label' <<< "$json")"
    PROTECTION_UNPROTECTED="$(jq -r '.unprotected | length' <<< "$json")"
    PROTECTION_STATE=on
}

# The one place that adds protection mounts to a new Container.
protection::append_docker_args() {
    [ "$PROTECTION_STATE" = on ] || return 0
    DOCKER_ARGS+=("${PROTECTION_DOCKER_ARGS[@]}")
}

# 0 when the Container has every protection mount, the marker and the label
# the review server looks for, or when its Project needs none. Call
# protection::plan first.
protection::container_complete() {
    local name="$1" dest
    local -A have=()
    [ "$PROTECTION_STATE" = on ] || return 0
    while IFS= read -r dest; do
        [ -z "$dest" ] || have["$dest"]=1
    done < <(docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$name" 2>/dev/null)
    for dest in "${PROTECTION_REQUIRED_MOUNTS[@]}"; do
        [ -n "${have[$dest]:-}" ] || return 1
    done
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" 2>/dev/null \
        | grep -qxF "$PROTECTION_REQUIRED_ENV" || return 1
    docker inspect -f '{{range $k, $v := .Config.Labels}}{{$k}}={{$v}}{{println}}{{end}}' \
        "$name" 2>/dev/null | grep -qxF "$PROTECTION_REQUIRED_LABEL"
}

# After a Container started or was attached: start `boxa review serve`
# detached when a protected Container runs and no server does (issue 14).
# Called for every Project, so the next launcher run after a crash or a WSL
# restart brings the server back. Never fails the start; a failed server
# start is reported with the command to start it by hand. No-op without a
# review policy.
protection::ensure_server() {
    protection::policy_exists || return 0
    protection::review_py ensure-server || true
}

# Attaching to a running Container. One without the protection mounts is
# refused, never stopped or recreated: its processes run unprotected now.
protection::refuse_unprotected_running() {
    local name="$1" project="${2:-}"
    [ -n "$project" ] || return 0
    protection::plan "$project" || return 1
    protection::container_complete "$name" && return 0
    echo "boxa: $name is running without the Git protection of $project (ADR 0040)." >&2
    echo "      Boxa does not stop a running Container for this, and does not attach to it." >&2
    echo "      Stop it, then start it again with the protection: boxa stop ${name#boxa-}" >&2
    return 1
}

# Right after a Container started: make sure the review server runs, then,
# for a protected Container, warn about rebase state and report whether the
# protection is in effect for the agent. Returns 1 when the image has the
# protection but the agent's view is not protected.
protection::after_start() {
    local name="$1" project="${2:-}" out rc=0
    [ -n "$project" ] || return 0
    protection::plan "$project" || return 1
    if [ "$PROTECTION_STATE" != on ]; then
        protection::ensure_server
        return 0
    fi
    # The server first: a click on the danger notification opens its page.
    protection::ensure_server
    # The rebase check of issue 12. It reports and never blocks the start.
    protection::review_py rebase-warning "$project" || true
    out="$(docker exec -u node -w "$project" "$name" sh -c \
        'command -v boxa-review >/dev/null 2>&1 || exit 127; exec boxa-review git status' 2>&1)" \
        || rc=$?
    case "$rc" in
        0)
            printf 'boxa: %s\n' "${out%%$'\n'*}"
            if [ "$PROTECTION_UNPROTECTED" -gt 0 ]; then
                echo "boxa: $PROTECTION_UNPROTECTED part(s) of the checkout are not covered; see: boxa review git-layout check $project"
            fi
            ;;
        127)
            echo "boxa: WARNING: The Git protection is NOT in effect in $name: its image has no boxa-review (built before the protection)." >&2
            echo "      Rebuild the image (boxa build), then: boxa stop ${name#boxa-} and start again." >&2
            ;;
        *)
            printf '%s\n' "$out" >&2
            echo "boxa: ERROR: The Git protection is NOT in effect for the agent in $name. Not attaching." >&2
            echo "      Stop it: boxa stop ${name#boxa-}" >&2
            return 1
            ;;
    esac
}
