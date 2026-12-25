#!/usr/bin/env python3
"""Install, remove and check the host's Git guard (ADR 0040, issue 17).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_guardhost   # repo root

:class:`Installation` plays the host in a throwaway inner container from the
local ``golang:1.22`` image, at the real paths: an unprivileged user runs the
real ``ensure-git-guard.sh`` and answers its question on a real terminal. The
image has no ``sudo``; a small setuid program stands in for it, without the
password, and counts its calls. ``docker`` there reports no container.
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
from review import cli, guard, guardhost, launch, service  # noqa: E402

SUDO = r"""
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    FILE *log = fopen("/var/log/sudo-calls", "a");
    if (argc < 3 || strcmp(argv[1], "--") || !log) return 90;
    fputs("call\n", log); fclose(log);
    if (access("/etc/sudo-denies", F_OK) == 0) { fputs("sudo: no\n", stderr); return 1; }
    if (setgid(0) || setuid(0)) return 91;
    execv(argv[2], argv + 2);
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
class Installation(unittest.TestCase):
    def setUp(self):
        self.name = f"boxa-guard-host-{uuid.uuid4().hex[:10]}"
        subprocess.run(["docker", "run", "-d", "--name", self.name, "--label", "boxa-test=guard17",
                        "--network", "none", "-v", f"{gs.SCRIPTS}:/opt/boxa-scripts:ro",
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
                text = self.step("enable", code=1)
                self.assertIn(words, text)
                self.assertIn("Install or repair the python3 package", text)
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
        self.sh("mkdir -p app/boxa; cp -r boxa/scripts app/boxa/")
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
                title, body = service.rebase_alert("/home/me/app", [finding])
                err = io.StringIO()
                with mock.patch.object(launch.gitlayout, "rebase_findings",
                                       return_value=[finding]), contextlib.redirect_stderr(err):
                    launch.rebase_warning("/home/me/app", rs.Recorder(), terminal=False)
            self.assertIn(wanted, err.getvalue())
            self.assertIn(wanted, out.getvalue())
            self.assertNotIn(absent, out.getvalue())
            self.assertIn("is installed" if guarded else "is not installed", body)
            if guarded:  # both ways to decide
                for text in (out.getvalue(), err.getvalue(), body):
                    self.assertIn("terminal", text)
                    self.assertIn("browser", text)
            self.assertIn("git rebase --continue", body)
            self.assertIn("DANGER", title)

    def test_review_offers_the_command(self):
        with mock.patch.object(guardhost, "main", return_value=7) as called:
            self.assertEqual(cli.main(["git-guard", "status"], platform=rs.Recorder()), 7)
        called.assert_called_once_with(["status"])


if __name__ == "__main__":
    unittest.main()
