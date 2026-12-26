"""Shared fixture for the review tests (ADR 0040, issue 03).

Builds a throwaway host tree in a temporary directory: a HOME with the
review policy, state and inbox at their default XDG locations, one Project
root, and a synthetic target file outside the Project. Nothing outside the
temporary directory is touched; servers bind ephemeral loopback ports.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
from typing import Optional
from urllib.parse import urlencode

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "scripts"))

from review import submit as review_submit  # noqa: E402
from review.paths import default_paths  # noqa: E402
from review.platform import Platform  # noqa: E402
from review.policy import POLICY_SCHEMA, channel_id  # noqa: E402
from review.server import ReviewServer  # noqa: E402
from review.service import ReviewService  # noqa: E402

REPO_ROOT = _REPO_ROOT
SCRIPTS = os.path.join(_REPO_ROOT, "scripts")
BASE_TEXT = b"greeting = hello\ncolor = blue\nsize = 3\n"
NEW_TEXT = b"greeting = hello\ncolor = green\nsize = 3\nextra = yes\n"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Recorder(Platform):
    """Records notifications and browser launches instead of showing them."""

    def __init__(self) -> None:
        self.notifications = []
        self.warnings = []
        self.opened = []
        self.cleared = []

    def notify(self, title, body, url, proposal_id, hint="", danger=False, quiet=False):
        self.notifications.append({"title": title, "body": body, "url": url,
                                   "proposal": proposal_id, "hint": hint, "danger": danger,
                                   "quiet": quiet})
        return True

    def open_url(self, url):
        self.opened.append(url)
        return True

    def warn(self, title, body, tag="", quiet=False):
        self.warnings.append({"title": title, "body": body, "tag": tag, "quiet": quiet})
        return True

    def clear(self, tags):
        self.cleared.append(list(tags))


class Fixture:
    def __init__(self, targets: Optional[list] = None, clock=None) -> None:
        self.tmp = tempfile.mkdtemp(prefix="boxa-review-test-")
        self.home = os.path.join(self.tmp, "home")
        self.project = os.path.join(self.tmp, "projects", "app")
        self.other_project = os.path.join(self.tmp, "projects", "other")
        self.target_dir = os.path.join(self.tmp, "fixture-targets")
        for d in (self.home, self.project, self.other_project, self.target_dir):
            os.makedirs(d)
        self.target = os.path.join(self.target_dir, "note.conf")
        with open(self.target, "wb") as fh:
            fh.write(BASE_TEXT)
        self.env = {"HOME": self.home}
        self.paths = default_paths(self.env)
        self.targets = targets if targets is not None else [self.default_target()]
        self.write_policy()
        self.log = []
        self.svc = ReviewService(self.paths, log=self.log.append,
                                 **({"clock": clock} if clock else {}))
        self.svc.start()
        self.outbox = os.path.join(self.paths.inbox_root, channel_id(self.project))
        os.makedirs(self.outbox, mode=0o700)
        self.other_outbox = os.path.join(self.paths.inbox_root, channel_id(self.other_project))
        os.makedirs(self.other_outbox, mode=0o700)

    def default_target(self, **over) -> dict:
        t = {"id": "fixture-note", "kind": "file", "path": self.target_path(),
             "effect": "Replace the fixture note", "scopes": ["project", "all-containers"]}
        t.update(over)
        return t

    def target_path(self) -> str:
        return os.path.join(self.tmp, "fixture-targets", "note.conf")

    def policy_doc(self) -> dict:
        return {"schema": POLICY_SCHEMA, "projects": [
            {"key": self.project, "targets": self.targets},
            {"key": self.other_project, "targets": [
                {"id": "other-only", "kind": "file",
                 "path": os.path.join(self.target_dir, "other.conf"),
                 "effect": "Replace the other fixture", "scopes": ["project"]}]},
        ]}

    def write_policy(self, doc: Optional[dict] = None) -> None:
        os.makedirs(os.path.dirname(self.paths.policy_path), exist_ok=True)
        with open(self.paths.policy_path, "w", encoding="utf-8") as fh:
            json.dump(doc or self.policy_doc(), fh)
        os.chmod(self.paths.policy_path, 0o600)

    def submit(self, new: bytes = NEW_TEXT, base: Optional[bytes] = BASE_TEXT,
               target: str = "fixture-note", scope: Optional[str] = None, note: str = "",
               outbox: Optional[str] = None) -> str:
        """Run the real Container-side submit command into an outbox."""
        newf = os.path.join(self.tmp, "new.in")
        with open(newf, "wb") as fh:
            fh.write(new)
        argv = ["submit", "--target", target, "--new", newf]
        if base is None:
            argv.append("--base-absent")
        else:
            argv += ["--base-sha256", sha(base)]
        if scope:
            argv += ["--scope", scope]
        if note:
            argv += ["--note", note]
        import io
        from contextlib import redirect_stderr, redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = review_submit.main(argv, env={"BOXA_REVIEW_OUTBOX": outbox or self.outbox})
        assert rc == 0, rc
        return out.getvalue().strip()

    def status(self, rid: str, outbox: Optional[str] = None) -> Optional[dict]:
        path = os.path.join(outbox or self.outbox, f"{rid}.status.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def read_target(self) -> bytes:
        with open(self.target, "rb") as fh:
            return fh.read()

    def cleanup(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


# --- review server processes (issue 14) ------------------------------------

_FAKE_DOCKER = """#!/bin/sh
# Stand-in for the host engine of `review.lifecycle`: `docker ps` prints the
# lines of $FAKE_DOCKER_PS (the running protected Containers), or fails when
# that file says FAIL. Every call is logged.
printf 'docker %s\\n' "$*" >> "$FAKE_DOCKER_LOG"
[ "$1" = ps ] || exit 0
if grep -qx FAIL "$FAKE_DOCKER_PS" 2>/dev/null; then exit 1; fi
cat "$FAKE_DOCKER_PS" 2>/dev/null
exit 0
"""


def fake_docker(tmp: str) -> dict:
    """A ``docker`` on PATH for Python processes, and the files that drive
    it. Returns the environment entries to add."""
    bindir = os.path.join(tmp, "fake-bin")
    os.makedirs(bindir, exist_ok=True)
    exe = os.path.join(bindir, "docker")
    with open(exe, "w", encoding="utf-8") as fh:
        fh.write(_FAKE_DOCKER)
    os.chmod(exe, 0o755)
    ps = os.path.join(tmp, "fake-docker-ps")
    open(ps, "w").close()
    return {"PATH": bindir + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_DOCKER_PS": ps, "FAKE_DOCKER_LOG": os.path.join(tmp, "fake-docker.log")}


def set_protected(env: dict, ids: list) -> None:
    with open(env["FAKE_DOCKER_PS"], "w", encoding="utf-8") as fh:
        fh.write("".join(i + "\n" for i in ids))


def review_servers(home: str) -> list:
    """PIDs of live ``boxa review serve`` processes whose HOME is ``home``."""
    return _processes(home, lambda argv: b"serve" in argv
                      and any(b"review.cli" in a for a in argv))


def review_watchers(home: str) -> list:
    """PIDs of the processes that wait for the end of those servers."""
    return _processes(home, lambda argv: any(b"review.watch" in a for a in argv))


def _processes(home: str, wanted) -> list:
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/cmdline", "rb") as fh:
                argv = fh.read().split(b"\0")
            with open(f"/proc/{name}/environ", "rb") as fh:
                environ = fh.read().split(b"\0")
        except OSError:
            continue
        if wanted(argv) and f"HOME={home}".encode() in environ:
            found.append(int(name))
    return sorted(found)


def stop_review_servers(home: str) -> None:
    """Kill every review server a test started (cleanup), first the processes
    that would work on in its place."""
    import signal
    import time
    for pid in review_watchers(home) + review_servers(home):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 10
    while review_watchers(home) + review_servers(home) and time.monotonic() < deadline:
        time.sleep(0.05)


# Referrer policies under which a real browser serializes the Origin of a
# same-origin form POST as "null" (Fetch, "serializing a request origin").
NULL_ORIGIN_POLICIES = {"no-referrer"}
_META_REFERRER_RE = re.compile(r'<meta name="referrer" content="([^"]*)">')


def referrer_policies(headers: dict, html: str) -> list:
    """Every referrer policy a response declares, header and meta tag."""
    found = [v.strip().lower() for v in headers.get("referrer-policy", "").split(",") if v.strip()]
    found += [m.lower() for m in _META_REFERRER_RE.findall(html)]
    return found


class Browser:
    """Minimal HTTP client that can send any Host, Origin and cookies.

    Like a real browser it remembers the referrer policy of the page it
    last loaded. A form POST from a page with a ``no-referrer`` policy goes
    out with ``Origin: null``. Host test 03 found that hand-set Origin
    headers hide exactly this failure.
    """

    def __init__(self, server: ReviewServer) -> None:
        self.server = server
        self.cookies = {}
        self.page_policies = []

    def request(self, method: str, path: str, body: Optional[dict] = None,
                headers: Optional[dict] = None, host: Optional[str] = None,
                origin: Optional[str] = "same", cookie: Optional[str] = None,
                raw_path: bool = False):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        hdrs = {"Host": host if host is not None else self.server.host}
        if cookie is not None:
            hdrs["Cookie"] = cookie
        elif self.cookies:
            hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        data = None
        if method == "POST":
            if origin == "same":
                hdrs["Origin"] = "null" if NULL_ORIGIN_POLICIES & set(self.page_policies) \
                    else self.server.origin
            elif origin is not None:
                hdrs["Origin"] = origin
            data = urlencode(body or {}).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
            hdrs["Content-Length"] = str(len(data))
        hdrs.update(headers or {})
        if not raw_path and path.startswith("/"):
            path = self.server.root + path
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(data)
        resp = conn.getresponse()
        payload = resp.read()
        result = (resp.status, {k.lower(): v for k, v in resp.getheaders()},
                  payload.decode("utf-8", "replace"))
        if method == "GET" and "text/html" in result[1].get("content-type", ""):
            self.page_policies = referrer_policies(result[1], result[2])
        set_cookie = resp.getheader("Set-Cookie")
        if set_cookie:
            name, _, rest = set_cookie.partition("=")
            self.cookies[name] = rest.split(";")[0]
        conn.close()
        return result

    def get(self, path: str, **kw):
        return self.request("GET", path, **kw)

    def post(self, path: str, body: dict, **kw):
        return self.request("POST", path, body=body, **kw)


def start_server(svc: ReviewService, log=None) -> ReviewServer:
    server = ReviewServer(svc, 0, log=log or (lambda m: None))
    svc.store.write_server_info({"instance": server.instance, "port": server.port,
                                 "root": server.root, "pid": os.getpid()})
    server.start_thread()
    return server


def login(server: ReviewServer, browser: Browser, next_path: str = "/") -> str:
    secret = server.service.store.create_ticket(server.instance, next_path)
    status, headers, _ = browser.get(f"/auth/{secret}")
    assert status == 303, status
    return secret


def form_fields(html: str, action: str) -> dict:
    """Extract the hidden inputs of the first form posting to ``action``."""
    import re
    start = html.index(f'{action}"')  # pages carry the server root in front
    end = html.index("</form>", start)
    chunk = html[start:end]
    return dict(re.findall(r'<input type="hidden" name="([a-z]+)" value="([^"]*)">', chunk))


