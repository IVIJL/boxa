#!/usr/bin/env python3
"""Container -> host transport and the shell entry points (issue 03).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_transport   # repo root
    python3 tests/test_review_transport.py                               # standalone

The Docker case starts a throwaway inner container from an image that is
already present locally (``golang:1.22``, which ships python3), with
``--network none``. It bind-mounts only the repository's ``scripts/``
read-only and one Project's outbox, exactly the shape the final product
would mount. It is skipped when Docker or the image is unavailable; nothing
is built or pulled.

What is load-bearing here:

  * a request written inside a container through the real ``boxa-review``
    command arrives on the host under the Project key of its channel;
  * a symlink planted in the outbox that points at a host file, a FIFO and a
    request naming a host path are refused without reading the host file;
  * the container sees its status but nothing of the host state;
  * ``scripts/review.sh`` runs Python isolated, so a ``review`` package
    planted in the current directory or on PYTHONPATH is never imported.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402

IMAGE = "golang:1.22"


def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class ShellEntryPoints(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def env(self, **extra):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.f.home}
        env.update(extra)
        return env

    def test_submit_wrapper_then_host_list(self):
        newf = os.path.join(self.f.tmp, "proposal.txt")
        with open(newf, "wb") as fh:
            fh.write(rs.NEW_TEXT)
        proc = subprocess.run([os.path.join(rs.SCRIPTS, "review-submit.sh"), "submit",
                               "--target", "fixture-note", "--new", newf,
                               "--base", self.f.target, "--note", "from the wrapper"],
                              env=self.env(BOXA_REVIEW_OUTBOX=self.f.outbox),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rid = proc.stdout.strip()
        self.assertEqual(len(self.f.svc.sweep()), 1)
        proc = subprocess.run([os.path.join(rs.SCRIPTS, "review.sh"), "list"], env=self.env(),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("fixture-note", proc.stdout)
        proc = subprocess.run([os.path.join(rs.SCRIPTS, "review-submit.sh"), "status", rid],
                              env=self.env(BOXA_REVIEW_OUTBOX=self.f.outbox),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(proc.stdout)["state"], "pending")

    def test_host_wrapper_ignores_planted_modules(self):
        planted = os.path.join(self.f.project, "review")
        os.makedirs(planted)
        marker = os.path.join(self.f.tmp, "PWNED")
        with open(os.path.join(planted, "__init__.py"), "w") as fh:
            fh.write(f"open({marker!r}, 'w').write('x')\n")
        with open(os.path.join(planted, "cli.py"), "w") as fh:
            fh.write(f"open({marker!r}, 'w').write('x')\ndef main(a): return 0\n")
        proc = subprocess.run([os.path.join(rs.SCRIPTS, "review.sh"), "list"],
                              env=self.env(PYTHONPATH=self.f.project), cwd=self.f.project,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(marker))

    def test_host_wrapper_refuses_state_inside_a_project(self):
        proc = subprocess.run([os.path.join(rs.SCRIPTS, "review.sh"), "list"],
                              env=self.env(BOXA_REVIEW_STATE_DIR=os.path.join(self.f.project, "s")),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("refusing", proc.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.f.project, "s")))


@unittest.skipUnless(docker_ready(), f"docker with a local {IMAGE} image is not available")
class InnerContainerTransport(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.indir = os.path.join(self.f.tmp, "agent-files")
        os.makedirs(self.indir)
        with open(os.path.join(self.indir, "new.txt"), "wb") as fh:
            fh.write(rs.NEW_TEXT)
        with open(os.path.join(self.indir, "base.txt"), "wb") as fh:
            fh.write(rs.BASE_TEXT)
        # A host file the agent would love to read.
        self.host_secret = os.path.join(self.f.tmp, "host-only-secret.txt")
        with open(self.host_secret, "w") as fh:
            fh.write("HOST-ONLY-SECRET\n")

    def in_container(self, script: str) -> subprocess.CompletedProcess:
        cmd = ["docker", "run", "--rm", "--network", "none",
               "-v", f"{rs.SCRIPTS}:/opt/boxa/scripts:ro",
               "-v", f"{self.f.outbox}:/run/boxa-review/outbox",
               "-v", f"{self.indir}:/agent:ro",
               IMAGE, "bash", "-c", script]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=180)

    def test_submit_from_container_arrives_under_channel_key(self):
        proc = self.in_container(
            "set -e; /opt/boxa/scripts/review-submit.sh submit --target fixture-note "
            "--new /agent/new.txt --base /agent/base.txt --note 'container <b>note</b>'; "
            # Attacks: a symlink to a host path, a FIFO, a request naming a path.
            f"ln -s {self.host_secret} /run/boxa-review/outbox/{'a' * 32}.json; "
            f"mkfifo /run/boxa-review/outbox/{'b' * 32}.json; "
            f"test ! -e {self.f.paths.state_dir}")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rid = proc.stdout.strip().splitlines()[0]
        created = self.f.svc.sweep()
        self.assertEqual(len(created), 1)
        rec = created[0]
        self.assertEqual(rec["project_key"], self.f.project)
        self.assertEqual(rec["request_id"], rid)
        self.assertEqual(rec["note"], "container <b>note</b>")
        self.assertEqual(self.f.status("a" * 32)["reason"], "not-a-regular-file")
        self.assertEqual(self.f.status("b" * 32)["reason"], "not-a-regular-file")
        with open(self.host_secret) as fh:
            self.assertEqual(fh.read(), "HOST-ONLY-SECRET\n")
        for name in os.listdir(self.f.outbox):
            with open(os.path.join(self.f.outbox, name), "rb") as fh:
                self.assertNotIn(b"HOST-ONLY-SECRET", fh.read())
        # The container reads its status back through the same channel.
        proc = self.in_container(f"/opt/boxa/scripts/review-submit.sh status {rid}")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        status = json.loads(proc.stdout)
        self.assertEqual((status["state"], status["proposal"]), ("pending", rec["id"]))
        # Approval happens on the host; the container then sees the outcome.
        self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        proc = self.in_container(f"/opt/boxa/scripts/review-submit.sh status {rid}")
        self.assertEqual(json.loads(proc.stdout)["state"], "applied")

    def test_container_cannot_name_another_project(self):
        newf = "/agent/new.txt"
        proc = self.in_container(
            f"/opt/boxa/scripts/review-submit.sh submit --target other-only --new {newf} "
            "--base-absent")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rid = proc.stdout.strip().splitlines()[0]
        self.assertEqual(self.f.svc.sweep(), [])
        self.assertEqual(self.f.status(rid)["reason"], "unknown-target")
        self.assertFalse(os.path.exists(os.path.join(self.f.target_dir, "other.conf")))


if __name__ == "__main__":
    unittest.main()
