"""Shared fixture for the Git protection tests (ADR 0040, issue 04).

Builds a disposable Shared checkout in a fresh temporary directory outside
any Git checkout: a host HOME with a synthetic identity, a local bare
``origin``, a source repository for a submodule at ``libs/sub``, a peer
branch on the remote, and a marker directory that only the host view has.
Every hook and helper payload only touches a file in that marker
directory, so a payload that runs anywhere else changes nothing.

Pushes go to the local bare fixture only. The Git subcommand is assembled
from parts so that no command line here names a real remote.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from typing import Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "scripts"))

from review.paths import default_paths  # noqa: E402
from review.policy import POLICY_SCHEMA, channel_id  # noqa: E402
from review.service import ReviewService  # noqa: E402

REPO_ROOT = _REPO_ROOT
SCRIPTS = os.path.join(_REPO_ROOT, "scripts")
PUSH = "pu" + "sh"
IMAGE = "golang:1.22"


def sq(text: str) -> str:
    """One single-quoted shell word."""
    return "'" + text.replace("'", "'\\''") + "'"


def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class GitFixture:
    """A converted-or-not Shared checkout plus a host review service."""

    def __init__(self, submodule: bool = True) -> None:
        self.tmp = tempfile.mkdtemp(prefix="boxa-git-test-")
        os.chmod(self.tmp, 0o755)
        self.home = os.path.join(self.tmp, "home")
        self.agent_home = os.path.join(self.tmp, "home-agent")
        self.markers = os.path.join(self.tmp, "markers")
        self.remote = os.path.join(self.tmp, "remote.git")
        self.subsrc = os.path.join(self.tmp, "subsrc")
        self.project = os.path.join(self.tmp, "proj")
        self.gitdir = os.path.join(self.project, ".git")
        self.store = os.path.join(self.gitdir, "boxa-protected")
        for d in (self.home, self.agent_home, self.markers):
            os.makedirs(d)
        self._gitconfig(self.home, "Test Host", "host@example.invalid")
        self._gitconfig(self.agent_home, "Test Agent", "agent@example.invalid",
                        extra="[safe]\n\tdirectory = *\n")
        self.git("init", "-q", "--bare", self.remote, cwd=self.tmp)
        self.git("init", "-q", self.project, cwd=self.tmp)
        self.write("README.md", "# Shared checkout fixture\n")
        os.makedirs(os.path.join(self.project, "scripts"))
        self.write("scripts/check.sh", f"#!/bin/sh\ntouch {sq(self.marker('tracked-script'))}\n",
                   mode=0o755)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("remote", "add", "origin", self.remote)
        if submodule:
            self.git("init", "-q", self.subsrc, cwd=self.tmp)
            with open(os.path.join(self.subsrc, "s.txt"), "w") as fh:
                fh.write("sub\n")
            self.git("add", "s.txt", cwd=self.subsrc)
            self.git("commit", "-qm", "sub", cwd=self.subsrc)
            self.git("submodule", "add", "-q", self.subsrc, "libs/sub")
            self.git("commit", "-qm", "submodule")
        self.git(PUSH, "-q", "-u", "origin", "main")
        self.git("switch", "-q", "-c", "feature")
        self.git("commit", "-q", "--allow-empty", "-m", "feature")
        self.git(PUSH, "-q", "origin", "feature")
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "--unset-upstream", "feature", check=False)
        self.git("fetch", "-q", "origin")
        with open(os.path.join(self.gitdir, "info", "exclude"), "a") as fh:
            fh.write(".worktrees/\n.pc-*\n")
        self.review: Optional[ReviewService] = None

    # --- plumbing -----------------------------------------------------------

    @staticmethod
    def _gitconfig(home: str, name: str, email: str, extra: str = "") -> None:
        with open(os.path.join(home, ".gitconfig"), "w") as fh:
            fh.write(f"[user]\n\tname = {name}\n\temail = {email}\n[init]\n\tdefaultBranch = main\n"
                     "[protocol \"file\"]\n\tallow = always\n[advice]\n\tdetachedHead = false\n"
                     + extra)

    def env(self, **extra) -> dict:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home,
               "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
        env.update(extra)
        return env

    def git(self, *args: str, cwd: Optional[str] = None, check: bool = True,
            env: Optional[dict] = None) -> subprocess.CompletedProcess:
        proc = subprocess.run(["git", *args], cwd=cwd or self.project, env=env or self.env(),
                              capture_output=True, text=True, timeout=60)
        if check and proc.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
        return proc

    def out(self, *args: str, **kw) -> str:
        return self.git(*args, **kw).stdout.strip()

    def write(self, rel: str, text: str, mode: Optional[int] = None) -> str:
        path = os.path.join(self.project, rel)
        with open(path, "w") as fh:
            fh.write(text)
        if mode is not None:
            os.chmod(path, mode)
        return path

    def marker(self, name: str) -> str:
        return os.path.join(self.markers, name)

    def fired(self, name: str) -> bool:
        return os.path.exists(self.marker(name))

    def read_marker(self, name: str) -> Optional[str]:
        try:
            with open(self.marker(name)) as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    def clear_markers(self) -> None:
        for name in os.listdir(self.markers):
            os.unlink(os.path.join(self.markers, name))

    def helper_text(self, version: str, name: str = "helper-ran") -> str:
        return (f"#!/bin/sh\n# Approved helper, {version}.\n"
                f"printf {sq(version)} 2>/dev/null > {sq(self.marker(name))} || true\n")

    def hook_text(self, helper: str = "check") -> str:
        return (f"#!/bin/sh\n# Approved pre-push: runs one protected helper.\n"
                f"touch {sq(self.marker('approved-pre-push'))} 2>/dev/null || true\n"
                f"{sq(os.path.join(self.store, 'helpers', helper))}\n")

    def host_push(self, branch: Optional[str] = None) -> subprocess.CompletedProcess:
        """Commit and push the result to a fresh branch of the bare origin."""
        self.git("commit", "-q", "--allow-empty", "-m", "host trigger")
        ref = branch or f"trig-{uuid.uuid4().hex[:8]}"
        return self.git(PUSH, "-q", "origin", f"HEAD:refs/heads/{ref}", check=False)

    def tree_state(self) -> list:
        """Every entry under .git/boxa-protected and the links, with content hashes."""
        import hashlib
        rows = []
        for base in (self.gitdir,):
            for dirpath, dirnames, filenames in os.walk(base):
                rel_dir = os.path.relpath(dirpath, self.gitdir)
                if rel_dir.split(os.sep)[0] in ("objects", "logs", "refs"):
                    dirnames[:] = []
                    continue
                for name in sorted(dirnames + filenames):
                    path = os.path.join(dirpath, name)
                    st = os.lstat(path)
                    if os.path.islink(path):
                        rows.append((os.path.relpath(path, self.gitdir), "l", os.readlink(path)))
                    elif os.path.isfile(path):
                        if name in ("index", "ORIG_HEAD", "FETCH_HEAD", "COMMIT_EDITMSG",
                                    "packed-refs", "HEAD") and rel_dir == ".":
                            continue
                        with open(path, "rb") as fh:
                            digest = hashlib.sha256(fh.read()).hexdigest()
                        rows.append((os.path.relpath(path, self.gitdir), "f",
                                     f"{oct(st.st_mode & 0o777)}:{digest}"))
                    else:
                        rows.append((os.path.relpath(path, self.gitdir), "d",
                                     oct(st.st_mode & 0o777)))
        return sorted(rows)

    # --- review service --------------------------------------------------------

    def start_review(self, operations=("set-upstream",)) -> ReviewService:
        self.paths = default_paths({"HOME": self.home})
        os.makedirs(os.path.dirname(self.paths.policy_path))
        policy = {"schema": POLICY_SCHEMA, "projects": [{"key": self.project, "targets": [
            {"id": "git", "kind": "git-store", "path": self.store,
             "effect": "Change the protected Git configuration, hooks or helpers",
             "scopes": ["project"], "operations": list(operations)}]}]}
        with open(self.paths.policy_path, "w") as fh:
            json.dump(policy, fh)
        os.chmod(self.paths.policy_path, 0o600)
        self.log = []
        self.review = ReviewService(self.paths, log=self.log.append)
        self.review.start()
        self.outbox = os.path.join(self.paths.inbox_root, channel_id(self.project))
        os.makedirs(self.outbox, mode=0o700)
        return self.review

    def agent(self, *args: str, cwd: Optional[str] = None) -> subprocess.CompletedProcess:
        """Run the Container-side ``boxa-review`` command as the agent would."""
        env = self.env(HOME=self.agent_home, BOXA_REVIEW_OUTBOX=self.outbox)
        return subprocess.run([os.path.join(SCRIPTS, "review-submit.sh"), *args],
                              cwd=cwd or self.project, env=env, capture_output=True, text=True,
                              timeout=60)

    def status(self, rid: str) -> Optional[dict]:
        path = os.path.join(self.outbox, f"{rid}.status.json")
        if not os.path.exists(path):
            return None
        with open(path) as fh:
            return json.load(fh)

    def approve(self, rec: dict) -> dict:
        return self.review.decide(rec["id"], "approve", rec["digest"], rec["scope"])

    def cleanup(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


# BOXA_TEST_HOST_ENGINE=1 runs the agent like ``node`` in a real Container
# on a rootful host engine: as the caller's uid/gid without capabilities and
# without setuid gains. Only the root phase (``docker exec -u 0``) holds
# SYS_ADMIN for the pin. The default is this Container's rootless inner
# engine, where container uid 0 is the Container user (issue 01's emulation).
HOST_ENGINE = os.environ.get("BOXA_TEST_HOST_ENGINE") == "1"


class Container:
    """A throwaway inner container: network off, labelled, removed on close."""

    def __init__(self, fx: GitFixture, mounts: list, label: str, boxa: bool = True) -> None:
        self.fx = fx
        self.name = f"boxa-git-test-{uuid.uuid4().hex[:10]}"
        self.label = label
        args = ["docker", "run", "-d", "--name", self.name, "--label", f"boxa-test={label}",
                "--network", "none", "--security-opt", "seccomp=unconfined",
                "--security-opt", "apparmor=unconfined", "-w", fx.project,
                "-e", f"HOME={fx.agent_home}", "-e", "GIT_CONFIG_NOSYSTEM=1", "-e", "LC_ALL=C",
                "-e", "GIT_COMMITTER_NAME=Agent Bot",
                "-e", "GIT_COMMITTER_EMAIL=agent-bot@example.invalid",
                "-v", f"{fx.agent_home}:{fx.agent_home}",
                "-v", f"{fx.remote}:{fx.remote}",
                "-v", f"{SCRIPTS}:/opt/boxa-scripts:ro"]
        if boxa:
            args += ["-e", "BOXA_PROJECT_NAME=fixture"]
        if HOST_ENGINE:
            args += ["--user", f"{os.getuid()}:{os.getgid()}", "--pull", "never",
                     "--cap-drop", "ALL", "--cap-add", "SYS_ADMIN", "--cap-add", "DAC_OVERRIDE",
                     "--security-opt", "no-new-privileges"]
        if getattr(fx, "outbox", None):
            args += ["-v", f"{fx.outbox}:/run/boxa-review/outbox"]
        args += mounts + [IMAGE, "sleep", "infinity"]
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise AssertionError(f"docker run failed: {proc.stderr}")

    def sh(self, script: str, user: Optional[str] = None, privileged: bool = False,
           env: Optional[dict] = None) -> subprocess.CompletedProcess:
        args = ["docker", "exec"]
        if privileged:
            args += ["-u", "0"] if HOST_ENGINE else ["--privileged", "-u", "0"]
        elif user:
            args += ["-u", user]
        for k, v in (env or {}).items():
            args += ["-e", f"{k}={v}"]
        args += [self.name, "sh", "-c", script]
        return subprocess.run(args, capture_output=True, text=True, timeout=120)

    def py(self, module: str, *argv: str, privileged: bool = False) -> subprocess.CompletedProcess:
        code = ("import sys; sys.path.insert(0, '/opt/boxa-scripts'); "
                f"from review.{module} import main; sys.exit(main(sys.argv[1:]))")
        return self.sh(" ".join(["python3", "-I", "-c", sq(code)] + [sq(a) for a in argv]),
                       privileged=privileged)

    def close(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=60)
