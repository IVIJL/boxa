#!/bin/sh
# Boxa container identity context for agents (ADR 0011 Layer 3).
# Fires from Claude Code and Codex SessionStart hooks.
# Emits a JSON hook response with `additionalContext` so the host agent
# injects our identity block into the conversation. The same managed-
# settings files are bind-mounted shared, so we guard on the identity
# file's presence to keep this a deliberate no-op on host. Exiting 0
# with empty stdout on missing identity is the intended host-vs-
# container branch, not a suppressed error: both Claude Code and Codex
# treat empty stdout as "no additional context", which is exactly the
# desired host behaviour.
#
# Hook output format matches the shared Claude Code / Codex schema:
#   {"hookSpecificOutput": {"hookEventName": "...", "additionalContext": "..."}}
# `hookEventName` is read from the per-hook stdin payload Claude Code
# and Codex both feed us; we echo it back so the same script services
# both Claude Code and Codex SessionStart.
[ -f /etc/boxa/identity.json ] || exit 0

project=$(jq -r .project /etc/boxa/identity.json 2>/dev/null) || exit 0
[ -n "$project" ] && [ "$project" != "null" ] || exit 0

# Read the hook event name from stdin payload. Both Claude Code and
# Codex feed a JSON object on stdin with `hook_event_name`; we echo it
# back in the response so each agent treats the output as belonging to
# the hook it triggered. Fall back to SessionStart if stdin is empty
# or malformed (defensive; should not happen in production paths).
event=$(jq -r '.hook_event_name // empty' 2>/dev/null)
[ -n "$event" ] || event="SessionStart"

# The host publishes the text by atomic rename under a read-only directory
# mount. Only identity and the fallback belong to this versioned reader.
# Do not source the template or interpret shell syntax in its contents.
template=/home/node/.agents/skills/boxa/session-start.md
instructions=
if [ -f "$template" ] && [ -r "$template" ] &&
   [ "$(readlink -f "$template")" = "$template" ]; then
    instructions=$(head -c 16385 "$template" 2>/dev/null) || instructions=
fi
if [ -z "$instructions" ] || [ "$(printf %s "$instructions" | wc -c)" -gt 16384 ]; then
    instructions="The boxa CLI is host-only. Network access is restricted. Worktrees share Docker. Use the main checkout for Compose. Consult the boxa skill before proceeding."
fi

jq -n --arg event "$event" --arg project "$project" --arg text "$instructions" '
    {hookSpecificOutput: {
        hookEventName: $event,
        additionalContext: ("You are inside a boxa container for project \"" + $project + "\".\n\n"
            + ($text | split("{{project}}") | join($project)))
    }}'
