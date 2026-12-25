#!/usr/bin/env python3
"""A narrow umask breaks no file that others read, and no narrow file gets wide.

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_system_files   # repo root

:class:`Host` plays a Linux host in a throwaway inner container from the local
``golang:1.22`` image, at the real paths. ``boxa-agent`` is the other user who
has to read what Boxa wrote as root. The image has no ``sudo``; a small setuid
program stands in for it. It does with the umask what the real one does by
default (``sudoers(5)``, tried with 1.9.13): it adds 022 to the caller's. It
writes down its calls, so a test sees that a right file is not written again.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402

REPO = gs.REPO_ROOT

SUDO = r"""
#include <pwd.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <grp.h>
#include <unistd.h>
int main(int argc, char **argv) {
    FILE *log = fopen("/var/log/sudo-calls", "a");
    struct passwd *who = getpwuid(0);
    int i, first = 1;
    if (!log) return 90;
    for (i = 1; i < argc; i++) fprintf(log, "%s ", argv[i]);
    fputs("\n", log); fclose(log);
    if (argc > 3 && !strcmp(argv[1], "-u")) { who = getpwnam(argv[2]); first = 3; }
    if (argc <= first || !who) return 91;
    umask(umask(022) | 022);
    if (setgroups(0, NULL) || setgid(who->pw_gid) || setuid(who->pw_uid)) return 92;
    execvp(argv[first], argv + first);
    return 93;
}
"""

SETUP = r"""
set -e
umask 022
useradd -m -u 1000 me; useradd -m node; useradd -m boxa-agent; usermod -aG boxa-agent me
cat > /tmp/sudo.c && gcc -o /usr/bin/sudo /tmp/sudo.c && chmod 4755 /usr/bin/sudo
for name in systemctl apt-get powershell.exe; do printf '#!/bin/sh\nexit 0\n' > /usr/bin/$name; done
printf '#!/bin/sh\necho key\n' > /usr/local/bin/curl
chmod 755 /usr/bin/systemctl /usr/bin/apt-get /usr/bin/powershell.exe /usr/local/bin/curl
rm -f /usr/bin/gpg
mkdir -p /etc/systemd /etc/NetworkManager
"""

RESOLVED = "/etc/systemd/resolved.conf.d/boxa.conf"
MANAGER = "/etc/NetworkManager/dnsmasq.d/boxa.conf"
MACOS = "/etc/resolver/test"
DNS = {"resolved": RESOLVED, "nm": MANAGER, "macos": MACOS}


def text_between(path: str, first: str, last: str) -> str:
    """The lines of a script from the one with ``first`` to the next with ``last``."""
    with open(os.path.join(REPO, path)) as fh:
        found = re.search(rf"^[^\n]*{re.escape(first)}.*?^{re.escape(last)}$", fh.read(), re.S | re.M)
    if not found:
        raise AssertionError(f"{path}: {first!r} not found")
    return found.group(0) + "\n"


@unittest.skipUnless(gs.docker_ready(), "needs Docker and the local golang:1.22 image")
class Host(unittest.TestCase):
    def setUp(self):
        self.name = f"boxa-system-files-{uuid.uuid4().hex[:10]}"
        subprocess.run(["docker", "run", "-d", "--name", self.name, "--label", "boxa-test=1",
                        "--network", "none", "-v", f"{REPO}/scripts:/opt/boxa/scripts:ro",
                        "-v", f"{REPO}/lib:/opt/boxa/lib:ro", gs.IMAGE, "sleep", "infinity"],
                       check=True, capture_output=True, timeout=60)
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", self.name], capture_output=True)
        proc = subprocess.run(["docker", "exec", "-i", self.name, "sh", "-c", SETUP],
                              input=SUDO, text=True, capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def sh(self, script, user="me", code=0):
        proc = subprocess.run(["docker", "exec", "-u", user, "-e", f"HOME=/home/{user}",
                               "-e", "USER=me", "-w", "/", self.name, "bash", "-c", script,
                               "/opt/boxa/scripts/a-test"],   # Boxa's scripts look at $0
                              capture_output=True, text=True, timeout=60)
        if code is not None:
            self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return (proc.stdout + proc.stderr).strip()

    def root(self, script):
        return self.sh(script, user="root")

    def modes(self, *paths):
        return self.root(f"stat -c '%a %U' {' '.join(paths)}").split("\n")

    def calls(self):
        """The sudo calls since the last question."""
        return self.root("cat /var/log/sudo-calls 2>/dev/null; rm -f /var/log/sudo-calls")

    def dns(self, name, umask="077"):
        run = "macos" if name == "macos" else f"linux_{name}"
        return self.sh(f"umask {umask}; source /opt/boxa/scripts/dns-install.sh; "
                       f"_dns::install_{run} || exit 1; umask")


class Dns(Host):
    def test_every_user_can_read_the_dns_files_whatever_the_umask(self):
        texts = {}
        for umask in ("022", "077"):
            for name, path in DNS.items():
                with self.subTest(umask=umask, name=name):
                    # The umask of the calling shell is the same afterwards.
                    self.assertTrue(self.dns(name, umask).endswith("0" + umask))
                    self.assertEqual(self.modes(path, os.path.dirname(path)),
                                     ["644 root", "755 root"])
                    text = self.sh(f"cat {path}", user="boxa-agent")
                    self.assertEqual(texts.setdefault(name, text), text)
            self.root(f"rm -r {' '.join(os.path.dirname(p) for p in DNS.values())}")
        self.assertEqual(texts, {
            "resolved": "# Managed by boxa dns-install — do not edit.\n[Resolve]\n"
                        "DNS=127.0.0.1\nDomains=~test",
            "nm": "server=/test/127.0.0.1", "macos": "nameserver 127.0.0.1"})

    def test_a_right_file_is_not_written_again(self):
        for name in DNS:
            self.dns(name)
        self.calls()
        for name in DNS:
            self.dns(name)
        self.assertEqual({c.split()[0] for c in self.calls().split("\n")}, {"systemctl"})

    def test_a_narrow_file_and_directory_are_repaired(self):
        for name, path in DNS.items():
            for folder in ("700", "755"):
                with self.subTest(name=name, folder=folder):
                    self.dns(name)
                    self.root(f"chmod 600 {path}; chmod {folder} $(dirname {path})")
                    self.dns(name)
                    self.assertEqual(self.modes(path, os.path.dirname(path)),
                                     ["644 root", "755 root"])
                    self.sh(f"grep -q . {path}", user="boxa-agent")

    def test_a_closed_directory_with_files_of_others_stays_closed(self):
        folder = os.path.dirname(RESOLVED)
        self.root(f"mkdir -p {folder}; echo x > {folder}/theirs.conf; chmod 700 {folder}")
        self.assertIn(f"To open it: sudo chmod 755 {folder}", self.dns("resolved"))
        self.assertEqual(self.modes(folder, RESOLVED), ["700 root", "644 root"])

    def test_update_and_doctor_see_a_file_that_the_resolver_cannot_read(self):
        ask = ("BOXA_LOCAL_TLD=test; source /opt/boxa/lib/system-file.sh; mkdir -p ~/.config/boxa; "
               "touch ~/.config/boxa/dns.conf; boxa::route_domain() { echo test; }; "
               "boxa::dns_preferred() { echo local; }\n"
               + text_between("docker-run.sh", "_boxa::resolver_drop_in_missing() {", "}")
               + "if _boxa::resolver_drop_in_missing; then echo repair; else echo fine; fi")
        self.assertEqual(self.sh(ask), "repair")
        self.dns("resolved")
        self.assertEqual(self.sh(ask), "fine")
        for change in (f"chmod 600 {RESOLVED}", f"chmod 700 $(dirname {RESOLVED})"):
            with self.subTest(change):
                self.root(change)
                self.assertEqual(self.sh(ask), "repair")
                self.dns("resolved")
                self.assertEqual(self.sh(ask), "fine")


class OtherFiles(Host):
    def test_the_docker_repository(self):
        script = ("set -euo pipefail; umask 077; PM=apt-get; INSTALLED=(); msg() { :; }; warn() { :; }; "
                  "has() { command -v \"$1\" >/dev/null; }\n"
                  + text_between("install.sh", "install_docker_ce() {", "}")
                  + "install_docker_ce; umask")
        self.assertTrue(self.sh(script).endswith("0077"))
        paths = ("/etc/apt/keyrings", "/etc/apt/keyrings/docker.asc",
                 "/etc/apt/sources.list.d/docker.list")
        self.assertEqual(self.modes(*paths), ["755 root", "644 root", "644 root"])
        self.assertIn("signed-by=/etc/apt/keyrings/docker.asc",
                      self.sh(f"cat {paths[2]}", user="boxa-agent"))

    def guard(self, umask="077", code=0):
        return self.sh("mkdir -p /tmp/c; chmod 755 /tmp/c; export BOXA_WSL_FORCE_PLATFORM=wsl2 "
                       f"BOXA_WSL_DRVFS_DIRS=/tmp/c; umask {umask}; "
                       "/opt/boxa/scripts/ensure-wsl-mount-guard.sh --quiet-if-noop", code=code)

    def test_wsl_conf(self):
        for umask in ("022", "077"):
            with self.subTest(umask):
                self.assertIn("Hardened", self.guard(umask))
                self.assertEqual(self.modes("/etc/wsl.conf"), ["644 root"])
                self.assertEqual(self.root("cat /etc/wsl.conf; rm /etc/wsl.conf"),
                                 '[automount]\noptions = "umask=077"')

    def test_a_wsl_conf_only_root_can_read_keeps_its_text_and_its_mode(self):
        self.root("printf '[boot]\\nsystemd=true\\n' > /etc/wsl.conf; chmod 600 /etc/wsl.conf")
        self.assertIn("Hardened", self.guard())
        wanted = '[boot]\nsystemd=true\n\n[automount]\noptions = "umask=077"'
        self.assertEqual(self.root("cat /etc/wsl.conf"), wanted)
        self.assertEqual(self.modes("/etc/wsl.conf"), ["600 root"])
        # Now it only waits for the restart of WSL.
        self.assertIn("wsl.exe --shutdown", self.guard())
        self.assertEqual(self.root("cat /etc/wsl.conf"), wanted)
        self.assertEqual(self.sh("ls /tmp/boxa-wsl-conf.* 2>/dev/null", code=None), "")

    def test_a_wsl_conf_that_cannot_be_read_is_not_overwritten(self):
        self.root("printf '[boot]\\nsystemd=true\\n' > /etc/wsl.conf; chmod 600 /etc/wsl.conf; "
                  "printf '#!/bin/sh\\nexit 1\\n' > /usr/bin/sudo; chmod 755 /usr/bin/sudo")
        self.assertIn("so it was not changed", self.guard(code=1))
        self.assertEqual(self.root("cat /etc/wsl.conf"), "[boot]\nsystemd=true")

    ALLOW_FOR = "umask 077; /opt/boxa/scripts/ensure-allow-for-host-state.sh --quiet-if-noop"

    def test_the_log_directories(self):
        logs = [f"/var/log/boxa{d}" for d in ("", "/allow-for", "/allow-for/pending",
                                              "/allow-for/.tmp", "/oom")]
        modes = ["755 root", "755 root", "755 me", "700 root", "755 me"]
        self.sh(self.ALLOW_FOR)
        self.assertEqual(self.modes(*logs), modes)
        self.calls()
        self.assertEqual((self.sh(self.ALLOW_FOR), self.calls()), ("", ""))
        self.root("chmod 700 /var/log/boxa")
        self.assertIn("/var/log/boxa is closed", self.sh(self.ALLOW_FOR))
        self.assertEqual(self.modes(*logs), modes)
        self.assertEqual(self.calls(), "chmod 0755 /var/log/boxa")

    def test_the_directories_of_agent_browser(self):
        start = ("umask 077; source <(sed '$d' /opt/boxa/scripts/agent-browser-broker.sh); go() {\n"
                 + text_between("scripts/agent-browser-broker.sh", "    local agent_parent", "    done")
                 + text_between("scripts/agent-browser-broker.sh",
                                '    if [ ! -d "$AGENT_NETLOG_ARCHIVE_DIR" ]; then', "    fi")
                 + "}; go; sudo -u boxa-agent touch /var/lib/boxa-agent/profiles/x "
                   "/var/log/boxa/agent-browser/x")
        paths = ("/var/lib/boxa-agent", "/var/lib/boxa-agent/profiles",
                 "/var/lib/boxa-agent/downloads", "/var/log/boxa", "/var/log/boxa/agent-browser")
        # Profiles, downloads and the archive stay narrow.
        modes = ["755 root", "700 boxa-agent", "700 boxa-agent", "755 root", "750 boxa-agent"]
        self.sh(start)
        self.assertEqual(self.modes(*paths), modes)
        self.root("chmod 700 /var/lib/boxa-agent")
        self.sh(start)
        self.assertEqual(self.modes(*paths), modes)

    def test_the_files_of_the_proxy_open_only_for_the_group_of_boxa_agent(self):
        for umask in ("022", "077"):
            with self.subTest(umask):
                self.sh("umask 022; mkdir -p ~/.config/boxa; echo a.example > "
                        "~/.config/boxa/agent-browser-allowed-domains.conf")
                self.root("rm -rf /srv/p; install -d -o boxa-agent -m 755 /srv/p")
                self.sh(f"umask {umask}; source <(sed '$d' /opt/boxa/scripts/agent-browser-broker.sh); "
                        "_stage_proxy_inputs /srv/p")
                self.assertEqual(self.modes("/srv/p/allowed-domains.conf", "/srv/p/active-mode"),
                                 ["640 boxa-agent"] * 2)
                self.assertEqual(self.sh("cat /srv/p/*", user="boxa-agent"), "default\na.example")

    def test_the_local_ca(self):
        """The CA certificate is for everybody, its key and directory are not."""
        self.root("cat > /usr/local/bin/mkcert <<'EOF'\n"
                  "#!/bin/sh\n"
                  "root=$HOME/.local/share/mkcert\n"
                  "[ \"$1\" != -CAROOT ] || { echo $root; exit; }\n"
                  "mkdir -p $root; echo cert > $root/rootCA.pem\n"
                  "(umask 377; echo key > $root/rootCA-key.pem)\n"
                  "echo cert | sudo tee /etc/ca.crt >/dev/null\n"
                  "EOF\nchmod 755 /usr/local/bin/mkcert")
        home = "/home/me/.local/share/mkcert"
        for umask, folder in (("022", "755"), ("077", "700")):
            with self.subTest(umask):
                self.root("rm -rf /etc/ca.crt /home/me/.local")
                out = self.sh(f"umask {umask}; source /opt/boxa/lib/mkcert.sh; "
                              "_mkcert::resolve_bin() { echo mkcert; }; seed_local_ca; echo; umask")
                self.assertEqual(out, f"{home}\n0{umask}")
                self.assertEqual(self.modes("/etc/ca.crt", home, f"{home}/rootCA-key.pem"),
                                 ["644 root", f"{folder} me", "400 me"])


class ContainerStart(Host):
    """The host's Git configuration in the Container, copied by root."""
    START = text_between("scripts/boxa-entrypoint.sh",
                         "    if [ -f /home/node/.gitconfig-host ]; then", "    fi")

    def test_node_can_use_git_and_a_narrow_file_opens_for_nobody_else(self):
        # Also after a restart: /etc/gitconfig is there from the last start.
        for host, wanted in (("600", "640 root node"), ("644", "644 root root"),
                             ("640", "640 root node")):
            with self.subTest(host):
                self.root("cd /home/node; rm -f .gitconfig-host; "
                          "printf '[user]\\n\\tname = Host\\n' > .gitconfig-host; "
                          f"chown node .gitconfig-host; chmod {host} .gitconfig-host")
                self.root("set -euo pipefail\n" + self.START)
                self.assertEqual(self.root("stat -c '%a %U %G' /etc/gitconfig"), wanted)
                self.assertEqual(self.sh("git config user.name", user="node"), "Host")
                self.sh("cat /etc/gitconfig", user="boxa-agent", code=0 if host == "644" else 1)

    def test_a_host_without_a_git_configuration(self):
        self.root("set -euo pipefail\n" + self.START + "[ ! -e /etc/gitconfig ]")


class Narrow(unittest.TestCase):
    """Secrets are 600 under every umask, from the first byte on."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        os.mkdir(os.path.join(self.home, "bin"))

    def program(self, name, text):
        path = os.path.join(self.home, "bin", name)
        with open(path, "w") as fh:
            fh.write("#!/bin/sh\n" + text)
        os.chmod(path, 0o755)

    def run_script(self, script, umask, answers=""):
        # Without the caller's XDG_* and BOXA_*: they name his real files.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "BOXA_"))}
        env.update(HOME=self.home, REPO=REPO,
                   PATH=os.path.join(self.home, "bin") + ":" + os.environ["PATH"])
        proc = subprocess.run(["bash", "-c", script], input=answers, env=env, umask=umask,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def mode(self, *names):
        return stat.S_IMODE(os.stat(os.path.join(self.home, *names)).st_mode)

    def test_the_claude_token(self):
        self.program("claude", "exit 0\n")
        # What chmod finds is the mode the token was written with.
        self.program("chmod", f"stat -c %a \"$2\" >> {self.home}/before; exec /bin/chmod \"$@\"\n")
        block = "MODE=claude-token\n" + text_between("docker-run.sh", 'if [ "$MODE" = "claude-token" ]',
                                                     "fi")
        for umask in (0o022, 0o077):
            with self.subTest(oct(umask)):
                self.run_script(block, umask, "\ntoken\n")
                path = os.path.join(self.home, ".config/boxa/claude-token")
                self.assertEqual(self.mode(path), 0o600)
                with open(path) as fh:
                    self.assertEqual(fh.read(), "token\n")
                os.unlink(path)
        with open(os.path.join(self.home, "before")) as fh:
            self.assertEqual(fh.read().split(), ["600", "600"])

    def test_the_key_of_a_project_certificate(self):
        self.program("mkcert", 'echo cert > "$2"; echo key > "$4"\n')
        for umask in (0o022, 0o077):
            with self.subTest(oct(umask)):
                self.run_script('source "$REPO/lib/naming.sh"; source "$REPO/lib/mkcert.sh"; '
                                'source "$REPO/lib/cert.sh"; BOXA_CERTS_DIR="$HOME/certs"; '
                                '_mkcert::resolve_bin() { echo mkcert; }; _cert::generate app', umask)
                self.assertEqual((self.mode("certs"), self.mode("certs/app.key")), (0o700, 0o600))

    def test_other_files_of_the_user(self):
        config = ".config/boxa/"
        cases = {
            config + "projects.json":
                text_between("docker-run.sh", "_boxa::record_project() {", "}")
                + '_boxa::record_project "$HOME" app',
            config + "keep-awake.conf":
                'KEEP_AWAKE_CONFIG_DIR="$HOME/.config/boxa"; '
                'KEEP_AWAKE_STATE_FILE="$KEEP_AWAKE_CONFIG_DIR/keep-awake.conf"\n'
                + text_between("scripts/ensure-keep-awake.sh", "keep_awake::write_state() {", "}")
                + "keep_awake::write_state true false",
            ".ssh/config":
                "info() { :; }; msg() { :; }; warn() { :; }; has() { false; }; SKIPPED=()\n"
                + text_between("install.sh", "configure_ssh_agent() {", "}") + "configure_ssh_agent",
        }
        for name, script in cases.items():
            for umask in (0o022, 0o077):
                with self.subTest(name, umask=oct(umask)):
                    self.run_script(script, umask)
                    self.assertEqual(self.mode(name), 0o600)
                    os.unlink(os.path.join(self.home, name))
        self.assertEqual(self.mode(".ssh"), 0o700)

    def test_the_job_keys(self):
        script = ("import sys; from jobs.store import ProjectStore; "
                  "ProjectStore('/x', root=sys.argv[1]).ensure()")
        self.run_script(f'PYTHONPATH="$REPO/scripts" python3 -c "{script}" "$HOME/jobs"', 0o022)
        (project,) = os.listdir(os.path.join(self.home, "jobs"))
        self.assertEqual(self.mode("jobs", project, "keys"), 0o700)


if __name__ == "__main__":
    unittest.main()
