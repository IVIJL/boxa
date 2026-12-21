"""Compose is always executed as node against the project's inner daemon."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess as sp
import tempfile
import threading

import routing as r


class ControlError(RuntimeError):
    """Only these explicitly authored control errors may reach the picker."""


CONFIG = r.LAB / "compose-auto.json"
NAMES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")


def detect(root):
    for folder in (root, root / "docker"):
        if folder.is_symlink():
            continue
        for name in NAMES:
            candidate = folder / name
            if candidate.is_file() and not candidate.is_symlink():
                return str(candidate.relative_to(root))
    return None


def preferences():
    return json.loads(CONFIG.read_text()) if CONFIG.exists() else {}


def save(root, enabled):
    if type(enabled) is not bool:
        raise ValueError()
    items = preferences()
    if enabled:
        file = detect(root)
        if not file:
            raise ControlError("V kořeni projektu ani v docker/ není soubor Compose.")
        items[str(root)] = file
    else:
        items.pop(str(root), None)
    with tempfile.NamedTemporaryFile("w", dir=CONFIG.parent, delete=False) as out:
        json.dump(items, out, sort_keys=True)
    Path(out.name).replace(CONFIG)


def inner(cid, root, *args):
    return ["docker", "exec", "-u", "node", "-w", str(root), cid, "docker", *args]


def compose(cid, root, file, *args):
    # Preserve Compose's normal automatic override loading in the project root.
    if not file or file != detect(root):
        raise ControlError("Soubor Compose chybí nebo se změnil. Obnov seznam.")
    flags = ["-f", file] if "/" in file else []
    return inner(cid, root, "compose", *flags, *args)


def observe(cid, root, file):
    # Do not evaluate a project's Compose file or .env when listing folders.
    fmt = '{{.State}}\t{{.Label "com.docker.compose.project.config_files"}}\t{{.Label "com.docker.compose.oneoff"}}'
    try:
        result = sp.run(inner(cid, root, "ps", "-a", "--filter", "label=com.docker.compose.project",
                              "--format", fmt), stdin=sp.DEVNULL, capture_output=True,
                        text=True, timeout=5, check=True)
    except (OSError, sp.SubprocessError, UnicodeError):
        return "unknown"
    states = []
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        if (len(fields) == 3 and fields[2].lower() != "true" and
                str(root / file) in fields[1].split(",")):
            states.append(fields[0])
    count = states.count("running")
    if not count:
        return "off" if all(s in ("exited", "created") for s in states) else "partial"
    return "on" if count == len(states) else "partial"


class Stacks:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="compose")
        self.tasks = {}

    def status(self, cid, root, file):
        entry = self.tasks.get(root)
        if entry and entry[0] == cid:
            task = entry[1]
            if not task.done():
                return "starting"
            if task.exception():
                return "error"
        return observe(cid, root, file) if file else None

    def idle(self, roots):
        if any(root in self.tasks and not self.tasks[root][1].done() for root in roots):
            raise ControlError("Compose se právě spouští. Počkej na dokončení a obnov seznam.")

    def up(self, cid, root, file):
        self.idle([root])
        args = compose(cid, root, file, "up", "-d")
        # No shell, Docker socket or arbitrary command from the web client.
        # The ID pins the command to this specific incarnation of the Boxa.
        task = self.pool.submit(sp.run, args, stdin=sp.DEVNULL, stdout=sp.DEVNULL,
                                stderr=sp.DEVNULL, timeout=1200, check=True)
        self.tasks[root] = (cid, task)

    def auto(self, root, cid):
        file = preferences().get(str(root))
        if file and file == detect(root):
            self.up(cid, root, file)

    def stop(self, cid, root):
        self.idle([root])
        args = compose(cid, root, detect(root), "stop")
        sp.run(args, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
               timeout=180, check=True)
        self.tasks.pop(root, None)
