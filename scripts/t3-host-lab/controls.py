"""Boxa controls for the authenticated Lab picker. Targets come from the host."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess as sp
import time

import lab_activity
import projects
import routing as r
import stacks
from stacks import ControlError
import stopping
import t3
import t3_web
import wsl_terminal
import wake


PREVIEW = 120   # s for which a confirmation that allows an emergency stop is valid
# The version of the confirmation dialog, the same number as in picker.js. Raise both
# when the dialog says something new that a person agrees to.
DIALOG = 1
OUTDATED = "Tato stránka je starší než T3 Lab. Načti ji znovu a akci zopakuj. Nic se nezastavilo."


def targets():
    """Running Boxas by Project root: name, full ID and exact start time."""
    ids = t3.output("docker", "ps", "-q", "--no-trunc", "--filter", "name=^/boxa-", timeout=6)
    if not ids:
        return {}, 0
    fields = ('{{.Id}} {{.Name}} {{.State.StartedAt}} {{range .Config.Env}}{{if eq (index (split . "=") 0) '
              '"BOXA_PROJECT_HOST_PATH"}}{{json .}}{{end}}{{end}}')
    result = t3.output("docker", "inspect", "-f", fields, *ids.splitlines(), timeout=8)
    live = {}
    for line in result.splitlines():
        cid, _, rest = line.partition(" ")
        name, _, rest = rest.partition(" ")
        started, _, raw = rest.partition(" ")
        if raw and re.fullmatch(r"/boxa-[a-zA-Z0-9][a-zA-Z0-9-]*", name):
            root = Path(json.loads(raw).partition("=")[2])
            live[root] = (name[1:], cid, started)
    return live, len(ids.splitlines())


def inventory():
    live, total = targets()
    return {root: entry[:2] for root, entry in live.items()}, total


def preview(root, entry, working):
    """What a person confirms. The start time tells two starts of one ID apart."""
    return {"name": root.name, "path": str(root), "container": entry[1], "started": entry[2],
            "working": working}


def activity(root):
    active = active_projects()
    return root in active if active is not None else None


def active_projects():
    try:
        with r.open_db() as db:
            return {Path(row[0]) for row in db.execute("""
                SELECT DISTINCT p.workspace_root
                FROM orchestration_v2_projection_runs x
                JOIN orchestration_v2_projection_threads t ON x.thread_id=t.thread_id
                JOIN projection_projects p ON p.project_id=t.project_id
                WHERE x.completed_at IS NULL AND t.deleted_at IS NULL
            """)}
    except sqlite3.Error:
        return None


def dialog_fields(body):
    """What this confirmation says about the dialog that the page drew."""
    fields = {"dialog", "fallback"}.intersection(body)
    if any(type(body[field]) is not int for field in fields):
        raise ValueError()
    return fields


def check_dialog(body, seconds):
    """Refuse a confirmation from a page with another dialog, before anything happens.
    `seconds` is the countdown to the forced end in its preview, None without one.

    This ties the consent to a page that has the text. It is no proof of a person."""
    if (body.get("dialog"), body.get("fallback")) != (DIALOG, seconds):
        raise ControlError(OUTDATED)


def job_state(cid):
    """Does a Boxa Job run in this Container? None when that cannot be verified."""
    try:
        return lab_activity.has_job(cid)
    except (OSError, ValueError, RuntimeError, sp.SubprocessError):
        return None


def check_job(cid, confirmed, fallback=False):
    """Refuse a stop that would end a Job which the person did not confirm.
    `confirmed` is the state in the preview. With `fallback` an unknown state stalls
    the stop, unless a Job or the unknown state was confirmed.

    Yes or no does not show that one running Job was replaced by another without
    a gap. A Job that begins between this check and `Popen` is not seen."""
    job = job_state(cid)
    if job is None and fallback:
        if confirmed is not False:
            return
        raise stopping.Stall("job")
    if job is None:
        raise stopping.Problem(stopping.UNTOUCHED, "Stav Boxa Jobs nelze ověřit. Boxa zůstala beze změny.")
    if job and confirmed is not True:
        raise stopping.Problem(stopping.SKIPPED, "Vynecháno, v Boxě běží Boxa Job." if confirmed is None
                               else "Vynecháno, po potvrzení začal Boxa Job.")


def current(root, expected):
    """Match the human-confirmed container ID, project mount and Boxa identity."""
    name, cid = expected[:2]
    if t3.project_names(str(root))[0] != name:
        raise ControlError("Název Boxy nesouhlasí s projektem.")
    info = t3.inspect_container(name)
    if not info or not info[1] or info[0] != cid:
        raise ControlError("Boxa se mezitím změnila. Obnov seznam.")
    projects.check_mounts(info, root)
    raw = t3.output("docker", "exec", "-u", "node", cid, "cat", "/etc/boxa/identity.json", timeout=8)
    identity = json.loads(raw)
    if identity.get("projectKey") != str(root) or name != "boxa-" + identity.get("project", ""):
        raise ControlError("Identita Boxy nesouhlasí s projektem.")
    return cid


def worktree_overview(root):
    projects.check_root(root)
    live, _ = inventory()
    if root not in live:
        raise ControlError("Pro přehled worktrees nejdřív spusť Boxu.")
    cid = current(root, live[root])
    # Never run status (including repository-defined filters) on the host.
    code = Path(__file__).with_name("worktrees.py").read_text()
    try:
        raw = t3.output("docker", "exec", "-u", "node", "-w", root, cid,
                        "/usr/bin/timeout", "-k", "1", "14", "/usr/bin/python3",
                        "-IB", "-c", code, timeout=18)
        return json.loads(raw)
    except (ValueError, OSError, sp.SubprocessError):
        raise ControlError("Přehled worktrees se nepodařilo načíst. Ověř Git v Boxě.") from None


def ready_box(root, expected, gate, last=None):
    """The checks right before the CLI run. For a stop with a recovery a Boxa that does
    not answer is a stall. An answer that does not fit stays a refusal."""
    try:
        current(root, expected)
    except (OSError, sp.SubprocessError):
        if not gate.fallback:
            raise
        raise stopping.Stall("inside") from None
    # Work can have begun while this waited for the lock.
    gate.check(root, expected)
    if last:
        last()


@contextmanager
def rescue_box(expected, verify):
    """The lock and the last look at the work for a step after a recovery window.
    `verify` refuses new work. What it cannot find out in a Boxa that does not answer
    was confirmed with the preview, which says so, and shown in the window."""
    with t3.lock(expected[0]):
        with suppress(stopping.Stall):
            verify()
        yield


def stop_box(root, expected, gate, *, strict=False, last=None):
    """Stop exactly the confirmed start of a Boxa. Returns how it ended, and
    raises when it did not end or that is not certain. With `strict` a cleanup
    error raises too. `last` is a slow check that belongs only here, under the
    lock, and not in the serial loop of `stop_many`. It raises to refuse."""
    with t3.lock(expected[0]):
        ready_box(root, expected, gate, last)
        # The CLI checks the ID and the start again and keeps its inner shutdown
        # and volume handling. It never falls back to a name or a picker.
        state, text = stopping.stop(*expected, gate.start, turn=gate)
    if state not in stopping.ENDED or (strict and state not in stopping.SUCCESS):
        raise stopping.Problem(state, text)
    return state


def thread_terminal(body, auto):
    """Check a local T3 thread before a fresh drawer or an external tab."""
    import launch
    import wake
    if set(body) != {"action","environment","project","thread","step","external"}:
        raise ValueError()
    step, external, thread = body["step"], body["external"], body["thread"]
    if (step not in ("check","start","open") or type(external) is not bool
            or (step == "open" and not external)
            or any(not isinstance(value,str) or not 1 <= len(value) <= 180
                   for value in [body["environment"],body["project"]] + ([] if thread is None else [thread]))):
        raise ValueError()
    if body["environment"] != launch.environment_id() or not launch.ready():
        raise ControlError("Terminál vyžaduje místní T3 Lab.")
    if external and not wsl_terminal.desktop():
        raise ControlError("WezTerm se ve Windows nepodařilo najít.")
    project = body["project"]
    # Drafts are client-local. They get the same registered Project check as
    # a picker click. A persisted thread must still belong to that Project.
    if thread is not None:
        with r.open_db() as db:
            if not db.execute("""SELECT 1 FROM orchestration_v2_projection_threads
                WHERE thread_id=? AND project_id=? AND deleted_at IS NULL""",
                    (thread,project)).fetchone():
                raise ControlError("Vlákno se změnilo. Otevři ho znovu.")
    route = wake.routes().get(project)
    if not route:
        raise ControlError("Projekt není připojený k Boxě. Otevři Projekty.")
    root, _, _ = route
    if step == "open":
        key = next((k for k,p in projects.paths().items() if p == root), None)
        wsl_terminal.open_tab(key)
    elif step == "start":
        # Only the explicit browser confirmation requests the usual cold start.
        projects.regular_container(root, wake=True, on_start=auto)
    else:
        info = t3.inspect_container(t3.project_names(str(root))[0])
        if not info or not info[1]:
            return {"sleeping":True, "name":root.name, "compose":bool(stacks.preferences().get(str(root)))}
    return {"ready":True}


class Manager:
    def __init__(self, secret):
        self.secret = secret
        self.previews = {}  # when the ones that allow an emergency stop expire
        self.stacks = stacks.Stacks()

    def open_started(self, root, cid):
        # A stopped Container can resume with its old ID. Unlike Start/Restart,
        # Open can reuse a previous 'ready' report from T3 for a known Project.
        key = r.route_key(root)
        if r.ROOTS.get(key) == root:
            wake.require_refresh([driver + "-" + key for driver in r.DRIVERS.values()])
        self.stacks.auto(root, cid)

    def listing(self):
        catalog = projects.paths()
        docker = True
        try:
            live, total = inventory()
        except (OSError, ValueError, sp.SubprocessError):
            live, total, docker = {}, 0, False
        saved = set(r.registered()).intersection(map(str, r.roots().values()))
        auto = stacks.preferences()
        active = active_projects()
        wezterm = wsl_terminal.desktop() is not None
        def row(item):
            key, root = item
            file = stacks.detect(root)
            wanted = auto.get(str(root))
            state = self.stacks.status(live[root][1], root, file) if root in live and file else None
            return {"id": key, "name": root.name, "path": str(root), "added": str(root) in saved,
                    "protected":r.protected(root),
                    "wezterm": wezterm and root in live and str(root) in saved,
                    "running": root in live, "working": root in active if active is not None else None,
                    "compose": file, "auto": bool(wanted), "changed": bool(wanted and file != wanted),
                    "stack": state}
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(row, catalog.items()))
        return {"docker": docker, "projects": rows, "unmanaged": total - sum(p["running"] for p in rows),
                "operation": None, "cleanup": [], **stopping.RECORD.view()}

    def perform(self, path, body):
        if path == "/worktrees" and set(body) == {"id"}:
            return worktree_overview(projects.resolve(body["id"]))
        if path == "/open" and set(body) == {"id"}:
            return projects.open_project(body["id"], on_start=self.open_started)
        if path == "/auto" and set(body) == {"id", "enabled"}:
            root = projects.resolve(body["id"])
            projects.check_root(root)
            stacks.save(root, body["enabled"])
            return {}
        if path == "/control" and body.get("action") == "terminal":
            return thread_terminal(body, self.open_started)
        if path == "/control" and body.get("action") == "wezterm" and set(body) == {"action", "id"}:
            return wsl_terminal.open_tab(body["id"])
        action = body.get("action")
        if path != "/control" or action not in ("start", "up", "stop", "restart", "stackStop", "stopAll"):
            raise ValueError()
        fields = {"action"} if action == "stopAll" else {"action", "id"}
        asks = action in ("stop", "restart", "stopAll")
        shown = dialog_fields(body) if asks and "confirm" in body else set()
        if set(body) - shown not in (fields, fields | {"confirm"}):
            raise ValueError()
        if action in ("start", "up") and "confirm" in body:
            raise ValueError()
        if action == "start":
            return projects.open_project(body["id"], manage_only=True, on_start=self.stacks.auto)
        chosen = None if action == "stopAll" else projects.resolve(body["id"])
        # A stalled stop can end by force, see stopping.py. The confirmation says so and
        # is about it too. A restart and a stop of the stack never get that far.
        fallback = stopping.WINDOW if action in ("stop", "stopAll") else None
        if asks and "confirm" in body:
            check_dialog(body, fallback)
        if action in ("restart", "up"):
            projects.check_root(chosen)
        live, total = targets()
        roots = [chosen] if chosen else sorted(set(projects.paths().values()).intersection(live))
        if not roots or any(root not in live for root in roots):
            raise ControlError("Boxa už neběží. Obnov seznam.")
        self.stacks.idle(roots)
        if action == "up":
            self.stacks.up(current(chosen, live[chosen]), chosen, stacks.detect(chosen))
            return {}

        # Scope the confirmation to the exact starts of the Containers and the
        # activity that the user saw. A later operation voids it. The number in
        # front names the operation, so only this preview can claim its record.
        items = [preview(root, live[root], activity(root)) for root in roots]
        if action != "stackStop":  # the Boxa and its Jobs go on there
            for item, job in zip(items, stopping.each(job_state, [live[root][1] for root in roots])):
                item["job"] = job
        snapshot = [action, stopping.RECORD.id, items, [live[root] for root in roots], fallback]
        def confirmation(operation):
            return operation + "." + t3_web.sign(self.secret, "controls:" + json.dumps([operation, *snapshot]))

        if "confirm" not in body:
            operation = secrets.token_hex(8)
            preview_of = {"confirm": confirmation(operation), "operation": operation, "items": items,
                          "unmanaged": total-len(items) if action=="stopAll" else 0}
            if fallback:
                now = time.monotonic()
                self.previews = {key: end for key, end in self.previews.items() if end > now}
                self.previews[operation] = now + PREVIEW
                preview_of["fallback"] = fallback
            return preview_of
        token = body["confirm"]
        operation = token.partition(".")[0] if isinstance(token, str) else ""
        if (not re.fullmatch("[0-9a-f]{16}", operation)
                or not hmac.compare_digest(token.encode(), confirmation(operation).encode())):
            raise ControlError("Změnil se seznam Box nebo aktivita agentů. Zkontroluj ho a potvrď znovu.")
        if fallback and self.previews.pop(operation, 0) <= time.monotonic():
            raise ControlError("Potvrzení vypršelo. Zkontroluj Boxy a potvrď znovu.")
        if action == "stackStop":
            self.stacks.stop(current(chosen, live[chosen]), chosen)
            return {}

        seen = dict(zip(roots, items))
        def job(root, expected):
            check_job(expected[1], seen[root]["job"], fallback)

        def stop(root, expected, gate):
            return stop_box(root, expected, gate, last=lambda: job(root, expected))

        def no_new_work(root, expected):
            # What ran in the preview may have ended with the services inside.
            if activity(root) not in (False, seen[root]["working"]):
                raise stopping.Problem(stopping.SKIPPED)
            job(root, expected)

        def stopped(states):
            kept = [root.name for root in roots if states[root] == stopping.KEPT]
            return {"stopped": len(roots)} | ({"kept": kept} if kept else {})

        recovery = {"rescue": lambda root, expected, _: rescue_box(expected, lambda: no_new_work(root, expected)),
                    "look": lambda root, expected, gate: ready_box(root, expected, gate, lambda: job(root, expected)),
                    } if fallback else {}

        def start(states):
            if states[chosen] != stopping.STOPPED:
                stopping.RECORD.note(unstarted)
                raise ControlError(f"{stopping.TEXTS[states[chosen]]} {unstarted}")
            with stopping.step("Boxa je zastavená, ale její nové spuštění se nedokončilo. Ověř její stav."):
                return projects.open_project(body["id"], manage_only=True, on_start=self.stacks.auto)

        unstarted = "Boxa se znovu nespustila." if action == "restart" else ""
        return stopping.stop_many(action, [(root, live[root]) for root in roots], stop,
                                  lambda root, _: activity(root) == seen[root]["working"], operation=operation,
                                  failure=unstarted,
                                  then=start if action == "restart" else stopped, **recovery)
