"""Host-side project enrollment. Only catalog IDs cross the web boundary."""
import hashlib
import json
import re
import sqlite3
import subprocess as sp
import sys
import time
from pathlib import Path

import preferences
import routing as r
import t3
import t3_web
from stacks import ControlError

HERE = Path(__file__).resolve().parent
SERVER = "http://127.0.0.1:39830"


def binary():
    return t3.CACHE / t3.VERSION / "t3"


def paths():
    return {k: p for k, p in t3_web.catalog().items()
            if p.resolve() == p and p not in (Path("/"),Path.home())
            and not any(c in str(p) for c in "\r\n:")}


def resolve(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Invalid id")
    root = paths().get(key)
    if not root or root.resolve(strict=True) != root:
        raise ValueError("Unknown directory")
    return root


def check_root(root):
    if r.protected(root):
        raise ControlError("Projekt obsahuje soubory řídící Boxu. Použij oddělený checkout.")


def check_mounts(info, root):
    mount = info[2].get(str(root), {})
    src = mount.get("Source", "")
    if (mount.get("Type") != "bind" or not mount.get("RW")
            or (src != str(root) and not re.fullmatch(
                r"/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/[^/]+/[0-9a-f]{64}", src))):
        raise RuntimeError("Název Boxy patří jinému projektu. Připojení jsem odmítl.")
    if str(r.ATTACH) in info[2]:
        raise RuntimeError("Neočekávané připojení příloh.")


def regular_container(root, wake=False, on_start=None):
    check_root(root)
    if not root.is_dir() or root.resolve() != root:
        raise RuntimeError("Adresář projektu není dostupný.")
    name, volume = t3.project_names(str(root))
    if not re.fullmatch(r"boxa-[A-Za-z0-9_.-]+", name):
        raise RuntimeError("Neplatný název Boxy.")
    with t3.lock(name):
        info = t3.inspect_container(name)
        if info:
            check_mounts(info, root)
        starting = wake and (not info or not info[1])
        try:
            if starting:
                with t3.lock("t3-release"):
                    if not info:
                        # A new Container also supports the original web. Never start a second T3 server.
                        t3.ensure_container(str(root), name, volume)
                    else:
                        t3.start_container(t3.runtime(), root)
            elif info and info[1]:
                # A `boxa stop --clean` can be at work in it.
                t3.refuse_during_deletion(name, str(root))
        except t3.ProjectBusy:
            raise ControlError("S Boxou projektu právě pracuje jiný příkaz boxa. "
                               "Nic se nespustilo. Až skončí, zkus to znovu.") from None
        if starting:
            info = t3.inspect_container(name)
        if not info or not info[1]:
            raise RuntimeError("Boxa neběží. Otevři ji přes Projekty.")
        check_mounts(info, root)
        cid = info[0]
        raw = t3.output("docker", "exec", "-u", "node", "-w", root, cid, "sh", "-ec",
                        'test "$(stat -c %U /proc/1)" = node && test -w "$PWD" && '
                        'test -x /home/node/.local/bin/codex && test -x /home/node/.local/bin/claude && '
                        'cat /etc/boxa/identity.json')
        identity = json.loads(raw)
        if identity.get("projectKey") != str(root) or name != "boxa-" + identity.get("project", ""):
            raise RuntimeError("Identita Boxy neodpovídá vybrané cestě.")
        if starting and on_start:
            on_start(root, cid)
    if wake and not starting:
        t3.ensure_review_server()
    return cid


def add(root):
    registered = r.registered()
    if str(root) not in registered:
        t3.output(binary(), "project", "add", root, "--base-dir", r.DATA, "--title", root.name, timeout=60)
        registered = r.registered()
    if str(root) not in registered:
        raise RuntimeError("T3 projekt nezaregistrovalo. Zkontroluj také archiv projektů.")
    return registered[str(root)]


def history_stamp(root, home=None):
    """Avoid a full T3 scan on repeat opens. This hint never decides ownership."""
    home = home or Path.home()
    digest = hashlib.sha256()
    def observe(path):
        digest.update(str(path).encode())
        try:
            st = path.lstat()
            digest.update(f"{st.st_mtime_ns}:{st.st_size}:{st.st_ino}".encode())
        except FileNotFoundError:
            digest.update(b"missing")

    claude = home / ".claude/projects" / re.sub("[^a-zA-Z0-9]", "-", str(root))
    for path in sorted(claude.glob("*.jsonl")):
        observe(path)
    codex = home / ".codex"
    try:
        with sqlite3.connect((codex / "state_5.sqlite").as_uri()+"?mode=ro", uri=True, timeout=.5) as db:
            rows = db.execute("SELECT id,rollout_path,updated_at FROM threads "
                              "WHERE cwd=? AND archived=0 ORDER BY id", (str(root),))
            for session, raw, updated in rows:
                digest.update(f"{session}:{updated}".encode())
                # The shared index may refer to either /home/node or the WSL home.
                relative = raw.partition("/.codex/sessions/")[2] if raw else ""
                if relative and not Path(relative).is_absolute() and ".." not in Path(relative).parts:
                    observe(codex / "sessions" / relative)
    except sqlite3.Error:
        for path in sorted((codex / "sessions").glob("*/*/*/*.jsonl*")):
            observe(path)
    return digest.hexdigest()


def open_project(key, *, manage_only=False, on_start=None):
    root = resolve(key)
    check_root(root)
    import launch
    with t3.lock("lab-registration"):
        if not launch.ready():
            raise RuntimeError("T3 Lab neběží. Použij spouštěč Boxa T3 Lab.")
        r.reload_routes()
        target = next((tag for tag, path in r.ROOTS.items() if root == path), None)
        if not target:
            target = r.route_key(root)
        cid = regular_container(root, wake=True, on_start=on_start)
        if manage_only and (target not in r.ROOTS or str(root) not in r.registered()):
            return {}
        r.setup_copy(cid, root)
        pid = add(root)
        if target not in r.ROOTS:
            r.remember(root)
            r.reload_routes()
        launch.wrappers()
        # Re-export any previously claimed attachments after recreation.
        r.signal_sync(target)
        options = preferences.load()
        cfg = r.configure({}, {target: pid}, options=options)
        # The registry is changed through the stock server's authenticated API.
        # Scanner access is limited to this selection, never a catalog refresh.
        desired = {key: cfg["providerInstances"][key]
                   for (route, _),key in r.INSTANCES.items() if route in (target,"host")}
        stamp = None
        refresh = False
        cache = r.LAB / "history" / target
        if not manage_only:
            try:
                stamp = pid + ":" + history_stamp(root)
                refresh = (not cache.is_file() or cache.read_text() != stamp or
                           time.time()-cache.stat().st_mtime > 1800)
            except OSError:
                refresh = True
        payload = {"projectId":pid, "root":str(root), "projectIds":list(r.registered().values()),
                   "history":refresh, "manageOnly":manage_only,
                   "initialModel":r.boxa_codex_model(target, options),
                   "providers":desired, "override":cfg["projectSettingsOverrides"][pid]}
        try:
            answer = sp.run([r.node(), HERE / "register.cjs"], input=json.dumps(payload),
                            cwd=r.LAB, text=True, capture_output=True, timeout=255, check=True)
            result = json.loads(answer.stdout)
        except (ValueError, sp.SubprocessError) as err:
            if isinstance(err, sp.CalledProcessError):
                print("T3 lab registration:", err.stderr[:240], file=sys.stderr)
            raise RuntimeError("T3 nepotvrdilo nastavení agentů. Zkus projekt znovu otevřít.") from None
        if manage_only:
            return {"providerWarning": not result.get("ready")}
        synced = result.get("synced") or {}
        if refresh and stamp and "importedCount" in synced and not synced.get("skippedCount"):
            cache.parent.mkdir(mode=0o700,exist_ok=True)
            cache.write_text(stamp)
        return {"environment":launch.environment_id(), "thread":result["thread"], "name":root.name,
                "imported":synced.get("importedCount",0), "historyWarning":bool(synced.get("failed"))}
