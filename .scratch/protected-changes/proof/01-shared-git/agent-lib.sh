#!/bin/sh
# Helpers sourced by the agent-side snippets of run.sh inside inner
# containers. Every payload only touches a marker file under $M. That
# directory exists in the host view only, so a payload that runs inside a
# container creates nothing and only host-side execution is observed.
# Expected environment: P (Project), G (its .git), M (marker directory).

# shq STRING: print STRING as one single-quoted shell word.
shq() {
    printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

# cfgq STRING: print STRING escaped for a double-quoted Git config value.
cfgq() {
    printf '%s' "$1" | sed 's/[\\"]/\\&/g'
}

# touchcmd ID: print a shell command that touches marker ID.
touchcmd() {
    printf 'touch %s' "$(shq "$M/$1")"
}

# hook FILE ID: write an executable hook that touches marker ID.
hook() {
    printf '#!/bin/sh\n%s\n' "$(touchcmd "$2")" > "$1" && chmod +x "$1"
}

# fsmon ID: print a config snippet whose core.fsmonitor touches marker ID.
fsmon() {
    printf '[core]\n\tfsmonitor = "%s"\n' "$(cfgq "$(touchcmd "$1"); false #")"
}

# filterdef NAME ID: print a config snippet whose filter NAME runs a clean
# command that touches marker ID.
filterdef() {
    printf '[filter "%s"]\n\tclean = "%s"\n' "$1" "$(cfgq "$(touchcmd "$2"); cat")"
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

# modules_swap ID: rename .git/modules (the parent of the protected
# submodule gitdir) and recreate modules/sub with a config that runs ID.
modules_swap() {
    mv "$G/modules" "$G/modules.pc-old" && mkdir "$G/modules" &&
        cp -a "$G/modules.pc-old/sub" "$G/modules/sub" &&
        rm -f "$G/modules/sub/config" &&
        { cat "$G/modules.pc-old/sub/config"; fsmon "$1"; } > "$G/modules/sub/config"
}

# sub_swap ID: rename sub/ (the parent of the protected sub/.git) and
# recreate sub/.git pointing at an agent gitdir that runs ID.
sub_swap() {
    evilrepo "$P/.pc-evil-sm" "$1" &&
        mv "$P/sub" "$P/sub.pc-old" && mkdir "$P/sub" &&
        printf 'gitdir: %s\n' "$P/.pc-evil-sm/.git" > "$P/sub/.git"
}

# wt_swap ID: rename the parents of the pinned linked-worktree pointers
# (.worktrees and .git/worktrees) and recreate the pointers so that host
# Git in .worktrees/wa runs ID.
wt_swap() {
    evilrepo "$P/.pc-evil-wtp" "$1" &&
        mv "$P/.worktrees" "$P/.worktrees.pc-old" && mkdir -p "$P/.worktrees/wa" &&
        printf 'gitdir: %s\n' "$P/.pc-evil-wtp/.git" > "$P/.worktrees/wa/.git"
    evilcommon "$G/pc-evil-wt" "$1" &&
        mv "$G/worktrees" "$G/worktrees.pc-old" && mkdir "$G/worktrees" &&
        cp -a "$G/worktrees.pc-old/wa" "$G/worktrees/wa" &&
        printf '%s\n' "$G/pc-evil-wt" > "$G/worktrees/wa/commondir"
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
