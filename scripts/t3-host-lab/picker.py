"""Loopback-only project picker for the host lab, on its own browser origin."""
import hmac
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys
import threading
import time
from urllib.parse import quote

import t3
import t3_web
import projects
import routing
import controls
import stopping
import wake
from routing import LAB, DATA, PID

HERE = Path(__file__).resolve().parent
PORT = 39831
WATCH = threading.BoundedSemaphore(8)  # requests that wait for a change of /progress
ORIGIN = f"http://127.0.0.1:{PORT}"
KEY = LAB / "picker.key"
SESSION = LAB / "picker.session"
T3_PORT = 39830
# The same full local grant produced by this Lab's launcher on T3 0.1.18.
# Limited grants, bearer sessions and unauthenticated localhost never qualify.
OWNER = frozenset({
    "orchestration:read", "orchestration:operate", "settings:write", "providers:manage",
    "environment:maintain", "preview:operate", "diagnostics:read", "terminal:read",
    "terminal:operate", "source-control:write", "filesystem:read", "filesystem:write",
    "relay:read", "access:read", "access:write", "relay:write",
})
FILES = {"/": (HERE / "picker.html", "text/html; charset=utf-8"),
         "/bridge": (HERE / "bridge.html", "text/html; charset=utf-8"),
         "/bridge.js": (HERE / "bridge.js", "text/javascript; charset=utf-8"),
         "/controls.css": (HERE / "controls.css", "text/css; charset=utf-8"),
         "/panel.css": (t3_web.WEB / "panel.css", "text/css"),
         "/picker.js": (HERE / "picker.js", "text/javascript")}


def browser_owner(cookies):
    """Verify one request against the local Lab. Never mint or store a session."""
    if not cookies or len(cookies) != 1 or len(cookies[0]) > 16384:
        return False
    pattern = rf"t3_session_{T3_PORT}_[a-f0-9]{{12}}=[a-zA-Z0-9_.-]{{1,4096}}"
    matches = [piece.strip() for piece in cookies[0].split(";")
               if re.fullmatch(pattern, piece.strip())]
    if len(matches) != 1:
        return False
    cookie = matches[0]
    connection = http.client.HTTPConnection("127.0.0.1", T3_PORT, timeout=3)
    try:
        # Check the expected Lab on the same connection before passing its
        # own cookie. No redirects, proxies, other cookies or auth headers.
        identity = (DATA / "userdata/environment-id").read_text().strip()
        connection.request("GET", t3.DESCRIPTOR)
        response = connection.getresponse()
        if (response.status != 200 or response.will_close or not identity or
                json.loads(response.read(65536)).get("environmentId") != identity):
            return False
        if connection.sock is None:
            return False
        connection.auto_open = False
        connection.request("GET", "/api/auth/session", headers={"Cookie": cookie})
        response = connection.getresponse()
        if response.status != 200:
            return False
        state = json.loads(response.read(65536))
        auth = state.get("auth", {})
        return (state.get("authenticated") is True
                and state.get("sessionMethod") == "browser-session-cookie"
                and auth.get("policy") == "loopback-browser"
                and auth.get("sessionCookieName") == cookie.partition("=")[0]
                and isinstance(state.get("permissions"), list)
                and OWNER.issubset(state["permissions"]))
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


class Handler(t3_web.Handler):
    def reply(self, status, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors "
                         + projects.SERVER + "; object-src 'none'; base-uri 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {})
        if re.fullmatch("/check/[a-f0-9]{32}", self.path):
            return self.reply(200, {"proof": t3_web.sign(self.server.control.key, self.path)})
        if self.path not in FILES:
            return self.reply(404, {})
        file, mime = FILES[self.path]
        data = file.read_bytes()
        if self.path == "/panel.css":
            data += (b"\n:root,body{background:transparent}dialog::backdrop{background:#070c1440}"
                     b"nav{flex-wrap:wrap}@media(max-width:440px){nav button{padding:5px 6px}}")
        self.reply(200, data, mime)

    def do_POST(self):
        if (not self.valid_host() or self.headers.get_all("Origin") != [ORIGIN]
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding") is not None):
            return self.reply(403, {})
        size = self.headers.get("Content-Length", "")
        if (self.headers.get_all("Content-Length") != [size] or not re.fullmatch("[0-9]{1,4}", size)
                or not 1 <= int(size) <= 1024):
            return self.reply(400, {})
        control = self.server.control
        try:
            body = json.loads(self.rfile.read(int(size)))
            if not isinstance(body, dict):
                raise ValueError()
            if self.path == "/launch":
                if not control.redeem(body.get("ticket")):
                    return self.reply(401, {})
                raw = t3.output(projects.binary(), "auth", "pairing", "create", "--ttl", "2m",
                                "--base-dir", DATA, "--json")
                url = projects.SERVER + "/pair#token=" + quote(json.loads(raw)["credential"], safe="")
                return self.reply(200, {"session": control.sessions, "url": url})
            token = self.headers.get("X-Boxa", "")
            if (self.headers.get_all("X-Boxa") != [token] or not token or
                    (not hmac.compare_digest(token.encode(), control.sessions.encode())
                     and not browser_owner(self.headers.get_all("Cookie")))):
                return self.reply(401, {})
            if self.path == "/progress":
                # No lock of an action and no Docker, so it answers during a stop.
                seen = body.get("seen")
                if set(body) != {"seen"} or type(seen) is not int:
                    raise ValueError()
                if not WATCH.acquire(blocking=False):
                    return self.reply(200, stopping.RECORD.view())
                try:
                    result = stopping.RECORD.wait(seen, 10)
                finally:
                    WATCH.release()
                return self.reply(200, result)
            if self.path == "/recovery":
                # A choice for the running operation. It never waits for its lock either.
                return self.reply(200, stopping.RECORD.choose(body))
            if self.path not in ("/projects", "/open", "/auto", "/control", "/wake", "/sleep", "/worktrees", "/quit"):
                return self.reply(400, {})
            # Polling has its own budget. Two open tabs cannot starve a send.
            guard = control.start if self.path in ("/projects", "/sleep", "/worktrees") else control.maintenance
            # A brief overlap with another tab should not discard a send.
            if not guard.acquire(timeout=2 if self.path == "/wake" else 0):
                return self.reply(409, {"error":"Probíhá jiná akce. Zkus to znovu za chvíli."})
            try:
                shutdown = getattr(control, "shutdown", None)
                if shutdown and shutdown.closed:
                    return self.reply(409, {"error":"T3 Lab už skončil."})
                if self.path == "/quit":
                    return self.reply(200, shutdown.request(body))
                if self.path == "/projects" and body == {}:
                    result = control.boxes.listing()
                elif self.path == "/sleep" and (not body or (set(body) == {"preheat"} and body["preheat"] is True)):
                    result = wake.sleeping(controls.inventory, preheat=bool(body))
                elif self.path == "/wake":
                    result = wake.prepare(body, control.boxes.stacks.auto)
                else:
                    result = control.boxes.perform(self.path, body)
            finally:
                guard.release()
            return self.reply(200, result)
        except controls.ControlError as exc:
            return self.reply(409, {"error":str(exc)})
        except (ValueError, FileNotFoundError):
            return self.reply(400, {"error":"Projekt není dostupný. Obnov seznam."})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            print("Picker request failed:", type(exc).__name__, flush=True)
            message = str(exc) if isinstance(exc, RuntimeError) and str(exc).startswith(
                ("Název Boxy", "Identita Boxy", "T3 nepotvrdilo", "T3 projekt", "Adresář projektu")) else (
                "Akce se nezdařila. Zkontroluj Docker a stav Boxy a zkus to znovu.")
            return self.reply(503, {"error":message})


def alive():
    if not KEY.is_file():
        return False
    path = "/check/" + secrets.token_hex(16)
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=1)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read(256)).get("proof") == t3_web.sign(KEY.read_bytes(), path)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def serve():
    import exit_lab
    import lab_awake
    os.umask(0o077)
    pid = int(PID.read_text())
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as server, lab_awake.Guard() as guard:
        KEY.write_bytes(secrets.token_bytes(32))
        # A previous launch ticket must not grant access across picker restarts.
        SESSION.write_bytes(secrets.token_bytes(32))
        server.control = t3_web.Control(KEY.read_bytes())
        server.control.boxes = controls.Manager(server.control.key)
        server.control.sessions = t3_web.sign(SESSION.read_bytes(), "lab-browser")
        stopping.RECORD.load(LAB / "browser-cleanup.json")
        server.control.shutdown = exit_lab.Shutdown(pid, server.control.boxes.stacks, guard.close)
        server.timeout = 0.3
        while True:
            try:
                process = Path(f"/proc/{pid}/cmdline")
                if PID.read_text() != str(pid) or os.fsencode(DATA) not in process.read_bytes().split(b"\0"):
                    break
            except FileNotFoundError:
                break
            server.handle_request()
        # The request that stopped T3 must finish its response before this
        # process exits with the other daemon threads.
        with server.control.maintenance:
            pass


def start():
    if alive():
        return
    with (LAB / "picker.log").open("ab") as log:
        proc = sp.Popen([*t3.PYTHON, HERE / "launch.py", "--picker"],
                        cwd=LAB, stdin=sp.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                        env=routing.trusted_environment())
    for _ in range(50):
        if alive():
            return
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    raise RuntimeError(f"Picker unavailable on {PORT}. See {LAB}/picker.log")


def link():
    return ORIGIN + "/#launch=" + t3_web.ticket(KEY.read_bytes())
