"""The slow path of the host's Git guard (ADR 0040, issue 17).

``scripts/git-guard.sh``, installed by root as ``/usr/local/bin/git``, hands
over (``exec``) only commands that may run a program from rebase or
cherry-pick state in a protected Project. Installed copies of this file and
of the modules it imports live in a root-owned directory; Python runs with
``-I -S`` so nothing else is importable.

  1. :func:`classify` resolves global options and aliases as Git does and
     returns ``continue`` (``--continue`` or ``--skip``), ``hold`` (a command
     during which Git reads the to-do again, see docs/protected-git.md,
     "A rebase that is still running") or ``pass``.
  2. :func:`locate` asks Git which repository the command would use;
     :func:`protected_keys` maps it to Projects of the host policy.
  3. A :class:`Keeper` pauses every Container that can write the Project,
     **before** the state is read. For ``continue`` the state is then read,
     shown and confirmed on the terminal. Git runs, and the Containers stay
     paused until it ends.

The keeper is a separate process in its own session. Only it pauses and
unpauses. It holds one end of a pipe, so it also unpauses when this process
is killed: after the Git it started, if any, has ended. What it paused is
recorded below the state directory before it pauses, so that the next guarded
command (or ``boxa doctor``) finds a Container that stayed paused because
both processes were killed at once.

Everything that decides uses the values root recorded at installation (real
Git, Docker CLI and endpoint, home, policy path), not the caller's
environment. The caller's environment goes to Git only.
"""

from __future__ import annotations

import difflib
import errno
import fcntl
import json
import os
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import termios
import time
from dataclasses import dataclass, replace
from typing import Optional

from . import fsops, gitlayout
from .paths import default_paths, is_within
from .policy import MAX_POLICY_BYTES, PolicyError, parse_policy

__all__ = ["Config", "GuardError", "classify", "containers_of", "load_keys", "locate", "main",
           "orphans", "protected_keys", "read_config"]

PASS, HOLD, CONTINUE = "pass", "hold", "continue"
CONFIG_KEYS = ("real_git", "policy", "home", "uid", "docker", "docker_host", "docker_context",
               "docker_config", "state_dir")
DOCKER_TIMEOUT = 30
LOCK_WAIT = 10.0
_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)


class GuardError(Exception):
    """Nothing may run; the message says why."""


class EngineDown(GuardError):
    """The Docker engine did not answer, so nothing could be paused."""


class Interrupted(Exception):
    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


@dataclass(frozen=True)
class Config:
    real_git: str
    policy: str
    home: str
    uid: int
    docker: str
    docker_host: str
    docker_context: str
    docker_config: str
    state_dir: str


def read_config(path: str) -> Config:
    values = {}
    with open(path, encoding="utf-8", errors="surrogateescape") as fh:
        for line in fh.read().split("\n"):
            key, sep, value = line.partition("=")
            if sep:
                values[key] = value
    missing = [k for k in CONFIG_KEYS if k not in values]
    if missing:
        raise GuardError(f"{path} lacks {', '.join(missing)}")
    return Config(**{k: int(values[k]) if k == "uid" else values[k] for k in CONFIG_KEYS})


def say(text: str) -> None:
    print(f"boxa: {text}", file=sys.stderr, flush=True)


# --- what the command line asks for ----------------------------------------------------

_TWO_WORDS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
              "--attr-source", "--super-prefix")
_ONE_WORD = frozenset((
    "-p", "-P", "--paginate", "--no-pager", "--no-replace-objects", "--no-lazy-fetch",
    "--no-optional-locks", "--no-advice", "--bare", "--literal-pathspecs",
    "--no-literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs"))
_GUARDED = ("rebase", "cherry-pick", "pull")
_WORD_RE = re.compile(r"[A-Za-z0-9_-]+")
_PULL_INTERACTIVE_RE = re.compile(r"^(--reb[a-z]*=|-[a-zA-Z]*r=?)i")


def split_globals(args: list) -> tuple:
    """``(global options, command, its arguments, understood)``. Not
    understood means an option this version does not know before the command."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in _TWO_WORDS:
            i += 2
        elif arg in _ONE_WORD or (arg.startswith("--") and "=" in arg):
            i += 1
        elif arg.startswith("-"):
            return args[:i], None, args[i:], False
        else:
            return args[:i], arg, args[i + 1:], True
    return args, None, [], True


def _resumes(args: list) -> bool:
    """``--continue`` or ``--skip``, also shortened as Git accepts it."""
    return any(len(a) > 2 and ("--continue".startswith(a) or "--skip".startswith(a))
               for a in args)


def _command_kind(cmd: str, args: list, settings: list) -> str:
    if cmd == "cherry-pick":
        return CONTINUE if _resumes(args) else PASS
    if cmd == "rebase":
        if _resumes(args):
            return CONTINUE
        ends = ("--abort", "--quit", "--edit-todo", "--show-current-patch", "-h", "--help")
        return PASS if any(a in ends for a in args) else HOLD
    # pull: only an interactive rebase reads the to-do again.
    interactive = any(_PULL_INTERACTIVE_RE.match(a) for a in args) or any(
        value.strip().lower() in ("i", "interactive") for key, value in settings
        if key == "pull.rebase" or (key.startswith("branch.") and key.endswith(".rebase")))
    return HOLD if interactive else PASS


def _alias(settings: list, name: str) -> Optional[str]:
    """The alias text for ``name`` (Git compares names without case)."""
    found = None
    for key, value in settings:
        if key.lower() in (f"alias.{name.lower()}", f"alias.{name.lower()}.command"):
            found = value
    return found


def classify(args: list, settings) -> tuple:
    """``(kind, where)`` of a command line. ``where`` is ``repo`` when only
    the repository Git would use counts, ``project`` when a shell alias (or
    ``submodule foreach``) may change to another one of the Project.

    ``settings``: a function returning ``[(key, value)]`` of the aliases and
    the few settings that matter, called at most once."""
    entries: list = []
    loaded = False

    def config() -> list:
        nonlocal entries, loaded
        if not loaded:
            entries, loaded = settings(), True
        return entries

    def shell(text: str, seen: frozenset) -> tuple:
        # A shell command can assemble anything. Any mention of a guarded
        # command, or of an alias that reaches one, counts as `--continue`:
        # the cost is a pause and, only when state exists, a question.
        for word in _WORD_RE.findall(text):
            if word in ("rebase", "cherry-pick"):
                return CONTINUE, "project"
            if word == "pull" and _command_kind("pull", text.split(), config()) != PASS:
                return CONTINUE, "project"
            if word.lower() not in seen and _alias(config(), word) is not None:
                if expand(word, [], seen)[0] != PASS:
                    return CONTINUE, "project"
        return PASS, "repo"

    def expand(cmd: str, rest: list, seen: frozenset) -> tuple:
        if cmd in _GUARDED:
            return _command_kind(cmd, rest, config() if cmd == "pull" else []), "repo"
        if cmd == "submodule":
            return shell(" ".join(rest), seen) if "foreach" in rest else (PASS, "repo")
        value = _alias(config(), cmd)
        if value is None:
            # help.autocorrect can run the command Git thinks was meant.
            names = list(_GUARDED) + [k.split(".")[1] for k, _ in config()
                                      if k.startswith("alias.")]
            wanted = [v for k, v in config() if k == "help.autocorrect"]
            if wanted and wanted[-1].strip().lower() not in ("0", "false", "off", "no", "never",
                                                             "show"):
                for name in difflib.get_close_matches(cmd, names, n=5, cutoff=0.5):
                    if name.lower() not in seen:
                        kind = expand(name, rest, seen | {cmd.lower()})
                        if kind[0] != PASS:
                            return kind
            return PASS, "repo"
        if cmd.lower() in seen:
            return PASS, "repo"  # Git refuses an alias loop
        seen = seen | {cmd.lower()}
        if value.lstrip().startswith("!"):
            return shell(" ".join([value] + rest), seen)
        try:
            words = shlex.split(value)
        except ValueError:
            return PASS, "repo"  # Git refuses it as well
        return command(words + rest, seen)

    def command(words: list, seen: frozenset) -> tuple:
        _, cmd, rest, understood = split_globals(words)
        if not understood:
            return shell(" ".join(rest), seen)
        return expand(cmd, rest, seen) if cmd is not None else (PASS, "repo")

    return command(args, frozenset())


def query_settings(cfg: Config, args: list, env: dict) -> list:
    """The aliases and settings :func:`classify` needs, as Git reads them for
    this command line. ``git config`` runs no program."""
    prefix = split_globals(args)[0]
    proc = subprocess.run(
        [cfg.real_git, *prefix, "config", "--null", "--get-regexp",
         r"^(alias\.|help\.autocorrect$|pull\.rebase$|branch\..*\.rebase$)"],
        env=env, stdin=subprocess.DEVNULL, capture_output=True)
    out = []
    for entry in proc.stdout.decode("utf-8", "surrogateescape").split("\0"):
        key, _, value = entry.partition("\n")
        if key:
            out.append((key, value))
    return out


# --- which Project ---------------------------------------------------------------------

@dataclass(frozen=True)
class Place:
    cwd: str
    gitdir: Optional[str]
    commondir: Optional[str]
    error: str = ""


def locate(cfg: Config, args: list, env: dict) -> Place:
    """The repository Git would use for this command line."""
    prefix = split_globals(args)[0]
    cwd, i = os.getcwd(), 0
    while i < len(prefix):
        if prefix[i] == "-C" and i + 1 < len(prefix):
            cwd = os.path.join(cwd, prefix[i + 1])
        i += 2 if prefix[i] in _TWO_WORDS else 1
    cwd = os.path.realpath(cwd)
    proc = subprocess.run(
        [cfg.real_git, *prefix, "rev-parse", "--path-format=absolute", "--git-dir",
         "--git-common-dir"], env=env, stdin=subprocess.DEVNULL, capture_output=True)
    lines = proc.stdout.decode("utf-8", "surrogateescape").split("\n")
    if proc.returncode != 0 or len(lines) != 3:
        return Place(cwd, None, None,
                     proc.stderr.decode("utf-8", "replace").strip() or "unexpected path")
    return Place(cwd, os.path.realpath(lines[0]), os.path.realpath(lines[1]))


def load_keys(cfg: Config) -> list:
    """Project keys with a ``git-store`` target in the host policy."""
    paths = replace(default_paths({"HOME": cfg.home}), policy_path=cfg.policy)
    try:
        raw = fsops.read_regular(os.path.realpath(cfg.policy), MAX_POLICY_BYTES)
        if raw is None:
            return []
        st = os.stat(cfg.policy)
        if st.st_uid not in (0, cfg.uid) or st.st_mode & 0o022:
            raise PolicyError("it must be owned by you and not group or world writable")
        policy = parse_policy(raw, paths)
        inside = [k for k in policy.projects if is_within(cfg.policy, k)]
        if inside:
            raise PolicyError(f"it lies inside the Project {inside[0]}, whose Container can "
                              "write it")
    except (PolicyError, fsops.FsError, OSError) as exc:
        raise GuardError(f"the review policy {cfg.policy} cannot be read ({exc}). It decides "
                         "which Projects are protected.") from None
    return [key for key, project in policy.projects.items()
            if any(t.kind == "git-store" for t in project.targets.values())]


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def protected_keys(keys: list, place: Place) -> list:
    """The protected Projects a command at ``place`` touches: by directory,
    gitdir (a submodule's lies below the Project's) or common directory (a
    linked worktree may lie outside the Project)."""
    where = [p for p in (place.cwd, place.gitdir, place.commondir) if p]
    return [k for k in keys if any(_within(p, os.path.realpath(k)) for p in where)]


# --- Containers ------------------------------------------------------------------------

def docker_env(cfg: Config) -> dict:
    env = {"PATH": "/usr/bin:/bin", "HOME": cfg.home, "LC_ALL": "C"}
    for name, value in (("DOCKER_HOST", cfg.docker_host), ("DOCKER_CONTEXT", cfg.docker_context),
                        ("DOCKER_CONFIG", cfg.docker_config)):
        if value:
            env[name] = value
    return env


def _docker(cfg: Config, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([cfg.docker, *args], env=docker_env(cfg), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace",
                              timeout=DOCKER_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineDown(f"docker {args[0]} failed ({exc.__class__.__name__})") from None


def _writable_binds(info: dict) -> list:
    """``(source, destination)`` of a Container's writable bind mounts."""
    host = info.get("HostConfig") or {}
    found = [(m.get("Source") or "", m.get("Destination") or "") for m in info.get("Mounts") or []
             if m.get("Type") == "bind" and m.get("RW", True)]
    # Docker Desktop may rewrite the source in `Mounts`, so read the request too.
    for bind in host.get("Binds") or []:
        parts = bind.split(":")
        if len(parts) > 1 and parts[0].startswith("/") \
                and not (len(parts) > 2 and "ro" in parts[2].split(",")):
            found.append((parts[0], parts[1]))
    found += [(m.get("Source") or "", m.get("Target") or "") for m in host.get("Mounts") or []
              if m.get("Type") == "bind" and not m.get("ReadOnly")]
    return found


def running_containers(cfg: Config) -> list:
    """``docker inspect`` of every Container that is not stopped."""
    for _ in range(5):
        listed = _docker(cfg, "ps", "-q", "--no-trunc")
        if listed.returncode != 0:
            raise EngineDown((listed.stderr.strip().splitlines() or ["docker ps failed"])[-1])
        ids = listed.stdout.split()
        if not ids:
            return []
        shown = _docker(cfg, "inspect", "--type", "container", *ids)
        if shown.returncode == 0:
            return json.loads(shown.stdout)
        time.sleep(0.1)  # one ended between the two calls
    raise GuardError("docker inspect failed: " + shown.stderr.strip()[-200:])


def containers_of(cfg: Config, keys: list) -> list:
    """Running or paused Containers that can write one of the Projects."""
    roots = [os.path.realpath(k) for k in keys]
    out = []
    for info in running_containers(cfg):
        if any(_within(os.path.realpath(src), r) or _within(r, os.path.realpath(src))
               or _within(dst, r)
               for src, dst in _writable_binds(info) if src for r in roots):
            out.append(info)
    return out


def _name(info: dict) -> str:
    return (info.get("Name") or info["Id"][:12]).lstrip("/")


def _is_paused(info: dict) -> bool:
    return bool((info.get("State") or {}).get("Paused"))


class _Record:
    """The locked record of one Container: who may unpause it. Empty while
    nobody paused it; the lock is held as long as a guard relies on it."""

    def __init__(self, cfg: Config, cid: str) -> None:
        self.path = os.path.join(cfg.state_dir, cid)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        if os.geteuid() == 0:
            os.fchown(self.fd, cfg.uid, -1)

    def lock(self) -> bool:
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES):
                return False
            raise
        return True

    def marked(self) -> bool:
        return os.fstat(self.fd).st_size > 0

    def mark(self, text: str) -> None:
        os.ftruncate(self.fd, 0)
        if text:
            os.pwrite(self.fd, text.encode(), 0)

    def close(self) -> None:
        os.close(self.fd)


def _state_dir(cfg: Config) -> None:
    os.makedirs(cfg.state_dir, mode=0o700, exist_ok=True)
    st = os.lstat(cfg.state_dir)
    if os.geteuid() == 0 and st.st_uid == 0 and cfg.uid != 0:
        os.chown(cfg.state_dir, cfg.uid, -1)
        st = os.lstat(cfg.state_dir)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != cfg.uid or st.st_mode & 0o022:
        raise GuardError(f"{cfg.state_dir} must be a directory only you can write")


def orphans(cfg: Config) -> list:
    """Names of Containers a dead guard left paused (for ``boxa doctor``)."""
    left = []
    try:
        names = os.listdir(cfg.state_dir)
    except OSError:
        return left
    for cid in names:
        if not re.fullmatch(r"[0-9a-f]{12,64}", cid):
            continue
        record = _Record(cfg, cid)
        try:
            if not record.lock() or not record.marked():
                continue
            shown = _docker(cfg, "inspect", "--type", "container", cid)
            info = json.loads(shown.stdout or "[]") if shown.returncode == 0 else []
            if info and _is_paused(info[0]):
                left.append(_name(info[0]))
        except GuardError:
            continue
        finally:
            record.close()
    return left


class _Holder:
    """Inside the keeper: the Containers it holds."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.records: dict = {}   # id -> _Record (locked)
        self.mine: dict = {}      # id -> name, the ones to unpause

    def pause(self, keys: list) -> dict:
        _state_dir(self.cfg)
        deadline, problem = time.monotonic() + LOCK_WAIT, ""
        paused_by_others: dict = {}
        while True:
            infos = containers_of(self.cfg, keys)
            waiting = False
            for info in infos:
                cid, name = info["Id"], _name(info)
                if cid not in self.records:
                    record = _Record(self.cfg, cid)
                    if not record.lock():
                        record.close()
                        waiting = True
                        problem = f"another guarded Git command holds {name}"
                        continue
                    self.records[cid] = record
                    if _is_paused(info) and record.marked():
                        self.mine[cid] = name  # a dead guard left it paused
                        continue
                    # Read again under the lock: a guard that just ended may
                    # have unpaused it after the listing.
                    waiting = waiting or _is_paused(info)
                    record.mark("")
                    if _is_paused(info):
                        paused_by_others[cid] = name
                    continue
                if _is_paused(info):
                    continue
                paused_by_others.pop(cid, None)
                self.records[cid].mark(json.dumps({"name": name, "keeper": os.getpid()}))
                self.mine[cid] = name
                done = _docker(self.cfg, "pause", cid)
                if done.returncode != 0:
                    problem = f"docker pause {name}: {done.stderr.strip()[-300:]}"
            if not waiting and all(_is_paused(i) for i in infos):
                return {"paused": sorted(self.mine.values()),
                        "already": sorted(paused_by_others.values())}
            if time.monotonic() > deadline:
                raise GuardError(problem or "the Containers do not stay paused")
            time.sleep(0.2 if waiting else 0.02)

    def release(self) -> list:
        """Unpause what this keeper paused; returns the names that stay paused."""
        stuck = []
        for cid, name in self.mine.items():
            for attempt in range(5):
                try:
                    _docker(self.cfg, "unpause", cid)
                    shown = _docker(self.cfg, "inspect", "--type", "container", cid)
                    if shown.returncode != 0 or not _is_paused(json.loads(shown.stdout)[0]):
                        self.records[cid].mark("")
                        break
                except GuardError:
                    pass
                time.sleep(0.3 * attempt)
            else:
                stuck.append(name)
        for record in self.records.values():
            record.close()
        self.records, self.mine = {}, {}
        return stuck


def _keeper_main(cfg: Config, keys: list, commands: int, replies: int) -> None:
    os.setsid()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGPIPE):
        signal.signal(sig, signal.SIG_IGN)
    null = os.open("/dev/null", os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    os.chdir("/")

    def reply(doc: dict) -> None:
        try:
            os.write(replies, json.dumps(doc).encode() + b"\n")
        except OSError:
            pass  # the guard is gone

    holder, child = _Holder(cfg), None
    try:
        reply(holder.pause(keys))
    except EngineDown as exc:
        stuck = holder.release()
        reply({"down": str(exc), "stuck": stuck})
        return
    except Exception as exc:  # noqa: BLE001 - the guard must learn that nothing holds
        stuck = holder.release()
        reply({"error": str(exc) or exc.__class__.__name__, "stuck": stuck})
        return
    buffered = b""
    while b"release\n" not in buffered:
        data = os.read(commands, 4096)
        if not data:  # the guard died; its Git may still run
            if child is not None:
                select.select([child], [], [])
            break
        buffered += data
        match = re.search(rb"child (\d+)\n", buffered)
        if match and child is None:
            try:
                child = os.pidfd_open(int(match.group(1)))
            except OSError:
                pass  # it ended already
    reply({"stuck": holder.release()})


class Keeper:
    """The process that pauses, and unpauses whatever happens to this one."""

    def __init__(self, cfg: Config, keys: list) -> None:
        self.cfg = cfg
        read_cmd, self.commands = os.pipe()
        self.replies, write_reply = os.pipe()
        self.released = False
        self.buffered = b""
        self.pid = os.fork()
        if self.pid == 0:
            code = 1
            try:
                os.close(self.commands)
                os.close(self.replies)
                _keeper_main(cfg, keys, read_cmd, write_reply)
                code = 0
            finally:
                os._exit(code)
        os.close(read_cmd)
        os.close(write_reply)

    def _reply(self) -> Optional[dict]:
        while b"\n" not in self.buffered:
            chunk = os.read(self.replies, 65536)
            if not chunk:
                return None
            self.buffered += chunk
        line, _, self.buffered = self.buffered.partition(b"\n")
        return json.loads(line)

    def wait_paused(self) -> dict:
        doc = self._reply()
        if doc is None:
            raise GuardError("the process that pauses the Containers died")
        if "stuck" in doc:
            self.released = True
            _report_stuck(doc["stuck"])
            raise (EngineDown(doc["down"]) if "down" in doc else GuardError(doc["error"]))
        return doc

    def announce_child(self) -> None:
        """In the forked Git process, before it becomes Git. Fails, so that
        Git does not run, when the keeper was killed."""
        if not self.released:
            signal.signal(signal.SIGPIPE, signal.SIG_IGN)
            os.write(self.commands, b"child %d\n" % os.getpid())
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)

    def release(self) -> None:
        if self.released:
            return
        self.released = True
        doc = None
        try:
            os.write(self.commands, b"release\n")
            doc = self._reply()
            while doc is not None and "stuck" not in doc:
                doc = self._reply()  # the answer to a pause nobody waited for
        except OSError:
            pass
        os.close(self.commands)
        os.waitpid(self.pid, 0)
        if doc is None:
            # The keeper was killed. Its records say what it paused.
            left = orphans(self.cfg)
            for name in left:
                _docker(self.cfg, "unpause", name)
            doc = {"stuck": orphans(self.cfg)}
        _report_stuck(doc["stuck"])


def _report_stuck(names: list) -> None:
    for name in names:
        say(f"WARNING: {name} is still paused. Unpause it: docker unpause {name}")


# --- the question ----------------------------------------------------------------------

def _open_terminal() -> Optional[int]:
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if os.tcgetpgrp(fd) == os.getpgrp():
            return fd
    except OSError:
        pass
    os.close(fd)  # a background job must not stop here with the Containers paused
    return None


def ask(text: str, question: str) -> Optional[bool]:
    """Show ``text`` and ask on the controlling terminal. None: there is none."""
    fd = _open_terminal()
    if fd is None:
        return None
    try:
        termios.tcflush(fd, termios.TCIFLUSH)  # nothing typed earlier answers
        data = (text + "\n" + question).encode("utf-8", "replace")
        while data:
            data = data[os.write(fd, data):]
        answer = b""
        while not answer.endswith(b"\n"):
            chunk = os.read(fd, 1024)
            if not chunk:
                break
            answer += chunk
        return answer.strip().lower() == b"yes"
    finally:
        os.close(fd)


def _confirm_state(cfg: Config, args: list, findings: list, paused: list) -> int:
    """0 when the command may run."""
    shown = "git " + " ".join(gitlayout._printable(a) for a in args)
    listing = "\n".join("  " + line for f in findings for line in f["message"].split("\n"))
    if not all(f["complete"] for f in findings):
        say(f"REFUSED: `{shown}` was not run. This state cannot be shown in full:")
        print(listing, file=sys.stderr)
        _ways_out()
        return 1
    held = ("Paused until you answer: " + ", ".join(paused) if paused
            else "No running Container can write this Project.")
    text = (f"\nboxa: `{shown}` would RUN THESE PROGRAMS on this machine. They come from files "
            f"the Container can write:\n{listing}\n{held}")
    answer = ask(text, "Run them and go on? Type yes, anything else runs nothing: ")
    if answer:
        return 0
    if answer is None:
        say(f"REFUSED: `{shown}` was not run. It would run the programs below, and there is no "
            "terminal to ask on. Run it in a terminal.")
        print(listing, file=sys.stderr)
    else:
        say("Nothing was run.")
    _ways_out()
    return 1


def _ways_out() -> None:
    say("Remove a line: git rebase --edit-todo. Give up: git rebase --abort, "
        "git cherry-pick --abort.")


# --- one guarded command ---------------------------------------------------------------

def _findings(where: str, place: Place, keys: list) -> list:
    root = os.path.realpath(keys[0])
    gitdirs = [(os.path.relpath(place.gitdir, root) if _within(place.gitdir, root)
                else place.gitdir, place.gitdir)]
    if where == "project":
        for key in keys:
            gitdirs += [g for g in gitlayout._rebase_gitdirs(os.path.join(os.path.realpath(key),
                                                                          ".git"))
                        if g[1] != place.gitdir]
    return gitlayout.gitdir_findings(gitdirs)


def _run_git(cfg: Config, args: list, env: dict, keeper: Keeper) -> int:
    def before_exec() -> None:
        keeper.announce_child()
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)

    def forward(signum, _frame):
        child.send_signal(signum)

    # Blocked until the handlers fit a running Git: an exception here would
    # unpause while Git runs.
    signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
    try:
        child = subprocess.Popen([cfg.real_git, *args], env=env, preexec_fn=before_exec)
        # The terminal sends an interrupt to Git as well, and Git decides.
        for sig in (signal.SIGINT, signal.SIGQUIT):
            signal.signal(sig, lambda *_: None)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, forward)
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)
    code = child.wait()
    return code if code >= 0 else 128 - code


def _guarded(cfg: Config, args: list, env: dict, kind: str, where: str, place: Place,
             keys: list) -> int:
    def interrupt(signum, _frame):
        raise Interrupted(signum)

    for sig in _SIGNALS:
        signal.signal(sig, interrupt)
    keeper = None
    code = 1
    try:
        # Blocked, so that no signal falls between the fork and the assignment.
        signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
        try:
            keeper = Keeper(cfg, keys)
        finally:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)
        try:
            held = keeper.wait_paused()
        except EngineDown as exc:
            text = (f"\nboxa: no Container could be paused, because Docker does not answer: {exc}\n"
                    "A Container that still runs could change the rebase state while Git runs.")
            answer = ask(text, "Go on without the pause? Type yes, anything else runs nothing: ")
            if not answer:
                say(f"REFUSED: nothing was run, Docker does not answer ({exc})."
                    + (" There is no terminal to ask on." if answer is None else ""))
                return 1
            held = {"paused": [], "already": []}
        names = sorted(held["paused"] + held["already"])
        if held["paused"]:
            say("paused while Git runs: " + ", ".join(held["paused"]))
        # Only now nothing can change any more: look again.
        again = locate(cfg, args, env)
        if again != place:
            raise GuardError("the repository changed while the Containers were being paused; "
                             "run the command again")
        if kind == CONTINUE:
            found = _findings(where, place, keys)
            if found:
                code = _confirm_state(cfg, args, found, names)
                if code:
                    return code
        code = _run_git(cfg, args, env, keeper)
        return code
    except Interrupted as exc:
        say("interrupted; nothing was run.")
        return 128 + exc.signum
    except subprocess.SubprocessError:
        say("REFUSED: nothing was run: the process that pauses the Containers was killed.")
        return 1
    except (GuardError, gitlayout.LayoutError, fsops.FsError, OSError) as exc:
        say(f"REFUSED: nothing was run: {exc}")
        return 1
    finally:
        for sig in _SIGNALS:
            signal.signal(sig, lambda *_: None)
        if keeper is not None:
            keeper.release()


def main(lib: str, ctype_was_set: str, args: list) -> int:
    env = dict(os.environ)
    if not ctype_was_set:
        env.pop("LC_CTYPE", None)  # Python sets it itself in a C locale
    try:
        cfg = read_config(os.path.join(lib, "config"))
    except (GuardError, OSError, ValueError) as exc:
        say(f"the Git guard's configuration is unusable ({exc}), so nothing was run. "
            "Repair it: boxa review git-guard install")
        return 1
    # From here on this process trusts no variable of the caller; `env` keeps
    # them for Git.
    os.environ.clear()
    os.environ.update({"PATH": os.path.dirname(cfg.real_git) + ":/usr/bin:/bin",
                       "HOME": cfg.home, "LC_ALL": "C.UTF-8", "TMPDIR": "/tmp"})

    def real() -> int:
        sys.stdout.flush()
        sys.stderr.flush()
        os.execve(cfg.real_git, ["git", *args], env)
        return 127

    try:
        kind, where = classify(args, lambda: query_settings(cfg, args, env))
        if kind == PASS:
            return real()
        place = locate(cfg, args, env)
        keys = protected_keys(load_keys(cfg), place)
        if not keys:
            return real()
        if place.gitdir is None:
            print(place.error, file=sys.stderr)
            return 128
    except (GuardError, OSError) as exc:
        say(f"REFUSED: nothing was run: {exc}")
        return 1
    return _guarded(cfg, args, env, kind, where, place, keys)
