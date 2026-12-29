"""Confirmed shutdown for the authenticated Lab picker, under its mutation lock."""
import errno
import fcntl
import hmac
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess as sp
import time

import controls
from controls import ControlError
import launch
import lab_activity
import projects
import routing
import preferences
import stopping
import t3
from wsl_keep_awake import POWERSHELL


def require_idle():
    # Include HOST runs and pending worker tasks even outside the catalog.
    try:
        with routing.open_db() as db:
            running = lab_activity.subagents(db) or db.execute("""
                SELECT EXISTS(SELECT 1 FROM orchestration_v2_projection_runs
                              WHERE completed_at IS NULL)
                    OR EXISTS(
                        SELECT 1 FROM orchestration_v2_projection_provider_threads AS p
                        WHERE json_array_length(p.payload_json, '$.pendingBackgroundTasks') > 0
                          AND NOT EXISTS (
                            SELECT 1 FROM orchestration_v2_projection_threads AS t
                            WHERE t.thread_id=p.thread_id AND t.deleted_at IS NOT NULL))
            """).fetchone()[0]
    except sqlite3.Error:
        raise ControlError("Aktivitu T3 nelze ověřit. Zkus to později.") from None
    if running:
        raise ControlError("T3 ještě pracuje nebo čeká na odpověď. Dokonči úlohy a zkus to znovu.")


def require_no_job(cid):
    try:
        busy = lab_activity.has_job(cid)
    except (OSError, ValueError, RuntimeError, sp.SubprocessError):
        raise ControlError("Stav Boxa Jobs nelze ověřit. Zkus to později.") from None
    if busy:
        raise ControlError("V Boxě ještě běží Job. Nech ho doběhnout a zkus to znovu.")


def verify_server(pid):
    if pid <= 1 or routing.PID.read_text() != str(pid):
        raise ControlError("Server se změnil. Otevři Projekty znovu.")
    argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    if os.fsencode(routing.DATA) not in argv or str(launch.PORT).encode() not in argv or not launch.ready():
        raise ControlError("Nelze ověřit běžící T3 Lab.")


def stop_server():
    launch.stop()
    # The CLI can exit before the child serving HTTP finishes draining.
    for _ in range(50):
        with socket.socket() as sock:
            sock.settimeout(.2)
            if sock.connect_ex(("127.0.0.1", launch.PORT)) == errno.ECONNREFUSED:
                return
        time.sleep(.1)
    raise ControlError("T3 stále odpovídá. Zkontroluj stav ve WSL.")


def app_close_tag():
    # A browser with navigation history may decline window.close(). This
    # fallback only runs after a confirmed shutdown on the Windows app path.
    # No client-controlled text or window handle enters the command.
    try:
        if not t3.is_wsl() or preferences.desktop()["windowsBrowser"] != "chrome-app":
            return None
        tag = secrets.token_hex(16)
        program = Path(__file__).with_name("close-lab-window.ps1").read_text(encoding="ascii")
        sp.Popen([POWERSHELL, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                  "-Command", f"$boxaTag = '{tag}'\n" + program],
                 cwd=os.path.dirname(POWERSHELL), start_new_session=True,
                 env={k: os.environ[k] for k in ("WSL_INTEROP",) if k in os.environ},
                 stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        return tag
    except (OSError, ValueError, RuntimeError, sp.SubprocessError):
        return None


class Shutdown:
    def __init__(self, pid, stacks, stop_guard=None):
        self.stop_guard = stop_guard
        self.pid = pid
        self.stacks = stacks
        self.pending = None
        self.closed = False

    def request(self, body):
        if body and (set(body) != {"confirm"} or not isinstance(body["confirm"], str)):
            raise ValueError()
        # Exclude a simultaneous launcher, repair or CLI stop. Don't hold
        # this lock between requests while a human considers the preview.
        with (routing.LAB / "host.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ControlError("T3 Lab se právě spouští nebo končí.") from None
            return self._request(body)

    def _request(self, body):
        previous, self.pending = self.pending, None
        verify_server(self.pid)
        require_idle()
        self.stacks.idle(self.stacks.tasks)
        live, total = controls.targets()
        targets = sorted(set(projects.paths().values()).intersection(live))
        if total != len(targets):
            raise ControlError("Některé Boxy jsou mimo katalog. Zkontroluj je přes boxa ls.")
        snapshot = [(root, live[root]) for root in targets]
        stopping.each(lambda target: require_no_job(target[1][1]), snapshot)
        if not body:
            token = secrets.token_hex(32)
            operation = secrets.token_hex(8)
            self.pending = (token, snapshot, time.monotonic() + 120, stopping.RECORD.id, operation)
            return {"confirm": token, "operation": operation, "items": [
                controls.preview(root, live[root], False) | {"job": False} for root in targets]}
        if (not previous or not hmac.compare_digest(previous[0].encode(), body["confirm"].encode())
                or previous[1] != snapshot or time.monotonic() > previous[2]
                # Any other operation since the preview voids it, whatever its result.
                or previous[3] != stopping.RECORD.id):
            raise ControlError("Potvrzení vypršelo nebo se Boxy změnily. Zkontroluj je znovu.")
        # Verify the full set before stopping the first Boxa. stop_box repeats
        # the identity check under each individual Container's lock.
        def verify(target):
            projects.check_root(target[0])
            controls.current(*target)

        def admit(_, expected):
            require_idle()
            require_no_job(expected[1])

        def end_lab(_):
            with stopping.step("Kontrola před ukončením T3 Lab neprošla, proto se neukončil."):
                if controls.inventory()[1]:
                    raise ControlError("Některá Boxa ještě běží. Zkontroluj seznam.")
                verify_server(self.pid)
                require_idle()
            with stopping.step("Ukončení T3 Lab se nedokončilo. Ověř jeho stav ve WSL."):
                stop_server()
                if self.stop_guard:
                    self.stop_guard()

        stopping.each(verify, snapshot)
        # The first problem leaves the rest of the Boxas and the Lab as they are.
        stopping.stop_many("quit", snapshot,
                           lambda root, expected, gate: controls.stop_box(root, expected, gate, strict=True),
                           admit, halt=True, operation=previous[4], then=end_lab)
        self.closed = True
        result = {"closed": True, "stopped": len(snapshot)}
        tag = app_close_tag()
        if tag:
            result["windowTag"] = tag
        return result
