"""Narrow web-send preflight. It cannot register a project, send a prompt or select a binary."""
import json
from pathlib import Path
import re
import subprocess as sp
import threading
import time

import projects
import routing as r
import t3
from stacks import ControlError

HERE = Path(__file__).resolve().parent
_checked = {}
_copied = {}
_needs_refresh = set()
_guard = threading.Lock()
_loading = False
_last_attempt = 0.0
TTL = 60


def routes():
    # A folder in ~/Projekty alone grants no permission to wake it.
    registered = r.registered()
    catalog = set(projects.paths().values())
    settings = json.loads((r.DATA / "userdata/settings.json").read_text())
    instances = settings.get("providerInstances", {})
    overrides = settings.get("projectSettingsOverrides", {})
    result = {}
    for key, root in r.roots().items():
        pid = registered.get(str(root))
        if (not pid or root not in catalog or root.resolve() != root
                or r.protected(root)):
            continue
        enabled = overrides.get(pid, {}).get("providerInstances", {})
        pair = []
        for driver in ("codex", "claudeAgent"):
            instance = driver + "-" + key
            entry = instances.get(instance, {})
            if (entry.get("driver") == driver and entry.get("enabled") is False
                    and entry.get("config", {}).get("binaryPath") == str(r.LAB / "bin" / instance)
                    and enabled.get(instance, {}).get("enabled") is True):
                pair.append(instance)
        if pair:
            result[pid] = (root, key, pair)
    return result


def preload(environment, running):
    """Populate only model availability. This cannot authorize or start a Boxa."""
    stamp = time.monotonic()
    request = {"environment":environment, "catalog":{p:pair for p,(_,pair) in running.items()}}
    try:
        proc = sp.run([r.node(), HERE / "ready.cjs"], input=json.dumps(request), text=True,
                      cwd=r.LAB, check=True, stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=25)
        available = json.loads(proc.stdout)
        if not isinstance(available,dict):
            return
        with _guard:
            for pid,(cid,pair) in running.items():
                for instance in pair:
                    old = _checked.get(instance)
                    if instance in _needs_refresh or (old and old[0] >= stamp):
                        continue
                    models = available.get(instance)
                    if isinstance(models,list) and all(isinstance(m,str) for m in models):
                        _checked[instance] = (stamp, environment, pid, cid, frozenset(models))
    except (OSError,ValueError,RuntimeError,sp.SubprocessError):
        # A miss always takes the ordinary synchronous check on send.
        return


def schedule(environment, running):
    global _loading, _last_attempt
    def run():
        global _loading
        try:
            preload(environment, running)
        finally:
            with _guard:
                _loading = False

    if not running or not environment or (r.LAB / "pending-import.json").exists():
        return
    with _guard:
        now = time.monotonic()
        if _loading or now - _last_attempt < 5:
            return
        if all((record := _checked.get(instance)) and now - record[0] < 30
               and record[1:4] == (environment,pid,cid)
               for pid,(cid,pair) in running.items() for instance in pair):
            return
        _loading, _last_attempt = True, now
    threading.Thread(target=run, daemon=True).start()


def sleeping(inventory, *, preheat=False):
    import launch
    live, _ = inventory()
    environment = launch.environment_id()
    configured = routes()
    if preheat:
        schedule(environment, {pid:(live[root][1],pair)
                               for pid,(root,_,pair) in configured.items() if root in live})
    return {"environment": environment,
            "projects": [{"id": pid, "instances": pair, "sleeping": root not in live}
                         for pid, (root, _, pair) in configured.items()]}


def target(body):
    import launch
    if (set(body) != {"environment", "project", "instance", "model"}
            or not isinstance(body.get("model"), str)
            or not re.fullmatch(r"[a-zA-Z0-9._:/+@-]{1,160}", body["model"])
            or any(not isinstance(s, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", s)
                   for k,s in body.items() if k != "model")):
        raise ValueError()
    if (r.LAB / "pending-import.json").exists():
        raise ControlError("Import historie nebyl dokončen. Otevři projekt přes výběr projektů.")
    if body["environment"] != launch.environment_id() or not launch.ready():
        raise ControlError("Prostředí T3 Lab není dostupné. Zpráva nebyla odeslána.")
    route = routes().get(body["project"])
    if not route or body["instance"] not in route[2]:
        raise ControlError("Agent nepatří k tomuto projektu. Otevři správnou Boxu přes Projekty.")
    projects.check_root(route[0])
    return route


def require_refresh(pair):
    # Only a successful native check can clear a restart, even if a background
    # catalog load completes between the restart and the first send.
    with _guard:
        _needs_refresh.update(pair)
        for provider in pair:
            _checked.pop(provider, None)


def prepare(body, auto):
    with t3.lock("lab-registration"):
        root, key, pair = target(body)
        started = False

        def cold_start(path, cid):
            nonlocal started
            started = True
            try:
                auto(path, cid)
            except (OSError, ValueError, ControlError, sp.SubprocessError) as err:
                print("Automatic Compose start failed",type(err).__name__,flush=True)

        cid = projects.regular_container(root, wake=True, on_start=cold_start)
        # Reuse a recent native check only for this exact verified Container.
        # A new Container ID or a cold start always forces a fresh check.
        instance = body["instance"]
        # A missing attachment marker in this process is not evidence that
        # a running Container was restarted. Enrollment already probes it.
        previous = _copied.get(key)
        changed = started or (previous is not None and previous != cid)
        if changed:
            require_refresh(pair)
        with _guard:
            refresh = instance in _needs_refresh
        if started or previous != cid:
            r.setup_copy(cid, root)
            r.signal_sync(key)
            _copied[key] = cid
        with _guard:
            record = _checked.get(instance)
        if (not refresh and record and record[1:4] == (body["environment"],body["project"],cid)
                and body["model"] in record[4] and time.monotonic() - record[0] < TTL):
            return {"ready": True, "started": False}
        # Revalidate after the slow path. No configuration edits or history imports.
        if target(body) != (root, key, pair):
            raise ControlError("Projekt se mezitím změnil. Zpráva zůstala rozepsaná.")
        payload = dict(body, pair=pair, started=refresh)
        try:
            sp.run([r.node(), HERE / "ready.cjs"], input=json.dumps(payload), text=True,
                   cwd=r.LAB, check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=70)
        except (OSError, sp.SubprocessError):
            raise ControlError("Boxa běží, ale vybraný agent není připravený. Zkontroluj ho v T3 a zkus odeslat znovu.") from None
        if target(body) != (root,key,pair) or projects.regular_container(root) != cid:
            raise ControlError("Boxa se mezitím změnila. Zpráva zůstala rozepsaná.")
        with _guard:
            _needs_refresh.discard(instance)
            _checked[instance] = (time.monotonic(), body["environment"], body["project"], cid,
                                  frozenset([body["model"]]))
        return {"ready": True, "started": started}
