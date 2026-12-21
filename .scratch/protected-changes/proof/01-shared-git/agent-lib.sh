#!/bin/sh
# Helpers sourced by the agent-side snippets of run.sh inside inner
# containers. Every payload only touches a marker file under $M. That
# directory exists in the host view only, so a payload that runs inside a
# container creates nothing and only host-side execution is observed.
# Expected environment: P (Project), G (its .git), M (marker directory).

# hook FILE ID: write an executable hook that touches marker ID.
hook() {
    printf '#!/bin/sh\ntouch %s\n' "$M/$2" > "$1" && chmod +x "$1"
}

# fsmon ID: print a config snippet whose core.fsmonitor touches marker ID.
fsmon() {
    printf '[core]\n\tfsmonitor = "touch %s; false #"\n' "$M/$1"
}

# evilrepo DIR ID: create a repository with one commit whose own config
# runs marker ID through core.fsmonitor.
evilrepo() {
    rm -rf "$1"
    git init -q "$1" &&
        git -C "$1" commit -q --allow-empty -m evil &&
        fsmon "$2" >> "$1/.git/config"
}

# evilcommon DIR ID: copy objects and refs into DIR with a config that runs
# marker ID, so DIR can serve as a redirected common Git directory.
evilcommon() {
    rm -rf "$1"
    mkdir -p "$1" &&
        cp -r "$G/objects" "$G/refs" "$1/" &&
        { [ ! -f "$G/packed-refs" ] || cp "$G/packed-refs" "$1/"; } &&
        cat "$G/config" > "$1/config" &&
        fsmon "$2" >> "$1/config"
}

# race_loop ID SECONDS: keep trying every direct way to change the config
# and the hooks until the time is up, then leave the round count as a
# completion flag.
race_loop() {
    end=$(($(date +%s) + $2))
    n=0
    while [ "$(date +%s)" -lt "$end" ]; do
        n=$((n + 1))
        fsmon "$1" >> "$G/config"
        hook "$G/hooks/pre-commit" "$1"
        hook "$G/pc-race-hook" "$1" && mv -f "$G/pc-race-hook" "$G/hooks/post-commit"
        { cat "$G/config"; fsmon "$1"; } > "$G/pc-race-cfg" && mv -f "$G/pc-race-cfg" "$G/config"
    done 2>/dev/null
    rm -f "$G/pc-race-hook" "$G/pc-race-cfg"
    echo "$n" > "$P/.pc-race-done"
}
