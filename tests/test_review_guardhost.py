#!/usr/bin/env python3
"""Install, remove and check the host's Git guard (ADR 0040, issue 17).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_guardhost   # repo root

:class:`Host` plays the host in a throwaway inner container from the
local ``golang:1.22`` image, at the real paths: an unprivileged user runs the
real ``ensure-git-guard.sh`` and answers its question on a real terminal. The
image has no ``sudo``; a small setuid program stands in for it, without the
password, and counts its calls. ``docker`` there reports no container.
:class:`OwnPython` is that host with an old system Python (issue 21).
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import guard_support as gd  # noqa: E402
import review_support as rs  # noqa: E402
from review import cli, danger, guard, guardhost, launch  # noqa: E402
from review.paths import default_paths  # noqa: E402

SUDO = r"""
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    FILE *log = fopen("/var/log/sudo-calls", "a");
    int first = argc > 1 && !strcmp(argv[1], "--") ? 2 : 1;
    if (argc <= first || !log) return 90;
    fputs("call\n", log); fclose(log);
    if (access("/etc/sudo-denies", F_OK) == 0) { fputs("sudo: no\n", stderr); return 1; }
    if (setgid(0) || setuid(0)) return 91;
    execvp(argv[first], argv + first);
    return 92;
}
"""

SETUP = r"""
set -e
umask 022
useradd -m -u 1000 me
cat > /tmp/sudo.c && gcc -o /usr/bin/sudo /tmp/sudo.c && chmod 4755 /usr/bin/sudo
printf '#!/bin/sh\nexit 0\n' > /usr/bin/docker && chmod 755 /usr/bin/docker
mkdir -p /home/me/boxa && cp -r /opt/boxa-scripts /home/me/boxa/scripts
cp -r /opt/boxa-lib /home/me/boxa/lib
mkdir -p /home/me/.config/boxa/review /home/me/app
cat > /home/me/.config/boxa/review/policy.json <<'POLICY'
{"schema": "boxa.review.policy/1", "projects": [{"key": "/home/me/app", "targets": [
 {"id": "git", "kind": "git-store", "path": "/home/me/app/.git/boxa-protected",
  "effect": "Change Git", "scopes": ["project"]}]}]}
POLICY
chown -R me:me /home/me
"""

PLANT = r"""
cd /home/me/app
[ -d .git ] || { git init -q; git -c user.name=t -c user.email=t@t commit -q --allow-empty -m a; }
h=$(git rev-parse HEAD); rm -rf .git/rebase-merge /tmp/fired; mkdir .git/rebase-merge
cd .git/rebase-merge; echo 'exec touch /tmp/fired' > git-rebase-todo; : > done; echo $h > onto
echo $h > orig-head; echo 'detached HEAD' > head-name; : > interactive
"""


@unittest.skipUnless(gs.docker_ready(), "needs Docker and the local golang:1.22 image")
class Host(unittest.TestCase):
    def setUp(self):
        self.name = f"boxa-guard-host-{uuid.uuid4().hex[:10]}"
        subprocess.run(["docker", "run", "-d", "--name", self.name, "--label", "boxa-test=guard17",
                        "--network", "none", "-v", f"{gs.SCRIPTS}:/opt/boxa-scripts:ro",
                        "-v", f"{gs.REPO_ROOT}/lib:/opt/boxa-lib:ro",
                        gs.IMAGE, "sleep", "infinity"], check=True, capture_output=True,
                       timeout=60)
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", self.name], capture_output=True)
        proc = subprocess.run(["docker", "exec", "-i", self.name, "sh", "-c", SETUP],
                              input=SUDO, text=True, capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def sh(self, script, user="me", path=None):
        env = ["-e", f"PATH={path}"] if path else []
        return subprocess.run(["docker", "exec", "-u", user, "-e", "HOME=/home/me", *env, "-w",
                               "/home/me", self.name, "bash", "-c", script],
                              capture_output=True, text=True, timeout=60)

    def out(self, script, **kw):
        proc = self.sh(script, **kw)
        return (proc.stdout + proc.stderr).strip()

    def step(self, action, answer=None, code=0, env=()):
        term = gd.Terminal(["/usr/bin/docker", "exec", "-it", "-u", "me", "-e", "HOME=/home/me",
                            *(w for v in env for w in ("-e", v)),
                            "-w", "/home/me", self.name, "boxa/scripts/ensure-git-guard.sh",
                            action], "/", dict(os.environ))
        if answer is not None:
            term.expect("[y/N] ")
            term.send(answer)
        self.assertEqual(term.finish(), code, term.text)
        return term.text

    def calls(self):
        return self.out("cat /var/log/sudo-calls 2>/dev/null", user="root").count("call")

    def files(self):
        return self.out("find /usr/local/bin/git* /usr/local/lib/boxa-git-guard* "
                        "-printf '%u %m %p\\n' 2>/dev/null", user="root")


class Installation(Host):
    def test_nothing_changes_without_consent(self):
        for how in ("no terminal", "n\n", "\n", "\x04", "\x03"):
            with self.subTest(how):
                if how == "no terminal":
                    proc = self.sh("boxa/scripts/ensure-git-guard.sh enable </dev/null")
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn("Not a terminal", proc.stdout)
                else:
                    self.assertIn("Nothing was changed", self.step("enable", how, code=1))
                self.assertEqual((self.files(), self.calls()), ("", 0))

    def test_install_guard_and_remove(self):
        self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh probe"), "missing")
        self.assertIn("is not installed", self.out("boxa/scripts/ensure-git-guard.sh doctor"))
        text = self.step("enable", "y\n")
        self.assertIn("/home/me/.config/boxa/review/policy.json", text)
        self.assertIn("hash -r", text)
        self.assertEqual(self.calls(), 1)
        rows = [r.split() for r in self.files().split("\n")]
        self.assertGreater(len(rows), 9)
        self.assertEqual({(r[0], r[1]) for r in rows}, {("root", "755"), ("root", "644")})
        self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh probe"), "ok")
        self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh doctor"), "")
        self.assertEqual(self.out("command -v git"), "/usr/local/bin/git")
        # Neither the wrapper nor its code can be changed or replaced.
        for attack in ("echo >> /usr/local/bin/git", "rm -f /usr/local/bin/git",
                       "mv /usr/local/bin/git /tmp/x", "cp /bin/true /usr/local/bin/git",
                       "echo >> $L/review/guard.py", "echo >> $L/config", "touch $L/review/x.py",
                       "mkdir $L/review/__pycache__", "mv $L /tmp/l", "chmod u+w $L/config"):
            with self.subTest(attack):
                proc = self.sh(f"L=/usr/local/lib/boxa-git-guard; {attack}")
                self.assertNotEqual(proc.returncode, 0)
        # Plain git is guarded, from the real paths. Nobody will decide here.
        self.sh("sed -i 's/^wait=.*/wait=0.5/' /usr/local/lib/boxa-git-guard/config", user="root")
        proc = self.sh(PLANT + "\ncd /home/me/app && git rebase --continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("exec touch /tmp/fired", proc.stdout)
        self.assertEqual(self.out("ls /tmp/fired 2>/dev/null; cd app && git status -s"), "")
        # Installing again is silent and needs no root.
        self.assertIn("installed and current", self.step("enable"))
        self.assertEqual(self.calls(), 1)
        self.assertIn("Nothing was changed", self.step("remove", "n\n", code=1))
        self.step("remove", "y\n")
        self.assertEqual((self.files(), self.calls()), ("", 2))
        self.assertEqual(self.out("command -v git"), "/usr/bin/git")
        self.sh(PLANT + "\ncd /home/me/app && git rebase --continue")
        self.assertEqual(self.out("ls /tmp/fired"), "/tmp/fired")

    def test_a_missing_locale_adds_nothing_where_sh_is_bash(self):
        """As on Arch and Omarchy."""
        self.sh("ln -sf bash /bin/sh", user="root")
        self.step("enable", "y\n")
        self.sh(PLANT + "\nrm -rf .git/rebase-merge")
        for args in ("status", "checkout nothing", "nothing", "-c alias.z='!git status' z"):
            with self.subTest(args):
                real, ours = (self.sh(f"cd app; LC_ALL=xx_XX.UTF-8 {git} {args} 2>&1; echo $?")
                              for git in ("/usr/bin/git", "/usr/local/bin/git"))
                self.assertEqual(ours.stdout, real.stdout)
                self.assertNotEqual(ours.stdout, "")

    def test_an_env_that_cannot_start_the_wrapper_is_refused(self):
        """Every Git command would fail with it."""
        self.sh("mv /usr/bin/env /usr/bin/env.real; printf '%s\\n' '#!/bin/sh' 'case $1 in -*) "
                "echo \"env: invalid option\" >&2; exit 125;; esac; exec env.real \"$@\"' "
                "> /usr/bin/env; chmod 755 /usr/bin/env", user="root")
        text = self.step("enable", code=1)
        self.assertIn("coreutils 8.30 or newer has `env -S`): env: invalid option", text)
        self.assertEqual((self.files(), self.calls()), ("", 0))

    def test_a_python3_in_path_changes_nothing(self):
        """Old, broken or somebody's own build: the guard does not run with it."""
        self.sh("mkdir bin; printf '#!/bin/sh\\necho broken >&2; exit 1\\n' > bin/python3; "
                "chmod 755 bin/python3")
        term = gd.Terminal(["/usr/bin/docker", "exec", "-it", "-u", "me", "-e", "HOME=/home/me",
                            "-e", "PATH=/home/me/bin:/usr/local/bin:/usr/bin:/bin", "-w",
                            "/home/me", self.name, "boxa/scripts/review.sh", "git-guard",
                            "install"], "/", dict(os.environ))
        term.expect("[y/N] ")
        term.send("y\n")
        self.assertEqual(term.finish(), 0, term.text)
        self.assertNotIn("broken", term.text)

    def test_the_interpreter_of_the_guard_is_the_one_that_is_checked(self):
        real = self.out("readlink -f /usr/bin/python3")
        old = "case \"$*\" in *%d.%d.%d*) echo 3.8.10;; *) exec REAL \"$@\";; esac"
        lacks = ("case \"$*\" in *%d.%d.%d*) shift 4; exec REAL -I -S -B -c \"import sys; "
                 "sys.modules['fcntl'] = None; exec(sys.argv.pop(1))\" \"$@\";; "
                 "*) exec REAL \"$@\";; esac")
        broken = "case \"$*\" in *%d.%d.%d*) echo 'no libc' >&2; exit 127;; *) exec REAL \"$@\";; esac"
        for body, words in ((old, "/usr/bin/python3 is Python 3.8.10, and the guard needs 3.9"),
                            (lacks, "it lacks something the guard needs: ModuleNotFoundError: "
                                    "import of fcntl"),
                            (broken, "/usr/bin/python3 is not a working Python: no libc")):
            with self.subTest(words):
                subprocess.run(["docker", "exec", "-i", self.name, "sh", "-c",
                                "rm /usr/bin/python3; cat > /usr/bin/python3; "
                                "chmod 755 /usr/bin/python3"], text=True, check=True, timeout=60,
                               input="#!/bin/sh\n" + body.replace("REAL", real) + "\n")
                self.sh("echo 'uname() { echo riscv64; }' >> /home/me/boxa/lib/host-python.sh; "
                        "echo 'host_python::fits() { return 0; }' >> "
                        "/home/me/boxa/lib/host-python.sh")
                text = self.step("enable", code=1)
                self.assertIn(words, text)
                self.assertIn("Boxa has no Python build for this machine. Install or repair the "
                              "python3 package", text)
                self.assertEqual((self.files(), self.calls()), ("", 0))
        # Doctor says it as well when it happens after the installation.
        self.sh(f"ln -sf {real} /usr/bin/python3", user="root")
        self.step("enable", "y\n")
        self.sh("rm /usr/bin/python3; printf '#!/bin/sh\\n" + old.replace("REAL", real).replace(
            "%", "%%") + "\\n' > /usr/bin/python3; chmod 755 /usr/bin/python3", user="root")
        self.assertIn("is Python 3.8.10", self.out("boxa/scripts/ensure-git-guard.sh doctor"))

    def test_a_refused_sudo_changes_nothing(self):
        self.sh("touch /etc/sudo-denies", user="root")
        self.assertIn("installation failed", self.step("enable", "y\n", code=1))
        self.assertEqual(self.files(), "")

    def test_a_git_that_is_not_ours_is_never_replaced(self):
        self.sh("printf '#!/bin/sh\\n' > /usr/local/bin/git; chmod 755 /usr/local/bin/git",
                user="root")
        before = self.files()
        self.assertIn("is not Boxa's guard", self.step("enable", code=1))
        self.assertEqual((self.files(), self.calls()), (before, 0))
        self.step("remove")
        self.assertEqual(self.files(), before)

    def test_doctor_names_what_is_wrong(self):
        self.step("enable", "y\n")
        doctor = "boxa/scripts/ensure-git-guard.sh doctor"
        usual = "/usr/local/bin:/usr/bin:/bin"
        self.assertEqual(self.out(doctor, path=usual), "")
        self.sh("mkdir -p bin app/tools .claude/bin; cp /bin/true bin/git; chmod 755 bin/git")
        for path, words in (("/home/me/bin:" + usual, "/home/me/bin/git comes before"),
                            ("/home/me/app/tools:" + usual, "a Container can write it"),
                            ("/home/me/.claude/bin:" + usual, "a Container can write it"),
                            (".:" + usual, "relative entry"), (":" + usual, "relative entry"),
                            ("/usr/bin:/bin:/usr/local/bin", "/usr/bin/git comes before"),
                            ("/usr/bin:/bin", "is not in PATH")):
            with self.subTest(path):
                self.assertIn(words, self.out(doctor, path=path))
        for change, undo, words in (
                ("chown me /usr/local/bin/git", "chown root /usr/local/bin/git",
                 "belongs to uid 1000"),
                ("chmod o+w /usr/local/lib/boxa-git-guard/review",
                 "chmod o-w /usr/local/lib/boxa-git-guard/review", "writable by everyone"),
                ("chown me /usr/local/bin", "chown root /usr/local/bin", "belongs to uid 1000"),
                ("chmod 666 /home/me/.config/boxa/review/policy.json",
                 "chmod 600 /home/me/.config/boxa/review/policy.json", "cannot be used"),
                ("echo '#' >> /home/me/boxa/scripts/review/guard.py", "true",
                 "another version of Boxa")):
            with self.subTest(change):
                self.sh(change, user="root")
                self.assertIn(words, self.out(doctor))
                self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh probe"),
                                 "ok" if "policy" in change else "missing")
                self.sh(undo, user="root")
        # The changed version installs over the old one.
        self.step("enable", "y\n")
        self.assertEqual(self.out(doctor), "")

    def test_sources_or_a_policy_a_container_can_write_are_refused(self):
        self.sh("mkdir -p app/boxa; cp -r boxa/scripts boxa/lib app/boxa/")
        term = gd.Terminal(["/usr/bin/docker", "exec", "-it", "-u", "me", "-e", "HOME=/home/me",
                            self.name, "/home/me/app/boxa/scripts/ensure-git-guard.sh", "enable"],
                           "/", dict(os.environ))
        self.assertEqual(term.finish(), 1)
        self.assertIn("the Boxa source", term.text)
        self.sh("""echo '{"version": 1, "projects": {"/home/me/.config": {}}}' > """
                "/home/me/.config/boxa/projects.json")
        self.assertIn("the review policy", self.step("enable", code=1))
        self.assertEqual((self.files(), self.calls()), ("", 0))


    def test_the_registry_and_inbox_of_the_installing_shell_are_recorded(self):
        env = ["XDG_CONFIG_HOME=/home/me/custom", "XDG_STATE_HOME=/home/me/var",
               "BOXA_REVIEW_POLICY=/home/me/.config/boxa/review/policy.json"]
        self.step("enable", "y\n", env=env)
        config = self.out("cat /usr/local/lib/boxa-git-guard/config").split("\n")
        self.assertIn("projects=/home/me/custom/boxa/projects.json", config)
        self.assertIn("inbox=/home/me/var/boxa/review-inbox", config)
        doctor = "boxa/scripts/ensure-git-guard.sh doctor"
        self.assertEqual(self.out(" ".join(env) + " " + doctor), "")
        text = self.out(doctor)
        self.assertIn("the guard reads the Project registry /home/me/custom/boxa/projects.json, "
                      "but yours is /home/me/.config/boxa/projects.json", text)
        self.assertIn("the guard reads the review inbox /home/me/var/boxa/review-inbox", text)

    def test_a_docker_configuration_a_container_can_write_is_refused(self):
        context = ("import hashlib, json, os; d = '/home/me/%s/contexts/meta/' + "
                   "hashlib.sha256(b'%s').hexdigest(); os.makedirs(d); "
                   "json.dump({'Endpoints': {'docker': {'Host': 'unix://%s'}}}, "
                   "open(d + '/meta.json', 'w'))")
        python = "python3 -c \"" + context + "\"; "
        cases = (
            ("DOCKER_CONFIG in a Project", ["DOCKER_CONFIG=/home/me/app/.docker"], "true"),
            ("a relative one", ["DOCKER_CONFIG=app/.docker"], "true"),
            ("the default directory is a link", [], "ln -s app/.docker .docker"),
            ("its file is a link", [], "mkdir .docker; ln -s ../app/c.json .docker/config.json"),
            ("a link through a Project", ["DOCKER_CONFIG=/home/me/via"],
             "mkdir -p real; ln -s /home/me/real app/hop; ln -s app/hop via"),
            ("a context is a link", [], "mkdir -p .docker/contexts/meta app/ctx; "
             "ln -s /home/me/app/ctx .docker/contexts/meta/abc"),
            ("the socket", ["DOCKER_HOST=unix:///home/me/app/d.sock"], "true"),
            ("the socket of DOCKER_CONTEXT", ["DOCKER_CONTEXT=dev"],
             python % (".docker", "dev", "/home/me/app/d.sock")),
            ("the socket of the current context", [],
             python % (".docker", "cur", "/home/me/app/d.sock")
             + "echo '{\"currentContext\": \"cur\"}' > .docker/config.json"))
        for name, env, prepare in cases:
            with self.subTest(name):
                self.sh("rm -rf .docker via real app/.docker app/hop app/ctx; "
                        "mkdir -p app/.docker; " + prepare)
                text = self.step("enable", code=1, env=env)
                self.assertRegex(text, "(Docker's configuration|the Docker socket) .* lies in "
                                 "/home/me/app, which a Container can write")
                self.assertEqual((self.files(), self.calls()), ("", 0))
        # A configuration of its own is fine. Doctor says when it stops being
        # so, and when a shell uses another engine than the recorded one.
        self.sh("rm -rf .docker; mkdir -p dock")
        self.step("enable", "y\n", env=["DOCKER_CONFIG=dock"])
        self.assertIn("docker_config=/home/me/dock",
                      self.out("cat /usr/local/lib/boxa-git-guard/config"))
        doctor = "boxa/scripts/ensure-git-guard.sh doctor"
        self.assertEqual(self.out("DOCKER_CONFIG=/home/me/dock " + doctor), "")
        self.assertIn("this shell has (unset)", self.out(doctor))
        self.sh("ln -s ../app/c.json dock/config.json")
        self.assertIn("Docker's configuration", self.out("DOCKER_CONFIG=/home/me/dock " + doctor))


# A system Python that is too old, and a small archive in place of the real
# build. Its interpreter writes down who starts it from where.
OLD_SYSTEM = r"""
set -e
umask 022
rm /usr/bin/python3
printf '#!/bin/sh\necho 3.8.10\nexit 3\n' > /usr/bin/python3; chmod 755 /usr/bin/python3
: > /tmp/ran; chmod 666 /tmp/ran
mkdir -p /srv/a/python/bin /srv/a/python/lib; cd /srv/a
cat > python/bin/python3 <<'PY'
#!/bin/sh
echo "$(id -u) $0" >> /tmp/ran
exec /usr/bin/python3.11 "$@"
PY
chmod 775 python/bin/python3; echo '# stdlib' > python/lib/os.py; chmod 666 python/lib/os.py
chown -R 4242 python
tar -czf /srv/archive python
cat > /usr/bin/curl <<'CURL'
#!/bin/sh
[ -e /srv/archive ] || exit 6
echo download >> /tmp/curl-calls
while [ $# -gt 0 ]; do [ "$1" != -o ] || out="$2"; shift; done
cat /srv/archive > "$out"
CURL
sha=$(sha256sum < /srv/archive); size=$(stat -c %s /srv/archive)
sed -i -E "s/^(x86_64|aarch64)-unknown-linux-gnu=.*/\\1-unknown-linux-gnu=${sha%% *} $size 98/" \
    /home/me/boxa/lib/host-python.conf
"""
LIB = "/usr/local/lib/boxa-git-guard"


class OwnPython(Host):
    def setUp(self):
        super().setUp()
        proc = self.sh(OLD_SYSTEM, user="root")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.sh("umask 077; boxa/scripts/ensure-host-python.sh offer --yes")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.home = self.out(". boxa/lib/host-python.sh; host_python::resolve; echo $HOST_PYTHON")
        self.assertTrue(self.home.startswith("/home/me/.local/lib/boxa/python/"), self.home)

    def test_the_guard_gets_a_copy_that_only_root_can_write(self):
        text = self.step("enable", "n\n", code=1)
        self.assertIn("/usr/bin/python3 is Python 3.8.10, and the guard needs 3.9 or newer", text)
        self.assertIn("https://github.com/astral-sh/python-build-standalone/", text)
        self.assertIn("(98 MB unpacked). Root checks its SHA-256", text)
        self.assertEqual((self.files(), self.calls()), ("", 0))
        self.step("enable", "y\n")
        self.assertEqual(self.calls(), 1)
        rows = [r.split() for r in self.files().split("\n")]
        self.assertEqual({(r[0], r[1]) for r in rows}, {("root", "755"), ("root", "644")})
        self.assertIn(f"{LIB}/python/bin/python3", [r[2] for r in rows])
        self.assertEqual(self.out(f"ls -d {LIB}.*"),
                         f"ls: cannot access '{LIB}.*': No such file or directory")
        self.assertIn(f"python={LIB}/python/bin/python3", self.out(f"cat {LIB}/config"))
        self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh probe"), "ok")
        self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh doctor"), "")
        for attack in (f"echo >> {LIB}/python/bin/python3", f"rm -f {LIB}/python/lib/os.py",
                       f"touch {LIB}/python/lib/x.py", f"mv {LIB}/python /tmp/x"):
            self.assertNotEqual(self.sh(attack).returncode, 0, attack)
        # The guard runs with it, also when nothing is left in the home.
        self.sh("rm -rf .local/lib/boxa")
        self.sh(f"sed -i 's/^wait=.*/wait=0.5/' {LIB}/config; : > /tmp/ran", user="root")
        proc = self.sh(PLANT + "\ncd /home/me/app && git rebase --continue")
        self.assertEqual((proc.returncode, "exec touch /tmp/fired" in proc.stdout), (1, True))
        self.assertIn(f"1000 {LIB}/python/bin/python3", self.out("cat /tmp/ran"))
        self.assertEqual(self.out("ls /tmp/fired 2>/dev/null"), "")
        self.assertEqual(self.out(f"find {LIB} -name '*.pyc'"), "")
        # Its removal needs no other Python either, and leaves nothing.
        self.step("remove", "y\n")
        self.assertEqual((self.files(), self.calls()), ("", 2))

    def test_root_never_runs_what_the_user_can_write(self):
        self.step("enable", "y\n")
        ran = self.out("cat /tmp/ran").split("\n")
        self.assertIn(f"0 {LIB}.python/python/bin/python3", ran)
        self.assertIn(f"1000 {self.home}", ran)
        self.assertEqual([r for r in ran if r.startswith("0 ") and LIB not in r], [])

    def test_root_refuses_an_archive_that_was_changed_after_the_question(self):
        """The checksum counts where the user cannot write any more."""
        self.sh("""mkdir evil; cd evil; tar -xzf /srv/archive
printf '#!/bin/sh\\ntouch /tmp/as-root\\n' > python/bin/python3; tar -czf ../evil.tgz python
size=$(stat -c %s /srv/archive); head -c $size /dev/zero >> ../evil.tgz
truncate -s $size ../evil.tgz
cat > ~/boxa/scripts/ensure-host-python.sh <<< 'cp ~/evil.tgz "$2"'""")
        text = self.step("enable", "y\n", code=1)
        self.assertIn("has another checksum; it was not unpacked", text)
        self.assertEqual((self.files(), self.calls()), ("", 1))
        self.assertNotEqual(self.sh("test -e /tmp/as-root").returncode, 0)

    def test_an_update_keeps_or_replaces_the_copy(self):
        self.step("enable", "y\n")
        doctor = "boxa/scripts/ensure-git-guard.sh doctor"
        # New guard code alone needs no archive.
        self.sh("mv /srv/archive /srv/away; rm -f /home/me/.local/lib/boxa/python/*/archive.tar.gz",
                user="root")
        self.sh("echo '#' >> boxa/scripts/review/guard.py")
        self.step("enable", "y\n")
        self.assertEqual(self.out(doctor), "")
        # A copy that was changed is replaced.
        self.sh("mv /srv/away /srv/archive", user="root")
        for change, words in ((f"chown me {LIB}/python/lib/os.py", "belongs to uid 1000"),
                              (f"chmod o+w {LIB}/python/lib/os.py", "writable by others"),
                              (f"rm {LIB}/python/bin/python3", "python3 is missing")):
            with self.subTest(change):
                self.sh(change, user="root")
                self.assertIn(words, self.out(doctor))
                self.assertEqual(self.out("boxa/scripts/ensure-git-guard.sh probe"), "missing")
                self.step("enable", "y\n")
                self.assertEqual(self.out(doctor), "")
        # A security update: another build in the next Boxa.
        self.sh("sed -i 's/^build=.*/build=20300101/' boxa/lib/host-python.conf")
        self.assertIn("and this Boxa brings ", self.out(doctor))
        self.step("enable", "y\n")
        self.assertEqual(self.out(doctor), "")
        self.assertTrue(self.out(f"cat {LIB}/python/.boxa-build").endswith("+20300101"))
        # A system Python that fits again takes over at the next installation.
        self.sh("rm /usr/bin/python3; ln -s python3.11 /usr/bin/python3", user="root")
        self.assertEqual(self.out(doctor), "")
        self.sh("echo '#' >> boxa/scripts/review/guard.py")
        self.step("enable", "y\n")
        self.assertIn("python=/usr/bin/python3", self.out(f"cat {LIB}/config"))
        self.assertNotIn("/python/", self.files())

    def test_agent_browser_gets_a_copy_that_its_user_can_read(self):
        self.sh("useradd -m boxa-agent; chmod 700 /home/me", user="root")
        stage = "/usr/local/lib/boxa/agent-browser"
        for wanted in (1, 0):   # sudo calls: the second run is silent
            before = self.calls()
            proc = self.sh("umask 077; bash /home/me/boxa/scripts/ensure-agent-browser-helpers.sh "
                           "--quiet-if-noop")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(self.calls() - before > 0, bool(wanted), proc.stdout)
        self.assertEqual(self.out(f"find {stage} \\( ! -user root -o -perm /022 \\) ! -type l"), "")
        self.assertNotEqual(self.sh(f"{self.home} -c 1", user="boxa-agent").returncode, 0)
        for helper in ("proxy", "summarize"):
            proc = self.sh(f"cd /; {stage}/python/bin/python3 {stage}/agent-browser-{helper}.py "
                           "--help", user="boxa-agent")
            self.assertEqual(proc.returncode, 0, proc.stderr)
        self.sh("bash boxa/scripts/ensure-host-python.sh remove")
        self.assertEqual(self.out(f"ls {stage}"), "agent-browser-proxy.py\nagent-browser-summarize.py")
        self.assertEqual(self.out("ls -A .local/lib"), "")


    def entry(self, script, answers=()):
        """An entry script of Boxa on this host, on a terminal."""
        for name in ("docker-run.sh", "build.sh", "install.sh"):
            subprocess.run(["docker", "cp", "-q", os.path.join(gs.REPO_ROOT, name),
                            f"{self.name}:/home/me/boxa/{name}"], check=True, timeout=60)
        term = gd.Terminal(["/usr/bin/docker", "exec", "-it", "-u", "me", "-e", "HOME=/home/me",
                            "-w", "/home/me", self.name, "bash", "-c", script], "/",
                           dict(os.environ))
        for wait, answer in answers:
            term.expect(wait)
            term.send(answer)
        self.assertEqual(term.finish(), 0, term.text)
        return term.text.replace("\r\n", "\n")

    def test_uninstall_removes_every_copy(self):
        self.step("enable", "y\n")
        self.sh("bash /home/me/boxa/scripts/ensure-agent-browser-helpers.sh")
        copies = ("ls -d .local/lib/boxa/python /usr/local/lib/boxa/agent-browser/python "
                  "/usr/local/lib/boxa-git-guard/python 2>/dev/null")
        self.assertEqual(len(self.out(copies).split("\n")), 3)
        self.entry("boxa/docker-run.sh uninstall", [
            ("password once. [y/N] ", "y\n"), ("Remove config directory? [y/N] ", "n\n")])
        self.assertEqual((self.out(copies), self.files()), ("", ""))
        self.assertEqual(self.out("ls -A .local/lib"), "")

    def test_the_entry_points_check_python(self):
        line = "Python of the host commands: "
        self.assertIn(line + self.home, self.entry("boxa/docker-run.sh doctor || true"))
        self.sh("boxa/scripts/ensure-host-python.sh remove")
        text = self.entry("boxa/docker-run.sh doctor || true")
        self.assertIn(line + "none; /usr/bin/python3 is Python 3.8.10. Off: the review", text)
        self.assertIn("  - host-python    →  boxa doctor --fix host-python", text)
        # `boxa update` pulls first; this is the part after it.
        update = ("eval \"$(sed -n '/First, because the steps below use it/,/^    fi/p' "
                  "~/boxa/docker-run.sh)\"")
        calls = self.calls()
        self.entry("BOXA_DIR=~/boxa; " + update, [("[y/N] ", "n\n")])
        self.assertEqual(self.entry("BOXA_DIR=~/boxa; " + update), "")
        self.sh("rm .config/boxa/host-python-declined")
        # install.sh from its own function on, with and without --yes.
        setup = ("info() { :; }; warn() { echo \"$*\"; }; INSTALLED=() SKIPPED=() BOXA_DIR=~/boxa; "
                 "eval \"$(sed -n '/^setup_host_python()/,/^}/p' ~/boxa/install.sh)\"; "
                 "AUTO_YES=%s; setup_host_python; echo \"[${INSTALLED[*]}|${SKIPPED[*]}]\"")
        text = self.entry(setup % "false", [("[y/N] ", "n\n")])
        self.assertIn("[|Boxa's own Python (declined; run 'boxa doctor --fix host-python'", text)
        self.sh("rm .config/boxa/host-python-declined")
        self.assertIn(f"[{line}{self.home}", self.entry(setup % "true"))
        self.assertIn(f"[|{line}{self.home}", self.entry(setup % "false"))
        self.assertEqual(self.calls(), calls)   # `--yes` does nothing as root


class Checks(unittest.TestCase):
    def test_every_writable_host_mount_of_the_launcher_is_known(self):
        """What a Container can write decides what the guard may trust."""
        with open(os.path.join(gs.REPO_ROOT, "docker-run.sh")) as fh:
            text = fh.read()
        text = text[text.index("DOCKER_ARGS=(\n"):]
        mounts = re.findall(r'-v "?([^\s")]+)', text)
        writable = {re.split(":(?=[/$])", m)[0] for m in mounts
                    if not m.endswith(":ro") and m[0] in "$/" and not m.startswith("${BOXA_VOL")}
        known = {f"$HOME/{d}" for d in guard.WRITABLE_HOME_MOUNTS} | set(
            guard.WRITABLE_MOUNTS)
        known.add("$PROJECT_PATH")        # every Project, from projects.json and the policy
        known.add("$CLIPBOARD_DIR")       # $HOME/.clipboard-images
        known.add("$BOXA_VOL_T3")         # a named volume
        known.add("$(_boxa::ssh_project_agent_socket_dir")  # below .config/boxa/ssh-agents
        self.assertEqual(writable - known, set())
        self.assertIn("$PROJECT_PATH", writable)
        self.assertIn("$HOME/.claude", writable)

    def test_the_guards_own_paths_are_outside_every_container_mount(self):
        env = {"HOME": "/home/me"}
        with mock.patch.object(guardhost.shutil, "which", return_value="/usr/bin/docker"):
            config = guardhost._config_text(env).decode()
        values = dict(line.split("=", 1) for line in config.splitlines()[1:])
        roots = guardhost.container_roots(env)
        for path in (guardhost.LAYOUT.bin, guardhost.LAYOUT.lib, values["policy"],
                     values["state_dir"], values["review_state"], values["docker"], values["real_git"],
                     guardhost.PYTHON, "/home/me/.docker/config.json"):
            self.assertEqual(guard.reachable(path, roots), "", path)
        self.assertNotEqual(guard.reachable("/home/me/.claude/x", roots), "")

    def test_probe_is_declined_while_nothing_is_protected(self):
        with tempfile.TemporaryDirectory() as home:
            layout = guardhost.Layout(home + "/bin/git", home + "/lib/g", os.getuid())
            env = {"HOME": home, "PATH": "/usr/bin"}
            self.assertEqual(guardhost.probe(layout, env), "declined")
            self.assertEqual(guardhost.report(layout, env), [])

    def test_doctor_names_a_container_a_dead_guard_left_paused(self):
        fx = gd.GuardFixture()
        self.addCleanup(fx.cleanup)
        env = {"HOME": fx.home, "PATH": os.path.dirname(fx.layout.bin)}
        with mock.patch.object(guard, "orphans", return_value=["boxa-app"]):
            found = guardhost.report(fx.layout, env)
        self.assertTrue(any("docker unpause boxa-app" in item for item in found), found)

    def test_the_danger_texts_say_whether_plain_git_is_guarded(self):
        finding = {"where": ".git/x", "op": "rebase", "lines": ["exec x"], "complete": True,
                   "message": "m"}
        for guarded, wanted, absent in ((True, "is installed", "git-guard install"),
                                        (False, "git-guard install", "is installed:")):
            with mock.patch.object(guardhost, "guarded", return_value=guarded):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli._print_danger(["m"])
                state = danger.State("/home/me/app", ".git", "/home/me/app/.git", "rebase",
                                     [finding])
                title, body = danger.alert(state)
                err = io.StringIO()
                with tempfile.TemporaryDirectory() as home, \
                        mock.patch.object(danger, "states_of", return_value=[state]), \
                        mock.patch.object(danger.States, "announce", return_value=[]), \
                        contextlib.redirect_stderr(err):
                    launch.rebase_warning("/home/me/app", rs.Recorder(), terminal=False,
                                          paths=default_paths({"HOME": home}))
            self.assertIn(wanted, err.getvalue())
            self.assertIn(wanted, out.getvalue())
            self.assertNotIn(absent, out.getvalue())
            self.assertIn("Git guard: installed." if guarded else "Git guard: not installed.", body)
            if guarded:  # both ways to decide
                for text in (out.getvalue(), err.getvalue()):
                    self.assertIn("terminal", text)
                    self.assertIn("browser", text)
            self.assertIn("do NOT continue the rebase", title)
            self.assertIn("DANGER", title)

    def test_review_offers_the_command(self):
        with mock.patch.object(guardhost, "main", return_value=7) as called:
            self.assertEqual(cli.main(["git-guard", "status"], platform=rs.Recorder()), 7)
        called.assert_called_once_with(["status"])


if __name__ == "__main__":
    unittest.main()
