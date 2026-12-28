#!/usr/bin/env python3
"""The one Python of the host commands (ADR 0041, issue 21).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_host_python   # repo root

:class:`Machine` is a copy of the scripts in a throwaway directory, where the
system Python, the pinned build and ``curl`` are stand-ins. The archive is
small and local: its ``python3`` starts the interpreter of this test. Questions
are answered on a real terminal. The root-owned copies are tested in
``test_review_guardhost.py``, which has a machine with a root.
"""

from __future__ import annotations

import ast
import hashlib
import io
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import guard_support as gd  # noqa: E402

BUILD = "9.9.1+20300101"
OLD = """#!/bin/sh
echo 3.8.10
exit 3
"""


def archive(extra=()) -> bytes:
    """A build as python-build-standalone packs it, except for its contents."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        def put(name, data=b"", mode=0o644, link=""):
            info = tarfile.TarInfo(name)
            info.mode, info.size, info.uid, info.gid = mode, len(data), 4242, 4242
            if link:
                info.type, info.linkname, info.size = tarfile.SYMTYPE, link, 0
            tar.addfile(info, None if link else io.BytesIO(data))
        put("python/bin/python3.13", f'#!/bin/sh\nexec {sys.executable} "$@"\n'.encode(), 0o775)
        put("python/bin/python3", link="python3.13")
        put("python/lib/python3.13/os.py", b"# stdlib\n", 0o664)
        for item in extra:
            put(*item)
    return raw.getvalue()


class Machine:
    def __init__(self, data=None):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="boxa-host-python-"))
        self.repo, self.home = self.tmp + "/repo", self.tmp + "/home"
        self.bin, self.system = self.tmp + "/bin", self.tmp + "/system/python3"
        self.log = self.tmp + "/curl.log"
        for folder in ("lib", "scripts"):
            shutil.copytree(os.path.join(gs.REPO_ROOT, folder), f"{self.repo}/{folder}",
                            ignore=shutil.ignore_patterns("__pycache__"))
        for folder in (self.home, self.bin, self.tmp + "/system"):
            os.makedirs(folder)
        self.edit("lib/host-python.sh", "HOST_PYTHON_SYSTEM=/usr/bin/python3",
                  f"HOST_PYTHON_SYSTEM={self.system}")
        self.root = self.home + "/.local/lib/boxa/python"
        self.pin(data or archive())
        self.script("curl", f'''printf '%s\\n' "$*" >> {self.log}
while [ $# -gt 0 ]; do [ "$1" != -o ] || out="$2"; shift; done
cat {self.tmp}/archive > "$out"''')

    def cleanup(self):
        shutil.rmtree(self.tmp)

    def edit(self, name, old, new):
        with open(f"{self.repo}/{name}") as fh:
            text = fh.read()
        assert old in text, old
        with open(f"{self.repo}/{name}", "w") as fh:
            fh.write(text.replace(old, new))

    def write(self, path, text, mode=0o755):
        with open(path, "w") as fh:
            fh.write(text)
        os.chmod(path, mode)

    def script(self, name, body):
        self.write(f"{self.bin}/{name}", f"#!/bin/sh\n{body}\n")

    def pin(self, data, build=BUILD, sha=""):
        with open(self.tmp + "/archive", "wb") as fh:
            fh.write(data)
        version, _, date = build.partition("+")
        path = self.repo + "/lib/host-python.conf"
        with open(path) as fh:
            text = fh.read()
        text = re.sub(r"(?m)^version=.*", "version=" + version, text)
        text = re.sub(r"(?m)^build=.*", "build=" + date, text)
        text = re.sub(r"(?m)^((?:x86_64|aarch64)-[a-z-]+)=.*",
                      rf"\1={sha or hashlib.sha256(data).hexdigest()} 31000000 98", text)
        with open(path, "w") as fh:
            fh.write(text)

    def env(self, **extra):
        env = {"HOME": self.home, "PATH": self.bin + ":" + os.environ["PATH"], "LANG": "C.UTF-8",
               "TERM": "dumb"}
        return dict(env, **extra)

    def ensure(self, *args, umask=-1, **extra):
        return subprocess.run([self.repo + "/scripts/ensure-host-python.sh", *args],
                              env=self.env(**extra), stdin=subprocess.DEVNULL, text=True,
                              capture_output=True, timeout=60, umask=umask, cwd="/")

    def ask(self, action, answer):
        term = gd.Terminal([self.repo + "/scripts/ensure-host-python.sh", action], "/", self.env())
        term.expect("[y/N] ")
        term.send(answer)
        code = term.finish()
        return code, term.text.replace("\r\n", "\n")

    def probe(self):
        return self.ensure("probe").stdout.strip()

    def chosen(self, **extra):
        """What the host scripts would run, and with which flags."""
        proc = subprocess.run(["bash", "-euc", '. "$1"; host_python::resolve || { echo "none: '
                               '$HOST_PYTHON_WHY"; exit 0; }; echo "${_HOST_PYTHON_CMD[*]}"', "sh",
                               self.repo + "/lib/host-python.sh"], env=self.env(**extra),
                              capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        return proc.stdout.strip()

    def tree(self, top=None):
        return sorted(os.path.relpath(os.path.join(d, n), top or self.home)
                      for d, dirs, names in os.walk(top or self.home) for n in dirs + names)

    def own(self, build=BUILD):
        return f"{self.root}/{build}/bin/python3"


class Base(unittest.TestCase):
    def machine(self, system=None, **kw):
        box = Machine(**kw)
        self.addCleanup(box.cleanup)
        if system:
            box.write(box.system, system)
        return box


REAL = f'#!/bin/sh\nexec {sys.executable} "$@"\n'


class Choice(Base):
    def test_a_fitting_system_python_is_used_and_nothing_happens(self):
        box = self.machine(REAL)
        self.assertEqual(box.probe(), "ok")
        for args in (["offer"], ["offer", "--yes"], ["offer", "--non-interactive"]):
            proc = box.ensure(*args)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))
        self.assertEqual(box.chosen(), box.system + " -I")
        self.assertRegex(box.ensure("doctor").stdout,
                         rf"^Python of the host commands: {box.system} \(3\.\d+\.\d+, the system's\)$")
        self.assertEqual((box.tree(), os.path.exists(box.log)), ([], False))

    def test_a_python3_in_path_is_never_the_choice(self):
        box = self.machine()
        box.script("python3", f"touch {box.tmp}/used; exec {sys.executable} \"$@\"")
        self.assertEqual(box.chosen(), f"none: {box.system} is missing")
        box.write(box.system, OLD)
        self.assertEqual(box.chosen(), f"none: {box.system} is Python 3.8.10")
        self.assertFalse(os.path.exists(box.tmp + "/used"))

    def test_a_python_without_the_modules_of_another_package_does_not_fit(self):
        """Debian's python3-minimal."""
        box = self.machine(f'''#!/bin/sh
exec {sys.executable} -I -S -B -c "import sys
import importlib.util as u; real = u.find_spec
u.find_spec = lambda name: None if name in ('ssl', 'json') else real(name)
exec(sys.argv.pop(1))" "$5" "$6"
''')
        self.assertRegex(box.chosen(), r"is Python 3\.\d+\.\d+ without the modules json ssl$")
        self.assertEqual(box.probe(), "missing")

    def test_a_module_whose_c_part_does_not_load_does_not_fit(self):
        """The package is there, and `import ctypes` fails: a Python built
        without libffi, or whose library is gone."""
        for name in ("ctypes", "sqlite3", "ssl"):
            with self.subTest(name):
                box = self.machine(f'''#!/bin/sh
exec {sys.executable} -I -S -B -c "import sys
sys.modules['_{name}'] = None
exec(sys.argv.pop(1))" "$5" "$6"
''')
                self.assertRegex(box.chosen(), rf"is Python 3\.\d+\.\d+ without the modules {name}$")
                self.assertEqual(box.probe(), "missing")

    def test_the_stub_of_macos_is_not_started(self):
        """It opens a dialog while Apple's command line tools are missing."""
        box = self.machine()
        box.write(box.system, f"#!/bin/sh\ntouch {box.tmp}/dialog\nexec {sys.executable} \"$@\"\n")
        box.script("uname", "[ \"$1\" = -m ] && echo arm64 || echo Darwin")
        tools = box.tmp + "/tools"
        box.edit("lib/host-python.sh", "/usr/bin/xcode-select", box.bin + "/xcode-select")
        for body in ("exit 2", f"echo {tools}"):   # not there; there without a python3
            box.script("xcode-select", body)
            self.assertIn("only offers to install Apple's command line tools", box.chosen())
            self.assertFalse(os.path.exists(box.tmp + "/dialog"))
        os.makedirs(tools + "/usr/bin")
        box.write(tools + "/usr/bin/python3", REAL)
        self.assertEqual(box.chosen(), box.system + " -I")
        # Without `sha256sum` and with BSD file names it installs there, too.
        os.unlink(box.system)
        os.makedirs(box.tmp + "/mac")
        for name in ("bash", "sh", "cat", "cp", "mv", "rm", "mkdir", "rmdir", "tar", "gzip", "chmod",
                     "grep", "sync", "touch", "id", "dirname"):
            os.symlink(shutil.which(name), f"{box.tmp}/mac/{name}")
        box.write(box.tmp + "/mac/shasum", f'#!/bin/sh\n[ "$*" = "-a 256" ] && exec '
                                           f'{shutil.which("sha256sum")}\n')
        proc = box.ensure("offer", "--yes", PATH=f"{box.bin}:{box.tmp}/mac")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("belongs to root", proc.stdout.replace("\n", " "))
        with open(box.log) as fh:
            self.assertIn("cpython-9.9.1%2B20300101-aarch64-apple-darwin-install_only_stripped", fh.read())
        self.assertEqual(box.chosen(), box.own() + " -I")

    def test_root_leaves_no_bytecode_in_the_system_python(self):
        box = self.machine(REAL)
        box.script("id", "echo 0")
        self.assertEqual(box.chosen(), box.system + " -IB")
        for flags, wanted in (("-IB", "-IB"), ("-I", "-I")):
            out = subprocess.run([sys.executable, flags, "-c", "import sys; sys.path.insert(0, "
                                  "sys.argv[1]); import t3; print(t3.PYTHON)", gs.SCRIPTS],
                                 capture_output=True, text=True, check=True).stdout
            self.assertEqual(ast.literal_eval(out), (sys.executable, wanted))

    def test_it_works_without_home(self):
        """The review server that a waiting Git command starts has none."""
        code = '. "$1"; printf %s "$HOST_PYTHON_ROOT"'
        out = subprocess.run(["bash", "-c", code, "sh", gs.REPO_ROOT + "/lib/host-python.sh"],
                             env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True).stdout
        import pwd
        self.assertEqual(out, pwd.getpwuid(os.getuid()).pw_dir + "/.local/lib/boxa/python")


class Installation(Base):
    def test_the_offer_says_everything_and_no_changes_nothing(self):
        box = self.machine(OLD)
        for answer in ("n\n", "\n", "\x04"):
            code, text = box.ask("offer", answer)
            self.assertEqual(code, 0)   # an answer, not a failure of install.sh
            for words in (f"{box.system} is Python 3.8.10", "https://github.com/astral-sh/"
                          "python-build-standalone/releases/download/20300101/cpython-9.9.1%2B",
                          "31 MB to download", "98 MB unpacked", f"{box.root}/{BUILD}",
                          "No system package", "Nothing was changed", "MCP servers, T3"):
                self.assertIn(words, text)
            self.assertFalse(os.path.exists(box.root) or os.path.exists(box.log))
            self.assertEqual(box.probe(), "declined")
            os.unlink(box.home + "/.config/boxa/host-python-declined")
        box.ask("offer", "n\n")
        proc = box.ensure("offer", "--yes")   # asked once per build
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))
        code, text = box.ask("enable", "y\n")  # until the owner names the step
        self.assertEqual((code, box.probe()), (0, "ok"), text)
        self.assertNotIn(".config/boxa/host-python-declined", box.tree())

    def test_it_installs_with_the_right_modes_and_touches_nothing_else(self):
        box = self.machine(OLD)
        uv = box.home + "/.local/share/uv/python/cpython-3.12"
        os.makedirs(uv)
        os.makedirs(box.home + "/.local/lib/boxa/keep-awake")
        system = box.tree(box.tmp + "/system")
        proc = box.ensure("offer", "--yes", umask=0o077)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("31 MB to download", proc.stdout)
        self.assertEqual((box.probe(), box.chosen()), ("ok", box.own() + " -I"))
        self.assertEqual(os.listdir(box.root), [BUILD])
        for path, mode in (("", 0o755), ("bin/python3.13", 0o755),
                           ("lib/python3.13/os.py", 0o644)):
            self.assertEqual(stat.S_IMODE(os.stat(f"{box.root}/{BUILD}/{path}").st_mode), mode)
        self.assertEqual((os.listdir(uv), box.tree(box.tmp + "/system")), ([], system))
        self.assertRegex(box.ensure("doctor").stdout, "Boxa's own; .* is Python 3.8.10")
        # The archive stays for the root-owned copies: no second download.
        self.assertEqual(box.ensure("fetch", box.tmp + "/again").returncode, 0)
        with open(box.tmp + "/again", "rb") as one, open(box.tmp + "/archive", "rb") as two:
            self.assertEqual(one.read(), two.read())
        with open(box.log) as fh:
            self.assertEqual(len(fh.readlines()), 1)
        # A damaged one is no choice, and the same step repairs it.
        os.unlink(box.own())
        self.assertEqual(box.probe(), "missing")
        self.assertEqual(box.ensure("offer", "--yes").returncode, 0)
        self.assertEqual(box.chosen(), box.own() + " -I")
        proc = box.ensure("remove")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(box.tree(), [".local", ".local/lib", ".local/lib/boxa",
                                      ".local/lib/boxa/keep-awake", ".local/share",
                                      ".local/share/uv", ".local/share/uv/python",
                                      ".local/share/uv/python/cpython-3.12"])

    def test_without_a_terminal_it_only_says_how(self):
        box = self.machine(OLD)
        proc = box.ensure("offer")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("boxa doctor --fix host-python", proc.stderr)
        proc = box.ensure("enable")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Not a terminal, so nothing was changed", proc.stdout)
        self.assertEqual(box.tree(), [])

    def test_a_wrong_checksum_is_not_unpacked(self):
        box = self.machine(OLD)
        box.pin(archive(), sha="0" * 64)
        box.script("tar", f"touch {box.tmp}/unpacked")
        proc = box.ensure("offer", "--yes")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("does not have the SHA-256 written in Boxa", proc.stderr)
        self.assertFalse(os.path.exists(box.tmp + "/unpacked"))
        self.assertEqual((os.listdir(box.root), box.probe()), ([], "missing"))
        self.assertIn("none: ", box.chosen())

    def test_a_failed_download_changes_nothing(self):
        box = self.machine(OLD)
        box.script("curl", "exit 6")
        proc = box.ensure("offer", "--yes")
        self.assertEqual((proc.returncode, os.listdir(box.root)), (1, []))
        self.assertIn("the download failed", proc.stderr)

    def test_an_archive_cannot_write_outside(self):
        box = self.machine(OLD)
        target = box.tmp + "/outside"
        for extra, words in (([("../evil", b"x")], "files outside"),
                             ([("python/../../evil", b"x")], "files outside"),
                             ([("/tmp/boxa-evil-absolute", b"x")], "files outside"),
                             ([("other/file", b"x")], "files outside"),
                             ([("python/out", b"", 0o777, target), ("python/out/evil", b"x")],
                              "could not be unpacked")):
            with self.subTest(extra[-1][0]):
                os.makedirs(target, exist_ok=True)
                box.pin(archive(extra))
                proc = box.ensure("offer", "--yes")
                self.assertEqual(proc.returncode, 1)
                self.assertIn(words, proc.stderr)
                self.assertEqual((os.listdir(target), os.listdir(box.root)), ([], []))
                self.assertFalse(os.path.lexists("/tmp/boxa-evil-absolute"))

    def test_a_build_that_does_not_run_here_is_not_kept(self):
        box = self.machine(OLD, data=archive([("python/bin/python3.13", b"#!/nonexistent\n", 0o755)]))
        proc = box.ensure("offer", "--yes")
        self.assertEqual((proc.returncode, os.listdir(box.root)), (1, []))
        self.assertIn("does not run on this machine", proc.stderr)

    def test_an_interrupted_installation_is_never_used(self):
        """At each slow step, killed and asked to end."""
        for signum in (signal.SIGKILL, signal.SIGTERM):
            for step in ("curl", "tar", "sync"):
                with self.subTest(step, signum=signum):
                    box = self.machine(OLD)
                    real = shutil.which(step)
                    if step != "curl":   # the listing of the archive comes first
                        box.script(step, f'case "$1" in -t*) exec {real} "$@";; esac\n{real} "$@"\n'
                                         f"touch {box.tmp}/there; sleep 30")
                    else:
                        box.script(step, f"touch {box.tmp}/there; sleep 30")
                    proc = subprocess.Popen(
                        [box.repo + "/scripts/ensure-host-python.sh", "offer", "--yes"],
                        env=box.env(), start_new_session=True, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL)
                    gd.wait_for(lambda: os.path.exists(box.tmp + "/there"))
                    time.sleep(0.1)
                    os.killpg(proc.pid, signum)
                    proc.wait(10)
                    self.assertEqual(box.probe(), "missing")
                    left = os.listdir(box.root)
                    self.assertEqual(left, [f".new.{proc.pid}"] if signum == signal.SIGKILL else [])
                    os.unlink(f"{box.bin}/{step}")
                    if step == "curl":
                        box.script("curl", 'while [ $# -gt 0 ]; do [ "$1" != -o ] || out="$2"; '
                                           f'shift; done; cat {box.tmp}/archive > "$out"')
                    self.assertEqual(box.ensure("offer", "--yes").returncode, 0)
                    self.assertEqual((os.listdir(box.root), box.probe()), ([BUILD], "ok"))

    def test_a_new_build_is_offered_and_the_old_one_works_until_then(self):
        box = self.machine(OLD)
        box.ensure("offer", "--yes")
        second, third = "9.9.2+20300201", "9.10.0+20300301"
        box.pin(archive([("python/new", b"2")]), second)
        self.assertEqual((box.probe(), box.chosen()), ("missing", box.own() + " -I"))
        self.assertIn("A newer build", box.ensure("offer").stdout)
        code, text = box.ask("offer", "n\n")
        self.assertIn(f"its own older build, {box.own()}", text)
        self.assertIn("keeps using", text)
        self.assertEqual((code, box.probe(), box.chosen()), (0, "declined", box.own() + " -I"))
        box.pin(archive([("python/new", b"3")]), third)   # the next one is asked again
        code, text = box.ask("offer", "y\n")
        self.assertEqual((code, box.probe(), box.chosen()), (0, "ok", box.own(third) + " -I"))
        # A running server may still start programs with the build before.
        self.assertEqual(sorted(os.listdir(box.root)), sorted([BUILD, third]))
        box.pin(archive([("python/new", b"4")]), "9.11.0+20300401")
        self.assertEqual(box.ensure("offer", "--yes").returncode, 0)
        self.assertEqual(sorted(os.listdir(box.root)), sorted([third, "9.11.0+20300401"]))

    def test_no_build_for_the_machine(self):
        box = self.machine(OLD)
        box.script("uname", "[ \"$1\" = -m ] && echo riscv64 || echo Linux")
        proc = box.ensure("offer", "--yes")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no Python build for this machine (Linux riscv64)", proc.stderr)


class Commands(Base):
    """Every host command, on a machine whose first python3 in PATH betrays
    its use."""

    COMMANDS = (["review.sh", "status"], ["review.sh", "git-guard", "status"],
                ["mcp-cli.sh", "list"], ["mcp-cli.sh", "catalog", "list"],
                ["ensure-mcp-onboarding.sh", "--non-interactive"],
                ["ensure-git-guard.sh", "doctor"], ["ensure-git-guard.sh", "probe"])

    def run_all(self, box):
        for name in ("docker-run.sh", "build.sh"):
            shutil.copy(os.path.join(gs.REPO_ROOT, name), box.repo)
        box.script("python3", f"echo \"$*\" >> {box.tmp}/used; exit 1")
        box.script("docker", "exit 1")
        out = {}
        for argv in self.COMMANDS:
            out[" ".join(argv)] = subprocess.run(
                [f"{box.repo}/scripts/{argv[0]}", *argv[1:]], env=box.env(), text=True, cwd="/",
                stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        for argv in (["t3", "--help"], ["review", "list"]):
            out["boxa " + argv[0]] = subprocess.run(
                [box.repo + "/docker-run.sh", *argv], env=box.env(), text=True, cwd="/",
                stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertFalse(os.path.exists(box.tmp + "/used"), "python3 of PATH was started")
        return out

    def test_they_use_the_system_python(self):
        for name, proc in self.run_all(self.machine(REAL)).items():
            self.assertNotIn("is off", proc.stderr, name)
            self.assertNotIn("Traceback", proc.stderr, name)

    def test_they_use_boxas_own(self):
        box = self.machine()
        box.ensure("offer", "--yes")
        for name, proc in self.run_all(box).items():
            self.assertNotIn("is off", proc.stderr, name)
            self.assertNotIn("Traceback", proc.stderr, name)

    def test_without_one_each_says_why(self):
        box = self.machine(OLD)
        for name, proc in self.run_all(box).items():
            if name.startswith("ensure-git-guard.sh"):   # nothing is protected here
                self.assertEqual((proc.returncode, proc.stderr), (0, ""))
                continue
            self.assertIn("is off: it needs Python 3.11 or newer on this machine, and "
                          f"{box.system} is Python 3.8.10.", proc.stderr, name)
            self.assertIn("boxa doctor --fix host-python", proc.stderr, name)
        for sub, code in (("start", 1), ("status", 0)):
            proc = subprocess.run([box.repo + "/scripts/agent-browser-broker.sh", sub, "boxa-x"],
                                  env=box.env(), text=True, capture_output=True, timeout=60)
            self.assertEqual("boxa agent-browser is off" in proc.stderr, code == 1)


# Started in the Container, or by Docker in one, with the image's own Python.
IN_CONTAINER = {"scripts/ensure-glab-config.sh", "scripts/git-protection.sh", "scripts/job.sh",
                "scripts/mcp-broker.sh", "scripts/mcp-run.sh", "scripts/review-submit.sh",
                "scripts/setup-claude.sh", "scripts/stage-mcp-secrets.sh"}
ALLOWED = {
    # The one place that knows the system Python, and the guard's own rule.
    "lib/host-python.sh": ["HOST_PYTHON_SYSTEM=/usr/bin/python3",
                           'if [ -z "$tools" ] || [ ! -x "$tools/usr/bin/python3" ]; then'],
    "scripts/git-guard.sh": ["_boxa_gg_python=/usr/bin/python3"],
    "scripts/review/guard.py": ['SYSTEM_PYTHON = "/usr/bin/python3"'],
    "scripts/review/guardhost.py": ['return os.path.join(layout.lib, "python", "bin", "python3")',
                                    '"Python build for this machine. Install or repair the python3 "'],
    # Started by the broker with the chosen interpreter, not by this line.
    "scripts/agent-browser-proxy.py": ["#!/usr/bin/env python3"],
    "scripts/agent-browser-summarize.py": ["#!/usr/bin/env python3"],
    # Names of programs, not calls.
    "scripts/mcp/catalog.py": ['if base in {"uvx", "uv", "python", "python3", "pipx"}:'],
    "scripts/mcp/classify.py": ['_PYTHON_LAUNCHERS = {"uvx", "uv", "python", "python3", "pipx"}'],
    "scripts/mcp/install.py": ['_PYTHON_LAUNCHERS = {"uvx", "uv", "python", "python3", "pipx"}'],
    "scripts/mcp/cli.py": ['python = {"uvx", "uv", "python", "python3", "pipx"}'],
    "scripts/mcp/lifecycle.py": ['python = {"uvx", "uv", "python", "python3", "pipx"}'],
    # `docker exec`: the Container's own.
    "scripts/t3_updates.py": [
        'return inside(cid, "t3_codex.py", "/usr/bin/python3", "-I", "-", *args,'],
    "scripts/t3-host-lab/codex_text.py": [
        'cmd = [*docker, "-e", "BOXA_T3_SCHEMA", cid, "/usr/bin/python3", "-IB",'],
    "scripts/t3-host-lab/controls.py": ['"/usr/bin/timeout", "-k", "1", "14", "/usr/bin/python3",'],
    "scripts/t3-host-lab/routing.py": [
        'sp.run(["docker","exec","-i","-u","node",cid,"/usr/bin/python3","-I","-c",code,'],
    "scripts/t3-host-lab/lab_activity.py": ['"/usr/bin/python3", "-IBS", "-c", WORKER_CHECK],'],
}
# The word where a program can stand: alone or in /usr/bin, and not in prose.
CALL = re.compile(r"""(?:^|[\s"'(`|;&!=]|/usr/bin/|/usr/local/bin/)"""
                  r"""(?:python3(?:\.\d+)?(?=["'`)]|\s+["'$<-]|\s*$)|python(?=\s+["'$<-]))""")


def host_files():
    names = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard",
                            "install.sh", "build.sh", "docker-run.sh", "lib", "scripts",
                            "completions", "keep-awake"], cwd=gs.REPO_ROOT, check=True,
                           capture_output=True, text=True).stdout.split()
    return [n for n in names if n not in IN_CONTAINER
            and not n.startswith(("scripts/jobs/", "scripts/hooks/"))
            # Its builds and browser runs work in disposable Inner containers. Only this one runs on the host.
            and (not n.startswith("scripts/t3-client/") or n.endswith("/lab_client.py"))
            and "/test_" not in n and not n.endswith((".md", ".go", ".png"))]


class Source(unittest.TestCase):
    maxDiff = None

    def test_no_host_script_names_a_python_itself(self):
        found, files = {}, host_files()
        self.assertGreater(len(files), 120)
        for name in files:
            with open(os.path.join(gs.REPO_ROOT, name), encoding="utf-8") as fh:
                text = fh.read()
            if name.endswith(".py"):   # a docstring starts nothing
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)):
                        text = text.replace(ast.get_docstring(node, clean=False) or "\0", "")
            for line in text.split("\n"):
                line = line.split("  # ")[0].strip()
                if CALL.search(line) and (line.startswith("#!") or not line.startswith("#")):
                    found.setdefault(name, []).append(line)
        self.assertEqual({n: r for n, r in found.items() if r != ALLOWED.get(n)}, {},
                         "use host_python (lib/host-python.sh), sys.executable or t3.PYTHON")

    def test_the_pattern_finds_a_new_call(self):
        for line in ('python3 - "$x" <<PY', 'exec python3 -I "$0"', "x | python3 -c '", "$(python3 <<'E'",
                     '["/usr/bin/python3", "-I"]', "#!/usr/bin/env python3", '"python3",',
                     "PYTHONPATH=x python3 -m mcp.cli", "python -c 1",
                     "sudo /usr/bin/python3 -c", "/usr/bin/python3.12 -c", "`python3 -V`"):
            self.assertTrue(CALL.search(line), line)

    def test_no_host_script_needs_python_or_git_in_windows(self):
        for name in host_files():
            with open(os.path.join(gs.REPO_ROOT, name), encoding="utf-8") as fh:
                self.assertNotRegex(fh.read(), r"(?i)\b(python3?|pyw?|git|winget|choco)\.exe\b", name)
        with open(os.path.join(gs.REPO_ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertIn("neither Python nor Git\ninstalled in Windows", fh.read())

    def test_the_minimum_is_written_once_and_fits_the_scripts(self):
        with open(os.path.join(gs.REPO_ROOT, "lib/host-python.conf")) as fh:
            conf = dict(line.strip().split("=", 1) for line in fh if "=" in line and line[0] != "#")
        self.assertEqual(sorted(conf), sorted([
            "min", "guard_min", "version", "build", "url", "x86_64-unknown-linux-gnu",
            "aarch64-unknown-linux-gnu", "x86_64-apple-darwin", "aarch64-apple-darwin"]))
        for name, row in conf.items():
            if "-" in name:
                self.assertRegex(row, r"^[0-9a-f]{64} \d{8} \d\d$")
        lowest = tuple(map(int, conf["min"].split(".")))
        guards = tuple(map(int, conf["guard_min"].split(".")))
        self.assertGreaterEqual(tuple(map(int, conf["version"].split(".")[:2])), lowest)
        from review import guardhost
        for name in host_files():
            path = os.path.join(gs.REPO_ROOT, name)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            if name.endswith(".py"):
                own = name.startswith("scripts/review/") and os.path.basename(name) in guardhost.MODULES
                ast.parse(text, name, feature_version=guards if own else lowest)
                self.assertNotRegex(text, r"version_info\s*[<>]", name)
            self.assertNotRegex(text, r"(?i)python 3\.\d+ or newer", name)

    def test_the_guard_uses_no_function_that_a_build_can_lack(self):
        """python-build-standalone until autumn 2025 had none of these."""
        from review import guardhost
        for name in guardhost.MODULES:
            with open(os.path.join(gs.SCRIPTS, "review", name)) as fh:
                self.assertNotRegex(fh.read(), r"\b(pidfd_\w+|memfd_create|copy_file_range|getrandom)\(")


if __name__ == "__main__":
    unittest.main()
