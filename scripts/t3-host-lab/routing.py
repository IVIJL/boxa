"""Project-scoped provider routes and attachment delivery for T3 on WSL."""
import functools
import hashlib
import json
import os
import re
import sqlite3
import subprocess as sp
import time
from contextlib import closing
from pathlib import Path

import preferences

ROOTS = {}
# Reserve T3's built-in names and disable obsolete unscoped instances.
RETIRED = ("codex","claudeAgent","codex-b","claudeAgent-b")
LAB = Path.home() / ".local/state/boxa/t3-host-lab"
DATA = LAB / "data"
ATTACH = DATA / "userdata/attachments"
DB = DATA / "userdata/statev2.sqlite"
PID = LAB / "host.pid"
DRIVERS = {"codex": "codex", "claude": "claudeAgent"}
REGISTRY = LAB / "routes.json"
LABELS = {}
INSTANCES = {}


def trusted_bins():
    # Never resolve a host executable from a project's cwd or its node_modules.
    versions = Path.home() / ".nvm/versions/node"
    def version(path):
        return tuple(map(int, path.name[1:].split(".")))
    dirs = [p for p in versions.glob("v*") if re.fullmatch(r"v\d+\.\d+\.\d+",p.name)]
    return [p / "bin" for p in sorted(dirs,key=version,reverse=True)] + [
        Path.home()/".local/bin", Path("/usr/local/bin"), Path("/usr/bin")]


def protected(root):
    """Keep Lab's trusted executables and state outside writable Projects."""
    import t3
    places = [t3.ROOT, t3.STATE, LAB, t3.CACHE, Path.home()/".local/share/boxa",
              t3.redirect_dir(), *trusted_bins()]
    places.extend(Path(p) for p in preferences.load()["protectedCheckouts"])
    root = root.resolve()
    return any(p.is_relative_to(root) or root.is_relative_to(p)
               for path in places for p in (path, path.resolve()))


def trusted_environment():
    # Lab and its child Git processes inherit these settings. Never change
    # the user's Git configuration or resolve programs via a workspace.
    paths = [str(p) for p in trusted_bins() if p.is_dir()]
    paths += ["/usr/local/sbin", "/usr/sbin", "/sbin", "/bin"]
    env = {k:v for k,v in os.environ.items()
           if not k.startswith("GIT_CONFIG_") and k not in {
               "GIT_DIR","GIT_WORK_TREE","GIT_INDEX_FILE","GIT_EXEC_PATH","BASH_ENV","ENV"}}
    env["PATH"] = os.pathsep.join(paths)
    git = {"core.hooksPath":"/dev/null", "core.fsmonitor":"false",
           "protocol.ext.allow":"never", "submodule.recurse":"false"}
    env["GIT_CONFIG_COUNT"] = str(len(git))
    for i, (name, value) in enumerate(git.items()):
        env[f"GIT_CONFIG_KEY_{i}"] = name
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


@functools.lru_cache(maxsize=1)
def node():
    for folder in trusted_bins():
        path = folder / "node"
        if path.is_file() and os.access(path, os.X_OK):
            result = sp.run([path,"--version"], capture_output=True, check=False, timeout=6, text=True)
            match = re.match(r"v(\d+)\.",result.stdout)
            if result.returncode == 0 and match and int(match.group(1)) >= 22:
                return path
    raise RuntimeError("Boxa T3 Lab requires Node.js 22+ in NVM or a standard Linux bin directory.")


def route_key(root):
    return "p" + hashlib.sha256(str(root).encode()).hexdigest()[:20]


def roots():
    result = {}
    if REGISTRY.exists():
        for raw in json.loads(REGISTRY.read_text()):
            path = Path(raw)
            if path.is_absolute() and path not in result.values() and path not in (Path("/"), Path.home()):
                result[route_key(path)] = path
    return result


def remember(root):
    current = roots()
    if root not in current.values():
        current[route_key(root)] = root
        tmp = REGISTRY.with_suffix(".tmp")
        tmp.write_text(json.dumps([str(p) for p in current.values()]))
        tmp.replace(REGISTRY)


def reload_routes():
    ROOTS.clear()
    ROOTS.update(roots())
    LABELS.clear()
    LABELS["host"] = "HOST WSL"
    for key, path in ROOTS.items():
        LABELS[key] = "Boxa " + path.name[:60]
    INSTANCES.clear()
    INSTANCES.update({(target, name): driver + "-" + target
                      for target in LABELS for name, driver in DRIVERS.items()})


reload_routes()


def host_binary(kind):
    if kind not in ("codex", "claude"):
        raise ValueError("Unsupported native provider")
    for folder in [Path.home()/".local/bin", *trusted_bins()]:
        cli = folder / kind
        if cli.is_file() and os.access(cli, os.X_OK):
            return cli
    raise RuntimeError(f"Missing native CLI {kind}")


def open_db():
    return sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=1)


def registered():
    with closing(open_db()) as db:
        return {path: pid for path, pid in db.execute(
            "SELECT workspace_root,project_id FROM projection_projects "
            "WHERE deleted_at IS NULL AND archived_at IS NULL")}


def scratch_thread(cwd):
    """Match T3's actual No project worktree, never an arbitrary host directory."""
    root = DATA / "scratch"
    if cwd.parent != root or cwd.resolve() != cwd:
        return False
    with closing(open_db()) as db:
        return db.execute("""
            SELECT 1 FROM projection_projects p
            JOIN orchestration_v2_projection_threads t ON t.project_id = p.project_id
            WHERE p.workspace_root = ? AND p.deleted_at IS NULL AND p.archived_at IS NULL
              AND t.deleted_at IS NULL AND t.archived_at IS NULL
              AND json_extract(t.payload_json, '$.worktreePath') = ?
            LIMIT 1
        """, (str(root), str(cwd))).fetchone() is not None


def configure_startup(settings):
    """Keep No project separate from both global providers and Boxa routes."""
    found = registered() if DB.is_file() else {}
    ids = {k: found[str(p)] for k, p in ROOTS.items() if str(p) in found}
    options = preferences.load()
    configure(settings, ids, options=options)
    scratch_id = found.get(str(DATA / "scratch"))
    overrides = settings["projectSettingsOverrides"]
    if scratch_id and (options["offerHost"] or scratch_id in overrides):
        entry = overrides.setdefault(scratch_id, {})
        entry["defaultRuntimeMode"] = "approval-required"
        choices = entry.setdefault("providerInstances", {})
        for (target, _), key in INSTANCES.items():
            if target == "host" and options["offerHost"]:
                choices.setdefault(key, {"enabled": True})
            else:
                choices[key] = {"enabled": False}
    return settings


def boxa_codex_model(target, options):
    return {"instanceId": INSTANCES[target, "codex"], "model": options["defaultCodexModel"]}


def configure(settings, ids, *, options=None):
    if options is None:
        options = preferences.load()
    overrides = settings.setdefault("projectSettingsOverrides", {})
    instances = settings.setdefault("providerInstances", {})
    settings.update(environmentName="Boxa Lab · WSL", defaultRuntimeMode="approval-required",
                    fallbackModelSelection=None, enableProviderUpdateChecks=False)
    # Keep built-in providers disabled, including old per-project overrides.
    for name in RETIRED:
        if name in instances:
            instances[name]["enabled"] = False
        for override in overrides.values():
            if name in override.get("providerInstances", {}):
                override["providerInstances"][name]["enabled"] = False
    for (target, cli), key in INSTANCES.items():
        name = "Claude" if cli == "claude" else "Codex"
        item = instances.setdefault(key, {})
        item.update(driver=DRIVERS[cli], enabled=False)
        item.setdefault("displayName", LABELS[target] + " · " + name)
        item.setdefault("accentColor", "#d97706" if target == "host" else "#0a9980")
        config = item.setdefault("config", {})
        config["binaryPath"] = str(LAB / "bin" / key)
        if cli == "codex":
            config["setupMode"] = "existing"
    # Provider instances are opt-in per project. There is no global host
    # fallback. T3 probes instances enabled by the project overrides.
    for target, pid in ids.items():
        if pid in overrides:
            project = overrides[pid]
            project["defaultRuntimeMode"] = "approval-required"
            if not options["offerHost"]:
                for cli in DRIVERS:
                    project.setdefault("providerInstances", {})[INSTANCES["host", cli]] = {"enabled":False}
            continue
        project = overrides.setdefault(pid, {})
        # Leave the chat model unset so T3 can carry the active thread's selection.
        model = boxa_codex_model(target, options)
        project.update(textGenerationModelSelection=model,
                       sourceControlWriterModelSelection=model, reviewGuideModelSelection=model,
                       defaultRuntimeMode="approval-required")
        project["providerInstances"] = {
            key: {"enabled": route == target or (route == "host" and options["offerHost"])}
            for (route, _), key in INSTANCES.items()
        }
    return settings


# Only committed message attachment IDs, not user-supplied filenames, decide
# visibility. Unknown, multiply owned and pending IDs are never published.
def publish(db, copy_state):
    owners = {}
    for path, key in db.execute("""
        SELECT p.workspace_root, json_extract(j.value, '$.id')
        FROM orchestration_v2_projection_messages m
        JOIN orchestration_v2_projection_threads t ON t.thread_id=m.thread_id
        JOIN projection_projects p ON p.project_id=t.project_id
        JOIN json_each(m.payload_json,'$.attachments') j
        WHERE t.deleted_at IS NULL AND p.deleted_at IS NULL
    """):
        if isinstance(key, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", key) and not key.startswith("pending-"):
            owners.setdefault(key, set()).add(path)
    files = {p.name: p for p in ATTACH.iterdir()
             if not p.is_symlink() and p.is_file() and not p.name.startswith(".")}
    for key, root in ROOTS.items():
        wanted = {name for name in files if owners.get(name.split(".", 1)[0]) == {str(root)}}
        if wanted or key in copy_state:
            publish_copy(key, root, files, wanted, copy_state)


def signal_sync(key):
    folder = LAB / "sync"
    folder.mkdir(exist_ok=True)
    (folder / key).touch()
    folder.touch()


def transfer(cid, root, manifest, sources):
    import tempfile
    code = Path(__file__).with_name("deliver.py").read_text()
    with tempfile.SpooledTemporaryFile(max_size=1024*1024, dir=LAB) as stream:
        stream.write((json.dumps(manifest) + "\n").encode())
        for path, size in sources:
            with path.open("rb") as src:
                remaining = size
                while remaining:
                    data = src.read(min(remaining, 1024*1024))
                    if not data:
                        raise ValueError("Changed attachment")
                    stream.write(data)
                    remaining -= len(data)
        stream.seek(0)
        sp.run(["docker","exec","-i","-u","node",cid,"/usr/bin/python3","-I","-c",code,
                ATTACH,root], stdin=stream, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
               timeout=90, check=True)


def setup_copy(cid, root):
    transfer(cid,root,None,[])


def publish_copy(key,root,files,wanted,state):
    import projects
    signal = LAB / "sync" / key
    epoch = signal.stat().st_mtime_ns if signal.exists() else 0
    versions = {name:(st.st_ino,st.st_size,st.st_mtime_ns)
                for name in sorted(wanted) if (st:=files[name].stat())}
    previous = state.get(key, ({}, 0, None, 0))
    if previous[:2] == (versions,epoch) and (previous[2] or time.monotonic() < previous[3]):
        return
    try:
        cid = projects.regular_container(root)
        old = previous[0] if previous[2] == cid and previous[1] == epoch else {}
        manifest = {n: (v[1] if old.get(n) != v else None) for n,v in versions.items()}
        transfer(cid, root, manifest, [(files[n],s) for n,s in manifest.items() if s is not None])
        state[key]=(versions,epoch,cid,0)
    except (OSError,ValueError,RuntimeError,sp.SubprocessError) as err:
        # Never wake an offline project merely to copy its attachments.
        state[key]=(versions,epoch,None,time.monotonic()+60)
        if not previous[3]:
            print("Attachment sync pending:",key,type(err).__name__,flush=True)


def watch():
    # SQLite's data_version also catches an upload already present at commit.
    import fcntl
    with (LAB / "watch.lock").open("a") as lock, open_db() as db:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        previous = None
        copy_state = {}
        while PID.exists():
            try:
                process = Path("/proc") / PID.read_text().strip() / "cmdline"
            except FileNotFoundError:
                return
            try:
                if os.fsencode(DATA) not in process.read_bytes().split(b"\0"):
                    return
                stamp = REGISTRY.stat().st_mtime_ns if REGISTRY.exists() else 0
                sync = (LAB / "sync").stat().st_mtime_ns if (LAB / "sync").exists() else 0
                current = (db.execute("PRAGMA data_version").fetchone()[0], ATTACH.stat().st_mtime_ns, stamp, sync)
                retry = any(deadline and time.monotonic() >= deadline for _,_,_,deadline in copy_state.values())
                if current != previous or retry:
                    if previous is None or stamp != previous[2]:
                        reload_routes()
                    publish(db, copy_state)
                    previous = current
            except (OSError, sqlite3.Error, ValueError, RuntimeError, sp.SubprocessError) as err:
                if previous is not None:
                    print("Attachment watcher retry:",type(err).__name__,flush=True)
                previous = None
                if not process.exists():
                    return
            time.sleep(.15)
