"""Loopback HTTP server for the review pages and decisions.

Authorization model:

* The server binds ``127.0.0.1`` only, on an ephemeral port by default.
* Every request must carry ``Host: 127.0.0.1:<port>`` exactly. Anything
  else (``localhost``, another port, a rebinding DNS name) gets 421 and no
  content.
* Every page lives below a random per-instance root (``/r/<16 hex>``) and
  the cookie's ``Path`` is that root. Browsers share ``127.0.0.1`` cookies
  across ports, so without this another local web app on another port would
  receive the session cookie; with it the browser sends the cookie only to
  that root path, which no other app serves.
* A session starts only from a launch ticket: the SHA-256 of a fresh secret,
  written into the 0700 state directory. ``/auth/<secret>`` is the launch
  link. ``boxa review open`` (a host command) opens one in the default
  browser, valid for two minutes. Every notification of this server carries
  one: for the page of a proposal, of a waiting Git command (issue 18,
  :mod:`review.approval`) or of a rebase or cherry-pick state that would run a
  program (issue 20, :mod:`review.danger`), or for the list when it is a
  summary. That one is valid as long as what it announced waits. The server
  consumes a ticket once (a replay fails), checks it belongs to this
  server instance and has not ended, and answers with a redirect that sets
  an ``HttpOnly; SameSite=Strict`` cookie whose name carries the instance id.
  Sessions live in memory only, so a restart invalidates all of them.
* Without that cookie every page is a fixed "no session" page. Foreign
  cookies (a T3 session, any other loopback app) are ignored.
* A launch link opens a page and decides nothing. One that was used, or whose
  page has ended, says so. It tells nothing else to a browser without a
  session.
* Decisions and restores are POST only, need a per-proposal anti-forgery
  token derived from the session and the displayed digest, and need
  ``Origin: http://127.0.0.1:<port>``.

What stops the Agent-browser (ADR 0010): it can reach host loopback, but it
runs as another OS user (or under a seatbelt profile on macOS) and cannot
read the state directory where tickets live, never sees a launch URL (those
go to the user's desktop and default browser), and does not share the default
browser's cookie jar. Without a session cookie it can only get the "no
session" page.

Logs carry the method, a route label and the status. Never a path with a
ticket, never a cookie, never content.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional
from urllib.parse import parse_qs

from . import approval, render
from .service import DecisionError, ReviewService
from .store import PENDING, since_boot

__all__ = ["ReviewServer", "SESSION_IDLE_SECONDS", "SESSION_MAX_SECONDS"]

SESSION_IDLE_SECONDS = 30 * 60
SESSION_MAX_SECONDS = 8 * 3600
MAX_FORM_BYTES = 4096
_ID = r"[0-9a-f]{32}"
_ROUTES_GET = (
    ("index", re.compile(r"^/$")),
    ("proposal", re.compile(rf"^/p/({_ID})$")),
    ("git-command", re.compile(rf"^/g/({_ID})$")),
    ("state", re.compile(rf"^/s/({_ID})$")),
    ("history", re.compile(r"^/history$")),
    ("record", re.compile(rf"^/h/({_ID})$")),
    ("restore-view", re.compile(rf"^/h/({_ID})/restore$")),
    ("auth", re.compile(r"^/auth/([A-Za-z0-9_-]{1,64})$")),
)
_ROUTES_POST = (
    ("decide", re.compile(rf"^/p/({_ID})/decide$")),
    ("restore", re.compile(rf"^/h/({_ID})/restore$")),
    ("git-command-decide", re.compile(rf"^/g/({_ID})/decide$")),
    ("state-decide", re.compile(rf"^/s/({_ID})/decide$")),
)
_NEXT_RE = re.compile(rf"^/([pgs]/{_ID})?$")


class ReviewServer:
    def __init__(self, service: ReviewService, port: int = 0,
                 log: Callable[[str], None] = None,
                 clock: Callable[[], float] = since_boot) -> None:
        self.service = service
        self.clock = clock
        self.instance = secrets.token_hex(16)
        self._key = secrets.token_bytes(32)
        self._sessions: dict = {}  # sha256(cookie) -> {"created", "seen"}
        self._slock = threading.Lock()
        self._opening = threading.Lock()  # held from the end of a launch link to its session
        self._log = log or (lambda m: print(f"boxa-review: {m}", file=sys.stderr, flush=True))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), self._handler_class())
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.host = f"127.0.0.1:{self.port}"
        self.cookie_name = f"boxa_review_{self.instance[:16]}"
        self.root = f"/r/{secrets.token_hex(8)}"
        self.base_url = self.origin + self.root

    # --- sessions -----------------------------------------------------------

    def new_session(self) -> str:
        value = secrets.token_urlsafe(32)
        now = self.clock()
        with self._slock:
            self._sessions[hashlib.sha256(value.encode()).hexdigest()] = {"created": now, "seen": now}
        return value

    @staticmethod
    def _over(sess: dict, now: float) -> bool:
        return now - sess["seen"] > SESSION_IDLE_SECONDS \
            or now - sess["created"] > SESSION_MAX_SECONDS

    def has_session(self) -> bool:
        """Can some browser still use the pages? One whose link was just used
        can, or the sweep would replace that link at once."""
        now = self.clock()
        with self._opening, self._slock:
            return any(not self._over(s, now) for s in self._sessions.values())

    def session_for(self, cookie_header: Optional[str]) -> Optional[str]:
        """Return the session key for our cookie, or None. Others are ignored."""
        if not cookie_header:
            return None
        for part in cookie_header.split(";"):
            name, _, value = part.strip().partition("=")
            if name != self.cookie_name or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
                continue
            key = hashlib.sha256(value.encode()).hexdigest()
            now = self.clock()
            with self._slock:
                sess = self._sessions.get(key)
                if sess is None:
                    continue
                if self._over(sess, now):
                    del self._sessions[key]
                    continue
                sess["seen"] = now
                return key
        return None

    def csrf(self, session_key: str, purpose: str, rec_id: str, digest: str) -> str:
        msg = f"{session_key}|{purpose}|{rec_id}|{digest}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    # --- lifecycle ----------------------------------------------------------

    def serve_forever(self) -> None:
        self.httpd.serve_forever(poll_interval=0.2)

    def start_thread(self) -> threading.Thread:
        thread = threading.Thread(target=self.serve_forever, daemon=True)
        thread.start()
        return thread

    def shutdown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    # --- handler ------------------------------------------------------------

    def _handler_class(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "boxa-review"
            sys_version = ""
            protocol_version = "HTTP/1.0"
            route = "-"

            def log_message(self, fmt, *args):  # noqa: N802 - stdlib name
                return  # log_request below logs method, route label and status only

            def log_request(self, code="-", size="-"):  # noqa: N802
                server._log(f"{self.command} {self.route} {code}")

            # -- responses --

            def _send(self, status: int, body: bytes, nonce: str,
                      extra: Optional[dict] = None) -> None:
                # Pages use root-relative links; anchor them below this
                # instance's root. Untrusted values are HTML-escaped (a quote
                # becomes &quot;), so they can never form these attributes.
                root = server.root.encode()
                body = body.replace(b'href="/', b'href="' + root + b"/") \
                           .replace(b'action="/', b'action="' + root + b"/")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Pragma", "no-cache")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("X-Content-Type-Options", "nosniff")
                # Not "no-referrer": under that policy a browser sends
                # "Origin: null" with every form POST, which the Origin check
                # below refuses, so no decision could be made (host test 03).
                # "same-origin" keeps Origin and still sends no referrer to
                # any other origin.
                self.send_header("Referrer-Policy", "same-origin")
                self.send_header("Cross-Origin-Opener-Policy", "same-origin")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("Content-Security-Policy",
                                 f"default-src 'none'; style-src 'nonce-{nonce}'; "
                                 "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _plain(self, status: int, text: str) -> None:
                nonce = secrets.token_urlsafe(16)
                self._send(status, render.message("Boxa review", text, nonce), nonce)

            def _host_ok(self) -> bool:
                if self.headers.get("Host") != server.host:
                    self.route = "bad-host"
                    self._plain(421, "Wrong Host header.")
                    return False
                return True

            def _match(self, routes) -> tuple:
                path = self.path
                if "?" in path or "#" in path:
                    return None, None
                if path == server.root:
                    path = "/"
                elif path.startswith(server.root + "/"):
                    path = path[len(server.root):]
                else:
                    return None, None
                for name, rx in routes:
                    m = rx.match(path)
                    if m:
                        return name, (m.group(1) if m.groups() else None)
                return None, None

            # -- GET --

            def do_GET(self):  # noqa: N802
                if not self._host_ok():
                    return
                name, arg = self._match(_ROUTES_GET)
                self.route = name or "unknown"
                if name == "auth":
                    return self._auth(arg)
                nonce = secrets.token_urlsafe(16)
                session = server.session_for(self.headers.get("Cookie"))
                if session is None:
                    return self._send(401, render.unauthorized(nonce), nonce)
                svc = server.service
                if name == "index":
                    return self._send(200, render.index(svc.store.pending(), nonce,
                                                        approval.waiting(svc.guard_dir),
                                                        [(s, svc.states.is_kept(s)) for s in
                                                         svc.states.found()[0]]), nonce)
                if name == "state":
                    return self._show_state(session, arg)
                if name == "git-command":
                    doc = approval.load(svc.guard_dir, arg)
                    if doc is None:
                        return self._plain(404, "No such Git command. A request is kept for one "
                                                "day.")
                    token = server.csrf(session, "git-command", arg, doc["digest"])
                    return self._send(200, render.git_command(doc, token, nonce), nonce)
                if name == "history":
                    return self._send(200, render.history(svc.history(), nonce), nonce)
                if name == "proposal":
                    rec = svc.store.load(arg)
                    if rec is None or rec.get("kind") != "proposal":
                        return self._plain(404, "No such proposal.")
                    old = svc.store.get_blob(rec["base_sha256"])
                    new = svc.store.get_blob(rec["new_sha256"])
                    token = server.csrf(session, "decide", rec["id"], rec["digest"])
                    return self._send(200, render.proposal(rec, old, new, token, nonce), nonce)
                if name == "record":
                    rec = svc.store.load(arg)
                    if rec is None:
                        return self._plain(404, "No such record.")
                    view = svc.restore_view(rec["id"])
                    old = None if rec.get("secret") else svc.store.get_blob(rec["base_sha256"])
                    new = None if rec.get("secret") else svc.store.get_blob(rec["new_sha256"])
                    return self._send(200, render.record(rec, old, new, view, nonce), nonce)
                if name == "restore-view":
                    try:
                        view = svc.restore_view(arg)
                    except DecisionError as exc:
                        return self._plain(exc.status, str(exc))
                    if not view["available"]:
                        return self._plain(409, "Restore unavailable: " + view["reason"])
                    token = server.csrf(session, "restore", arg, view["digest"])
                    return self._send(200, render.restore_page(view, token, nonce), nonce)
                return self._plain(404, "Not found.")

            def _show_state(self, session: str, state_id: str, notice: str = "") -> None:
                svc = server.service
                state = svc.states.find(state_id)
                doc = svc.states.view(state) if state else {"findings": []}
                nonce = secrets.token_urlsafe(16)
                if not doc["findings"]:
                    return self._send(200 if notice else 404, render.message(
                        "Boxa review", (notice or "This is over: the rebase or cherry-pick is "
                                        "gone, or it does not run a program any more. There is "
                                        "nothing to decide."), nonce), nonce)
                token = server.csrf(session, "state", state_id, doc["digest"])
                return self._send(409 if notice else 200,
                                  render.state(doc, token, nonce, notice), nonce)

            def _decide_state(self, session: str, state_id: str, digest: str,
                              form: dict) -> None:
                # The token of the second question is another one, so nobody
                # goes on without the pause who has not read that there is none.
                no_pause = form.get("nopause") == "1"
                expected = server.csrf(session, "state-nopause" if no_pause else "state",
                                       state_id, digest)
                if not hmac.compare_digest(form.get("csrf", ""), expected):
                    return self._plain(403, "Invalid anti-forgery token. Nothing was changed.")
                states, action = server.service.states, form.get("action", "")
                state = states.find(state_id)
                if state is None:
                    return self._show_state(session, state_id)
                result = states.decide(state, action, digest, no_pause)
                if result["phase"] == "changed":
                    return self._show_state(session, state_id, result["text"])
                nonce = secrets.token_urlsafe(16)
                if result["phase"] == "down":
                    doc = states.view(state)
                    if doc["digest"] != digest:
                        return self._show_state(session, state_id, "The state changed after it was "
                                                "shown, so nothing was changed. This is the new "
                                                "state.")
                    token = server.csrf(session, "state-nopause", state_id, digest)
                    return self._send(409, render.state_without_pause(
                        doc, action, token, result["text"], nonce), nonce)
                return self._send(200 if result["good"] else 409, render.state_result(
                    state_id, result["good"], result["text"], nonce), nonce)

            def _spent(self, secret: str) -> None:
                """A link that starts no session: used, ended or unknown."""
                svc = server.service
                nxt, used = svc.store.spent_ticket(secret, server.instance) or (None, False)
                if nxt and _NEXT_RE.match(nxt) and server.session_for(self.headers.get("Cookie")):
                    # This browser has its session already, so only the page counts.
                    nonce = secrets.token_urlsafe(16)
                    return self._send(303, render.message("Boxa review", "Go on.", nonce, "ok"),
                                      nonce, {"Location": server.root + nxt})
                again = "A launch link works once, and this one was used already."
                if nxt is None:
                    said = ["Boxa does not know this launch link any more. It was used already, is "
                            "older than two minutes, or an earlier review server made it."]
                elif nxt.startswith("/g/"):
                    doc = approval.load(svc.guard_dir, nxt[3:])
                    said = [again, "The Git command still waits. A new notification with a new "
                            "link comes within a minute."] if doc and approval.is_waiting(doc) \
                        else ["This request has ended: the Git command does not wait any more, so "
                              "there is nothing to decide. This is not a fault."]
                elif nxt.startswith("/s/"):
                    state = svc.states.find(nxt[3:])
                    said = [again, "The rebase or cherry-pick is still there and would run a "
                            "program. " + ("You keep it, so it is not announced until it changes."
                                           if svc.states.is_kept(state) else
                                           "Its notification gets a new link within a minute.")] \
                        if state else \
                        ["This is over: the rebase or cherry-pick is gone, or it does not run a "
                         "program any more. There is nothing to decide."]
                elif nxt.startswith("/p/"):
                    rec = svc.store.load(nxt[3:])
                    said = [again, "The proposal still waits. Its notification gets a new link "
                            "within a minute, once no browser has a review session."] \
                        if rec and rec["state"] == PENDING else \
                        ["This link has ended: the proposal does not wait any more, so there is "
                         "nothing to decide. This is not a fault."]
                elif used:
                    said = [again]
                else:
                    said = ["This link has ended: what its notification announced does not wait "
                            "any more, or a newer notification took its place. This is not a "
                            "fault."]
                nonce = secrets.token_urlsafe(16)
                self._send(403, render.spent_link(said, nonce), nonce)

            def _auth(self, secret: str) -> None:
                with server._opening:
                    nxt = server.service.store.consume_ticket(secret, server.instance)
                    value = None if nxt is None else server.new_session()
                if nxt is None:
                    return self._spent(secret)
                if not _NEXT_RE.match(nxt):
                    nxt = "/"
                nonce = secrets.token_urlsafe(16)
                body = render.message("Boxa review", "Session started.", nonce, "ok")
                self._send(303, body, nonce, {
                    "Location": server.root + nxt,
                    "Set-Cookie": (f"{server.cookie_name}={value}; Path={server.root}; HttpOnly; "
                                   "SameSite=Strict"),
                })

            # -- POST --

            def do_POST(self):  # noqa: N802
                if not self._host_ok():
                    return
                name, arg = self._match(_ROUTES_POST)
                self.route = name or "unknown"
                length = self.headers.get("Content-Length")
                if length is None or not length.isdigit() or int(length) > MAX_FORM_BYTES:
                    return self._plain(413, "Request body missing or too large.")
                raw = self.rfile.read(int(length))
                if self.headers.get("Origin") != server.origin:
                    return self._plain(403, "Cross-origin request refused.")
                site = self.headers.get("Sec-Fetch-Site")
                if site is not None and site != "same-origin":
                    return self._plain(403, "Cross-site request refused.")
                session = server.session_for(self.headers.get("Cookie"))
                if session is None:
                    nonce = secrets.token_urlsafe(16)
                    return self._send(401, render.unauthorized(nonce), nonce)
                if name is None:
                    return self._plain(404, "Not found.")
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
                if ctype != "application/x-www-form-urlencoded":
                    return self._plain(415, "Unsupported form encoding.")
                try:
                    form = {k: v[0] for k, v in parse_qs(raw.decode("ascii"), strict_parsing=False,
                                                         max_num_fields=8).items() if len(v) == 1}
                except (UnicodeDecodeError, ValueError):
                    return self._plain(400, "Malformed form.")
                digest = form.get("digest", "")
                svc = server.service
                if name == "decide":
                    expected = server.csrf(session, "decide", arg, digest)
                    if not hmac.compare_digest(form.get("csrf", ""), expected):
                        return self._plain(403, "Invalid anti-forgery token. Nothing was changed.")
                    try:
                        rec = svc.decide(arg, form.get("action", ""), digest, form.get("scope", ""))
                    except DecisionError as exc:
                        return self._plain(exc.status, str(exc))
                    verb = "Applied" if rec["state"] == "applied" else "Rejected"
                    nonce = secrets.token_urlsafe(16)
                    return self._send(200, render.message(
                        "Boxa review", f"{verb}: {rec['effect']} ({rec['target_id']}).", nonce,
                        "ok"), nonce)
                if name == "git-command-decide":
                    return self._decide_git_command(session, arg, digest, form)
                if name == "state-decide":
                    return self._decide_state(session, arg, digest, form)
                expected = server.csrf(session, "restore", arg, digest)
                if not hmac.compare_digest(form.get("csrf", ""), expected):
                    return self._plain(403, "Invalid anti-forgery token. Nothing was changed.")
                try:
                    rec = svc.restore(arg, digest, form.get("confirm") == "restore")
                except DecisionError as exc:
                    return self._plain(exc.status, str(exc))
                nonce = secrets.token_urlsafe(16)
                return self._send(200, render.message(
                    "Boxa review", f"Restored the previous version of {rec['target_id']}.",
                    nonce, "ok"), nonce)

            def _decide_git_command(self, session: str, arg: str, digest: str,
                                    form: dict) -> None:
                expected = server.csrf(session, "git-command", arg, digest)
                if not hmac.compare_digest(form.get("csrf", ""), expected):
                    return self._plain(403, "Invalid anti-forgery token. Nothing was run.")
                where = server.service.guard_dir
                try:
                    approval.decide(where, arg, form.get("action", ""), digest)
                    doc = approval.follow(where, arg)
                except approval.RequestError as exc:
                    return self._plain(409, str(exc))
                good, text = approval.describe(doc)
                nonce = secrets.token_urlsafe(16)
                return self._send(200, render.git_command_result(doc, good, text, nonce), nonce)

            def _refuse(self):
                if self._host_ok():
                    self.route = "method"
                    self._plain(405, "Method not allowed.")

            # HEAD is refused too: a link prefetcher must not consume a ticket.
            do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _refuse

        return Handler
