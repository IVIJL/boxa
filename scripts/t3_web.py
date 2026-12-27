"""Local multi-project T3 web. Keep Boxa control and T3 on separate origins."""

import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys
import threading
import time
from urllib.parse import unquote, urlsplit

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import t3
import t3_updates

IP = "127.0.0.1"
PANEL, CLIENT = 39730, 39731
ORIGIN = f"http://{IP}:{PANEL}"
T3_ORIGIN = f"http://{IP}:{CLIENT}"
WEB = Path(__file__).resolve().parent / "t3-web"
KEY = t3.STATE / "web.key"
# T3 v0.1.18 embeds its hosted-app origin in the browser release. Substitute
# just that setting in memory, never edit the shared T3 runtime or its servers.
BUNDLE = "assets/ownerWindow-yERPV0Qm.js"
BUNDLE_SHA = "2dc565745bb7a56081108171026219d25a3dc8f2b698c6c0de3675c5f287744a"
ORIGINAL = b"function Hon(){return nH}"
# The chunk that holds the origin, by release: ownerWindow since 0.1.18.
CHUNKS = ("ownerWindow", "diffRendering")


def hosted_bundle(root):
    data = (root / BUNDLE).read_bytes()
    if (t3.VERSION != "0.1.18" or hashlib.sha256(data).hexdigest() != BUNDLE_SHA
            or data.count(ORIGINAL) != 1):
        raise RuntimeError("Unexpected T3 client. Check the release before enabling shared web.")
    return data.replace(ORIGINAL, b"function Hon(){return window.location.origin}")


def prepare_client(root, release):
    if release == (t3.VERSION, t3.SHA256):
        return root, BUNDLE, hosted_bundle(root)
    # Only a verified upstream tarball reaches here. Minifier symbols change
    # across releases. Require the exact hosted-origin getter and RPC protocol.
    matches = []
    for path in (p for name in CHUNKS for p in (root / "assets").glob(name + "-*.js")):
        data = path.read_bytes()
        names = re.findall(rb"([\w$]+)=`https://app\.t3\.codes`", data)
        protocol = re.findall(rb"([\w$]+)=`orchestrationProtocol`", data)
        if (len(names) != 1 or len(protocol) != 1
                or b".searchParams.set(" + protocol[0] + b",`2`)" not in data):
            continue
        pattern = rb"(function [\w$]+\(\)\{return )" + re.escape(names[0]) + rb"\}"
        patched, count = re.subn(pattern, rb"\g<1>window.location.origin}", data)
        if count == 1:
            matches.append((root, path.relative_to(root).as_posix(), patched))
    if len(matches) != 1 or not (root / "index.html").is_file():
        raise RuntimeError("Incompatible T3 hosted web build.")
    return matches[0]


def catalog():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    paths = t3.project_choices(Path.home(), config / "boxa/projects.json")
    return {hashlib.sha256(str(p).encode()).hexdigest(): p for p in paths}


def project_list():
    projects = catalog()
    active = {}
    docker = True
    try:
        ids = t3.output("docker", "ps", "-q", "--no-trunc", "--filter", "name=^/boxa-", timeout=6)
        if ids:
            fields = ('{{.Name}} {{range .Config.Env}}{{if eq (index (split . "=") 0) '
                      '"BOXA_PROJECT_HOST_PATH"}}{{json .}}{{end}}{{end}}')
            info = t3.output("docker", "inspect", "-f", fields, *ids.splitlines(), timeout=8)
            for line in info.splitlines():
                name, _, raw = line.partition(" ")
                if raw:
                    active[json.loads(raw).partition("=")[2]] = name.lstrip("/")
    except (OSError, ValueError, sp.SubprocessError):
        docker = False
    rows = []
    for key, path in projects.items():
        name = active.get(str(path))
        rows.append({"id": key, "name": path.name, "path": str(path), "running": bool(name)})
    return {"projects": rows, "docker": docker, "host": "WSL" if t3.is_wsl() else "Linux"}


def open_project(request):
    # Rebuild the allowlist on every request. Neither a shell command nor a
    # filesystem path, container name or proxy destination is accepted over HTTP.
    key = request.get("id")
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Invalid project id")
    path = catalog().get(key)
    if path is None or path.resolve(strict=True) != path:
        raise ValueError("Unknown Project")
    cid, environment, address = t3.ensure_project(path)
    result = {"environment": environment, "address": address, "name": path.name}
    if request.get("known") == environment and request.get("address") == address:
        try:
            threads = json.loads(t3.output("docker", "exec", "-u", "node", "-w", str(path),
                                           cid, t3.T3, "thread", "list", "--json", timeout=12))
            if threads:
                result["thread"] = threads[0]["threadId"]
        except (KeyError, ValueError, sp.SubprocessError):
            pass  # The T3 home view can still restore the last selection.
    else:
        result["pairing"] = t3.issue_pairing_code(cid, str(path))
    return result


def sign(key, purpose):
    return hmac.new(key, purpose.encode("ascii"), "sha256").hexdigest()


def ticket(key):
    value = f"{int(time.time())}.{secrets.token_hex(16)}"
    return value + "." + sign(key, "launch:" + value)


class Control:
    def __init__(self, key):
        self.key = key
        self.sessions = sign(key, "local-browser")
        self.used = {}
        self.guard = threading.Lock()
        self.start = threading.BoundedSemaphore(2)
        self.maintenance = threading.Lock()

    def redeem(self, value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}", value):
            return False
        head, mac = value.rsplit(".", 1)
        now = time.time()
        timestamp = int(head.split(".")[0])
        if not 0 <= now - timestamp < 120 or not hmac.compare_digest(sign(self.key, "launch:" + head), mac):
            return False
        with self.guard:
            self.used = {k: ts for k, ts in self.used.items() if now - ts < 120}
            if mac in self.used:
                return False
            self.used[mac] = timestamp
            return True


class Handler(BaseHTTPRequestHandler):
    # Avoid logging URLs, pairing credentials or user paths.
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def valid_host(self):
        return self.headers.get_all("Host") == [f"{IP}:{self.server.server_port}"]

    def reply(self, status, data, mime="application/json", cache=False):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.server.server_port == PANEL:
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                             "object-src 'none'; base-uri 'none'; frame-src " + T3_ORIGIN)
        else:
            self.send_header("Content-Security-Policy", "frame-ancestors " + ORIGIN)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {})
        path = unquote(urlsplit(self.path).path)
        if self.server.server_port == PANEL:
            if re.fullmatch("/check/[a-f0-9]{32}", path):
                return self.reply(200, {"proof": sign(self.server.control.key, path)})
            files = {"/": "index.html", "/panel.js": "panel.js", "/panel.css": "panel.css"}
            if path not in files:
                return self.reply(404, {})
            root, rel = WEB, files[path]
        else:
            root, bundle, script = self.server.assets
            rel = path.lstrip("/")
            if rel == bundle:
                return self.reply(200, script, "text/javascript", True)
            if not rel.startswith("assets/") and rel not in {
                "favicon.ico", "favicon-16x16.png", "favicon-32x32.png", "apple-touch-icon.png",
                "manifest.webmanifest", "icon-192x192.png", "icon-512x512.png",
                "epub-preview.html", "third-party-licenses.json",
            }:
                if path.startswith(("/api/", "/.well-known/", "/oauth/")):
                    return self.reply(404, {})
                rel = "index.html"  # T3 SPA routes, including /pair and /threads/...
        try:
            file = (root / rel).resolve(strict=True)
            if not file.is_relative_to(root) or not file.is_file():
                return self.reply(404, {})
            mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if file.suffix in (".mjs", ".js"):
                mime = "text/javascript"
            self.reply(200, file.read_bytes(), mime, rel.startswith("assets/"))
        except (OSError, ValueError):
            self.reply(404, {})

    def do_POST(self):
        if (self.server.server_port != PANEL or not self.valid_host()
                or self.headers.get_all("Origin") != [ORIGIN]
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")):
            return self.reply(403, {})
        control = self.server.control
        size = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,4}", size) or not 1 <= int(size) <= 1024:
            return self.reply(400, {})
        try:
            body = json.loads(self.rfile.read(int(size)))
            if not isinstance(body, dict):
                raise ValueError()
        except ValueError:
            return self.reply(400, {})
        if self.path == "/launch":
            if control.redeem(body.get("ticket")):
                return self.reply(200, {"session": control.sessions})
            return self.reply(401, {})
        if self.path == "/shutdown":
            if not hmac.compare_digest(self.headers.get("X-Boxa", "").encode(), sign(control.key, "stop").encode()):
                return self.reply(403, {})
            self.reply(200, {"stopped": True})
            self.server.shutdown()
            return
        if not hmac.compare_digest(self.headers.get("X-Boxa", "").encode(), control.sessions.encode()):
            return self.reply(401, {})
        if self.path == "/projects":
            return self.reply(200, project_list())
        if self.path in ("/versions", "/maintain"):
            if not control.maintenance.acquire(blocking=False):
                return self.reply(409, {"error": "Jiná kontrola nebo aktualizace už běží."})
            try:
                if self.path == "/versions":
                    result = t3_updates.versions()
                else:
                    result = t3_updates.maintain(body, self.server.client)
                return self.reply(200, result)
            except t3_updates.MaintenanceError as err:
                return self.reply(409, {"error": str(err)})
            except ValueError:
                return self.reply(400, {"error": "Neplatná operace nebo verze."})
            except t3_updates.FAILURES:
                return self.reply(503, {"error": "Kontrola selhala. Ověř Docker a připojení hostu."})
            finally:
                control.maintenance.release()
        if self.path != "/open":
            return self.reply(404, {})
        if not control.start.acquire(blocking=False):
            return self.reply(429, {"error": "Jiný projekt se právě spouští. Zkus to za chvíli."})
        try:
            try:
                result = open_project(body)
            except RuntimeError as err:
                if "predates T3" in str(err):
                    return self.reply(409, {"error": "Tahle Boxa běží bez T3. Až dokončíš práci, "
                                       "spusť v její složce na hostu příkaz boxa stop bez --clean. "
                                       "Pak ji otevři tady. Běžící práci jsem nepřerušil."})
                return self.reply(409, {"error": "Ověření projektu nebo prostředí T3 selhalo. "
                                   "Zkontroluj cestu, název a původ datového svazku na hostu."})
            except (ValueError, KeyError, FileNotFoundError):
                return self.reply(400, {"error": "Projekt už není dostupný. Obnov seznam."})
            except (sp.SubprocessError, OSError):
                return self.reply(503, {"error": "Spuštění selhalo. Zkontroluj Docker "
                                   "a zkus ve složce projektu příkaz boxa t3 --json."})
            return self.reply(200, result)
        finally:
            control.start.release()


class WebServer(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = True

    def handle_error(self, *_):
        # A browser can cancel an asset fetch during navigation.
        pass


def serve():
    os.umask(0o077)
    root = t3.runtime() / "client"
    with WebServer((IP, PANEL), Handler) as panel, WebServer((IP, CLIENT), Handler) as client:
        client.prepare = prepare_client
        client.assets = client.prepare(root, t3.active_release())
        panel.client = client
        panel.control = Control(secrets.token_bytes(32))
        temp = KEY.with_suffix(".tmp")
        temp.write_bytes(panel.control.key)
        temp.replace(KEY)
        thread = threading.Thread(target=client.serve_forever, daemon=True)
        thread.start()
        try:
            panel.serve_forever()
        finally:
            client.shutdown()


def current():
    if not KEY.is_file():
        return None
    key = KEY.read_bytes()
    path = "/check/" + secrets.token_hex(16)
    connection = http.client.HTTPConnection(IP, PANEL, timeout=1.5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status == 200 and json.loads(response.read(1024)).get("proof") == sign(key, path):
            return key
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    return None


def launch(args):
    with t3.lock("shared-web"):
        key = current()
        if args.stop_web:
            if key:
                conn = http.client.HTTPConnection(IP, PANEL, timeout=5)
                try:
                    conn.request("POST", "/shutdown", b"{}", {"Origin": ORIGIN,
                                 "Content-Type": "application/json", "X-Boxa": sign(key, "stop")})
                    if conn.getresponse().status != 200:
                        raise RuntimeError("Failed to stop the local web client.")
                finally:
                    conn.close()
            print("Boxa web stopped. Project Containers were not touched.")
            return
        if not key:
            prepare_client(t3.runtime() / "client", t3.active_release())
            proc = sp.Popen([*t3.PYTHON, __file__], stdin=sp.DEVNULL,
                            stdout=sp.DEVNULL, stderr=sp.DEVNULL, start_new_session=True)
            for _ in range(80):
                time.sleep(0.1)
                key = current()
                if key or proc.poll() is not None:
                    break
            if not key:
                if proc.poll() is None:
                    proc.terminate()
                raise RuntimeError(f"Cannot start shared T3. Check localhost ports {PANEL} and {CLIENT}.")
    if args.json:
        print(json.dumps({"url": ORIGIN, "client": T3_ORIGIN}))
        return
    url = ORIGIN + "/#launch=" + ticket(key)
    if args.pair:
        print(url)
        return
    if not t3.open_url(url):
        raise RuntimeError("Open the link from 'boxa t3 --web --pair' in this browser.")
    print("Boxa T3 web: " + ORIGIN)


if __name__ == "__main__":
    serve()
