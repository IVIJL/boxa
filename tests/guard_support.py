"""Shared fixture for the Git guard tests (ADR 0040, issues 17 and 18).

Installs the real wrapper and the real modules below a temporary directory
with the installer's own root step (run here as the test user); the only
change is the library path in the wrapper. The host user, the policy, the
Shared checkout and the Containers are the disposable ones of
``git_support``.

``docker`` is the real CLI and engine except for two things. The engine
inside a Boxa Container has no cgroup freezer, so ``docker pause`` fails
there. The stand-in below carries out ``pause`` and ``unpause`` with SIGSTOP
and SIGCONT for every process of the container's PID namespace and shows the
state in ``docker inspect``. With ``BOXA_TEST_REAL_PAUSE=1`` (a host engine)
it passes these through as well. And the review server's ``docker ps`` lists
only Containers of the fixture, because the server would stay for a protected
Container of the machine.
"""

from __future__ import annotations

import base64
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import time
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import review_support as rs  # noqa: E402
from review import approval, guardhost, lifecycle  # noqa: E402

DOCKER_STAND_IN = r'''#!/usr/bin/python3 -I
import fcntl, json, os, signal, subprocess, sys, time
REAL, STATE, PASS, MOUNT = @REAL@, @STATE@, @PASS@, @MOUNT@
args = sys.argv[1:]
def note(text):
    with open(STATE + "/log", "a") as fh:
        fh.write(text + "\n")
def real(*a, **kw):
    return subprocess.run([REAL, *a], env=dict(os.environ, DOCKER_HOST=@HOST@), **kw)
if os.path.exists(STATE + "/down"):
    print("Cannot connect to the Docker daemon at unix:///x. Is it running?", file=sys.stderr)
    sys.exit(1)
if args[0] == "ps":
    with open(STATE + "/env", "w") as fh:
        json.dump({k: v for k, v in os.environ.items() if k.startswith("DOCKER") or k == "HOME"}, fh)
if args[0] == "pause" and os.path.exists(STATE + "/raced"):
    os.unlink(STATE + "/raced")  # someone else is faster than this pause
    subprocess.run([sys.argv[0], *args], check=True)
if args[0] in ("pause", "unpause"):
    shown = json.loads(real("inspect", args[1], capture_output=True).stdout)[0]
    cid, name, flag = shown["Id"], shown["Name"].lstrip("/"), STATE + "/paused-" + shown["Id"]
    if args[0] == "pause" and os.path.exists(STATE + "/no-pause"):
        print("Error response from daemon: cannot pause", file=sys.stderr)
        sys.exit(1)
    if args[0] == "pause" and os.path.exists(STATE + "/slow-pause"):
        time.sleep(1.5)
    note(args[0] + " " + name)
    if PASS:
        sys.exit(real(*args).returncode)
    if (args[0] == "pause") == os.path.exists(flag):
        print("Error response from daemon: Container " + cid + " is already in that state", file=sys.stderr)
        sys.exit(1)
    space = os.readlink("/proc/%d/ns/pid" % shown["State"]["Pid"])
    def members():
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                if os.readlink("/proc/" + pid + "/ns/pid") == space:
                    with open("/proc/" + pid + "/stat") as fh:
                        yield int(pid), fh.read().rsplit(")", 1)[1].split()[0]
            except OSError:
                pass
    def send(pid, signum):
        try:
            os.kill(pid, signum)
        except ProcessLookupError:
            pass  # it ended after the listing
    if args[0] == "pause":
        while True:
            running = [p for p, state in members() if state not in "TZ"]
            if not running:
                break
            for pid in running:
                send(pid, signal.SIGSTOP)
            time.sleep(0.005)
        open(flag, "w").close()
    else:
        os.unlink(flag)
        for pid, _ in members():
            send(pid, signal.SIGCONT)
    sys.exit(0)
if args[0] == "inspect" and not PASS:
    done = real(*args, capture_output=True)
    sys.stderr.buffer.write(done.stderr)
    doc = json.loads(done.stdout or b"[]")
    for info in doc:
        if os.path.exists(STATE + "/paused-" + info["Id"]):
            info["State"].update(Paused=True, Status="paused")
    print(json.dumps(doc))
    sys.exit(done.returncode)
if args[0] == "ps" and any(a.startswith("label=") for a in args):
    # The review server's question: only Containers of this fixture count.
    args += ["--filter", "volume=" + MOUNT]
note(args[0])
sys.exit(real(*args).returncode)
'''

REAL_GIT = "/usr/bin/git"
# Another interpreter to run the guard with, such as the oldest supported one.
GUARD_PYTHON = os.environ.get("BOXA_TEST_GUARD_PYTHON") or guardhost.PYTHON


class GuardFixture(gs.GitFixture):
    """A protected Shared checkout and an installed guard."""

    def __init__(self, submodule: bool = False, convert: bool = True) -> None:
        super().__init__(submodule=submodule)
        from review import gitlayout
        if convert:
            gitlayout.convert(self.project)
        self.start_review()
        self.root = os.path.join(self.tmp, "root")
        self.layout = guardhost.Layout(os.path.join(self.root, "bin", "git"),
                                       os.path.join(self.root, "lib", "boxa-git-guard"),
                                       os.getuid())
        self.engine = os.path.join(self.tmp, "engine")
        self.docker = os.path.join(self.root, "docker")
        for d in (os.path.dirname(self.layout.bin), os.path.dirname(self.layout.lib), self.engine):
            os.makedirs(d)
        text = DOCKER_STAND_IN
        for key, value in (("REAL", shutil.which("docker") or "/bin/false"),
                           ("STATE", self.engine), ("MOUNT", self.agent_home),
                           ("PASS", os.environ.get("BOXA_TEST_REAL_PAUSE") == "1"),
                           ("HOST", os.environ.get("DOCKER_HOST", ""))):
            text = text.replace(f"@{key}@", repr(value))
        with open(self.docker, "w") as fh:
            fh.write(text)
        os.chmod(self.docker, 0o755)
        self.state = os.path.join(self.home, ".local", "state", "boxa", "git-guard")
        self.server_lock = lifecycle.acquire_server_lock(self.review.store.root, 1)
        self.server = rs.start_server(self.review)
        self.install()

    def install(self, real_git: str = REAL_GIT, docker_config: str = "",
                projects: str = "", inbox: str = "", wait: float = 0.3,
                scripts: str = gs.SCRIPTS) -> None:
        """``wait`` is short: most tests give no answer to a request."""
        files = guardhost._sources()
        lib = guardhost.LAYOUT.lib.encode()
        assert files["git"].count(b"=" + lib) == 1
        files["git"] = files["git"].replace(b"=" + lib, b"=" + self.layout.lib.encode())
        files["git"] = files["git"].replace(b"/usr/bin/python3", GUARD_PYTHON.encode())
        files["config"] = "".join(f"{k}={v}\n" for k, v in (
            ("real_git", real_git), ("policy", self.paths.policy_path), ("home", self.home),
            ("uid", os.getuid()), ("docker", self.docker), ("docker_host", ""),
            ("docker_context", ""), ("docker_config", docker_config), ("state_dir", self.state),
            ("projects", projects or os.path.join(self.home, ".config", "boxa", "projects.json")),
            ("inbox", inbox or self.paths.inbox_root), ("review_state", self.paths.state_dir),
            ("scripts", scripts), ("wait", wait))).encode()
        doc = {"bin": self.layout.bin, "lib": self.layout.lib, "marker": guardhost.MARKER.decode(),
               "files": {k: base64.b64encode(v).decode() for k, v in files.items()}}
        subprocess.run([sys.executable, "-I", "-c", guardhost._ROOT_INSTALL],
                       input=json.dumps(doc).encode(), check=True)

    def env(self, **extra) -> dict:
        env = super().env(GIT_EDITOR="true", GIT_SEQUENCE_EDITOR="true")
        env.update(extra)
        return env

    # --- running Git ----------------------------------------------------------

    def guard(self, *args: str, cwd: Optional[str] = None, env: Optional[dict] = None,
              **kw) -> subprocess.CompletedProcess:
        """Plain ``git`` through the wrapper, without a terminal."""
        return subprocess.run([self.layout.bin, *args], cwd=cwd or self.project,
                              env=env or self.env(), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=90,
                              start_new_session=True, **kw)

    def terminal(self, *args: str, cwd: Optional[str] = None,
                 env: Optional[dict] = None) -> "Terminal":
        return Terminal([self.layout.bin, *args], cwd or self.project, env or self.env())

    def second_project(self, name: str = "other") -> str:
        """Another protected Shared checkout in the policy."""
        path = os.path.join(self.tmp, name)
        self.git("init", "-q", path, cwd=self.tmp)
        self.git("commit", "-q", "--allow-empty", "-m", "other", cwd=path)
        with open(self.paths.policy_path) as fh:
            policy = json.load(fh)
        target = dict(policy["projects"][0]["targets"][0],
                      path=os.path.join(path, ".git", "boxa-protected"))
        policy["projects"].append({"key": path, "targets": [target]})
        with open(self.paths.policy_path, "w") as fh:
            json.dump(policy, fh)
        return path

    # --- a command that waits for a decision ------------------------------------

    def background(self, *args: str, cwd: Optional[str] = None,
                   env: Optional[dict] = None) -> subprocess.Popen:
        """Like an editor: no terminal, both outputs read by the caller."""
        return subprocess.Popen([self.layout.bin, *args], cwd=cwd or self.project,
                                env=env or self.env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                start_new_session=True)

    def request(self, other_than: tuple = ()) -> dict:
        """The one request that waits now."""
        found: list = []

        def one() -> bool:
            found[:] = [d for d in approval.waiting(self.state) if d["id"] not in other_than]
            return bool(found)
        wait_for(one, what="a request")
        assert len(found) == 1, found
        return found[0]

    def stop_server(self) -> None:
        """No review server runs, as after the last Container ended."""
        self.server.shutdown()
        self.review.store.clear_server_info(self.server.instance)
        os.close(self.server_lock)
        self.server = None

    def cleanup(self) -> None:
        if self.server is not None:
            self.stop_server()
        rs.stop_review_servers(self.home)
        super().cleanup()

    # --- state the agent plants ------------------------------------------------

    def plant(self, gitdir: Optional[str] = None, line: str = "") -> str:
        """A whole rebase from nothing (docs/protected-git.md, R1)."""
        state = os.path.join(gitdir or self.gitdir, "rebase-merge")
        shutil.rmtree(state, ignore_errors=True)
        os.mkdir(state)
        work = {"cwd": self.project}
        head = self.out("rev-parse", "HEAD", **work) if gitdir in (None, self.gitdir) else \
            subprocess.run([REAL_GIT, "--git-dir", gitdir, "rev-parse", "HEAD"], text=True,
                           capture_output=True, env=self.env(), check=True).stdout.strip()
        for name, text in (("git-rebase-todo", line or self.fires("planted")), ("done", ""),
                           ("onto", head + "\n"), ("orig-head", head + "\n"),
                           ("head-name", "detached HEAD\n"), ("interactive", "")):
            with open(os.path.join(state, name), "w") as fh:
                fh.write(text)
        return os.path.join(state, "git-rebase-todo")

    def fires(self, name: str) -> str:
        return f"exec touch {gs.sq(self.marker(name))}\n"

    # --- the engine -------------------------------------------------------------

    def calls(self) -> list:
        try:
            with open(os.path.join(self.engine, "log")) as fh:
                return fh.read().split("\n")[:-1]
        except FileNotFoundError:
            return []

    def pauses(self, name: str) -> list:
        """``pause`` and ``unpause`` of one container, in order."""
        return [line.split()[0] for line in self.calls() if line.endswith(" " + name)]

    def paused(self, name: str) -> bool:
        shown = subprocess.run([self.docker, "inspect", name], capture_output=True, text=True)
        return json.loads(shown.stdout)[0]["State"]["Paused"]

    def switch(self, name: str, on: bool = True) -> None:
        path = os.path.join(self.engine, name)
        if on:
            open(path, "w").close()
        elif os.path.exists(path):
            os.unlink(path)


# ``fork`` of a child that owns a new terminal. A `pty.fork` child runs
# Python code only until the exec.
class Terminal:
    """A command on its own pseudo-terminal."""

    def __init__(self, argv: list, cwd: str, env: dict) -> None:
        self.text = ""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(argv[0], argv, env)
            finally:
                os._exit(127)
        self.code: Optional[int] = None

    def expect(self, needle: str, timeout: float = 40) -> str:
        end = time.monotonic() + timeout
        while needle not in self.text:
            ready, _, _ = select.select([self.fd], [], [], max(0, end - time.monotonic()))
            data = b""
            if ready:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    data = b""
            if not data:
                raise AssertionError(f"no {needle!r} in: {self.text}")
            self.text += data.decode("utf-8", "replace")
        return self.text

    def send(self, text: str) -> None:
        os.write(self.fd, text.encode())

    def kill(self, signum: int) -> None:
        os.kill(self.pid, signum)

    def finish(self, timeout: float = 60) -> int:
        """Read to the end; the exit code, 128 + N after a signal."""
        end = time.monotonic() + timeout
        while self.code is None:
            ready, _, _ = select.select([self.fd], [], [], 0.05)
            if ready:
                try:
                    self.text += os.read(self.fd, 65536).decode("utf-8", "replace")
                except OSError:
                    time.sleep(0.02)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                code = os.waitstatus_to_exitcode(status)
                self.code = code if code >= 0 else 128 - code
            elif time.monotonic() > end:
                os.kill(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)
                raise AssertionError(f"still running: {self.text}")
        os.set_blocking(self.fd, False)
        try:
            while True:
                data = os.read(self.fd, 65536)
                if not data:
                    break
                self.text += data.decode("utf-8", "replace")
        except OSError:
            pass
        os.close(self.fd)
        self.text = self.text.replace("\r\n", "\n")
        return self.code


def wait_for(check, timeout: float = 20, what: str = "") -> None:
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError(f"timed out: {what or check}")
        time.sleep(0.03)
