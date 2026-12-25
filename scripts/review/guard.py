"""The slow path of the host's Git guard (ADR 0040, issues 17 and 18).

``scripts/git-guard.sh``, installed by root as ``/usr/local/bin/git``, hands
over (``exec``) only commands that may run a program from rebase or
cherry-pick state in a protected Project. Installed copies of this file and
of the modules it imports live in a root-owned directory; Python runs with
``-I -S`` so nothing else is importable.

  1. :func:`classify` resolves global options and aliases as Git does and
     returns ``continue`` (``--continue`` or ``--skip``), ``hold`` (a command
     during which Git may read the to-do again, see docs/protected-git.md,
     "A rebase that is still running") or ``pass``. A ``git rebase`` that
     starts one passes only in a form that was measured to ignore a later
     write (:func:`_plain_rebase`).
  2. :func:`locate` asks Git which repository the command would use;
     :func:`protected_keys` maps it to Projects of the host policy.
  3. A :class:`Keeper` pauses every Container that can write the Project,
     **before** the state is read. For ``continue`` the state is then read,
     shown and confirmed on the terminal. Git runs, and the Containers stay
     paused until it ends.
  4. Without a terminal the state is written into a request
     (:mod:`review.approval`), the Containers are released, and this process
     waits. Until there is an outcome it speaks on standard output
     (:func:`tell_early`). The owner decides in the browser or with
     ``boxa review``. After Agree the Containers are paused again and the
     state is read again. Git runs only when its fingerprint is the one that
     was shown.

The keeper is a separate process in its own session. Only it pauses and
unpauses. It holds one end of a pipe, so it also unpauses when this process
is killed: after the Git it started, if any, has ended. What it paused is
recorded below the state directory before it pauses, so that the next guarded
command (or ``boxa doctor``) finds a Container that stayed paused because
both processes were killed at once.

Everything that decides uses the values root recorded at installation (real
Git, Docker CLI and endpoint, home, policy path), not the caller's
environment. The caller's environment goes to Git only. The one exception
decides nothing: a review server started here gets the caller's desktop
variables, so that its notification finds the desktop.
"""

from __future__ import annotations

import difflib
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import termios
import time
from dataclasses import dataclass, replace
from typing import Optional

from . import approval, fsops, gitlayout
from .paths import default_paths, is_within
from .policy import MAX_POLICY_BYTES, PolicyError, parse_policy

__all__ = ["Config", "GuardError", "classify", "containers_of", "load_keys", "locate", "main",
           "orphans", "protected_keys", "read_config"]

PASS, HOLD, CONTINUE = "pass", "hold", "continue"
CONFIG_KEYS = ("real_git", "policy", "home", "uid", "docker", "docker_host", "docker_context",
               "docker_config", "state_dir", "projects", "inbox", "review_state", "scripts",
               "wait")
SYSTEM_PYTHON = "/usr/bin/python3"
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
    projects: str  # Boxa's registry of Projects, as the installing shell had it
    inbox: str
    review_state: str = ""  # the review server's state, with its launch tickets
    scripts: str = ""       # the Boxa checkout's scripts, to start that server
    wait: float = approval.DEFAULT_LIMIT  # seconds a request waits
    python: str = SYSTEM_PYTHON  # runs the guard: the system's, or a copy only root can write


def read_config(path: str) -> Config:
    with open(path, encoding="utf-8", errors="surrogateescape") as fh:
        return parse_config(fh.read(), path)


def parse_config(text: str, path: str) -> Config:
    values = {}
    for line in text.split("\n"):
        key, sep, value = line.partition("=")
        if sep:
            values[key] = value
    missing = [k for k in CONFIG_KEYS if k not in values]
    if missing:
        raise GuardError(f"{path} lacks {', '.join(missing)}")
    convert = {"uid": int, "wait": float}
    return Config(python=values.get("python", SYSTEM_PYTHON),  # not in a configuration of old
                  **{k: convert.get(k, str)(values[k]) for k in CONFIG_KEYS})


def tell(text: str) -> None:
    try:
        print(text, file=sys.stderr, flush=True)
    except OSError:  # the caller is gone; the exit must not fail over this line
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def say(text: str) -> None:
    tell(f"boxa: {text}")


def tell_early(text: str) -> None:
    """On standard output, for a command without a terminal that has no outcome
    yet. An editor shows one line of standard error when Git fails, so that
    stream has to begin with what happened, and it cannot be taken back."""
    if sys.stdout is None:
        return  # the caller closed it; the number may be another file by now
    data = f"{text}\n".encode("utf-8", "backslashreplace")
    try:
        while data:
            data = data[os.write(1, data):]
    except OSError:
        pass  # the caller is gone, or wants no output


def say_early(text: str) -> None:
    tell_early(f"boxa: {text}")


# --- what the command line asks for ----------------------------------------------------

_TWO_WORDS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
              "--attr-source", "--super-prefix")
_ONE_WORD = frozenset((
    "-p", "-P", "--paginate", "--no-pager", "--no-replace-objects", "--no-lazy-fetch",
    "--no-optional-locks", "--no-advice", "--bare", "--literal-pathspecs",
    "--no-literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs"))
_GUARDED = ("rebase", "cherry-pick", "pull")
_WORD_RE = re.compile(r"[A-Za-z0-9_-]+")
# `git pull` options whose value may be the next word; `--no-rebase` there is
# that value. Git accepts long options shortened.
_PULL_VALUES = ("--strategy", "--strategy-option", "--upload-pack", "--depth", "--deepen",
                "--shallow-since", "--shallow-exclude", "--refmap", "--server-option",
                "--negotiation-tip", "--cleanup")
_INTERACTIVE = ("i", "interactive")
# In the text of a shell command the order is not known, so any mention counts.
_PULL_MENTION_RE = re.compile(r"""--reb[a-z]*=["']?i|(?<!\S)["']?-[a-zA-Z0-9]*r["']?i""")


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


def _pull_option(args: list) -> Optional[str]:
    """The value of the last rebase option of ``git pull``, which overrides
    every setting: ``false`` for ``--no-rebase``; None without such an option."""
    value, i = None, 0
    while i < len(args) and args[i] != "--":
        arg = args[i]
        i += 1
        name, sep, given = arg.partition("=")
        if arg.startswith("--"):
            if len(name) >= 5 and "--rebase".startswith(name):
                value = given if sep else "true"
            elif len(name) >= 8 and "--no-rebase".startswith(name):
                value = "false"
            elif not sep and len(name) > 3 and any(o.startswith(name) for o in _PULL_VALUES):
                i += 1
        elif arg.startswith("-"):
            for at, letter in enumerate(arg[1:], 2):
                if letter == "r":
                    value = arg[at:] or "true"
                elif letter in "sXo" and at == len(arg):
                    i += 1
                if letter in "rsXojS":
                    break  # the rest of the word is its value
    return value


def _pull_setting(settings: list) -> bool:
    """May the configuration ask for an interactive rebase? A branch's own
    setting counts for every branch: the Container can change HEAD."""
    last = {key: value.strip().lower() for key, value in settings
            if key == "pull.rebase" or (key.startswith("branch.") and key.endswith(".rebase"))}
    return any(value in _INTERACTIVE for value in last.values())


# Settings of a plain rebase that were measured to change nothing. Any other
# `rebase.*` setting, or value, may make Git open an editor or run a command
# during the rebase, so the Containers are paused then.
_OFF = ("false", "no", "off", "0")
_PLAIN_SETTINGS = {"rebase.autosquash": _OFF, "rebase.updaterefs": _OFF,
                   "rebase.rebasemerges": _OFF, "rebase.stat": _OFF, "rebase.backend": ("merge",),
                   "rebase.autostash": _OFF + ("true", "yes", "on", "1")}


def _plain_rebase(args: list, settings: list) -> bool:
    """A starting rebase of a form that ``tests/running-rebase.sh`` measured
    as ``ignored``: nothing written while it runs, or before it starts, is
    run by it. Options are compared as written, so a shortened one, a new one
    or a combination of letters is not plain."""
    names, i = 0, 0
    while i < len(args):
        if args[i] == "--onto":
            i += 1
            if i == len(args):
                return False
        elif args[i].startswith("-") or not args[i]:
            if args[i] not in ("--autostash", "--no-autostash") \
                    and not args[i].startswith("--onto="):
                return False
        else:
            names += 1
        i += 1
    for key, value in settings:
        # The Container can change HEAD, and with it which file is included.
        if key.startswith("includeif.onbranch:") or key.startswith("rebase.") \
                and value.strip().lower() not in _PLAIN_SETTINGS.get(key, ()):
            return False
    return names <= 2


def _command_kind(cmd: str, args: list, settings) -> str:
    if cmd == "cherry-pick":
        return CONTINUE if _resumes(args) else PASS
    if cmd == "rebase":
        if _resumes(args):
            return CONTINUE
        ends = ("--abort", "--quit", "--edit-todo", "--show-current-patch", "-h", "--help")
        if any(a in ends for a in args):
            return PASS
        return PASS if _plain_rebase(args, settings()) else HOLD
    # pull: only an interactive rebase reads the to-do again.
    option = _pull_option(args)
    interactive = _pull_setting(settings()) if option is None else option in _INTERACTIVE
    return HOLD if interactive else PASS


def _alias(settings: list, name: str) -> Optional[str]:
    """The alias text for ``name`` (Git compares names without case)."""
    found = None
    for key, value in settings:
        if key.lower() in (f"alias.{name.lower()}", f"alias.{name.lower()}.command"):
            found = value
    return found


def classify(args: list, settings) -> tuple:
    """``(kind, where, command)`` of a command line. ``command`` is the Git
    command it ends in, "" for a shell command. ``where`` is ``repo`` when only
    the repository Git would use counts, ``any`` when a shell command (an
    alias or ``submodule foreach``) may change to any other one: into another
    protected Project too, so every one of them counts.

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
                return CONTINUE, "any", ""
            if word == "pull" and (_PULL_MENTION_RE.search(text) or _pull_setting(config())):
                return CONTINUE, "any", ""
            if word.lower() not in seen and _alias(config(), word) is not None:
                if expand(word, [], seen)[0] != PASS:
                    return CONTINUE, "any", ""
        return PASS, "repo", ""

    def expand(cmd: str, rest: list, seen: frozenset) -> tuple:
        if cmd in _GUARDED:
            return _command_kind(cmd, rest, config), "repo", cmd
        if cmd == "submodule":
            return shell(" ".join(rest), seen) if "foreach" in rest else (PASS, "repo", "")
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
            return PASS, "repo", ""
        if cmd.lower() in seen:
            return PASS, "repo", ""  # Git refuses an alias loop
        seen = seen | {cmd.lower()}
        if value.lstrip().startswith("!"):
            return shell(" ".join([value] + rest), seen)
        try:
            words = shlex.split(value)
        except ValueError:
            return PASS, "repo", ""  # Git refuses it as well
        return command(words + rest, seen)

    def command(words: list, seen: frozenset) -> tuple:
        _, cmd, rest, understood = split_globals(words)
        if not understood:
            return shell(" ".join(rest), seen)
        return expand(cmd, rest, seen) if cmd is not None else (PASS, "repo", "")

    return command(args, frozenset())


def query_settings(cfg: Config, args: list, env: dict) -> list:
    """The aliases and settings :func:`classify` needs, as Git reads them for
    this command line. ``git config`` runs no program."""
    prefix = split_globals(args)[0]
    proc = subprocess.run(
        [cfg.real_git, *prefix, "config", "--null", "--get-regexp",
         r"^(alias\.|help\.autocorrect$|pull\.rebase$|branch\..*\.rebase$|rebase\."
         r"|includeif\.onbranch:)"],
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
    index: str = ""  # GIT_INDEX_FILE of the caller counts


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
         "--git-common-dir", "--git-path", "index"], env=env, stdin=subprocess.DEVNULL, capture_output=True)
    lines = proc.stdout.decode("utf-8", "surrogateescape").split("\n")
    if proc.returncode != 0 or len(lines) != 4:
        return Place(cwd, None, None,
                     proc.stderr.decode("utf-8", "replace").strip() or "unexpected path")
    return Place(cwd, os.path.realpath(lines[0]), os.path.realpath(lines[1]), index=lines[2])


# Host directories below $HOME that docker-run.sh mounts writable into every
# Container (`-v` without `:ro`); a test compares this with the script.
WRITABLE_HOME_MOUNTS = (".claude", ".codex", ".clipboard-images", ".config/boxa/ssh-agents")
WRITABLE_MOUNTS = ("/var/log/boxa/allow-for",)


def known_roots(home: str, policy: str, inbox_root: str, projects_file: str) -> list:
    """Host paths a Container can write, as far as files tell: the launcher's
    own mounts and every Project of Boxa or of the policy."""
    roots = [os.path.join(home, d) for d in WRITABLE_HOME_MOUNTS]
    roots += list(WRITABLE_MOUNTS) + [inbox_root]
    for path, pick in ((projects_file, lambda d: list(d["projects"])),
                       (policy, lambda d: [p["key"] for p in d["projects"]])):
        try:
            with open(path, encoding="utf-8") as fh:
                roots += [p for p in pick(json.load(fh)) if isinstance(p, str)]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return sorted({r for r in roots if r and r != "/"})


def _hops(path: str) -> list:
    """Every name that opening ``path`` goes through, links included."""
    rest = [p for p in path.split("/") if p]
    seen, at, links = [], "", 0
    while rest:
        part = rest.pop(0)
        if part in (".", ".."):
            at = os.path.dirname(at).rstrip("/") if part == ".." else at
            continue
        here = f"{at}/{part}"
        seen.append(here)
        try:
            target = os.readlink(here) if links < 40 else ""
        except OSError:
            target = ""
        if target:
            links += 1
            rest = [p for p in target.split("/") if p] + rest
            at = "" if target.startswith("/") else at
        else:
            at = here
    return seen


def reachable(path: str, roots: list) -> str:
    """The Container-writable root through which ``path`` leads; "" when none."""
    hops = _hops(path)
    for root in roots:
        if any(_within(hop, r) for hop in hops for r in (root, os.path.realpath(root))):
            return root
    return ""


def docker_inputs(cfg: Config) -> list:
    """What decides which engine the guard asks: Docker's configuration
    directory with its contexts, and the socket the engine answers on."""
    base = cfg.docker_config or os.path.join(cfg.home, ".docker")
    contexts = os.path.join(base, "contexts")
    paths = [base]
    try:
        paths += [os.path.join(base, n) for n in os.listdir(base)]
    except OSError:
        pass
    for top, dirs, names in os.walk(contexts):
        paths += [os.path.join(top, n) for n in dirs + names]
    endpoint = cfg.docker_host
    try:  # the CLI's own order: DOCKER_HOST, DOCKER_CONTEXT, `docker context use`
        name = cfg.docker_context
        if not endpoint and not name:
            with open(os.path.join(base, "config.json"), encoding="utf-8") as fh:
                name = json.load(fh).get("currentContext") or ""
        if not endpoint and name:
            meta = os.path.join(contexts, "meta", hashlib.sha256(name.encode()).hexdigest(),
                                "meta.json")
            with open(meta, encoding="utf-8") as fh:
                endpoint = json.load(fh)["Endpoints"]["docker"]["Host"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # without a usable context Docker itself fails, and nothing runs unasked
    found = [("Docker's configuration", p) for p in paths]
    if isinstance(endpoint, str) and endpoint.startswith("unix://"):
        found.append(("the Docker socket", endpoint[len("unix://"):]))
    return found


def check_inputs(cfg: Config) -> None:
    """Refuse when a Container can write what the guard decides by. The
    installation checks the same; a Project may have been added since."""
    roots = known_roots(cfg.home, cfg.policy, cfg.inbox, cfg.projects)
    for what, path in [("the review policy", cfg.policy), *docker_inputs(cfg)]:
        root = reachable(path, roots)
        if root:
            raise GuardError(f"{what} {path} lies in {root}, which a Container can write, so it "
                             "cannot decide what is paused")


def decision_paths(cfg: Config) -> list:
    """Who can write here can file, change or decide a request."""
    return [("the guard's state directory", cfg.state_dir),
            ("the review state directory", cfg.review_state)]


def check_channel(cfg: Config, engine: bool) -> None:
    """Refuse to ask through files that a Container can write: by the known
    mounts and, while the engine answers, by those that exist now."""
    roots = known_roots(cfg.home, cfg.policy, cfg.inbox, cfg.projects)
    if engine:
        roots += [src for info in running_containers(cfg) for src, _ in _writable_binds(info)
                  if src.startswith("/")]
    for what, path in decision_paths(cfg):
        root = reachable(path, roots)
        if root:
            raise GuardError(f"{what} {path} lies in {root}, which a Container can write, so no "
                             "decision can come through it. Run the command in a terminal")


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
    nobody paused it; the lock is held as long as a guard relies on it. The
    record of a Project (:class:`_Claim`) is a lock and stays empty."""

    def __init__(self, cfg: Config, cid: str) -> None:
        self.path = os.path.join(cfg.state_dir, cid)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        if os.geteuid() == 0:
            os.fchown(self.fd, cfg.uid, -1)

    def lock(self, shared: bool = False) -> bool:
        try:
            fcntl.flock(self.fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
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


class _Claim:
    """Who works with the rebase state of the Projects now. Guarded Git
    commands share it. A decision on the DANGER page (:mod:`review.danger`)
    holds it ``alone``, because it changes the files such a command compared a
    moment ago. It works without Docker and without a running Container, and
    the kernel ends it with the process."""

    def __init__(self, cfg: Config, keys: list, alone: bool) -> None:
        _state_dir(cfg)
        self.records: list = []
        deadline = time.monotonic() + LOCK_WAIT
        for key in sorted({os.path.realpath(k) for k in keys}):
            name = "project-" + hashlib.sha256(os.fsencode(key)).hexdigest()[:32]
            self.records.append(_Record(cfg, name))
            while not self.records[-1].lock(shared=not alone):
                if time.monotonic() > deadline:
                    self.close()
                    raise GuardError(f"another guarded Git command or decision works in {key}")
                time.sleep(0.05)

    def close(self) -> None:
        while self.records:
            self.records.pop().close()


def orphans(cfg: Config, release: bool = False) -> list:
    """Names of Containers a dead guard left paused (for ``boxa doctor``).
    ``release`` unpauses them, and only those that resist are named."""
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
                if release and _docker(cfg, "unpause", cid).returncode == 0:
                    record.mark("")
                else:
                    left.append(_name(info[0]))
            elif time.time() - os.fstat(record.fd).st_mtime > 2 * DOCKER_TIMEOUT:
                # Unpaused by hand: a later pause by someone is not the guard's.
                record.mark("")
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
                # Recorded first: a kill right after the pause must leave a
                # record for the next guard.
                self.records[cid].mark(json.dumps({"name": name, "keeper": os.getpid()}))
                self.mine[cid] = name
                done = _docker(self.cfg, "pause", cid)
                if done.returncode != 0:
                    problem = f"docker pause {name}: {done.stderr.strip()[-300:]}"
                    if "Error response from daemon" in done.stderr:
                        # The engine refused, so this pause did nothing. When
                        # the Container is paused now, someone else did it.
                        # After any other error it may be ours and stays so.
                        del self.mine[cid]
                        self.records[cid].mark("")
                        paused_by_others[cid] = name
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


def _started(pid: int) -> Optional[int]:
    """When this process started (clock ticks since boot), or None when it has
    ended. A process number is used again, the pair is not."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as fh:
            fields = fh.read().rpartition(b")")[2].split()  # the name can hold anything
    except (FileNotFoundError, ProcessLookupError):
        return None
    return None if fields[0] in (b"Z", b"X") else int(fields[19])


def _wait_until_ended(pid: int, started: int) -> None:
    """For a process that is no child of this one."""
    while True:
        try:
            if _started(pid) != started:
                return
        except OSError:
            pass  # not known, so it may still run
        time.sleep(0.1)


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
                _wait_until_ended(*child)
            break
        buffered += data
        match = re.search(rb"child (\d+) (\d+)\n", buffered)
        if match:
            child = int(match.group(1)), int(match.group(2))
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

    def wait_paused(self, out=say) -> dict:
        doc = self._reply()
        if doc is None:
            raise GuardError("the process that pauses the Containers died")
        if "stuck" in doc:
            self.released = True
            _report_stuck(doc["stuck"], out)
            raise (EngineDown(doc["down"]) if "down" in doc else GuardError(doc["error"]))
        return doc

    def announce_child(self) -> None:
        """In the forked Git process, before it becomes Git. Fails, so that
        Git does not run, when the keeper was killed."""
        if not self.released:
            signal.signal(signal.SIGPIPE, signal.SIG_IGN)
            os.write(self.commands, b"child %d %d\n" % (os.getpid(), _started(os.getpid())))
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)

    def release(self, out=say) -> None:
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
        _report_stuck(doc["stuck"], out)


def _report_stuck(names: list, out=say) -> None:
    for name in names:
        out(f"WARNING: {name} is still paused. Unpause it: docker unpause {name}")


# --- the question ----------------------------------------------------------------------

def _open_terminal() -> Optional[int]:
    # An editor started from a shell keeps that shell's terminal, where nobody
    # would look for its question. Its Git has no terminal of its own.
    if not any(map(os.isatty, (0, 1, 2))):
        return None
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


def has_terminal() -> bool:
    fd = _open_terminal()
    if fd is not None:
        os.close(fd)
    return fd is not None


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


def _confirm_state(cfg: Config, args: list, findings: list, paused: list, where: str) -> int:
    """0 when the command may run."""
    shown = "git " + " ".join(gitlayout._printable(a) for a in args)
    listing = "\n".join("  " + line for f in findings for line in f["message"].split("\n"))
    if not all(f["complete"] for f in findings):
        say(f"REFUSED: `{shown}` was not run. This state cannot be shown in full:")
        tell(listing)
        _ways_out()
        return 1
    held = ("Paused until you answer: " + ", ".join(paused) if paused
            else "No running Container can write "
            + ("this Project." if where == "repo" else "a protected Project."))
    text = (f"\nboxa: `{shown}` would RUN THESE PROGRAMS on this machine. They come from files "
            f"the Container can write:\n{listing}\n{held}")
    answer = ask(text, "Run them and go on? Type yes, anything else runs nothing: ")
    if answer:
        return 0
    if answer is None:
        say(f"REFUSED: `{shown}` was not run. It would run the programs below, and there is no "
            "terminal to ask on. Run it in a terminal.")
        tell(listing)
    else:
        say("Nothing was run.")
    _ways_out()
    return 1


def _ways_out() -> None:
    say("Remove a line: git rebase --edit-todo. Give up: git rebase --abort, "
        "git cherry-pick --abort.")


# --- one guarded command ---------------------------------------------------------------

class Caller:
    """The program that started this Git. When it is gone, nobody waits for
    the answer and nothing may run any more."""

    def __init__(self) -> None:
        self.parent = os.getppid()
        self.streams = []
        for fd in (1, 2):
            try:
                mode = os.fstat(fd).st_mode
            except OSError:
                continue
            if stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):
                self.streams.append(fd)

    def gone(self) -> bool:
        if os.getppid() != self.parent:
            return True
        poll = select.poll()
        for fd in self.streams:
            poll.register(fd, 0)  # only "the other end is closed"
        return bool(poll.poll(0))


@dataclass(frozen=True)
class Job:
    """One guarded command line and what is known about it."""
    cfg: Config
    args: list
    env: dict
    kind: str
    where: str
    command: str  # "rebase" or "cherry-pick"; "" for a shell command
    place: Place
    keys: list
    caller: Caller

    @property
    def shown(self) -> str:
        return "git " + " ".join(gitlayout._printable(a) for a in self.args)

    def gitdirs(self) -> list:
        """``(shown name, path)`` of every gitdir whose state may be used."""
        place = self.place
        home = [os.path.realpath(k) for k in protected_keys(self.keys, place)]
        root = next((r for r in home if _within(place.gitdir, r)), "")
        found = [(os.path.relpath(place.gitdir, root) if root else place.gitdir, place.gitdir)]
        if self.where == "any":
            for key in map(os.path.realpath, self.keys):
                found += [(name if key in home else os.path.join(key, name), path)
                          for name, path in gitlayout._rebase_gitdirs(os.path.join(key, ".git"))
                          if path != place.gitdir]
        return found


# What Git reads from a gitdir on `--continue`, `--skip` and `--abort` besides
# the index, HEAD and the refs a rebase keeps for itself.
STATE_DIRS = ("rebase-merge", "rebase-apply", "sequencer")
STATE_FILES = ("HEAD", "MERGE_HEAD", "MERGE_MSG", "MERGE_MODE", "MERGE_RR", "MERGE_AUTOSTASH",
               "SQUASH_MSG", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD", "AUTO_MERGE")
_STATE_ENTRIES = 20000
_STATE_BYTES = 256 * 1024 * 1024
_COMMITS_SHOWN = 100
_COMMITS_BYTES = 256 * 1024
MAX_CHANGES = 5  # new requests of one command in a row, each soon after the last
RESTED = 60.0    # seconds after which a change does not count as "again"


# These calls run before anyone agreed. The configuration of the Shared checkout
# is protected, but a repository nested in the Project has one of its own that
# the Container can write.
_QUERY = ("--no-pager", "-c", "core.fsmonitor=false")


def _query(cfg: Config, gitdir: str, *args: str, index: str = "") -> tuple:
    """``(exit code, output)`` of a Git that only reads, without the caller's
    environment and outside every work tree."""
    env = dict(_query_env(cfg), **({"GIT_INDEX_FILE": index} if index else {}))
    try:
        proc = subprocess.run([cfg.real_git, *_QUERY, "--git-dir", gitdir, *args], cwd="/",
                              stdin=subprocess.DEVNULL, env=env, capture_output=True,
                              timeout=60)
    except subprocess.TimeoutExpired:
        raise GuardError(f"git {args[0]} did not end") from None
    return proc.returncode, proc.stdout


def _query_env(cfg: Config) -> dict:
    return {"PATH": "/usr/bin:/bin", "HOME": cfg.home, "LC_ALL": "C.UTF-8",
            "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none"}


def _tree(dfd: int, shown: str, rows: list, room: list, depth: int = 0) -> None:
    """A row for everything below an open directory, by content."""
    for name in sorted(os.listdir(dfd)):
        path = f"{shown}/{name}"
        mode = os.stat(name, dir_fd=dfd, follow_symlinks=False).st_mode
        room[0] -= 1
        if stat.S_ISDIR(mode) and depth < 8 and room[0] > 0:
            rows.append([path, "directory"])
            sub = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                          dir_fd=dfd)
            try:
                _tree(sub, path, rows, room, depth + 1)
            finally:
                os.close(sub)
        elif stat.S_ISREG(mode) and room[0] > 0:
            data = fsops.read_regular_at(dfd, name, room[1])
            if data is None:
                raise GuardError(f"{gitlayout._printable(path)} went away while it was read")
            room[1] -= len(data)
            rows.append([path, hashlib.sha256(data).hexdigest()])
        else:
            raise GuardError(f"the state has something Git does not write or too much of it: "
                             f"{gitlayout._printable(path)}")


# `ls-files --stage` lists a file that is only announced (`git add -N`) like a
# staged empty one; `--debug` has the flag, among time stamps that do not count.
_FLAGS_RE = re.compile(rb"\tflags: ([0-9a-f]+)$", re.M)
_INTENT_TO_ADD = 1 << 29


def fingerprint(cfg: Config, gitdirs: list, place: Optional[Place] = None) -> str:
    """One value for all state Git reads when it goes on with a rebase or
    cherry-pick: every file below the three state directories, the files of
    :data:`STATE_FILES`, the staged content, the commit of HEAD and
    ``refs/rewritten``. The index counts by content, because ``git status``
    rewrites its time stamps. ``place`` names the index the command uses."""
    rows: list = []
    room = [_STATE_ENTRIES, _STATE_BYTES]
    for shown, gitdir in gitdirs:
        rows.append([shown, os.path.isdir(gitdir)])
        if not rows[-1][1]:
            continue  # a Project of the policy that is not there
        for name in STATE_FILES:
            data = fsops.read_regular(os.path.join(gitdir, name), 16 * 1024 * 1024)
            rows.append([f"{shown}/{name}", hashlib.sha256(data).hexdigest()
                         if data is not None else None])
        for name in STATE_DIRS:
            path = os.path.join(gitdir, name)
            rows.append([f"{shown}/{name}", os.path.lexists(path)])
            if rows[-1][1]:
                dfd = fsops.open_dir_nofollow(path)
                try:
                    _tree(dfd, f"{shown}/{name}", rows, room)
                finally:
                    os.close(dfd)
        index = place.index if place is not None and gitdir == place.gitdir else ""
        for what, *query in (("staged", "ls-files", "--stage", "-v", "-z"),
                             ("announced", "ls-files", "--debug", "-z"),
                             ("commit", "rev-parse", "--verify", "--quiet", "HEAD^{commit}"),
                             ("refs", "for-each-ref", "--format=%(refname) %(objectname)",
                              "refs/rewritten")):
            code, out = _query(cfg, gitdir, *query, index=index)
            if code != 0 and what != "commit":
                raise GuardError(f"git {query[0]} failed in {shown}")
            if what == "announced":
                out = b"".join(b"1" if int(f, 16) & _INTENT_TO_ADD else b"0"
                               for f in _FLAGS_RE.findall(out))
            rows.append([f"{shown} {what}", hashlib.sha256(out).hexdigest()])
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _in_progress(job: Job) -> bool:
    names = {"rebase": STATE_DIRS[:2], "cherry-pick": ("sequencer", "CHERRY_PICK_HEAD")}
    wanted = names.get(job.command, STATE_DIRS + ("CHERRY_PICK_HEAD",))
    return any(os.path.lexists(os.path.join(path, name))
               for _, path in job.gitdirs() for name in wanted)


_STARTS = {"rebase": ("rebase-merge/onto", "rebase-apply/onto"), "cherry-pick": ("sequencer/head",)}


def _commits(cfg: Config, gitdir: str, op: str = "") -> tuple:
    """``(text, remark)``: the commits the operation made so far, with their
    changes. The start is what the state says, so it is only a help. Without
    ``op`` it is the operation that is found first."""
    for name in _STARTS.get(op) or _STARTS["rebase"] + _STARTS["cherry-pick"]:
        data = fsops.read_regular(os.path.join(gitdir, name), 200)
        if data is not None:
            break
    if data is None:
        return "", ""
    start = data.decode("ascii", "replace").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", start):
        return "", f"The commits cannot be listed: {name} names no commit."
    code, count = _query(cfg, gitdir, "rev-list", "--count", f"{start}..HEAD", "--")
    if code != 0:
        return "", "The commits cannot be listed: Git does not know the commit the state names."
    remark = ""
    if int(count) > _COMMITS_SHOWN:
        remark = f"Only the last {_COMMITS_SHOWN} of {int(count)} commits are listed."
    # Read up to the limit only: the changes can be of any size.
    with subprocess.Popen(
            [cfg.real_git, *_QUERY, "--git-dir", gitdir, "log", "--no-color", "--no-ext-diff",
             "--no-textconv", "--no-show-signature", "--no-notes", "--no-decorate",
             "--submodule=short", "--format=medium", "--stat", "--patch", "--reverse",
             f"--max-count={_COMMITS_SHOWN}", f"{start}..HEAD", "--"], cwd="/",
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=_query_env(cfg)) as proc:
        out = proc.stdout.read(_COMMITS_BYTES + 1)
        if len(out) > _COMMITS_BYTES:
            proc.kill()
            out, remark = out[:_COMMITS_BYTES], "The list is cut at the end because it is long."
    return out.decode("utf-8", "replace"), remark


def snapshot(cfg: Config, gitdirs: list, place: Place, op: str = "") -> dict:
    """What would run, and the fingerprint of exactly this state. Without a
    pause a Container may write in between, so the value is taken twice."""
    for _ in range(5):
        before = fingerprint(cfg, gitdirs, place)
        findings = gitlayout.gitdir_findings(gitdirs)
        commits, remark = _commits(cfg, place.gitdir, op)
        if fingerprint(cfg, gitdirs, place) == before:
            return {"fingerprint": before, "findings": findings, "commits": commits,
                    "remark": remark}
    raise GuardError("the state changes while it is read")


# --- a request instead of a question --------------------------------------------------------

_ENSURE_SERVER = ("import sys; sys.path.insert(0, sys.argv[1]); from review.launch import main; "
                  "sys.exit(main(['ensure-server', '--for-request']))")
# Where a notification can be shown. They choose the desktop and nothing else.
_DESKTOP = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS", "WSL_INTEROP")
LOOK_EVERY = 1.0
CALM_AFTER = 600.0  # a wait can last for days: from then on it looks less often
CALM_LOOK = 15.0
SERVER_EVERY = 300.0


class ServerStart:
    """Starts the review server like the launcher, next to the waiting. The
    request can be decided in a terminal without it."""

    def __init__(self, cfg: Config, env: dict) -> None:
        self.cfg, self.env, self.proc, self.said = cfg, env, None, False
        self.start()

    def start(self) -> None:
        cfg, env = self.cfg, self.env
        self.next_at = time.monotonic() + SERVER_EVERY
        if self.proc is not None:
            return
        root = reachable(cfg.scripts, known_roots(cfg.home, cfg.policy, cfg.inbox, cfg.projects))
        if root:
            self.failed(f"its code {cfg.scripts} lies in {root}, which a Container can write")
            return
        server_env = {k: env[k] for k in _DESKTOP if k in env}
        server_env.update(docker_env(cfg), BOXA_REVIEW_POLICY=cfg.policy,
                          BOXA_REVIEW_STATE_DIR=cfg.review_state, BOXA_REVIEW_INBOX_DIR=cfg.inbox,
                          PATH=os.path.dirname(cfg.docker) + ":/usr/local/bin:/usr/bin:/bin")
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", "-S", "-B", "-c", _ENSURE_SERVER, cfg.scripts],
                env=server_env, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, start_new_session=True)
        except OSError as exc:
            self.failed(str(exc))

    def failed(self, why: str) -> None:
        if self.said:
            return
        self.said = True
        say_early(f"there is no page and no notification, because the review server cannot be "
                  f"started: {why}. Decide in a terminal.")

    def look(self) -> None:
        if self.proc is not None and self.proc.poll() is not None:
            text = self.proc.stderr.read().decode("utf-8", "replace")
            if self.proc.returncode != 0:
                rows = [row for row in text.split("\n") if row.strip()]
                self.failed(gitlayout._printable(rows[0]) if rows else "it failed")
            self.proc.stderr.close()
            self.proc = None
        if time.monotonic() >= self.next_at:
            self.start()  # it may have crashed since; a running one is left alone


def _file(job: Job, snap: dict, names: list, down: str) -> approval.Request:
    findings = snap["findings"]
    return approval.Request(job.cfg.state_dir, {
        "command": job.shown, "op": job.command, "projects": job.keys,
        "directory": job.place.cwd, "programs": sum(len(f["lines"]) for f in findings),
        "findings": [f["message"] for f in findings], "commits": snap["commits"],
        "remark": snap["remark"], "containers": names, "down": down,
        "fingerprint": snap["fingerprint"]}, job.cfg.wait)


def _duration(seconds: float) -> str:
    return f"{seconds / 60:.0f} minutes" if seconds >= 120 else f"{seconds:g} seconds"


def _announce(job: Job, request: approval.Request, again: bool) -> None:
    doc = request.doc
    if again:
        say_early("the state changed after it was shown, so nothing was run. This is the new "
                  "state.")
    else:
        say_early(f"`{job.shown}` runs only after you agree, because "
                  + ("it would run programs from files a Container can write."
                     if doc["findings"] or not doc["down"] else
                     "Docker does not answer and no Container can be paused."))
    say_early(("It waits until you decide" if math.isinf(job.cfg.wait) else
               f"Decide within {_duration(job.cfg.wait)}")
              + ": in the browser (a notification opens the page) or in a terminal: "
              f"boxa review show {approval.short(request.id)}")
    if doc["down"]:
        say_early(f"no Container could be paused, because Docker does not answer: {doc['down']}")
    tell_early("\n".join("  " + row for f in doc["findings"] for row in f.split("\n"))
               or "  There is no program line in the state.")


def _wait(job: Job, request: approval.Request, server: ServerStart) -> str:
    """The outcome of the request. Nothing is paused meanwhile."""
    gitdirs, look_at, start = job.gitdirs(), 0.0, time.monotonic()
    while True:
        outcome = request.outcome()
        if outcome:
            return outcome
        if job.caller.gone():
            return request.end("gone")
        if request.expired():
            return request.end("timeout")
        now = time.monotonic()
        if now >= look_at:
            try:
                same = (fingerprint(job.cfg, gitdirs, job.place)
                        == request.doc["fingerprint"])
            except (GuardError, fsops.FsError, OSError):
                same = False  # it is read again under the pause, which says why
            if not same:
                return request.end("changed")
            # A large index takes longer to read; never more than 5% of the time.
            look_at = time.monotonic() + max(
                CALM_LOOK if now - start > CALM_AFTER else LOOK_EVERY,
                20 * (time.monotonic() - now))
        server.look()
        time.sleep(0.5 if now - start > CALM_AFTER else 0.1)


def _run_git(cfg: Config, args: list, env: dict, keeper: Keeper, stderr=None) -> int:
    def before_exec() -> None:
        keeper.announce_child()
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)

    def forward(signum, _frame):
        child.send_signal(signum)

    # Blocked until the handlers fit a running Git: an exception here would
    # unpause while Git runs.
    signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
    try:
        child = subprocess.Popen([cfg.real_git, *args], env=env, stderr=stderr,
                                 preexec_fn=before_exec)
        # The terminal sends an interrupt to Git as well, and Git decides.
        for sig in (signal.SIGINT, signal.SIGQUIT):
            signal.signal(sig, lambda *_: None)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, forward)
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)
    code = child.wait()
    return code if code >= 0 else 128 - code


class _Hold:
    """The pause of one command, which can take it more than once. ``out``
    says what goes wrong with it before the command has an outcome."""

    def __init__(self, cfg: Config, keys: list, out, alone: bool = False) -> None:
        self.cfg, self.keys, self.out, self.alone = cfg, keys, out, alone
        self.keeper: Optional[Keeper] = None
        self.claim: Optional[_Claim] = None

    def take(self) -> dict:
        self.claim = _Claim(self.cfg, self.keys, self.alone)
        # Blocked, so that no signal falls between the fork and the assignment.
        signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
        try:
            self.keeper = Keeper(self.cfg, self.keys)
        finally:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)
        return self.keeper.wait_paused(self.out)

    def drop(self, out=say) -> None:
        signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
        try:
            if self.keeper is not None:
                self.keeper.release(out)
                self.keeper = None
            if self.claim is not None:
                self.claim.close()
                self.claim = None
        finally:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)


def _say_held(held: dict, out) -> None:
    if held["paused"]:
        out("paused while Git runs: " + ", ".join(held["paused"]))
    if held["already"]:
        out("paused by someone else, stays paused: " + ", ".join(held["already"]))


def _carry_out(job: Job, request: approval.Request, action: str, held: dict,
               keeper: Keeper) -> int:
    """After Agree or Abort, with the Containers paused and the state equal."""
    _say_held(held, say_early)
    if action != "abort":
        request.result("running")
        code = _run_git(job.cfg, job.args, job.env, keeper)
        request.result("done", code=code)
        return code
    args = [*split_globals(job.args)[0], job.command, "--abort"]
    # What Git says comes after the outcome, which is known only at its end. A
    # file, because a pipe could stay open in a process that Git leaves behind.
    with tempfile.TemporaryFile() as fh:
        request.result("running")
        code = _run_git(job.cfg, args, job.env, keeper, stderr=fh)
        request.result("done", code=code)
        fh.seek(0)
        words = fh.read().decode("utf-8", "backslashreplace").rstrip("\n")
    if code == 0:
        # Alone on standard error: an editor may show its last line instead.
        say(f"aborted as you decided: git {job.command} --abort ran, none of the programs did.")
    else:
        say(f"git {job.command} --abort failed. None of the programs ran.")
    if words:
        (tell if code else tell_early)(words)
    return code or 1  # the command that was asked for did not run


def _guarded(job: Job) -> int:
    def interrupt(signum, _frame):
        raise Interrupted(signum)

    for sig in _SIGNALS:
        signal.signal(sig, interrupt)
    cfg = job.cfg
    terminal = has_terminal()
    hold = _Hold(cfg, job.keys, say if terminal else say_early)
    # Another user (root) cannot be answered through files of this one.
    by_request = job.kind == CONTINUE and os.geteuid() == cfg.uid and not terminal
    request: Optional[approval.Request] = None
    server: Optional[ServerStart] = None
    decided, changes, filed, why = "", 0, time.monotonic(), ""
    try:
        while True:
            down, held = "", {"paused": [], "already": []}
            try:
                held = hold.take()
            except EngineDown as exc:
                down = str(exc)
                if not by_request:
                    text = ("\nboxa: no Container could be paused, because Docker does not answer: "
                            f"{exc}\nA Container that still runs could change the rebase state "
                            "while Git runs.")
                    answer = ask(text, "Go on without the pause? Type yes, anything else runs "
                                       "nothing: ")
                    if not answer:
                        say(f"REFUSED: nothing was run, Docker does not answer ({exc})."
                            + (" There is no terminal to ask on." if answer is None else ""))
                        return 1
            names = sorted(held["paused"] + held["already"])
            if terminal:  # an editor would show it as the reason when Git fails
                _say_held(held, say)
            # Only now nothing can change any more: look again.
            if locate(cfg, job.args, job.env) != job.place:
                raise GuardError("the repository changed while the Containers were being paused; "
                                 "run the command again")
            if not by_request:
                found = gitlayout.gitdir_findings(job.gitdirs()) if job.kind == CONTINUE else []
                code = _confirm_state(cfg, job.args, found, names, job.where) if found else 0
                return code or _run_git(cfg, job.args, job.env, hold.keeper)

            if request is None:
                # Nothing to decide: as with a terminal, without a word more.
                found = gitlayout.gitdir_findings(job.gitdirs())
                if not found and down and not _in_progress(job):
                    raise GuardError(f"Docker does not answer ({down}) and no "
                                     f"{job.command or 'rebase or cherry-pick'} is in progress")
                if not found and not down:
                    return _run_git(cfg, job.args, job.env, hold.keeper)
                if not all(f["complete"] for f in found):
                    return _confirm_state(cfg, job.args, found, names, job.where)
            elif not _in_progress(job):
                raise GuardError(f"no {job.command or 'rebase or cherry-pick'} is in progress "
                                 "any more")
            snap = snapshot(cfg, job.gitdirs(), job.place)
            if decided:
                check_channel(cfg, not down)
                if snap["fingerprint"] == request.doc["fingerprint"] \
                        and not (down and not request.doc["down"]):
                    if job.caller.gone():
                        raise GuardError("the program that called Git is gone")
                    return _carry_out(job, request, decided, held, hold.keeper)
            if not all(f["complete"] for f in snap["findings"]):
                raise GuardError("the state changed and cannot be shown in full any more. See: "
                                 "boxa review git-layout check")
            if time.monotonic() - filed > RESTED:
                changes = 0
            changes += request is not None
            if changes > MAX_CHANGES:
                raise GuardError("the state changes again and again, so it cannot be decided")
            check_channel(cfg, not down)
            hold.drop(hold.out)  # nothing stands still while the owner thinks
            new = _file(job, snap, names, down)
            if request is not None:
                request.result("changed", next=new.id)
                request.close()
            request, decided, filed = new, "", time.monotonic()
            _announce(job, request, again=changes > 0)
            server = server or ServerStart(cfg, job.env)
            outcome = _wait(job, request, server)
            if outcome in ("agree", "abort"):
                decided = outcome
            elif outcome != "changed":
                request.result("ended")
                work = job.command or "rebase or cherry-pick"
                if outcome == "reject":
                    say(f"rejected, nothing was run. The {work} is still in progress.")
                elif outcome == "timeout":
                    say(f"REFUSED: nobody decided within {_duration(cfg.wait)}, so nothing was "
                        f"run. The {work} is still in progress. Run the command again to ask "
                        "again.")
                else:
                    say("the program that called Git is gone; nothing was run.")
                return 1
    except Interrupted as exc:
        why = "it was interrupted."
        say("interrupted; nothing was run.")
        return 128 + exc.signum
    except subprocess.SubprocessError:
        why = "the process that pauses the Containers was killed."
        say(f"REFUSED: nothing was run: {why}")
        return 1
    except (GuardError, approval.RequestError, gitlayout.LayoutError, fsops.FsError,
            OSError) as exc:
        why = f"{exc}."
        say(f"REFUSED: nothing was run: {exc}")
        return 1
    finally:
        for sig in _SIGNALS:
            signal.signal(sig, lambda *_: None)
        hold.drop()
        if request is not None:
            if not request.finished:
                request.end("gone")
                request.result("failed", message=why)
            request.close()


def main(lib: str, ctype: str, args: list) -> int:
    """``ctype``: the caller's ``LC_CTYPE`` after an ``x``, "" when not set."""
    caller = Caller()
    env = dict(os.environ)
    env.pop("LC_CTYPE", None)  # Python sets it itself in a C locale
    if ctype:
        env["LC_CTYPE"] = ctype[1:]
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
        kind, where, command = classify(args, lambda: query_settings(cfg, args, env))
        if kind == PASS:
            return real()
        place = locate(cfg, args, env)
        every = load_keys(cfg)
        keys = protected_keys(every, place)
        if not keys:
            return real()
        check_inputs(cfg)
        if where == "any":
            keys = every
        if place.gitdir is None:
            print(place.error, file=sys.stderr)
            return 128
    except (GuardError, OSError) as exc:
        say(f"REFUSED: nothing was run: {exc}")
        return 1
    return _guarded(Job(cfg, args, env, kind, where, command, place, keys, caller))
