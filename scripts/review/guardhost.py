"""Host side of the Git guard: install, remove, status (ADR 0040, issues 17 and 18).

``boxa review git-guard install|remove|status`` and, for the provisioning
registry (ADR 0017), ``scripts/ensure-git-guard.sh probe|enable|doctor``.

Root owns everything the guard executes or reads before it decides, except
the review policy, which no Container mount reaches (:func:`container_roots`
lists what Containers can write). The unprivileged part reads the sources,
shows what will be installed and asks. One ``sudo`` then writes exactly the
bytes that were read: they travel over its standard input, so nothing on
disk is read again as root.

The guard runs with the system's Python when that one fits. Otherwise the
installation offers Boxa's own (lib/host-python.conf) as a copy below the
library directory. Its archive travels the same way, and root checks its
SHA-256 before it unpacks (HOST_PYTHON_ROOT_UNPACK in lib/host-python.sh). A
Python that you can write, such as one from ``uv`` or Boxa's own in your home,
never runs the guard.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from . import approval, guard
from .paths import default_paths

__all__ = ["Layout", "LAYOUT", "REMEDY", "container_roots", "guarded", "install", "main",
           "path_problems", "problems", "remove"]

REMEDY = "boxa review git-guard install"
MARKER = b"# boxa-git-guard:"
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = ("__init__.py", "approval.py", "fsops.py", "gitcheck.py", "gitlayout.py", "guard.py",
           "paths.py", "policy.py")
PYTHON = guard.SYSTEM_PYTHON  # never the ``python3`` in PATH
_HOST_PYTHON = os.path.join(os.path.dirname(_SCRIPTS_DIR), "lib", "host-python")
BUILD_MARK = ".boxa-build"  # in a copy of Boxa's own Python: which build it is
SHELL = "/bin/bash"
ENV = "/usr/bin/env"  # starts the shell, see the first line of git-guard.sh
REAL_GIT = "/usr/bin/git"


@dataclass(frozen=True)
class Layout:
    """Where the guard is installed. Only tests use another one."""
    bin: str = "/usr/local/bin/git"
    lib: str = "/usr/local/lib/boxa-git-guard"
    owner: int = 0


LAYOUT = Layout()


@dataclass
class Status:
    installed: bool = False
    broken: list = field(default_factory=list)     # not (safely) guarding
    outdated: list = field(default_factory=list)   # guards, but install again


@dataclass(frozen=True)
class Build:
    """Boxa's own Python for this machine, as lib/host-python.conf pins it."""
    id: str
    sha256: str
    size: str
    megabytes: str
    url: str
    unpack: str  # the root shell program that checks and unpacks it


# --- the interpreter ----------------------------------------------------------------------

def _conf(key: str) -> str:
    with open(_HOST_PYTHON + ".conf", encoding="utf-8") as fh:
        for line in fh:
            name, _, value = line.rstrip("\n").partition("=")
            if name == key:
                return value
    raise guard.GuardError(f"{_HOST_PYTHON}.conf has no {key}")


def _build() -> Optional[Build]:
    """None when there is no build for this machine."""
    proc = subprocess.run(
        [SHELL, "-c", '. "$1" && host_python::pin && printf "%s\\n" "$(host_python::build_id)" '
         '"$PIN_SHA" "$PIN_BYTES" "$PIN_MB" "$PIN_URL" "$HOST_PYTHON_ROOT_UNPACK"', "sh",
         _HOST_PYTHON + ".sh"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return Build(*proc.stdout.split("\n", 5)) if proc.returncode == 0 else None


# Runs in the interpreter it asks about, with the guard's own flags. The first
# line has to work in any Python.
_PROBE = """import sys
print("%d.%d.%d" % sys.version_info[:3])
sys.stdout.flush()
if list(sys.version_info[:2]) >= [int(n) for n in sys.argv[2].split(".")]:
    sys.path.insert(0, sys.argv[1])
    import base64, shutil
    import review.guard
"""


def interpreter_problem(python: str) -> str:
    """Why this interpreter cannot run the guard; "" when it can."""
    wanted = _conf("guard_min")
    try:
        proc = subprocess.run([python, "-I", "-S", "-B", "-c", _PROBE, _SCRIPTS_DIR, wanted],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=30, cwd="/")
    except FileNotFoundError:
        return f"{python} is missing"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{python} does not start ({getattr(exc, 'strerror', None) or 'no answer'})"
    version = proc.stdout.strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        said = (proc.stderr.strip().splitlines() or ["no message"])[-1]
        return f"{python} is not a working Python: {said}"
    if list(map(int, version.split(".")[:2])) < list(map(int, wanted.split("."))):
        return f"{python} is Python {version}, and the guard needs {wanted} or newer"
    if proc.returncode != 0:
        said = (proc.stderr.strip().splitlines() or ["no message"])[-1]
        return f"{python} is Python {version}, but it lacks something the guard needs: {said}"
    return ""


def _own_python(layout: Layout) -> str:
    return os.path.join(layout.lib, "python", "bin", "python3")


def _own_build(layout: Layout) -> str:
    try:
        with open(os.path.join(layout.lib, "python", BUILD_MARK), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _build_id() -> str:
    return f"{_conf('version')}+{_conf('build')}"


# --- what belongs on disk ----------------------------------------------------------------

def _sources() -> dict:
    """Relative path below the library directory -> bytes; ``git`` is the wrapper."""
    files = {}
    with open(os.path.join(_SCRIPTS_DIR, "git-guard.sh"), "rb") as fh:
        files["git"] = fh.read()
    for name in MODULES:
        with open(os.path.join(_SCRIPTS_DIR, "review", name), "rb") as fh:
            files[f"review/{name}"] = fh.read()
    return files


def _docker_values(env: dict) -> dict:
    """The caller's choice of engine. Recorded at installation; the guard
    never reads these variables of the shell it is called from."""
    folder = env.get("DOCKER_CONFIG", "")
    return {"docker_host": env.get("DOCKER_HOST", ""),
            "docker_context": env.get("DOCKER_CONTEXT", ""),
            "docker_config": os.path.abspath(folder) if folder else ""}


def _projects_file(env: dict) -> str:
    """The registry of Projects, where ``docker-run.sh`` writes it."""
    config_home = env.get("XDG_CONFIG_HOME") or os.path.join(default_paths(env).home, ".config")
    return os.path.abspath(os.path.join(config_home, "boxa", "projects.json"))


def _config_text(env: dict, python: str = PYTHON) -> bytes:
    paths = default_paths(env)
    values = {
        "real_git": REAL_GIT, "policy": paths.policy_path, "home": paths.home,
        "uid": str(os.getuid()),
        # As found, not resolved: Docker Desktop repoints this link itself.
        "docker": shutil.which("docker", path="/usr/bin:/usr/local/bin:/bin") or "",
        **_docker_values(env),
        "state_dir": approval.state_dir_for(paths),
        "projects": _projects_file(env), "inbox": paths.inbox_root,
        "review_state": paths.state_dir, "scripts": _SCRIPTS_DIR,
        "wait": str(approval.DEFAULT_LIMIT),
    }
    for key, value in values.items():
        if "\n" in value or value.endswith("="):
            raise guard.GuardError(f"{key} has a value the guard cannot store: {value!r}")
    if not values["docker"]:
        raise guard.GuardError("no docker command in /usr/bin, /usr/local/bin or /bin")
    text = "# Written by `boxa review git-guard install`.\n"
    text += "".join(f"{k}={values[k]}\n" for k in guard.CONFIG_KEYS)
    return (text + f"python={python}\n").encode(
        "utf-8", "surrogateescape")


# --- checks ------------------------------------------------------------------------------

def _not_only(owner: int, path: str) -> str:
    """Why someone else than ``owner`` could change ``path``; "" when none."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        return f"{path}: {exc.strerror}"
    if stat.S_ISLNK(st.st_mode):
        return f"{path} is a link"
    if st.st_uid not in (0, owner):
        return f"{path} belongs to uid {st.st_uid}, not to root"
    if st.st_mode & stat.S_IWOTH and not st.st_mode & stat.S_ISVTX:
        return f"{path} is writable by everyone"
    if st.st_mode & stat.S_IWGRP and st.st_gid != 0 \
            and st.st_gid in os.getgroups() + [os.getgid()]:
        return f"{path} is writable by one of your groups"
    return ""


def _chain(path: str) -> list:
    """``path`` and every directory above it."""
    out = [path]
    while out[-1] != "/":
        out.append(os.path.dirname(out[-1]))
    return out


def _owned(owner: int, path: str) -> list:
    """Problems of a file and its directories; a system link is followed."""
    real = os.path.realpath(path)
    return [p for p in (_not_only(owner, item) for item in _chain(real)) if p]


def _tree_problem(owner: int, top: str) -> str:
    """The first thing below ``top`` that someone else than ``owner`` can
    change; "" when there is none."""
    for folder, dirs, names in os.walk(top):
        for path in (os.path.join(folder, name) for name in dirs + names):
            st = os.lstat(path)
            if st.st_uid not in (0, owner):
                return f"{path} belongs to uid {st.st_uid}, not to root"
            if not stat.S_ISLNK(st.st_mode) and st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                return f"{path} is writable by others than its owner"
    return ""


def problems(layout: Optional[Layout] = None, env: Optional[dict] = None) -> Status:
    """State of the installation, from files only (no Docker, no ``PATH``)."""
    layout, env = layout or LAYOUT, dict(os.environ if env is None else env)
    status = Status()
    if not os.path.lexists(layout.bin) and not os.path.lexists(layout.lib):
        return status
    try:
        with open(layout.bin, "rb") as fh:
            wrapper = fh.read()
    except OSError as exc:
        status.broken.append(f"{layout.bin}: {exc.strerror}")
        return status
    if MARKER not in wrapper[:200]:
        if os.path.lexists(layout.lib):
            status.broken.append(f"{layout.bin} is not Boxa's guard")
        return status
    status.installed = True
    expected = _sources()
    seen = set()
    for item in [layout.bin, os.path.join(layout.lib, "config")] + \
            [os.path.join(layout.lib, n) for n in expected if n != "git"]:
        for part in _chain(item):
            if part not in seen:
                seen.add(part)
                why = _not_only(layout.owner, part)
                if why:
                    status.broken.append(why)
    if not os.access(layout.bin, os.X_OK):
        status.broken.append(f"{layout.bin} is not executable")
    try:
        cfg = guard.read_config(os.path.join(layout.lib, "config"))
    except (guard.GuardError, OSError, ValueError) as exc:
        status.broken.append(f"the guard's configuration is unusable ({exc})")
        return status
    for program in (cfg.real_git, cfg.python, SHELL, ENV):
        if not os.access(program, os.X_OK):
            status.broken.append(f"{program} is missing")
        else:
            status.broken += _owned(layout.owner, program)
    own = cfg.python == _own_python(layout)
    if own:
        why = _tree_problem(layout.owner, os.path.join(layout.lib, "python"))
        status.broken += [why] if why else []
    elif cfg.python != PYTHON:
        status.broken.append(f"{cfg.python} is not an interpreter that Boxa gives the guard")
    if status.broken:
        return status
    for name, data in expected.items():
        path = layout.bin if name == "git" else os.path.join(layout.lib, name)
        with open(path, "rb") as fh:
            if fh.read() != data:
                status.outdated.append(f"{path} is from another version of Boxa")
    if own and _own_build(layout) != _build_id():
        status.outdated.append(f"the guard's Python is build {_own_build(layout) or '(unknown)'}, "
                               f"and this Boxa brings {_build_id()}")
    paths = default_paths(env)
    for what, used, yours in (("policy", cfg.policy, paths.policy_path),
                              ("Project registry", cfg.projects, _projects_file(env)),
                              ("review inbox", cfg.inbox, paths.inbox_root),
                              ("decisions in", cfg.state_dir, approval.state_dir_for(paths)),
                              ("review state", cfg.review_state, paths.state_dir),
                              ("Boxa scripts", cfg.scripts, _SCRIPTS_DIR)):
        if used != yours:
            status.outdated.append(f"the guard reads the {what} {used}, but yours is {yours}")
    for key, value in _docker_values(env).items():
        if getattr(cfg, key) != value:
            status.outdated.append(f"the guard pauses with {key.upper()}="
                                   f"{getattr(cfg, key) or '(unset)'}, but this shell has "
                                   f"{value or '(unset)'}")
    return status


def guarded(layout: Optional[Layout] = None) -> bool:
    """Is plain ``git rebase --continue`` guarded, as far as files tell?"""
    try:
        status = problems(layout)
    except OSError:
        return False
    return status.installed and not status.broken


def container_roots(env: Optional[dict] = None, cfg: Optional[guard.Config] = None) -> list:
    """Host paths a Container can write: the launcher's own mounts, every
    known Project, and what the running Containers really have."""
    env = dict(os.environ if env is None else env)
    paths = default_paths(env)
    roots = guard.known_roots(paths.home, paths.policy_path, paths.inbox_root,
                              _projects_file(env))
    if cfg is not None:
        try:
            for info in guard.running_containers(cfg):
                roots += [src for src, _ in guard._writable_binds(info) if src.startswith("/")]
        except guard.GuardError:
            pass
    return sorted({r for r in roots if r and r != "/"})


def path_problems(layout: Layout, search: str, roots: list) -> list:
    """What makes plain ``git`` in a shell with this ``PATH`` miss the guard."""
    out = []
    entries = search.split(":")
    for entry in entries:
        if entry == os.path.dirname(layout.bin):
            return out
        shown = entry or "(empty)"
        if not os.path.isabs(entry):
            out.append(f"PATH has the relative entry {shown} before {layout.bin}: any directory "
                       "you enter can bring its own git")
            continue
        root = guard.reachable(entry, roots)
        if root:
            out.append(f"PATH has {entry} before {layout.bin}, and a Container can write it "
                       f"(through {root}): it could put its own git there")
        candidate = os.path.join(entry, "git")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            out.append(f"{candidate} comes before {layout.bin} in PATH, so plain git is not "
                       "guarded")
    out.append(f"{os.path.dirname(layout.bin)} is not in PATH, so plain git is not guarded")
    return out


def protected_projects(env: dict) -> Optional[list]:
    """Keys the policy protects; None when the policy cannot be read."""
    paths = default_paths(env)
    if not os.path.lexists(paths.policy_path):
        return []
    try:
        return guard.load_keys(guard.Config(
            real_git="", policy=paths.policy_path, home=paths.home, uid=os.getuid(), docker="",
            docker_host="", docker_context="", docker_config="", state_dir="",
            projects="", inbox=""))
    except guard.GuardError:
        return None


# --- install and remove ----------------------------------------------------------------------

# Runs as root. Gets everything on standard input and reads no other file.
_ROOT_INSTALL = r'''
import base64, json, os, shutil, sys
doc = json.load(sys.stdin)
bin_path, lib, marker = doc["bin"], doc["lib"], doc["marker"].encode()
os.umask(0o022)
if os.path.lexists(bin_path):
    if os.path.islink(bin_path) or marker not in open(bin_path, "rb").read(200):
        sys.exit(bin_path + " exists and is not Boxa's guard; nothing was changed")
def put(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        os.fchown(fh.fileno(), os.geteuid(), os.getegid())
        os.fchmod(fh.fileno(), mode)
        fh.flush()
        os.fsync(fh.fileno())
def directory(path):
    os.mkdir(path, 0o755)
    os.chown(path, os.geteuid(), os.getegid())
    os.chmod(path, 0o755)
new, old, wrapper = lib + ".new", lib + ".old", bin_path + ".boxa-new"
for path in (new, old):
    if os.path.lexists(path):
        shutil.rmtree(path)
if os.path.lexists(wrapper):
    os.unlink(wrapper)
directory(new)
directory(os.path.join(new, "review"))
files = {k: base64.b64decode(v) for k, v in doc["files"].items()}
put(wrapper, files.pop("git"), 0o755)
for name, data in files.items():
    put(os.path.join(new, name), data, 0o644)
if doc.get("python"):  # a tree that only root could write until now
    os.rename(doc["python"], os.path.join(new, "python"))
if os.path.lexists(lib):
    os.rename(lib, old)
os.rename(new, lib)
os.replace(wrapper, bin_path)
if os.path.lexists(old):
    shutil.rmtree(old)
'''

# Runs in a root shell: it has to work when no Python does.
_ROOT_REMOVE = r'''
set -eu
PATH=/usr/bin:/bin:/usr/sbin:/sbin
if [ -e "$1" ] || [ -L "$1" ]; then
    if [ ! -L "$1" ] && head -c 200 "$1" | grep -qF "$3"; then
        rm -f "$1"
    else
        echo "boxa: kept $1: it is not Boxa's guard" >&2
    fi
fi
rm -rf "$2" "$2.new" "$2.old" "$2.python"
'''

# After HOST_PYTHON_ROOT_UNPACK, in the same root shell: $4 is the name of the
# build and $5 is _ROOT_INSTALL, which the new interpreter runs.
_ROOT_OWN_PYTHON = r'''
printf '%s\n' "$4" > "$1/python/@MARK@"
code=0
"$1/python/bin/python3" -I -S -B -c "$5" < "$1/rest" || code=$?
rm -rf "$1"
exit "$code"
'''.replace("@MARK@", BUILD_MARK)


def _err(text: str) -> int:
    print(f"boxa: {text}", file=sys.stderr)
    return 1


def _as_root(argv: list, data: bytes) -> int:
    if os.geteuid() != 0:
        argv = ["/usr/bin/sudo", "--"] + argv
    try:
        return subprocess.run(argv, input=data).returncode
    except OSError as exc:
        return _err(f"cannot become root: {exc}")


def _fetch(build: Build) -> Optional[bytes]:
    """The archive, from the user's own installation or from the network."""
    with tempfile.TemporaryDirectory() as folder:
        file = os.path.join(folder, "archive")
        if subprocess.run([SHELL, os.path.join(_SCRIPTS_DIR, "ensure-host-python.sh"), "fetch",
                           file]).returncode != 0:
            return None
        with open(file, "rb") as fh:
            return fh.read()


def _agrees(question: str) -> Optional[bool]:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        return input(question).strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def _choose_python(layout: Layout) -> tuple:
    """``(interpreter, build to install or None, why not the system's)``."""
    why = interpreter_problem(PYTHON)
    if not why:
        return PYTHON, None, ""
    own = _own_python(layout)
    if _own_build(layout) == _build_id() and not interpreter_problem(own) \
            and not _owned(layout.owner, own) \
            and not _tree_problem(layout.owner, os.path.join(layout.lib, "python")):
        return own, None, why
    build = _build()
    if build is None:
        raise guard.GuardError(f"{why}. The guard runs with no other python3, and Boxa has no "
                               "Python build for this machine. Install or repair the python3 "
                               "package of the system")
    return own, build, why


def _cannot_start(wrapper: bytes) -> str:
    """Why the first line of the wrapper does not work here; "" when it does.
    The call is the kernel's, with an empty file as the wrapper. ``env`` knows
    ``-S`` since coreutils 8.30; without it no Git command would start."""
    program, _, words = wrapper.split(b"\n", 1)[0][2:].decode().partition(" ")
    try:
        proc = subprocess.run([program, words, "/dev/null"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace")
    except OSError as exc:
        return f"{program} cannot be started: {exc.strerror}"
    if proc.returncode == 0 and not proc.stderr:
        return ""
    return (f"{program} does not start {SHELL} the way the guard needs (coreutils 8.30 or newer "
            f"has `env -S`): {(proc.stderr.strip().splitlines() or ['no message'])[0]}")


def _is_wsl2() -> bool:
    try:
        with open("/proc/version", encoding="utf-8", errors="replace") as fh:
            return "microsoft" in fh.read().lower()
    except OSError:
        return False


def _about(build: Optional[Build], why: str) -> str:
    if not why:
        return ""
    text = f"\n                  Boxa's own build, because {why}"
    if build:
        text += (f"\n                  CPython {build.id}, {int(build.size) // 1000000} MB from"
                 f"\n                  {build.url}"
                 f"\n                  ({build.megabytes} MB unpacked). Root checks its SHA-256 and "
                 "owns the copy.")
    return text


def install(layout: Optional[Layout] = None, env: Optional[dict] = None) -> int:
    import base64

    layout, env = layout or LAYOUT, dict(os.environ if env is None else env)
    if not _is_wsl2():
        return _err("the Git guard is not verified on this platform yet; only WSL2 is "
                    "supported. Nothing was changed.")
    if os.geteuid() == 0 and env.get("SUDO_USER"):
        return _err("run this as yourself, not through sudo; it asks for root once. The guard "
                    "stores your home and policy.")
    status = problems(layout, env)
    if status.installed and not status.broken and not status.outdated:
        print(f"The Git guard is installed and current: {layout.bin}")
        return 0
    if os.path.lexists(layout.bin) and not status.installed:
        return _err(f"{layout.bin} exists and is not Boxa's guard. Move it away first; nothing "
                    "was changed.")
    try:
        python, build, why_own = _choose_python(layout)
        config = _config_text(env, python)
        cfg = guard.parse_config(config.decode("utf-8", "surrogateescape"), "the configuration")
        files = _sources()
    except (guard.GuardError, OSError) as exc:
        return _err(f"{exc}. Nothing was changed.")
    blockers = []
    for program in (REAL_GIT, SHELL, ENV, *(() if why_own else (PYTHON,))):
        blockers += _owned(layout.owner, program) if os.access(program, os.X_OK) \
            else [f"{program} is missing"]
    for target in (os.path.dirname(layout.bin), os.path.dirname(layout.lib)):
        blockers += _owned(layout.owner, target)
    blockers.append(_cannot_start(files["git"]))
    roots = container_roots(env, cfg)
    for what, path in (("the Boxa source", _SCRIPTS_DIR), ("the review policy", cfg.policy),
                       *guard.decision_paths(cfg),
                       ("the docker command", cfg.docker), *guard.docker_inputs(cfg)):
        root = guard.reachable(path, roots)
        if root:
            blockers.append(f"{what} {path} lies in {root}, which a Container can write")
    blockers = [item for item in dict.fromkeys(blockers) if item]
    if blockers:
        for item in blockers:
            _err(item)
        return _err("The Git guard was not installed; nothing was changed.")
    print(f"""The Git guard puts a small wrapper in front of this machine's Git (ADR 0040):
  {layout.bin}   the wrapper; every other command becomes {REAL_GIT} directly
  {layout.lib}/   its code and configuration
Both belong to root, so nothing without root can change them.
In a Project the policy protects, `--continue` or `--skip` of a rebase or
cherry-pick and an interactive rebase then pause its Containers while Git runs.
When the state would run a program, it is shown and you are asked first: on the terminal, or without one (an
editor) in the browser or with `boxa review show`.
  installed from: {_SCRIPTS_DIR}
  policy:         {cfg.policy}
  docker:         {cfg.docker}{' on ' + cfg.docker_host if cfg.docker_host else ''}
  runs with:      {python}{_about(build, why_own)}
Remove it with: boxa review git-guard remove""")
    answer = _agrees("Install it now? sudo asks for your password once. [y/N] ")
    if not answer:
        print("Nothing was changed." if answer is False else
              f"Not a terminal, so nothing was changed. Run it in one: {REMEDY}")
        return 1
    files["config"] = config
    unpacked = layout.lib + ".python"
    doc = json.dumps({
        "bin": layout.bin, "lib": layout.lib, "marker": MARKER.decode(),
        "python": os.path.join(unpacked if build else layout.lib, "python") if why_own else "",
        "files": {k: base64.b64encode(v).decode() for k, v in files.items()}}).encode()
    if build:
        archive = _fetch(build)
        if archive is None:
            return _err("The Git guard was not installed; nothing was changed.")
        code = _as_root(["/bin/sh", "-c", build.unpack + _ROOT_OWN_PYTHON, "sh", unpacked,
                         build.sha256, build.size, build.id, _ROOT_INSTALL], archive + doc)
    else:
        code = _as_root([python, "-I", "-S", "-B", "-c", _ROOT_INSTALL], doc)
    if code != 0:
        return _err("the installation failed; see above. Run it again, or: "
                    "boxa review git-guard remove")
    status = problems(layout, env)
    if status.broken or not status.installed:
        for item in status.broken:
            _err(item)
        return _err("the installation did not verify.")
    print("Installed. Shells that are already open may still use the old path: run `hash -r` "
          "there.\nRestart VS Code and other editors, which look Git up once at their start.")
    for item in path_problems(layout, env.get("PATH", ""), roots):
        print(f"WARNING: {item}")
    return 0


def remove(layout: Optional[Layout] = None, if_installed: bool = False) -> int:
    layout = layout or LAYOUT
    ours = problems(layout).installed
    if not ours and not os.path.lexists(layout.lib):
        if not if_installed:
            print("The Git guard is not installed.")
        return 0
    print(f"This removes the Git guard: {layout.bin} and {layout.lib}/. Plain git is then "
          f"{REAL_GIT} again.")
    answer = _agrees("Remove it now? sudo asks for your password once. [y/N] ")
    if not answer:
        print("Nothing was changed." if answer is False else
              "Not a terminal, so nothing was changed. Run it in one: "
              "boxa review git-guard remove")
        return 1
    if _as_root(["/bin/sh", "-c", _ROOT_REMOVE, "sh", layout.bin, layout.lib,
                 MARKER.decode()], b"") != 0:
        return _err("the removal failed; see above.")
    print("Removed. Open shells may still remember the old path: run `hash -r` there.")
    return 0


# --- doctor --------------------------------------------------------------------------------------

def probe(layout: Optional[Layout] = None, env: Optional[dict] = None) -> str:
    """The registry's state (ADR 0017): ``ok``, ``missing``, or ``declined``
    while no Project is protected and nothing asks for the guard."""
    env = dict(os.environ if env is None else env)
    status = problems(layout, env)
    if status.installed or status.broken:
        return "missing" if status.broken or status.outdated else "ok"
    return "declined" if protected_projects(env) == [] or not _is_wsl2() else "missing"


def report(layout: Optional[Layout] = None, env: Optional[dict] = None) -> list:
    """Every problem ``boxa doctor`` shows; empty when all is well or when
    nothing is protected and nothing is installed."""
    layout, env = layout or LAYOUT, dict(os.environ if env is None else env)
    status = problems(layout, env)
    if not status.installed and not status.broken:
        if probe(layout, env) == "declined":
            return []
        return ["the Git guard is not installed: plain `git rebase --continue` in a protected "
                f"Project is not guarded. Install it: {REMEDY}"]
    out = [f"{item}. Repair it: {REMEDY}" for item in status.broken + status.outdated]
    if protected_projects(env) is None:
        out.append(f"the review policy {default_paths(env).policy_path} cannot be used, so guarded "
                   "commands are refused. See: boxa review check")
    cfg = None
    try:
        cfg = guard.read_config(os.path.join(layout.lib, "config"))
    except (guard.GuardError, OSError, ValueError):
        pass
    roots = container_roots(env, cfg)
    if status.installed:
        why = interpreter_problem(cfg.python) if cfg is not None else ""
        out += [f"{why}. Repair it: {REMEDY}"] if why else []
        out += path_problems(layout, env.get("PATH", ""), roots)
    if cfg is not None:
        for what, path in [("the review policy", cfg.policy), *guard.decision_paths(cfg),
                           *guard.docker_inputs(cfg)]:
            root = guard.reachable(path, roots)
            if root:
                out.append(f"{what} {path} lies in {root}, which a Container can write")
        out += [f"{name} is still paused by a guarded Git command that was killed. Unpause it: "
                f"docker unpause {name}" for name in guard.orphans(cfg)]
    return out


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    action, rest = (argv[0], argv[1:]) if argv else ("", [])
    if action == "probe" and not rest:
        print(probe())
        return 0
    if action in ("install", "enable") and not rest:
        return install()
    if action == "remove" and rest in ([], ["--if-installed"]):
        return remove(if_installed=bool(rest))
    if action in ("status", "doctor") and not rest:
        found = report()
        for item in found:
            print(f"WARNING: {item}")
        if action == "status" and not found:
            print("The Git guard is installed and comes first in this PATH." if guarded() else
                  "The Git guard is not installed, and the policy protects no Project.")
        return 1 if found and action == "status" else 0
    print("usage: git-guard install|remove [--if-installed]|status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
