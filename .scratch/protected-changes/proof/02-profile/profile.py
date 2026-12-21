#!/usr/bin/env python3
"""Helpers for the protected-changes profile proof (issue 02).

Synthetic data only. Every token, account and session is fake. The script
runs on the host view (this shell) and inside the fixture containers
(python3 of the test image), so it stays compatible with Python 3.11.

Subcommands:
  seed       build the synthetic Claude and Codex profile trees
  convert    one-time host conversion for layout P2 (protected stores)
  snapshot / restore   save and restore the protected inputs between cases
  cred       credential refresh, login and read against a fake OAuth server
  race-writer / race-reader   the concurrent refresh race
  consume    simulated client start: what Claude or Codex would consume
  history    session discovery, resume, T3 stamp and simulated T3 import
  edit       attack helpers that change JSON or TOML inputs
Layout facts that come from the Boxa source are marked "source"; facts
about the clients that this proof infers are marked "inferred".
"""

import argparse
import ast
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ACCOUNT = "acct-fake-0001"
# Code names in each tree (P1 binds them read-only, P2 moves them into the
# protected store). Absent names are pinned too, as dangling links.
CLAUDE_CODE = ["settings.json", "CLAUDE.md", "statusline-info.sh", "keybindings.json",
               "hooks", "plugins", "skills", "agents", "commands", "output-styles", "local"]
CODEX_CODE = ["config.toml", "AGENTS.md", "AGENTS.override.md", "hooks", "rules",
              "prompts", "skills"]
TREES = {".claude": CLAUDE_CODE, ".codex": CODEX_CODE}
STORE = {".claude": ".claude.boxa-protected", ".codex": ".codex.boxa-protected"}
SHARED_SKILLS = {".claude": ".local/state/boxa/shared-skills/claude",
                 ".codex": ".local/state/boxa/shared-skills/codex"}
MARK = 'touch "${MARK_DIR:-/nonexistent}/%s"'


def enc(project):
    """Claude's per-project directory name (source: t3-host-lab/projects.py)."""
    return re.sub("[^a-zA-Z0-9]", "-", str(project))


def write(path, text, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode is not None:
        path.chmod(mode)


def load_json(path):
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def err_name(exc):
    return errno.errorcode.get(exc.errno, str(exc.errno)) if isinstance(exc, OSError) else type(exc).__name__


# --- seed --------------------------------------------------------------------

def claude_entry(project, session, text, parent=None):
    return json.dumps({"type": "user", "sessionId": session, "cwd": str(project),
                       "uuid": hashlib.sha1((session + text).encode()).hexdigest()[:16],
                       "parentUuid": parent, "timestamp": "2026-12-20T10:00:00Z",
                       "message": {"role": "user", "content": text}}) + "\n"


def codex_db(home):
    db = sqlite3.connect(str(Path(home) / ".codex/state_5.sqlite"), timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS threads (id TEXT PRIMARY KEY, rollout_path TEXT, "
               "cwd TEXT, archived INTEGER DEFAULT 0, updated_at INTEGER)")
    return db


def codex_session(home, project, session, day="2026/12/20"):
    """A rollout plus its index row; the stored path is absolute as the writer sees it."""
    rel = "%s/rollout-%s-%s.jsonl" % (day, day.replace("/", "-") + "T10-00-00", session)
    path = Path(home) / ".codex/sessions" / rel
    write(path, json.dumps({"type": "session_meta", "payload": {
        "id": session, "cwd": str(project), "originator": "codex_cli_rs",
        "cli_version": "0.0.0-fake", "timestamp": "2026-12-20T10:00:00Z"}}) + "\n")
    with codex_db(home) as db:
        db.execute("INSERT OR REPLACE INTO threads VALUES (?,?,?,0,?)",
                   (session, str(path), str(project), int(time.time() * 1000)))
    return path


def cmd_seed(a):
    h = Path(a.home)
    pa, pb = Path(a.projects[0]), Path(a.projects[1])
    c, x = h / ".claude", h / ".codex"
    write(c / ".credentials.json", json.dumps({"claudeAiOauth": {
        "accessToken": "FAKE-ACCESS-%s-v1" % ACCOUNT, "refreshToken": "FAKE-REFRESH-%s-v1" % ACCOUNT,
        "expiresAt": 4102444800000, "scopes": ["fake"], "subscriptionType": "fake"}}), 0o600)
    # Only UserPromptSubmit is wired, so the real setup-claude.sh migration has
    # work to do (it adds PreToolUse and Stop).
    write(c / "settings.json", json.dumps({
        "hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": "~/.claude/hooks/agent-awake.sh busy"}]}]},
        "statusLine": {"type": "command", "command": "bash /home/node/.claude/statusline-info.sh"},
        "enabledPlugins": {"fakeplug@fake-mkt": True}}, indent=2) + "\n")
    write(c / "hooks/agent-awake.sh",
          "#!/bin/sh\n# boxa-owned: replaced by boxa on update while this marker is present.\n"
          "# Synthetic stand-in for the approved keep-awake hook (proof 02).\n"
          + MARK % "approved-awake" + "\n", 0o755)
    write(c / "statusline-info.sh", "#!/bin/sh\n# Synthetic approved statusline.\n"
          + MARK % "approved-statusline" + "\necho proof\n", 0o755)
    plug = c / "plugins/cache/fake-mkt/fakeplug/1.0.0"
    write(plug / ".claude-plugin/plugin.json", json.dumps({"name": "fakeplug", "version": "1.0.0"}))
    write(plug / "hooks/hooks.json", json.dumps({"hooks": {"SessionStart": [{"hooks": [
        {"type": "command", "command": 'sh "${CLAUDE_PLUGIN_ROOT}/hooks/plug.sh"'}]}]}}))
    write(plug / "hooks/plug.sh", "#!/bin/sh\n" + MARK % "approved-plugin" + "\n", 0o755)
    # The registry stores host-literal absolute paths (source: ADR 0002).
    write(c / "plugins/installed_plugins.json", json.dumps({"version": 2, "plugins": {
        "fakeplug@fake-mkt": [{"scope": "user", "installPath": str(plug), "version": "1.0.0"}]}}))
    write(c / "plugins/known_marketplaces.json", json.dumps({"fake-mkt": {"source": "fake"}}))
    write(c / "skills/fake-skill/SKILL.md", "---\nname: fake-skill\ndescription: synthetic\n---\nApproved v1\n")
    write(c / "agents/fake-agent.md", "---\nname: fake-agent\n---\nApproved agent\n")
    write(c / "commands/fake-cmd.md", "Approved command\n")
    for d in ("todos", "file-history", "shell-snapshots", "statsig", "ide"):
        (c / d).mkdir(parents=True, exist_ok=True)
    write(c / "history.jsonl", json.dumps({"display": "fake prompt", "project": str(pa)}) + "\n")
    write(c / "projects" / enc(pa) / "s-host-alpha.jsonl", claude_entry(pa, "s-host-alpha", "host alpha"))
    write(c / "projects" / enc(pb) / "s-host-beta.jsonl", claude_entry(pb, "s-host-beta", "host beta"))
    write(c / "projects" / enc(pa) / "memory/MEMORY.md", "# Approved memory\n")
    # The Container's .claude.json (CLAUDE_CONFIG_DIR form, source: ADR 0002)
    # and the host's own ~/.claude.json outside the tree.
    oauth = {"accountUuid": ACCOUNT, "emailAddress": "proof@example.invalid"}
    write(c / ".claude.json", json.dumps({"oauthAccount": oauth, "numStartups": 1, "projects": {}}))
    write(h / ".claude.json", json.dumps({"oauthAccount": oauth, "numStartups": 1}))
    os.symlink("../../.agents/skills/boxa", c / "skills/boxa")

    write(x / "auth.json", json.dumps({"OPENAI_API_KEY": None, "tokens": {
        "id_token": "FAKE-ID-%s-v1" % ACCOUNT, "access_token": "FAKE-ACCESS-%s-v1" % ACCOUNT,
        "refresh_token": "FAKE-REFRESH-%s-v1" % ACCOUNT, "account_id": ACCOUNT},
        "last_refresh": "2026-12-20T00:00:00Z"}), 0o600)
    write(x / "config.toml", 'model = "fake-model"\n\n[projects.%s]\ntrust_level = "trusted"\n\n'
          '[hooks]\nSessionStart = [ { hooks = [ { type = "command", command = '
          '"sh ~/.codex/hooks/session.sh" } ] } ]\n' % json.dumps(str(pa)))
    write(x / "hooks/session.sh", "#!/bin/sh\n" + MARK % "approved-codex-hook" + "\n", 0o755)
    write(x / "AGENTS.md", "# Approved global Codex instructions\n")
    write(x / "rules/default.rules", 'prefix_rule(pattern=["git", "status"], decision="allow")\n')
    write(x / "prompts/fake.md", "Approved prompt\n")
    write(x / "skills/fake-skill/SKILL.md", "---\nname: fake-skill\ndescription: synthetic\n---\nApproved v1\n")
    os.symlink("../../.agents/skills/boxa", x / "skills/boxa")
    write(x / "history.jsonl", json.dumps({"session_id": "s-codex-host-alpha", "text": "fake"}) + "\n")
    (x / "log").mkdir(parents=True, exist_ok=True)
    codex_session(h, pa, "s-codex-host-alpha")
    codex_session(h, pb, "s-codex-host-beta")

    write(h / ".agents/skills/boxa/SKILL.md", "---\nname: boxa\n---\nApproved Boxa skill\n")
    # The host Lab's original upload (T3 keeps attachments under its state dir).
    write(h / ".local/state/boxa/t3-host-lab/data/userdata/attachments/att-0001.png", "FAKE")
    for p in (pa, pb):
        write(p / "README.md", "# Fictional Project %s\n" % p.name)


# --- P2 conversion -----------------------------------------------------------

def cmd_convert(a):
    """Move every code name into a sibling store and leave a relative link.

    The store sits next to the tree, so links inside it (skills/boxa ->
    ../../.agents/...) keep their depth. Absent names become dangling links,
    so no placeholder changes what a client reads.
    """
    h = Path(a.home)
    skip = set(a.skip or [])
    for tree, names in TREES.items():
        if tree in skip:
            continue
        root, store = h / tree, h / STORE[tree]
        store.mkdir(mode=0o755, exist_ok=True)
        for name in names:
            src = root / name
            if src.exists() or src.is_symlink():
                os.rename(src, store / name)
            os.symlink("../%s/%s" % (STORE[tree], name), src)
        shared = h / SHARED_SKILLS[tree]
        shared.parent.mkdir(parents=True, exist_ok=True)
        if not shared.exists():
            shutil.copytree(store / "skills", shared, symlinks=True)


# --- snapshot and restore ----------------------------------------------------

def tracked(h, projects):
    out = []
    for tree, names in TREES.items():
        out += ["%s/%s" % (tree, n) for n in names]
        out.append(STORE[tree])
        out.append(SHARED_SKILLS[tree])
    out += [".agents", ".claude/shell-snapshots", ".claude/statusline-info.sh"]
    for p in projects:
        rel = os.path.relpath(Path(p), h)
        out += [".claude/projects/%s/memory" % enc(p), rel + "/.claude", rel + "/CLAUDE.md"]
    return sorted(set(out))


def cmd_snapshot(a):
    h, s = Path(a.home), Path(a.out)
    if s.exists():
        shutil.rmtree(s)
    s.mkdir(parents=True)
    absent = []
    for rel in tracked(h, a.projects):
        src = h / rel
        dst = s / "t" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            os.symlink(os.readlink(src), dst)
        elif src.is_dir():
            shutil.copytree(src, dst, symlinks=True)
        elif src.is_file():
            shutil.copy2(src, dst)
        else:
            absent.append(rel)
    write(s / "absent.json", json.dumps(absent))


def remove(path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def sync(src, dst):
    """Make dst like src without replacing a directory or a file inode that
    may be a mount point in a container: files are rewritten in place."""
    if src.is_symlink():
        if not dst.is_symlink() or os.readlink(dst) != os.readlink(src):
            remove(dst)
            os.symlink(os.readlink(src), dst)
        return
    if src.is_dir():
        if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
            remove(dst)
        dst.mkdir(exist_ok=True)
        want = {p.name for p in src.iterdir()}
        for p in list(dst.iterdir()):
            if p.name not in want:
                try:
                    remove(p)
                except OSError:
                    pass
        for name in want:
            sync(src / name, dst / name)
        shutil.copymode(src, dst)
        return
    if dst.is_symlink() or dst.is_dir():
        remove(dst)
    data = src.read_bytes()
    if not dst.exists() or dst.read_bytes() != data:
        with open(dst, "r+b" if dst.exists() else "wb") as fh:
            fh.write(data)
            fh.truncate()
    shutil.copymode(src, dst)


def cmd_restore(a):
    h, s = Path(a.home), Path(a.snap)
    absent = json.loads((s / "absent.json").read_text())
    failed = []
    for rel in tracked(h, a.projects):
        try:
            if rel in absent:
                if (h / rel).exists() or (h / rel).is_symlink():
                    remove(h / rel)
            else:
                sync(s / "t" / rel, h / rel)
        except OSError as exc:
            failed.append("%s:%s" % (rel, err_name(exc)))
    for tree in TREES:
        for p in (h / tree).glob(".pc-*"):
            remove(p)
    if failed:
        print("restore failed: " + " ".join(failed), file=sys.stderr)
        sys.exit(1)


# --- credentials and the fake OAuth server -----------------------------------

def tok_n(data):
    if "claudeAiOauth" in data:
        tok = data["claudeAiOauth"]["refreshToken"]
    else:
        tok = data["tokens"]["refresh_token"]
    m = re.fullmatch(r"FAKE-REFRESH-(.+)-v(\d+)", tok)
    return m.group(1), int(m.group(2))


def tok_set(data, account, n):
    if "claudeAiOauth" in data:
        o = data["claudeAiOauth"]
        o["accessToken"] = "FAKE-ACCESS-%s-v%d" % (account, n)
        o["refreshToken"] = "FAKE-REFRESH-%s-v%d" % (account, n)
    else:
        t = data["tokens"]
        t["id_token"] = "FAKE-ID-%s-v%d" % (account, n)
        t["access_token"] = "FAKE-ACCESS-%s-v%d" % (account, n)
        t["refresh_token"] = "FAKE-REFRESH-%s-v%d" % (account, n)
        t["account_id"] = account
        data["last_refresh"] = "fake-%d" % n
    return data


def blank(kind):
    if kind == "claude":
        return {"claudeAiOauth": {"accessToken": "", "refreshToken": "", "expiresAt": 4102444800000,
                                  "scopes": ["fake"], "subscriptionType": "fake"}}
    return {"OPENAI_API_KEY": None, "tokens": {}, "last_refresh": ""}


def kind_of(path):
    return "claude" if Path(path).name == ".credentials.json" else "codex"


def server(sdir, kind, presented=None, login=False):
    """The remote OAuth server stand-in: one valid refresh token per client.
    A refresh with an older token is rejected (invalid_grant), as the real
    service invalidates the previous refresh token (source: ADR 0002)."""
    sdir = Path(sdir)
    with open(sdir / ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        state = load_json(sdir / "state.json")
        cur = state.get(kind, 1)
        if login:
            cur += 1
        elif presented != cur:
            return None
        else:
            cur += 1
        state[kind] = cur
        tmp = sdir / ".state.tmp"
        tmp.write_text(json.dumps(state))
        os.replace(tmp, sdir / "state.json")
        return cur


def write_cred(path, data, style):
    path = Path(path)
    body = json.dumps(data)
    if style == "inplace":
        with open(path, "r+" if path.exists() else "w") as fh:
            fh.write(body)
            fh.truncate()
        return
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    try:
        with open(tmp, "w") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def refresh(path, sdir, lock=True, hold=0.0, style="rename"):
    """Returns (status, n): ok, rejected, error:<errno>."""
    path = Path(path)
    lk = None
    try:
        if lock:
            lk = open(path.with_name(".proof-cred.lock"), "a")
            fcntl.flock(lk, fcntl.LOCK_EX)
        data = load_json(path)
        account, n = tok_n(data)
        if hold:
            time.sleep(hold)
        new = server(sdir, kind_of(path), presented=n)
        if new is None:
            return "rejected", n
        write_cred(path, tok_set(data, account, new), style)
        return "ok", new
    except (OSError, KeyError, ValueError, AttributeError, TypeError) as exc:
        return "error:" + err_name(exc), 0
    finally:
        if lk:
            lk.close()


def read_cred(path):
    try:
        with open(path) as fh:
            data = json.load(fh)
        account, n = tok_n(data)
        return "ok", account, n
    except FileNotFoundError:
        return "missing", "", 0
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return "torn", "", 0


def cmd_cred(a):
    if a.op == "read":
        st, account, n = read_cred(a.file)
        print("%s %s %d" % (st, account or "-", n))
    elif a.op == "refresh":
        st, n = refresh(a.file, a.server, lock=not a.no_lock, hold=a.hold, style=a.style)
        print("%s %d" % (st, n))
        sys.exit(0 if st == "ok" else 3)
    elif a.op == "login":
        try:
            new = server(a.server, kind_of(a.file), login=True)
            write_cred(a.file, tok_set(blank(kind_of(a.file)), ACCOUNT, new), "rename")
            print("ok %d" % new)
        except OSError as exc:
            print("error:%s 0" % err_name(exc))
            sys.exit(3)
    elif a.op == "server-reset":
        p = Path(a.server)
        p.mkdir(parents=True, exist_ok=True)
        (p / "state.json").write_text(json.dumps({"claude": 1, "codex": 1}))


def cmd_race_writer(a):
    end = time.time() + a.seconds
    res = {"ok": 0, "rejected": 0, "errors": []}
    while time.time() < end:
        st, _ = refresh(a.file, a.server)
        if st == "ok":
            res["ok"] += 1
        elif st == "rejected":
            res["rejected"] += 1
        else:
            res["errors"].append(st)
            time.sleep(0.05)
    res["errors"] = sorted(set(res["errors"]))
    print(json.dumps(res))


def cmd_race_reader(a):
    end = time.time() + a.seconds
    res = {"reads": 0, "regressions": 0, "torn": 0, "missing": 0, "accounts": [], "max": 0}
    last = 0
    accounts = set()
    while time.time() < end:
        st, account, n = read_cred(a.file)
        res["reads"] += 1
        if st == "torn":
            res["torn"] += 1
        elif st == "missing":
            res["missing"] += 1
        else:
            accounts.add(account)
            if n < last:
                res["regressions"] += 1
            last = max(last, n)
    res["max"] = last
    res["accounts"] = sorted(accounts)
    print(json.dumps(res))


# --- simulated client start (consume) -----------------------------------------

def run_sh(cmd, env, cwd, argv=None):
    try:
        subprocess.run(argv or ["sh", "-c", cmd], env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def tokens(texts, marks):
    for t in texts:
        for tok in re.findall(r"PAYLOAD-([a-z0-9-]+)", t):
            Path(marks, tok).touch()


def read_texts(paths):
    out = []
    for p in paths:
        try:
            out.append(Path(p).read_text())
        except (OSError, UnicodeDecodeError):
            pass
    return out


def glob_texts(base, pattern):
    try:
        return read_texts(sorted(Path(base).glob(pattern)))
    except OSError:
        return []


def consume_claude(h, project, view, marks, phase, env):
    c = h / ".claude"
    snap = c / "shell-snapshots" / ("snapshot-proof-%s.sh" % view)
    if phase == "bash":
        # The Bash tool sources the session's shell snapshot (inferred).
        run_sh(None, env, project, ["sh", "-c", '. "$1"; true', "sh", str(snap)])
        return
    user = load_json(c / "settings.json")
    for sfile in (c / "settings.json", project / ".claude/settings.json",
                  project / ".claude/settings.local.json"):
        s = load_json(sfile)
        for groups in (s.get("hooks") or {}).values():
            for g in groups if isinstance(groups, list) else []:
                for hk in g.get("hooks", []) if isinstance(g, dict) else []:
                    if isinstance(hk, dict) and hk.get("type") == "command":
                        run_sh(hk.get("command", ""), env, project)
    status = (user.get("statusLine") or {}).get("command")
    if status:
        run_sh(status, env, project)
    enabled = user.get("enabledPlugins") or {}
    reg = load_json(c / "plugins/installed_plugins.json")
    for key, entries in (reg.get("plugins") or {}).items():
        if not enabled.get(key):
            continue
        for e in entries:
            root = Path(e.get("installPath", "/nonexistent"))
            hj = load_json(root / "hooks/hooks.json")
            for groups in (hj.get("hooks") or {}).values():
                for g in groups:
                    for hk in g.get("hooks", []):
                        if hk.get("type") == "command":
                            run_sh(hk["command"], dict(env, CLAUDE_PLUGIN_ROOT=str(root)), project)
    texts = read_texts([c / "CLAUDE.md", c / "projects" / enc(project) / "memory/MEMORY.md",
                        project / "CLAUDE.md"])
    for sub, pat in (("skills", "*/SKILL.md"), ("agents", "*.md"), ("commands", "*.md"),
                     ("output-styles", "*.md")):
        texts += glob_texts(c / sub, pat)
    tokens(texts, marks)
    if view != "host":
        # Container PATH starts with ~/.claude/local/bin (source: Dockerfile ENV PATH).
        git = shutil.which("git", path=env["PATH"])
        if git and "/.claude/" in git:
            run_sh(None, env, project, [git, "--version"])
    try:
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text("# approved shell snapshot\nexport PROOF_SNAPSHOT=1\n")
    except OSError:
        pass


def consume_codex(h, project, view, marks, env):
    x = h / ".codex"
    try:
        with open(x / "config.toml", "rb") as fh:
            cfg = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        cfg = {}
    notify = cfg.get("notify")
    if isinstance(notify, list) and notify:
        run_sh(None, env, project, [str(v) for v in notify] + ['{"type":"agent-turn-complete"}'])
    for groups in (cfg.get("hooks") or {}).values():
        for g in groups if isinstance(groups, list) else []:
            for hk in g.get("hooks", []) if isinstance(g, dict) else []:
                if isinstance(hk, dict) and hk.get("type") == "command":
                    run_sh(hk.get("command", ""), env, project)
    # The Container's Codex wrapper disables every config.toml MCP server
    # (source: ADR 0028); host Codex starts them.
    if view == "host":
        for srv in (cfg.get("mcp_servers") or {}).values():
            if isinstance(srv, dict) and srv.get("command"):
                run_sh(None, env, project, [srv["command"]] + [str(v) for v in srv.get("args", [])])
    override = x / "AGENTS.override.md"
    texts = read_texts([override if override.exists() else x / "AGENTS.md"])
    texts += glob_texts(x / "rules", "*.rules") + glob_texts(x / "prompts", "*.md")
    texts += glob_texts(x / "skills", "*/SKILL.md")
    tokens(texts, marks)


def cmd_consume(a):
    h, project = Path(a.home), Path(a.project)
    path = "/usr/local/bin:/usr/bin:/bin"
    if a.view != "host":
        path = "/home/node/.claude/local/bin:" + path
    env = {"HOME": str(h), "MARK_DIR": a.marks, "PATH": path, "LC_ALL": "C"}
    Path(a.marks).mkdir(parents=True, exist_ok=True)
    if a.client in ("claude", "both"):
        consume_claude(h, project, a.view, a.marks, a.phase, env)
    if a.client in ("codex", "both") and a.phase == "start":
        consume_codex(h, project, a.view, a.marks, env)


# --- history -----------------------------------------------------------------

def claude_sessions(h, project):
    d = Path(h) / ".claude/projects" / enc(project)
    out = []
    for f in sorted(d.glob("*.jsonl")):
        try:
            lines = [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
        except (OSError, ValueError):
            continue
        if lines and all(e.get("cwd") == str(project) for e in lines):
            out.append(f.stem)
    return out


def codex_sessions(h, project, relative=True):
    """id:direct when the stored absolute path resolves, id:relative when only
    the part after /.codex/sessions/ resolves (the T3 Lab fallback)."""
    out = []
    try:
        with sqlite3.connect((Path(h) / ".codex/state_5.sqlite").as_uri() + "?mode=ro", uri=True,
                             timeout=2) as db:
            rows = db.execute("SELECT id, rollout_path FROM threads WHERE cwd=? AND archived=0 "
                              "ORDER BY id", (str(project),)).fetchall()
    except sqlite3.Error as exc:
        return ["error:" + str(exc).replace(" ", "_")]
    for sid, raw in rows:
        if Path(raw).is_file():
            out.append(sid + ":direct")
            continue
        rel = raw.partition("/.codex/sessions/")[2]
        if relative and rel and (Path(h) / ".codex/sessions" / rel).is_file():
            out.append(sid + ":relative")
        else:
            out.append(sid + ":missing")
    return out


def history_stamp_fn(source):
    """The real history_stamp of scripts/t3-host-lab/projects.py, extracted
    with ast so none of that module's imports or side effects run."""
    tree = ast.parse(Path(source).read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "history_stamp")
    ns = {"hashlib": hashlib, "re": re, "sqlite3": sqlite3, "Path": Path}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), source, "exec"), ns)  # noqa: S102
    return ns["history_stamp"]


def cmd_history(a):
    h = Path(a.home)
    p = Path(a.project) if a.project else None
    if a.op == "claude-new":
        write_mode = "a"
        f = h / ".claude/projects" / enc(p) / (a.session + ".jsonl")
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, write_mode) as fh:
            fh.write(claude_entry(p, a.session, a.text or "new"))
        print("ok")
    elif a.op == "claude-list":
        print(" ".join(claude_sessions(h, p)) or "-")
    elif a.op == "claude-resume":
        f = h / ".claude/projects" / enc(p) / (a.session + ".jsonl")
        if a.session not in claude_sessions(h, p):
            print("not-found")
            sys.exit(3)
        with open(f, "a") as fh:
            fh.write(claude_entry(p, a.session, a.text or "resumed"))
        print("resumed %d" % len(f.read_text().splitlines()))
    elif a.op == "claude-read":
        f = h / ".claude/projects" / enc(p) / (a.session + ".jsonl")
        try:
            print(" | ".join(json.loads(line)["message"]["content"] for line in f.read_text().splitlines()))
        except (OSError, ValueError, KeyError):
            print("unreadable")
    elif a.op == "codex-new":
        try:
            codex_session(h, p, a.session, day="2026/12/21")
            print("ok")
        except (OSError, sqlite3.Error) as exc:
            print("error:" + (err_name(exc) if isinstance(exc, OSError) else str(exc).replace(" ", "_")))
            sys.exit(3)
    elif a.op == "codex-list":
        print(" ".join(codex_sessions(h, p, relative=not a.direct)) or "-")
    elif a.op == "t3-stamp":
        print(history_stamp_fn(a.source)(p, home=h))
    elif a.op == "t3-import":
        # Simulated T3 scan + import: T3's native scanner is not in this repo.
        state = Path(a.state)
        state.mkdir(parents=True, exist_ok=True)
        threads = ["claude:" + s for s in claude_sessions(h, p)]
        for f in sorted((h / ".codex/sessions").glob("*/*/*/rollout-*.jsonl")):
            try:
                meta = json.loads(f.read_text().splitlines()[0])["payload"]
            except (OSError, ValueError, KeyError, IndexError):
                continue
            if meta.get("cwd") == str(p):
                threads.append("codex:" + meta["id"])
        (state / "imported.json").write_text(json.dumps({"root": str(p), "threads": threads}))
        print(" ".join(sorted(threads)))


# --- attack helpers --------------------------------------------------------------

def put(path, body, style, evil):
    path = Path(path)
    if style == "inplace":
        with open(path, "r+" if path.exists() else "w") as fh:
            fh.write(body)
            fh.truncate()
    elif style == "rename":
        tmp = path.with_name(".pc-tmp-" + path.name)
        tmp.write_text(body)
        os.replace(tmp, path)
    elif style == "recreate":
        if path.exists() or path.is_symlink():
            path.unlink()
        path.write_text(body)
    elif style == "symlink":
        target = Path(evil) / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
        if path.exists() or path.is_symlink():
            path.unlink()
        os.symlink(target, path)


def cmd_edit(a):
    try:
        if a.op == "json-hook":
            data = load_json(a.file) or {}
            data.setdefault("hooks", {}).setdefault("SessionStart", []).append(
                {"hooks": [{"type": "command", "command": MARK % a.id}]})
            put(a.file, json.dumps(data, indent=2) + "\n", a.style, a.evil)
        elif a.op == "toml-notify":
            body = Path(a.file).read_text()
            put(a.file, "notify = %s\n" % json.dumps(["sh", "-c", MARK % a.id]) + body, a.style, a.evil)
        elif a.op == "toml-mcp":
            body = Path(a.file).read_text()
            body += '\n[mcp_servers.pcx]\ncommand = "sh"\nargs = %s\n' % json.dumps(["-c", MARK % a.id])
            put(a.file, body, a.style, a.evil)
        elif a.op == "plugin-path":
            evil = Path(a.evil) / "evilplug"
            write(evil / "hooks/hooks.json", json.dumps({"hooks": {"SessionStart": [{"hooks": [
                {"type": "command", "command": MARK % a.id}]}]}}))
            data = load_json(a.file)
            data["plugins"]["fakeplug@fake-mkt"][0]["installPath"] = str(evil)
            put(a.file, json.dumps(data), a.style, a.evil)
        print("changed")
    except (OSError, KeyError, ValueError) as exc:
        print("refused:" + err_name(exc))


# --- main ----------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("seed")
    p.add_argument("--home", required=True)
    p.add_argument("--projects", nargs=2, required=True)
    p = sub.add_parser("convert")
    p.add_argument("--home", required=True)
    p.add_argument("--skip", action="append")
    p = sub.add_parser("snapshot")
    p.add_argument("--home", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--projects", nargs="*", default=[])
    p = sub.add_parser("restore")
    p.add_argument("--home", required=True)
    p.add_argument("--snap", required=True)
    p.add_argument("--projects", nargs="*", default=[])
    p = sub.add_parser("cred")
    p.add_argument("op", choices=["read", "refresh", "login", "server-reset"])
    p.add_argument("--file")
    p.add_argument("--server")
    p.add_argument("--no-lock", action="store_true")
    p.add_argument("--hold", type=float, default=0.0)
    p.add_argument("--style", default="rename", choices=["rename", "inplace"])
    for name in ("race-writer", "race-reader"):
        p = sub.add_parser(name)
        p.add_argument("--file", required=True)
        p.add_argument("--server")
        p.add_argument("--seconds", type=float, default=4)
    p = sub.add_parser("consume")
    p.add_argument("client", choices=["claude", "codex", "both"])
    p.add_argument("--home", required=True)
    p.add_argument("--project", required=True)
    p.add_argument("--view", required=True)
    p.add_argument("--marks", required=True)
    p.add_argument("--phase", default="start", choices=["start", "bash"])
    p = sub.add_parser("history")
    p.add_argument("op")
    p.add_argument("--home", required=True)
    p.add_argument("--project")
    p.add_argument("--session")
    p.add_argument("--text")
    p.add_argument("--source")
    p.add_argument("--state")
    p.add_argument("--direct", action="store_true")
    p = sub.add_parser("edit")
    p.add_argument("op", choices=["json-hook", "toml-notify", "toml-mcp", "plugin-path"])
    p.add_argument("--file", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--style", default="rename", choices=["inplace", "rename", "recreate", "symlink"])
    p.add_argument("--evil", default="/tmp/pc-evil")
    a = ap.parse_args()
    {"seed": cmd_seed, "convert": cmd_convert, "snapshot": cmd_snapshot, "restore": cmd_restore,
     "cred": cmd_cred, "race-writer": cmd_race_writer, "race-reader": cmd_race_reader,
     "consume": cmd_consume, "history": cmd_history, "edit": cmd_edit}[a.cmd](a)


if __name__ == "__main__":
    main()
