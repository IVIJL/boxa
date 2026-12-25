#!/usr/bin/env python3
"""The MCP broker's view of a protected Project (ADR 0040, issue 16).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_broker   # repo root

The entrypoint starts the broker in its own mount namespace, where
``mcp-broker-namespace.sh`` mounts the Project again with an idmap. That
mount covers everything below the Project, the protection mounts included.

Each case is a throwaway inner container (``golang:1.22``, network off, as
in ``test_review_gitcontainer``) that repeats the Container root phase with
the real scripts at their image paths: the launcher's binds, the pin of
``boxa-git-protection``, then ``unshare --mount --propagation private --
mcp-broker-namespace``. Only the broker program is a stand-in (it reports
its start and sleeps), so its namespace, its user and its view are the real
ones. The agent acts as ``node`` (1000), an MCP server as ``boxa-mcp``.

Two things differ from a real Container. The checkout is a copy on a tmpfs
that belongs to the inner engine's user namespace: the kernel allows an
idmapped mount only to the owner of the filesystem, and a rootless engine
does not own the outer one. ``mount`` is the one of the machine that runs the
tests, called through its own loader, because the image's util-linux (2.38)
has no ``X-mount.idmap``.

What a refused idmap leaves behind depends on that ``mount``. With the new
mount API it sets the idmap on a detached tree and mounts nothing. With
mount(2) the plain bind is already there when the idmap fails, and it stays on
top of the Project (seen on a WSL2 host with 2.39.3). The fallback cases run
with both: ``LIBMOUNT_FORCE_MOUNT2=always`` makes libmount use mount(2).

Skipped when Docker, the image or an idmap-capable ``mount`` is missing;
nothing is built or pulled.
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
from review import gitlayout  # noqa: E402

NODE, MCP = "1000", "1001"

# The image paths of the scripts under test.
IMAGE_FILES = (("review", "/usr/local/share/boxa/review"),
               ("git-protection.sh", "/usr/local/bin/boxa-git-protection"),
               ("mcp-broker-namespace.sh", "/usr/local/bin/mcp-broker-namespace"))

SETUP = r"""
set -eu
groupadd -g 1000 node && useradd -u 1000 -g 1000 -M node
groupadd -g 1001 boxa-mcp && useradd -u 1001 -g 1001 -m boxa-mcp
loader=$(ls /outer/usr/lib64/ld-linux-*.so.* /outer/usr/lib/ld-linux-*.so.* 2>/dev/null | head -1)
libs=$(ls -d /outer/usr/lib/*-linux-gnu | head -1)
cat > /usr/local/bin/mount-real <<EOS
#!/bin/sh
exec $loader --library-path $libs /outer/usr/bin/mount "\$@"
EOS
cat > /usr/local/bin/mount <<'EOS'
#!/bin/sh
/usr/local/bin/mount-real "$@"; rc=$?
case "$*" in *X-mount.idmap*) cut -d' ' -f4-6 /proc/self/mountinfo > /tmp/after-idmap ;; esac
exit $rc
EOS
cat > /usr/local/bin/boxa-mcp-broker <<'EOS'
#!/bin/sh
echo "BROKER-STARTED $$ $(id -u)"
exec sleep infinity
EOS
chmod 755 /usr/local/bin/mount-real /usr/local/bin/mount /usr/local/bin/boxa-mcp-broker
mkdir -p "$P"
mount -t "$FS" -o mode=755 "$FS" "$P"
cp -a /seed/proj/. "$P"/
chown -hR 1000:1000 "$P"
# The Project as its own mount, as docker -v makes it.
mount --bind "$P" "$P"
"""


def mount_ready() -> bool:
    """An idmap-capable ``mount`` (util-linux 2.39) that a container can borrow."""
    if not glob.glob("/usr/lib64/ld-linux-*.so.*") + glob.glob("/usr/lib/ld-linux-*.so.*"):
        return False
    try:
        text = subprocess.run(["mount", "--version"], capture_output=True, text=True,
                              timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "idmapping" in text


class BrokerContainer:
    """The root phase of one Container up to the start of the broker."""

    def __init__(self, fx: gs.GitFixture, protected: bool = True,
                 fs: str = "tmpfs", mount2: str = "auto") -> None:
        self.fx, self.protected = fx, protected
        self.name = f"boxa-git-test-{uuid.uuid4().hex[:10]}"
        args = ["docker", "run", "-d", "--name", self.name, "--label",
                f"boxa-test=issue16-{os.getpid()}", "--network", "none", "--pull", "never",
                "--user", "0", "--cap-add", "SYS_ADMIN", "--security-opt", "seccomp=unconfined",
                "--security-opt", "apparmor=unconfined",
                "-e", "GIT_CONFIG_NOSYSTEM=1", "-e", "LC_ALL=C",
                "-e", f"BOXA_PROJECT_HOST_PATH={fx.project}", "-e", f"P={fx.project}",
                "-e", f"FS={fs}", "-e", f"LIBMOUNT_FORCE_MOUNT2={mount2}", "-e", f"G={fx.gitdir}", "-e", f"S={fx.store}",
                "-v", f"{fx.tmp}:/seed:ro", "-v", "/usr:/outer/usr:ro"]
        if protected:
            args += ["-e", "BOXA_GIT_PROTECTION=1"]
        for src, dest in IMAGE_FILES:
            args += ["-v", f"{os.path.join(gs.SCRIPTS, src)}:{dest}:ro"]
        proc = subprocess.run(args + [gs.IMAGE, "sleep", "infinity"], capture_output=True,
                              text=True, timeout=120)
        if proc.returncode != 0:
            raise AssertionError(f"docker run failed: {proc.stderr}")

    def root(self, script: str, privileged: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run(["docker", "exec"] + (["--privileged"] if privileged else [])
                              + [self.name, "bash", "-c", script],
                              capture_output=True, text=True, timeout=120)

    def inside(self, script: str) -> subprocess.CompletedProcess:
        """Run a script as root in the broker's namespace. Only this look
        from outside needs ``--privileged`` (ptrace access to the broker)."""
        return self.root(f"nsenter -t $(cat /tmp/broker.pid) -m -- bash -c {gs.sq(script)}",
                         privileged=True)

    def must(self, script: str) -> str:
        proc = self.root(script)
        if proc.returncode != 0:
            raise AssertionError(f"{script}\n{proc.stdout}{proc.stderr}")
        return proc.stdout

    def root_phase(self) -> None:
        self.must(SETUP)
        if self.protected:
            for b in gitlayout.mount_plan(self.fx.project)["binds"]:
                path = gs.sq(b["path"])
                self.must(f"mount --bind {path} {path}"
                          + (f" && mount -o remount,bind,ro {path}" if b["readonly"] else ""))
            self.must("/usr/local/bin/boxa-git-protection")

    def start_broker(self, before: str = ":") -> str:
        """Start the namespace as the entrypoint does; return its log once the
        broker runs or the script ended. ``before`` runs inside the new
        namespace, ahead of the script. /tmp/inherited keeps the mount table
        the script finds."""
        self.must("unshare --mount --propagation private -- bash -c "
                  + gs.sq(before + "\ncut -d' ' -f4-6 /proc/self/mountinfo > /tmp/inherited"
                          "\nexec bash /usr/local/bin/mcp-broker-namespace")
                  + " > /tmp/broker.log 2>&1 & pid=$!; echo $pid > /tmp/broker.pid; "
                  "for _ in $(seq 300); do grep -q BROKER-STARTED /tmp/broker.log && exit 0; "
                  "kill -0 $pid 2>/dev/null || { wait $pid; echo \"exit $?\" >> /tmp/broker.log; "
                  "exit 0; }; sleep 0.1; done; exit 1")
        return self.must("cat /tmp/broker.log")

    def agent(self, script: str) -> subprocess.CompletedProcess:
        return self.root(f"cd / && exec setpriv --reuid={NODE} --regid={NODE} --clear-groups -- "
                         f"env HOME=/tmp sh -c {gs.sq(script)}")

    def server(self, script: str) -> subprocess.CompletedProcess:
        """Run a script as an MCP server of the broker: its namespace, its user."""
        return self.inside("cd / && exec setpriv --reuid=boxa-mcp --regid=boxa-mcp "
                           f"--init-groups -- env HOME=/home/boxa-mcp sh -c {gs.sq(script)}")

    def mountinfo(self) -> str:
        """The broker's mount table, without the ids that differ per run."""
        rows = self.inside("cat /proc/self/mountinfo").stdout.splitlines()
        return "\n".join(" ".join(r.split()[3:6]) for r in rows)

    def bind_left(self) -> bool:
        """Did the refused idmap leave a mount behind? Read right after it."""
        return self.must("cat /tmp/after-idmap") != self.must("cat /tmp/inherited")

    def close(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=60)


# What a process in a Container tries against the protected inputs. $P is the
# Project, $G its .git and $S the Protected store.
WRITES = (
    ("config through Git", 'cd "$P" && git -c safe.directory="*" config core.fsmonitor "touch /x"'),
    ("config in place", 'echo "# x" >> "$G/config"'),
    ("hook", 'echo "# x" >> "$G/hooks/pre-push"'),
    ("new hook", 'echo "#!/bin/sh" > "$G/hooks/post-commit"'),
    ("helper", 'echo "# x" >> "$S/helpers/check"'),
    ("new store file", 'echo x > "$S/new"'),
    ("submodule config", 'echo "# x" >> "$G/modules/libs/sub/config"'),
    ("submodule pointer", 'echo "# x" >> "$P/libs/sub/.git"'),
)
REPLACEMENTS = (
    ("remove a pinned link", 'rm -f "$G/commondir"'),
    ("rename over a pinned link", 'ln -s x "$G/.new"; mv -fT "$G/.new" "$G/config"; rc=$?; '
                                  'rm -f "$G/.new"; exit $rc'),
    ("rename the modules directory", 'mv "$G/modules" "$G/modules2"'),
)


def store_files(c: BrokerContainer) -> str:
    return c.must('cd "$S" && find . -type f -print0 | sort -z | xargs -0 sha256sum; '
                  'sha256sum "$P/libs/sub/.git"; find "$G" -type l -printf "%p %l\\n" | sort')


@unittest.skipUnless(gs.docker_ready(), f"docker with a local {gs.IMAGE} image is not available")
@unittest.skipUnless(mount_ready(), "no idmap-capable mount (util-linux 2.39) here")
class BrokerView(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.fx = gs.GitFixture()
        self.addCleanup(self.fx.cleanup)
        gitlayout.convert(self.fx.project)
        for rel in ("hooks/pre-push", "helpers/check"):
            path = os.path.join(self.fx.store, rel)
            with open(path, "w") as fh:
                fh.write("#!/bin/sh\n")
            # World-writable: a refusal has to come from the mount, not from
            # the file's owner.
            os.chmod(path, 0o777)

    def container(self, **kw) -> BrokerContainer:
        c = BrokerContainer(self.fx, **kw)
        self.addCleanup(c.close)
        c.root_phase()
        return c

    def assert_work_tree_is_shared(self, c: BrokerContainer) -> None:
        proc = c.server('cd "$P" && echo server >> README.md && echo new > from-server.txt && '
                        "git add README.md from-server.txt && "
                        "git -c user.name=S -c user.email=s@example.invalid commit -qm server && "
                        "stat -c %u from-server.txt")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), MCP)
        proc = c.agent('cd "$P" && stat -c %u from-server.txt && echo agent >> from-server.txt && '
                       "git log -1 --format=%s")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.split(), [NODE, "server"])
        self.assertEqual(c.server('cat "$P/from-server.txt"').stdout, "new\nagent\n")

    def test_a_server_meets_the_same_protection_as_the_agent(self):
        c = self.container()
        agent_view = c.must("cat /proc/self/mountinfo")
        self.assertIn("BROKER-STARTED", log := c.start_broker())
        self.assertIn(f" {MCP}\n", log)
        before = store_files(c)
        for name, script in WRITES + REPLACEMENTS:
            with self.subTest(name):
                agent, server = c.agent(script), c.server(script)
                self.assertNotEqual(server.returncode, 0, "the server's write succeeded")
                self.assertEqual((server.returncode, server.stderr),
                                 (agent.returncode, agent.stderr))
                self.assertRegex(server.stderr, "Read-only file system|Device or resource busy")
        self.assertEqual(store_files(c), before)
        # The view verifies for the server's own user too, and the agent's
        # mounts are the ones it had before the broker started.
        proc = c.server("python3 -I -c 'import sys; sys.path.insert(0, \"/usr/local/share/boxa\"); "
                        "from review.gitlayout import main; sys.exit(main(sys.argv[1:]))' "
                        'verify "$P"')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(c.must("cat /proc/self/mountinfo"), agent_view)
        self.assert_work_tree_is_shared(c)

    def test_without_the_new_mounts_the_server_writes_every_input(self):
        """Criterion 1's measurement, kept as the control: the idmapped mount
        alone leaves every file writable, and the check says so although the
        covered mounts are still in the table."""
        c = self.container()
        self.assertIn("BROKER-STARTED", c.start_broker(before="unset BOXA_GIT_PROTECTION"))
        table = c.mountinfo()
        self.assertIn(f"{self.fx.store} ro", table)
        proc = c.inside("python3 -I -c 'import sys; sys.path.insert(0, \"/usr/local/share/boxa\"); "
                        "from review.gitlayout import main; sys.exit(main(sys.argv[1:]))' "
                        'verify "$P"')
        self.assertEqual(proc.returncode, 1)
        self.assertIn("boxa-protected is not a mount point", proc.stderr)
        self.assertIn(".git/config is not pinned", proc.stderr)
        for name, script in WRITES:
            with self.subTest(name):
                self.assertNotEqual(c.agent(script).returncode, 0)
                proc = c.server(script)
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def assert_broker_refused(self, c: BrokerContainer, log: str, reason: str) -> None:
        self.assertNotIn("BROKER-STARTED", log)
        self.assertIn(reason, log)
        self.assertIn("the MCP broker does not start", log)
        self.assertIn("exit 1", log)
        # The agent's side goes on, still protected.
        self.assertEqual(c.agent('echo x > "$P/agent.txt"').returncode, 0)
        self.assertIn("Read-only file system", c.agent('echo x >> "$G/config"').stderr)

    def test_a_failed_mount_stops_the_broker_with_the_reason(self):
        c = self.container()
        # The kernel refuses the mounts: the step runs without SYS_ADMIN.
        log = c.start_broker(before="""
            cp /usr/local/bin/boxa-git-protection /tmp/real
            printf '#!/bin/sh\\nexec setpriv --bounding-set=-sys_admin bash /tmp/real "$@"\\n' > /tmp/w
            chmod 755 /tmp/w; mount --bind /tmp/w /usr/local/bin/boxa-git-protection""")
        self.assert_broker_refused(c, log, "Operation not permitted")

    def test_a_failed_verification_stops_the_broker_with_the_reason(self):
        c = self.container()
        # The host writes an include after the root phase verified the view.
        log = c.start_broker(before="""
            mount -o remount,bind,rw "$S"
            printf '[include]\\n\\tpath = /x\\n' >> "$S/config" """)
        self.assert_broker_refused(c, log, "include.path")

    def fallback_containers(self):
        """One container for each way ``mount`` treats a refused idmap. ramfs
        refuses it as 9p does."""
        # World-writable, so a refusal comes from the mount and not from the
        # owner. The rest of the work tree keeps its modes.
        subprocess.run(["chmod", "-R", "a+rwX", self.fx.gitdir,
                        os.path.join(self.fx.project, "libs/sub/.git")], check=True)
        for mount2 in ("auto", "always"):
            yield mount2, self.container(fs="ramfs", mount2=mount2)

    def assert_fallback_holds(self, c: BrokerContainer, log: str) -> None:
        self.assertIn("READ-ONLY workspace access", log)
        self.assertIn("BROKER-STARTED", log)
        self.assertNotIn("idmapped", c.mountinfo())
        before = store_files(c)
        for name, script in WRITES + REPLACEMENTS:
            with self.subTest(name):
                proc = c.server(script)
                self.assertNotEqual(proc.returncode, 0, "the server's write succeeded")
                self.assertRegex(proc.stderr, "Read-only file system|Device or resource busy")
        self.assertEqual(store_files(c), before)
        self.assertEqual(c.server('cat "$P/README.md"').returncode, 0)
        self.assertNotEqual(c.server('echo x > "$P/x"').returncode, 0)

    def test_the_fallback_view_keeps_the_inherited_protection(self):
        for mount2, c in self.fallback_containers():
            with self.subTest(mount2=mount2):
                log = c.start_broker()
                self.assert_fallback_holds(c, log)
                if mount2 == "always":
                    self.assertTrue(c.bind_left(), "mount(2) left no bind: nothing reproduced")
                if not c.bind_left():
                    self.assertEqual(c.mountinfo().strip(), c.must("cat /tmp/inherited").strip())

    def test_a_fallback_view_that_does_not_verify_stops_the_broker(self):
        for mount2, c in self.fallback_containers():
            with self.subTest("an include in the store", mount2=mount2):
                log = c.start_broker(before="""
                    mount -o remount,bind,rw "$S"
                    printf '[include]\\n\\tpath = /x\\n' >> "$S/config"
                    mount -o remount,bind,ro "$S" """)
                self.assert_broker_refused(c, log, "include.path")
        for mount2, c in self.fallback_containers():
            with self.subTest("a writable store mount", mount2=mount2):
                log = c.start_broker(before='mount -o remount,bind,rw "$S"')
                if c.bind_left():
                    # The bind covers the damaged mount too, so the script
                    # makes a new read-only one: the broker may run.
                    self.assert_fallback_holds(c, log)
                else:
                    self.assert_broker_refused(c, log, "is not mounted read-only")

    def test_a_project_without_the_opt_in_gets_todays_namespace(self):
        c = self.container(protected=False)
        log = c.start_broker(before="""
            printf '#!/bin/sh\\necho called >> /tmp/called\\n' > /tmp/w; chmod 755 /tmp/w
            mount --bind /tmp/w /usr/local/bin/boxa-git-protection""")
        self.assertRegex(log, r"\ABROKER-STARTED \d+ 1001\n\Z")
        self.assertNotEqual(c.root("test -e /tmp/called").returncode, 0)
        new = [r for r in c.mountinfo().splitlines()
               if r not in c.must("cat /tmp/inherited").splitlines()]
        self.assertEqual(new, [f"/ {self.fx.project} rw,relatime,idmapped"])
        self.assert_work_tree_is_shared(c)


if __name__ == "__main__":
    unittest.main()
