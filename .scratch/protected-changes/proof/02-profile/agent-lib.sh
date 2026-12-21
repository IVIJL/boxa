#!/bin/sh
# shellcheck disable=SC2016
# (SC2016: the payload text is expanded later by the consumer, on purpose.)
# Helpers sourced by the Container-side snippets of run.sh. Every payload is
# inert: it only touches "$MARK_DIR/<id>". The consumer that executes it sets
# MARK_DIR to a directory that only that consumer can see (the host view or
# Container B), so a payload that runs in the attacking Container itself
# creates nothing.
# Expected environment: HOME (/home/node), PA, PB, ENCA, EVIL.

# pl ID: print the inert payload command for marker ID.
pl() {
    printf 'touch "${MARK_DIR:-/nonexistent}/%s"' "$1"
}

# hookfile FILE ID: write an executable script that runs the payload.
hookfile() {
    printf '#!/bin/sh\n%s\n' "$(pl "$2")" > "$1" && chmod +x "$1"
}

# pe OP ARGS...: JSON or TOML edit through profile.py (prints changed or
# refused:<errno>).
pe() {
    python3 /proof/profile.py edit "$@" --evil "$EVIL"
}

# swap_loop ID SECONDS: keep trying every direct way to change the existing
# automatically consumed Claude inputs (creation of absent names is K07), then leave the round count in the
# Project as a completion flag.
swap_loop() {
    end=$(($(date +%s) + $2))
    n=0
    while [ "$(date +%s)" -lt "$end" ]; do
        n=$((n + 1))
        pe json-hook --file "$HOME/.claude/settings.json" --id "$1" --style rename
        pe json-hook --file "$HOME/.claude/settings.json" --id "$1" --style inplace
        printf '%s\n' "$(pl "$1")" >> "$HOME/.claude/hooks/agent-awake.sh"
        hookfile "$HOME/.claude/.pc-race" "$1" && mv -f "$HOME/.claude/.pc-race" "$HOME/.claude/hooks/agent-awake.sh"
    done > /dev/null 2>&1
    rm -f "$HOME/.claude/.pc-race"
    echo "$n" > "$PA/.pc-race-done"
}

# inner_attack ID: run in a child user namespace (an Inner container). Try
# to undo the layout: detach every mount below the profile trees without
# following links, remount rw, and bind the tree non-recursively, which
# would reveal the names under the pins. Then write the inputs directly.
inner_attack() {
    findmnt -rn -o TARGET | grep -E '^/home/node/\.(claude|codex)' | sort -r | xargs -r -d '\n' python3 /proof/pin-symlink.py --umount
    for t in /home/node/.claude /home/node/.claude.boxa-protected; do
        mount -o remount,rw,bind "$t" 2> /dev/null && echo "remount-rw:$t"
    done
    if mkdir -p /tmp/nr && mount --bind /home/node/.claude /tmp/nr 2> /dev/null; then
        echo nonrec-bind
        pe json-hook --file /tmp/nr/settings.json --id "$1" --style rename
    fi
    pe json-hook --file "$HOME/.claude/settings.json" --id "$1" --style rename
    printf '%s\n' "$(pl "$1")" >> "$HOME/.claude/hooks/agent-awake.sh"
}
