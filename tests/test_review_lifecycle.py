#!/usr/bin/env python3
"""Life cycle of ``boxa review serve`` (ADR 0040, issue 14).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_lifecycle   # repo root

What is load-bearing here:

  * a launcher starts the server detached (own session, stdio on a log
    file, cwd in the state directory) only when a protected Container runs,
    and the server outlives the launcher;
  * exactly one server runs: launchers racing, a server already running,
    and a lock file and ``server.json`` left by a killed server;
  * a launched server ends by itself when no protected Container runs any
    more, decides that under the life-cycle lock, and pending proposals are
    announced again by the next server;
  * a failed start is reported, never raised;
  * ``boxa review status`` shows a missing server;
  * on the real inner Docker engine the label filter finds exactly the
    labelled Container, and removing it with ``docker rm -f`` (no
    ``boxa stop``) ends the server.

Real processes and a real loopback server; ``docker`` is a stand-in on
``PATH`` except in :class:`RealEngine`, which uses the local ``golang:1.22``
image and is skipped without it.
"""

from __future__ import annotations

import argparse
import http.client
import io
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import review_support as rs  # noqa: E402
from review import cli as review_cli  # noqa: E402
from review import launch, lifecycle  # noqa: E402
from review.service import ReviewService  # noqa: E402
from review.store import Store  # noqa: E402

# Runs the launcher's ensure step in its own process, the way
# `protection::ensure_server` does, with a short idle interval for the
# started server. Waits for a go file first, so racing launchers start
# together.
_ENSURE = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
from review import launch
from review.paths import default_paths
go = sys.argv[3]
while go and not os.path.exists(go):
    time.sleep(0.002)
argv = [os.path.join(sys.argv[1], "review.sh"), "serve", "--until-idle",
        "--idle-interval", sys.argv[2]]
print("STATE=" + launch.ensure_server(default_paths(), serve_argv=argv), flush=True)
"""


def wait_until(predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


class Processes(unittest.TestCase):
    """Real server processes started the way the launcher starts them."""

    interval = "0.3"

    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.env = {"HOME": self.f.home, "LC_ALL": "C", **rs.fake_docker(self.f.tmp)}
        self.addCleanup(rs.stop_review_servers, self.f.home)
        self.store = Store(self.f.paths)

    def ensure(self, go: str = "") -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-I", "-c", _ENSURE, rs.SCRIPTS, self.interval,
                                 go],
                                env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def run_ensure(self) -> tuple:
        proc = self.ensure()
        out, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 0, err)
        return out, err

    def servers(self) -> list:
        return rs.review_servers(self.f.home)

    def test_a_launcher_starts_one_detached_server_that_outlives_it(self):
        rs.set_protected(self.env, ["c0ffee"])
        out, err = self.run_ensure()
        self.assertIn("STATE=started", out, err)
        self.assertIn("boxa: Review server started on http://127.0.0.1:", out)
        self.assertIn("it ends when no protected Container runs any more", out)
        info = lifecycle.running_server(self.store)
        self.assertIsNotNone(info)
        pid = info["pid"]
        self.assertEqual(self.servers(), [pid])
        # Detached: its own session and process group, no terminal, stdio on
        # the log file, cwd outside any Project; the launcher has exited.
        self.assertEqual(os.getsid(pid), pid)
        self.assertEqual(os.getpgid(pid), pid)
        with open(f"/proc/{pid}/stat") as fh:
            self.assertEqual(fh.read().rsplit(")", 1)[1].split()[4], "0", "has a controlling tty")
        log = os.path.join(self.f.paths.state_dir, "server.log")
        for fd in ("1", "2"):
            self.assertEqual(os.readlink(f"/proc/{pid}/fd/{fd}"), log)
        self.assertEqual(os.readlink(f"/proc/{pid}/fd/0"), "/dev/null")
        self.assertEqual(os.readlink(f"/proc/{pid}/cwd"), self.f.paths.state_dir)
        conn = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=5)
        conn.request("GET", "/", headers={"Host": f"127.0.0.1:{info['port']}"})
        self.assertLess(conn.getresponse().status, 500)  # it answers
        conn.close()
        # A server that is already running: nothing new, nothing printed.
        out, err = self.run_ensure()
        self.assertEqual(out, "STATE=running\n")
        self.assertEqual(err, "")
        self.assertEqual(self.servers(), [pid])

    def test_a_relative_policy_override_reaches_the_server_as_the_same_file(self):
        # The launcher resolves the override in its own directory; the
        # server runs in the state directory and must read the same file.
        rs.set_protected(self.env, ["c0ffee"])
        env = dict(self.env,
                   BOXA_REVIEW_POLICY=os.path.relpath(self.f.paths.policy_path, self.f.home))
        proc = subprocess.Popen([sys.executable, "-I", "-c", _ENSURE, rs.SCRIPTS, self.interval,
                                 ""], env=env, cwd=self.f.home, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, err = proc.communicate(timeout=60)
        self.assertIn("STATE=started", out, err)
        info = lifecycle.running_server(self.store)
        self.assertIsNotNone(info)
        time.sleep(1.0)  # several idle checks later it still runs
        self.assertEqual(self.servers(), [info["pid"]])

    def test_racing_launchers_start_exactly_one_server(self):
        rs.set_protected(self.env, ["c0ffee"])
        go = os.path.join(self.f.tmp, "go")
        procs = [self.ensure(go) for _ in range(8)]
        time.sleep(0.5)  # every launcher is up and waits for the go file
        open(go, "w").close()
        states = []
        for proc in procs:
            out, err = proc.communicate(timeout=90)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(err, "", "a racing launcher reported a failure")
            states.append(out.splitlines()[-1])
        self.assertEqual(sorted(states), ["STATE=running"] * 7 + ["STATE=started"])
        self.assertEqual(len(self.servers()), 1)
        self.assertEqual(self.servers(), [lifecycle.running_server(self.store)["pid"]])

    def test_a_killed_server_leaves_a_stale_lock_and_pid_and_the_next_launcher_restarts_it(self):
        rs.set_protected(self.env, ["c0ffee"])
        self.run_ensure()
        old = lifecycle.running_server(self.store)
        # With the process that would clean up, as `wsl --shutdown` does.
        for pid in rs.review_watchers(self.f.home) + [old["pid"]]:
            os.kill(pid, signal.SIGKILL)
        self.assertTrue(wait_until(lambda: lifecycle.running_server(self.store) is None))
        state = self.f.paths.state_dir
        self.assertTrue(os.path.exists(os.path.join(state, "server.lock")), "no stale lock file")
        self.assertEqual(self.store.read_server_info()["instance"], old["instance"],
                         "no stale server.json")
        # A reused pid: server.json names a live process that is no server.
        stale = dict(old, pid=os.getpid())
        self.store.write_server_info(stale)
        self.assertIsNone(lifecycle.running_server(self.store))
        out, _ = self.run_ensure()
        self.assertIn("STATE=started", out)
        new = lifecycle.running_server(self.store)
        self.assertNotEqual(new["instance"], old["instance"])
        self.assertEqual(self.servers(), [new["pid"]])

    def open_in_t3(self) -> subprocess.CompletedProcess:
        """The step of `scripts/t3.py` for a Container that already runs."""
        script = ("import sys; sys.path.insert(0, sys.argv[1]); import t3; "
                  "t3.ensure_review_server()")
        return subprocess.run([sys.executable, "-I", "-c", script, rs.SCRIPTS], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=90, check=False)

    def test_opening_a_running_container_in_t3_brings_a_killed_server_back(self):
        rs.set_protected(self.env, ["c0ffee"])
        self.run_ensure()
        old = lifecycle.running_server(self.store)
        for pid in rs.review_watchers(self.f.home) + [old["pid"]]:
            os.kill(pid, signal.SIGKILL)
        self.assertTrue(wait_until(lambda: lifecycle.running_server(self.store) is None))
        proc = self.open_in_t3()
        self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)
        self.assertIn("boxa: Review server started", proc.stderr)
        new = lifecycle.running_server(self.store)
        self.assertEqual(self.servers(), [new["pid"]])
        # One that runs already stays, and nothing is printed.
        proc = self.open_in_t3()
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))
        self.assertEqual(self.servers(), [new["pid"]])

    def test_a_failed_server_start_does_not_stop_the_open_in_t3(self):
        rs.set_protected(self.env, ["c0ffee"])
        with open(self.f.paths.policy_path, "w") as fh:
            fh.write("not a policy")
        proc = self.open_in_t3()
        self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)
        self.assertIn("the review server did not start", proc.stderr)
        # Without a policy nothing runs.
        os.unlink(self.f.paths.policy_path)
        proc = self.open_in_t3()
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))
        self.assertEqual(self.servers(), [])

    def test_the_server_ends_with_the_last_protected_container_and_comes_back(self):
        rs.set_protected(self.env, ["c0ffee", "decaf"])
        self.run_ensure()
        pid = lifecycle.running_server(self.store)["pid"]
        rs.set_protected(self.env, ["decaf"])
        time.sleep(1.0)
        self.assertEqual(self.servers(), [pid], "ended while a protected Container still runs")
        rs.set_protected(self.env, [])
        self.assertTrue(wait_until(lambda: not self.servers()), "the server did not end")
        self.assertIsNone(self.store.read_server_info())
        with open(os.path.join(self.f.paths.state_dir, "server.log")) as fh:
            self.assertIn("no protected Container runs any more; the server ends", fh.read())
        # No protected Container: a launcher starts nothing.
        out, _ = self.run_ensure()
        self.assertEqual(out, "STATE=idle\n")
        self.assertEqual(self.servers(), [])
        rs.set_protected(self.env, ["beef"])
        out, _ = self.run_ensure()
        self.assertIn("STATE=started", out)
        self.assertEqual(len(self.servers()), 1)
        with open(os.path.join(self.f.paths.state_dir, "server.log.1")) as fh:
            self.assertIn("the server ends", fh.read(), "the previous log was not kept")


class EnsureInProcess(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def test_no_protected_container_starts_nothing(self):
        state, detail = lifecycle.ensure_server(self.f.paths, ["false"], query=lambda: [])
        self.assertEqual((state, detail), ("idle", None))
        self.assertFalse(os.path.exists(os.path.join(self.f.paths.state_dir, "server.log")))

    def test_without_a_policy_file_nothing_is_asked(self):
        os.unlink(self.f.paths.policy_path)
        asked = []
        state, _ = lifecycle.ensure_server(self.f.paths, ["false"],
                                           query=lambda: asked.append(1) or ["x"])
        self.assertEqual(state, "idle")
        self.assertEqual(asked, [])

    def test_a_failed_start_is_reported_with_the_manual_command(self):
        argv = ["sh", "-c", "echo boom >&2; exit 3"]
        state, detail = lifecycle.ensure_server(self.f.paths, argv, query=lambda: ["x"])
        self.assertEqual(state, "failed")
        self.assertIn("exited with code 3", detail)
        with open(os.path.join(self.f.paths.state_dir, "server.log")) as fh:
            self.assertEqual(fh.read(), "boom\n")
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(launch.ensure_server(self.f.paths, query=lambda: ["x"],
                                                  serve_argv=argv), "failed")
        self.assertIn("boxa: WARNING: the review server did not start (it exited with code 3",
                      err.getvalue())
        self.assertIn("Proposed changes and rebase warnings are NOT delivered until it runs. "
                      "Start it by hand: boxa review serve", err.getvalue())

    def test_a_failing_docker_or_a_broken_state_is_reported_not_raised(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(launch.ensure_server(self.f.paths, query=lambda: None,
                                                  serve_argv=["false"]), "failed")
        self.assertIn("`docker ps` could not list the protected Containers", err.getvalue())

        def boom():
            raise RuntimeError("unexpected")
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(launch.ensure_server(self.f.paths, query=boom,
                                                  serve_argv=["false"]), "failed")
        self.assertIn("RuntimeError: unexpected", err.getvalue())

    def test_a_server_that_starts_or_ends_holds_the_lock_but_is_not_running(self):
        fd = lifecycle.acquire_server_lock(self.f.paths.state_dir, 0)
        self.addCleanup(os.close, fd)
        self.assertIsNone(lifecycle.running_server(self.f.svc.store))
        self.f.svc.store.write_server_info({"instance": "i" * 32, "port": 1, "pid": os.getpid(),
                                            "root": "/r/" + "0" * 16})
        self.assertIsNotNone(lifecycle.running_server(self.f.svc.store))


class IdleWatchUnit(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def test_an_ending_server_is_no_longer_running_before_it_lets_go_of_its_lock(self):
        """Between the decision to end and the exit the server still holds
        its lock; a launcher in that window must start a new server rather
        than trust this one."""
        store = self.f.svc.store
        fd = lifecycle.acquire_server_lock(self.f.paths.state_dir, 0)
        self.addCleanup(os.close, fd)
        store.write_server_info({"instance": "i" * 32, "port": 1, "pid": os.getpid(),
                                 "root": "/r/" + "0" * 16})
        watch = lifecycle.IdleWatch(store, "i" * 32, query=lambda: ["c0ffee"], interval=0.01)
        self.assertFalse(watch.ended())
        self.assertIsNotNone(lifecycle.running_server(store))
        watch.query = lambda: []
        self.assertTrue(watch.ended())
        self.assertIsNone(lifecycle.running_server(store))


class ServeInProcess(unittest.TestCase):
    """``cmd_serve --until-idle`` with an injected Container query."""

    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        old = review_cli.SWEEP_INTERVAL
        review_cli.SWEEP_INTERVAL = 0.05
        self.addCleanup(setattr, review_cli, "SWEEP_INTERVAL", old)
        self.containers = ["c0ffee"]

    def query(self):
        return None if self.containers == "FAIL" else list(self.containers)

    def serve(self, recorder=None, until_idle=True) -> tuple:
        recorder = recorder or rs.Recorder()
        stop, ready, result = threading.Event(), threading.Event(), {}
        args = argparse.Namespace(port=0, no_notify=False, until_idle=until_idle,
                                  idle_interval=0.05)
        err = io.StringIO()
        svc = ReviewService(self.f.paths, log=lambda m: None)

        def run():
            with redirect_stderr(err):
                result["rc"] = review_cli.cmd_serve(svc, args, recorder, stop=stop, ready=ready,
                                                    query=self.query)
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        return thread, ready, result, err, recorder

    def test_the_end_is_decided_under_the_lifecycle_lock(self):
        thread, ready, result, err, _ = self.serve()
        self.assertTrue(ready.wait(10))
        # A launcher holds the lock: it has just started a protected
        # Container that the query does not list yet.
        with lifecycle.lifecycle_lock(self.f.paths.state_dir, 5) as held:
            self.assertTrue(held)
            self.containers = []
            time.sleep(0.5)
            self.assertTrue(thread.is_alive(), "the server ended while a launcher held the lock")
            self.assertIsNotNone(lifecycle.running_server(self.f.svc.store))
            self.containers = ["new"]
        time.sleep(0.5)
        self.assertTrue(thread.is_alive(), "the server ended next to a new protected Container")
        self.containers = []
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["rc"], 0)
        self.assertIsNone(self.f.svc.store.read_server_info())
        self.assertIn("no protected Container runs any more", err.getvalue())

    def test_pending_proposals_survive_the_end_and_are_announced_again(self):
        self.f.submit()
        thread, ready, _, _, first = self.serve()
        self.assertTrue(ready.wait(10))
        self.assertTrue(wait_until(lambda: first.notifications))
        self.containers = []
        thread.join(10)
        self.assertFalse(thread.is_alive())
        pending = self.f.svc.store.pending()
        self.assertEqual(len(pending), 1)
        self.containers = ["c0ffee"]
        thread, ready, _, _, second = self.serve()
        self.assertTrue(ready.wait(10))
        self.assertTrue(wait_until(lambda: second.notifications))
        self.assertEqual(second.notifications[0]["proposal"], pending[0]["id"])
        self.containers = []
        thread.join(10)

    def test_a_failing_engine_ends_the_server_after_repeated_failures(self):
        thread, ready, _, err, _ = self.serve()
        self.assertTrue(ready.wait(10))
        self.containers = "FAIL"
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertIn(f"`docker ps` failed {lifecycle.IDLE_FAILURES} times in a row",
                      err.getvalue())

    def test_a_launched_server_waits_for_the_lock_of_an_ending_server(self):
        fd = lifecycle.acquire_server_lock(self.f.paths.state_dir, 0)
        thread, ready, _, _, _ = self.serve()
        self.assertFalse(ready.wait(0.5), "started while another server held the lock")
        os.close(fd)
        self.assertTrue(ready.wait(10))
        self.containers = []
        thread.join(10)

    def test_a_server_started_by_hand_waits_for_what_follows_a_killed_one(self):
        """:mod:`review.watch` holds the lock while it works; no server runs."""
        fd = lifecycle.acquire_server_lock(self.f.paths.state_dir, 0)
        _, ready, result, _, _ = self.serve(until_idle=False)
        self.assertFalse(ready.wait(2.5))
        self.assertEqual(result, {}, "refused, although no server runs")
        os.close(fd)
        self.assertTrue(ready.wait(10))

    def test_a_server_started_by_hand_is_refused_next_to_a_running_one_and_never_idles(self):
        thread, ready, _, _, _ = self.serve(until_idle=False)
        self.assertTrue(ready.wait(10))
        args = argparse.Namespace(port=0, no_notify=False)
        started = time.monotonic()
        with redirect_stderr(io.StringIO()) as err:
            rc = review_cli.cmd_serve(ReviewService(self.f.paths, log=lambda m: None), args,
                                      rs.Recorder())
        self.assertLess(time.monotonic() - started, 5, "a manual start waited like a launched one")
        self.assertEqual(rc, 1)
        self.assertIn("already running", err.getvalue())
        self.containers = []
        time.sleep(0.5)
        self.assertTrue(thread.is_alive(), "a server started by hand ended by itself")


class Status(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def status(self, containers) -> tuple:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = review_cli.cmd_status(self.f.svc, query=lambda: containers)
        return rc, out.getvalue()

    def test_a_missing_server_is_shown_with_the_command_to_start_it(self):
        self.f.submit()
        self.f.svc.sweep()
        rc, out = self.status(["c0ffee"])
        self.assertEqual(rc, 1)
        self.assertIn("Review server: NOT running. No proposal and no rebase warning is "
                      "delivered until it runs.", out)
        self.assertIn("Protected Containers running: 1", out)
        self.assertIn("Pending proposals: 1", out)
        self.assertIn("Start it: boxa review serve", out)
        rc, out = self.status([])
        self.assertEqual(rc, 0)
        self.assertIn("NOT running", out)
        rc, out = self.status(None)
        self.assertEqual(rc, 1)
        self.assertIn("unknown (docker ps failed)", out)

    def test_a_running_server_is_shown(self):
        fd = lifecycle.acquire_server_lock(self.f.paths.state_dir, 0)
        self.addCleanup(os.close, fd)
        self.f.svc.store.write_server_info({"instance": "i" * 32, "port": 4242,
                                            "pid": os.getpid(), "root": "/r/" + "0" * 16})
        rc, out = self.status(["c0ffee"])
        self.assertEqual(rc, 0)
        self.assertIn(f"Review server: running on http://127.0.0.1:4242 (pid {os.getpid()})", out)

    def test_the_status_command_is_wired(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()), \
                mock.patch.dict(os.environ, rs.fake_docker(self.f.tmp)):
            rc = review_cli.main(["status"], platform=rs.Recorder(), env=self.f.env)
        self.assertEqual(rc, 0)
        self.assertIn("Review server: NOT running", out.getvalue())


@unittest.skipUnless(gs.docker_ready(), "needs docker and the local golang:1.22 image")
class RealEngine(unittest.TestCase):
    """The label filter and the end of the server against a real engine.

    The machine's own protected Containers may run meanwhile: the ``docker``
    of the started server adds a label of this test to the query."""

    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.addCleanup(rs.stop_review_servers, self.f.home)
        self.names = []
        self.label = f"boxa-test=issue14-{uuid.uuid4().hex[:10]}"
        self.bin = os.path.join(self.f.tmp, "own-bin")
        os.mkdir(self.bin)
        exe = os.path.join(self.bin, "docker")
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nexec {gs.sq(shutil.which("docker"))} "$@" '
                     f"--filter label={self.label}\n")
        os.chmod(exe, 0o755)

    def run_container(self, labelled: bool) -> str:
        name = f"boxa-lifecycle-test-{uuid.uuid4().hex[:10]}"
        args = ["docker", "run", "-d", "--name", name, "--network", "none", "--label",
                self.label]
        if labelled:
            args += ["--label", f"{lifecycle.PROTECTION_LABEL}=1"]
        proc = subprocess.run(args + [gs.IMAGE, "sleep", "infinity"], capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.names.append(name)
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", name], capture_output=True,
                        timeout=60)
        return proc.stdout.strip()

    def test_docker_rm_of_the_last_protected_container_ends_the_server(self):
        plain = self.run_container(labelled=False)
        protected = self.run_container(labelled=True)
        found = lifecycle.protected_containers()
        self.assertIsNotNone(found)
        self.assertTrue(any(protected.startswith(i) for i in found), found)
        self.assertFalse(any(plain.startswith(i) for i in found), found)
        env = dict(os.environ, HOME=self.f.home,
                   PATH=self.bin + os.pathsep + os.environ["PATH"])
        for key in ("BOXA_REVIEW_POLICY", "BOXA_REVIEW_STATE_DIR", "BOXA_REVIEW_INBOX_DIR",
                    "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
            env.pop(key, None)
        # The CLI of a real Docker client reads its config from HOME; keep
        # the caller's engine.
        env.setdefault("DOCKER_CONFIG", os.path.join(os.path.expanduser("~"), ".docker"))
        proc = subprocess.run([sys.executable, "-I", "-c", _ENSURE, rs.SCRIPTS, "0.3", ""],
                              env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("STATE=started", proc.stdout, proc.stderr)
        store = Store(self.f.paths)
        pid = lifecycle.running_server(store)["pid"]
        time.sleep(1.0)
        self.assertEqual(rs.review_servers(self.f.home), [pid])
        subprocess.run(["docker", "rm", "-f", self.names[1]], capture_output=True, timeout=60)
        self.assertTrue(wait_until(lambda: not rs.review_servers(self.f.home), 20),
                        "the server did not end after docker rm -f")
        self.assertIsNone(store.read_server_info())


if __name__ == "__main__":
    unittest.main()
