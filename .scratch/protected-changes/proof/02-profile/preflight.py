#!/usr/bin/env python3
"""Preflight for the P2 profile layout (proof 02, not a product).

Usage: preflight.py --home H --inspect FILE [--mountinfo NAME=FILE ...]
                    [--container-home /home/node]

Refuses activation (exit 1) when any write path into a protected profile
input exists anywhere on the engine:
  host layout   every code name of ~/.claude and ~/.codex is a relative link
                into its sibling Protected store, and both trees are converted
                (a half-converted installation is mixed); no entry inside a
                store links out of it, except into the read-only ~/.agents
  containers    every container, running or stopped, from `docker inspect`:
                a read-write bind of a tree, a store or any parent of them is a
                write path unless the container carries the P2 layout (label,
                read-only store mounts); a running P2 container must also show
                each pin in its own mountinfo (a missing pin means a stale or
                never-made pin)
It never changes anything. Output: one line per finding, FAIL/NOTE/OK.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

TREES = {
    ".claude": ["settings.json", "CLAUDE.md", "statusline-info.sh", "keybindings.json", "hooks",
                "plugins", "skills", "agents", "commands", "output-styles", "local"],
    ".codex": ["config.toml", "AGENTS.md", "AGENTS.override.md", "hooks", "rules", "prompts", "skills"],
}
STORE = {".claude": ".claude.boxa-protected", ".codex": ".codex.boxa-protected"}
# Read-only in every Container; a store entry may link into it.
READONLY_ROOT = ".agents"
LABEL = "boxa.proof.profile-layout"


def covers(src, target):
    """True when a mount of src exposes target (src is target or an ancestor)."""
    src, target = src.rstrip("/") or "/", target.rstrip("/")
    return target == src or target.startswith(src if src == "/" else src + "/")


def unescape(field):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def mountinfo(path):
    out = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) > 5:
            out[unescape(parts[4])] = parts[5].split(",")
    return out


def host_layout(home, out):
    converted = {}
    if (home / READONLY_ROOT).is_symlink():
        out.append(("FAIL", "host layout: %s is a link; its target is outside the read-only mount" % READONLY_ROOT))
    for tree, names in TREES.items():
        store = home / STORE[tree]
        bad = []
        if not store.is_dir() or store.is_symlink():
            bad.append("store %s missing or redirected" % STORE[tree])
        for name in names:
            p = home / tree / name
            want = "../%s/%s" % (STORE[tree], name)
            if not p.is_symlink() or os.readlink(p) != want:
                bad.append(name)
        converted[tree] = len(bad) < len(names)
        outward_links(home, store, tree, out)
        for b in bad:
            out.append(("FAIL", "host layout: %s/%s is not a link into the Protected store" % (tree, b)))
    if len(set(converted.values())) > 1:
        out.append(("FAIL", "mixed installation: %s protected, %s unprotected" % (
            ",".join(t for t, v in converted.items() if v), ",".join(t for t, v in converted.items() if not v))))


def outward_links(home, store, tree, out):
    """A link inside the store whose target lies outside it is a write path:
    the store mount is read-only, the target is not."""
    if not store.is_dir() or store.is_symlink():
        return
    allowed = [os.path.realpath(store)]
    agents = home / READONLY_ROOT
    # Only the plain directory counts: a container check covers ~/.agents by
    # its own path, never the target of a link.
    if agents.is_dir() and not agents.is_symlink() and os.path.realpath(agents) == os.path.abspath(agents):
        allowed.append(os.path.abspath(agents))
    for base, dirs, files in os.walk(store, followlinks=False):
        for entry in dirs + files:
            p = os.path.join(base, entry)
            if not os.path.islink(p):
                continue
            target = os.path.realpath(p)
            if not any(covers(root, target) for root in allowed):
                out.append(("FAIL", "host layout: %s/%s resolves outside the Protected store to %s" % (
                    tree, os.path.relpath(p, store), target)))


def conforming(c, home, chome):
    labels = (c.get("Config") or {}).get("Labels") or {}
    if labels.get(LABEL) != "P2":
        return False
    ro = {(m.get("Source"), m.get("Destination")) for m in c.get("Mounts") or [] if not m.get("RW")}
    return all((str(home / STORE[t]), "%s/%s" % (chome, STORE[t])) in ro for t in TREES)


def containers(home, inspect, infos, chome, out):
    targets = {}
    for tree, names in TREES.items():
        targets[str(home / tree)] = [str(home / tree / n) for n in names]
        targets[str(home / STORE[tree])] = [str(home / STORE[tree])]
    targets[str(home / READONLY_ROOT)] = [str(home / READONLY_ROOT)]
    for c in inspect:
        name = (c.get("Name") or "?").lstrip("/")
        running = bool((c.get("State") or {}).get("Running"))
        state = "running" if running else "stopped"
        ok = conforming(c, home, chome)
        for m in c.get("Mounts") or []:
            if m.get("Type") != "bind" or not m.get("RW"):
                continue
            src = m.get("Source", "")
            for root, code in targets.items():
                exposed = [t for t in code if covers(src, t)]
                if not exposed and not covers(root, src):
                    continue
                if src == root and root.endswith(tuple(TREES)) and ok:
                    continue
                if not exposed and covers(root, src):
                    # A data sub-path of a tree; a code sub-path is caught below.
                    if not any(covers(t, src) for t in code):
                        continue
                    exposed = [src]
                out.append(("FAIL", "%s container %s: read-write mount of %s exposes %s" % (
                    state, name, src, ", ".join(sorted({os.path.relpath(t, home) for t in exposed})))))
        if not ok:
            continue
        if not running:
            out.append(("NOTE", "stopped P2 container %s: pins are made and verified at its next start" % name))
            continue
        info = infos.get(name)
        if info is None:
            out.append(("FAIL", "running P2 container %s: no mountinfo, pins unverified" % name))
            continue
        for tree, names in TREES.items():
            st = info.get("%s/%s" % (chome, STORE[tree]))
            if st is None or "ro" not in st:
                out.append(("FAIL", "running P2 container %s: store %s not mounted read-only" % (name, STORE[tree])))
            for n in names:
                if "%s/%s/%s" % (chome, tree, n) not in info:
                    out.append(("FAIL", "running P2 container %s: %s/%s is not pinned (stale or missing pin)" % (
                        name, tree, n)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--inspect", required=True)
    ap.add_argument("--mountinfo", action="append", default=[])
    ap.add_argument("--container-home", default="/home/node")
    a = ap.parse_args()
    home = Path(a.home)
    inspect = json.loads(Path(a.inspect).read_text() or "[]")
    infos = {}
    for item in a.mountinfo:
        name, _, path = item.partition("=")
        infos[name] = mountinfo(path)
    out = []
    host_layout(home, out)
    containers(home, inspect, infos, a.container_home, out)
    if not any(level == "FAIL" for level, _ in out):
        out.append(("OK", "no write path into protected profile inputs found"))
    for level, msg in out:
        print("%s %s" % (level, msg))
    sys.exit(1 if any(level == "FAIL" for level, _ in out) else 0)


if __name__ == "__main__":
    main()
