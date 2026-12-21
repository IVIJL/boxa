#!/usr/bin/env bash
# Offline SessionStart, provisioning and update tests in a disposable HOME.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
tmp=$(cd "$tmp" && pwd -P)
export HOME="$tmp/home" BOXA_DIR="$tmp/repo"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE
mkdir -p "$HOME" "$BOXA_DIR/scripts" "$BOXA_DIR/skills/boxa"
cp "$repo/scripts/ensure-boxa-skill.sh" "$BOXA_DIR/scripts/"
cp "$repo/skills/boxa/"{SKILL.md,session-start.md} "$BOXA_DIR/skills/boxa/"
# shellcheck source=../lib/provisioning.sh
source "$repo/lib/provisioning.sh"
cd "$BOXA_DIR"
git init -q
snapshot() {
    git add -- .
    git -c user.name=Test -c user.email=test@example.invalid -c core.hooksPath=/dev/null \
        commit -qm fixture
}
snapshot
before=$(git rev-parse HEAD)
if boxa::agent_text_only_update "$before"; then exit 1; fi
if boxa::agent_text_only_update ""; then exit 1; fi
boxa::run_provisioning repair-a boxa-skill
[[ "${BOXA_PROVISIONING_REPAIRED[*]}" == boxa-skill ]]
dest="$HOME/.agents/skills/boxa/session-start.md"
for agent in .claude .codex; do
    cmp skills/boxa/session-start.md "$HOME/$agent/skills/boxa/session-start.md"
done
boxa::run_provisioning repair-a boxa-skill
[[ "${BOXA_PROVISIONING_OK[*]}" == boxa-skill ]]

# Replace just the two absolute paths in a fixture. The real hook has no
# environment override that a Project could use to select a template.
sed -e "s|/etc/boxa/identity.json|$tmp/identity.json|g" \
    -e "s|/home/node/.agents/|$HOME/.agents/|g" \
    "$repo/scripts/hooks/boxa-identity-context.sh" > "$tmp/reader"
run_reader() {
    printf '{"hook_event_name":"SessionStart"}' | "$1" "$tmp/reader"
}
[[ -z "$(run_reader sh)" ]]
echo '{"project":"fixture"}' > "$tmp/identity.json"
run_reader sh | jq -e '.hookSpecificOutput.additionalContext |
    contains("Git worktrees") and contains("allow-for <minutes> fixture")' >/dev/null
cat > skills/boxa/session-start.md <<'TEXT'
updated {{project}} $(touch should-not-exist) `false` $HOME
TEXT
snapshot
boxa::agent_text_only_update "$before"
boxa::run_provisioning repair-a boxa-skill
for shell in sh bash; do
    run_reader "$shell" | jq -e '.hookSpecificOutput | .hookEventName=="SessionStart" and
        (.additionalContext | contains("updated fixture $(touch should-not-exist) `false` $HOME"))' >/dev/null
done
[[ ! -e should-not-exist ]]
echo extra >> skills/boxa/SKILL.md
snapshot
boxa::agent_text_only_update "$before"
touch Dockerfile
snapshot
if boxa::agent_text_only_update "$before"; then exit 1; fi

mv "$dest" "$tmp/previous"
ln -s "$tmp/previous" "$dest"
printf 'user text' > "$tmp/previous"
scripts/ensure-boxa-skill.sh --quiet-if-noop 2>"$tmp/warnings"
grep -q 'user-managed' "$tmp/warnings"
[[ -L "$dest" && $(cat "$tmp/previous") == "user text" ]]
run_reader sh | jq -e '.hookSpecificOutput.additionalContext | contains("host-only")' >/dev/null
rm "$dest"
head -c 17000 /dev/zero | tr '\000' x > "$dest"
run_reader bash | jq -e '.hookSpecificOutput.additionalContext | contains("host-only")' >/dev/null
mkdir -p "$tmp/linked-home/.agents" "$tmp/dotfiles"
ln -s "$tmp/dotfiles" "$tmp/linked-home/.agents/skills"
HOME="$tmp/linked-home" scripts/ensure-boxa-skill.sh --quiet-if-noop 2>"$tmp/warnings"
grep -q 'user-managed' "$tmp/warnings"
grep -q 'SessionStart.*fallback' "$tmp/warnings"
[[ ! -e "$tmp/dotfiles/boxa" ]]
echo "SessionStart, literal text, live refresh, redirects and image build selection OK"
