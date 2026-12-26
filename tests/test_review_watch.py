#!/usr/bin/env python3
"""The notifications of a killed review server (issue host-test-findings 15).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_watch   # repo root

What is load-bearing here:

  * after ``kill -9`` no notification has a link any more, and those of what
    still waits name the terminal command; they pop up again where the
    replacement takes the old popup off the screen, and only after a kill;
  * a server that ends in order is not cleaned up after a second time;
  * the notifications of the next server are not touched.

:class:`Killed` uses real processes. Only ``powershell.exe`` is a stand-in that
writes down what it was asked to show, so it needs a WSL kernel.
"""

from __future__ import annotations

import http.client
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guard_support as gd  # noqa: E402
import review_support as rs  # noqa: E402
from review import approval, lifecycle, watch  # noqa: E402
from review import platform as review_platform  # noqa: E402
from test_review_danger import Base  # noqa: E402

TERMINAL = "In a terminal: boxa review show"


class Waiting(Base):
    def request(self):
        """A Git command that waits for a decision."""
        request = approval.Request(self.svc.guard_dir, {
            "command": "git rebase --continue", "op": "rebase", "projects": [self.fx.project],
            "directory": self.fx.project, "programs": 1, "findings": ["x"], "commits": "",
            "remark": "", "containers": [], "down": "", "fingerprint": ""}, 600)
        self.addCleanup(request.close)
        return approval.waiting(self.svc.guard_dir)[0]["id"]


class TakeOver(Waiting):
    def killed(self):
        """The server is gone, and only the kernel cleaned up after it."""
        server, self.fx.server = self.fx.server, None
        server.shutdown()
        os.close(self.fx.server_lock)
        return server

    def take_over(self, server, quiet_hides=False):
        desktop = rs.Recorder()
        desktop.quiet_hides = quiet_hides
        done = watch.take_over(self.fx.paths, server.instance, desktop, self.fx.log.append)
        return done, desktop

    def test_what_still_waits_names_the_command_quietly(self):
        self.fx.plant()
        req_id = self.request()
        self.notify()
        server = self.killed()
        self.assertIsNotNone(self.svc.store.read_server_info())
        done, desktop = self.take_over(server)
        self.assertTrue(done)
        self.assertEqual(desktop.cleared, [[]])  # everything with a link
        self.assertEqual(desktop.notifications, [])
        self.assertEqual([(w["tag"], w["quiet"], w["body"].split("\n")[0])
                          for w in desktop.warnings],
                         [(self.one().id, True, TERMINAL), (req_id, True, TERMINAL)])
        self.assertIsNone(self.svc.store.read_server_info())
        # The next server gives them a link again, also without a new alert.
        self.fx.server = server  # its values only
        nxt = rs.Recorder()
        self.svc.notify_rebase(nxt, "next", server.base_url)
        self.fx.server = None
        self.assertEqual([n["quiet"] for n in nxt.notifications], [True])

    def test_what_still_waits_comes_back_to_the_screen(self):
        self.fx.plant()
        req_id = self.request()
        self.notify()
        _, desktop = self.take_over(self.killed(), quiet_hides=True)
        self.assertEqual([(w["tag"], w["quiet"]) for w in desktop.warnings],
                         [(self.one().id, False), (req_id, False)])

    def test_a_state_nobody_has_announced_is_an_alert(self):
        self.fx.plant()
        _, desktop = self.take_over(self.killed())
        self.assertEqual([(w["quiet"], w["body"].split("\n")[0]) for w in desktop.warnings],
                         [(False, TERMINAL)])

    def test_a_kept_state_stays_silent(self):
        self.conflict()
        self.add("exec touch /tmp/x\n")
        self.notify()
        self.assertEqual(self.decide("keep")["phase"], "done")
        _, desktop = self.take_over(self.killed())
        self.assertEqual((desktop.cleared[0], desktop.warnings), ([], []))

    def test_the_next_server_is_left_alone(self):
        self.fx.plant()
        self.notify()
        with mock.patch.object(watch, "LOCK_WAIT", 0.1):  # the fixture's server holds the lock
            done, desktop = self.take_over(self.fx.server)
        self.assertFalse(done)
        self.assertEqual((desktop.cleared, desktop.warnings), ([], []))
        self.assertIsNotNone(lifecycle.running_server(self.svc.store))

    def test_a_sender_that_never_ends_does_not_hold_the_lock_forever(self):
        self.fx.plant()
        server = self.killed()
        sender_fd = lifecycle.acquire_sender_lock(self.fx.paths.state_dir, 0)
        self.addCleanup(os.close, sender_fd)
        def held():
            fd = lifecycle.acquire_server_lock(self.fx.paths.state_dir, 0)
            if fd is None:
                return True
            os.close(fd)
            return False

        for sender_wait, send_wait, warnings in ((0.2, 40, 1), (5, 0.2, 0)):
            with self.subTest(sender_wait=sender_wait, send_wait=send_wait):
                desktop, done, result = rs.Recorder(), threading.Event(), []

                def take():
                    result.append(watch.take_over(self.fx.paths, server.instance, desktop,
                                                  self.fx.log.append))
                    done.set()

                with mock.patch.object(lifecycle, "SENDER_WAIT", sender_wait), \
                        mock.patch.object(watch, "SEND_WAIT", send_wait):
                    worker = threading.Thread(target=take, daemon=True)
                    worker.start()
                    gd.wait_for(held, timeout=1, what="the lock held while waiting for the sender")
                    self.assertTrue(done.wait(2), "still waits for the sender")
                    worker.join()
                self.assertEqual(result, [True])
                self.assertEqual(len(desktop.warnings), warnings)
                self.assertFalse(held(), "the next server cannot take the lock")

    def test_slow_takeover_starts_nothing_after_its_deadline(self):
        self.fx.plant()
        self.fx.git("worktree", "add", "-q", "--detach", self.fx.project + "/second")
        shutil.copytree(os.path.dirname(self.todo),
                        os.path.join(self.fx.gitdir, "worktrees", "second", "rebase-merge"))
        states = self.svc.states.found()[0]
        self.assertEqual(len(states), 2)
        server = self.killed()

        class Slow(rs.Recorder):
            slow = ""

            def clear(self, tags):
                super().clear(tags)
                if self.slow == "clear":
                    time.sleep(0.2)  # a slow desktop call, not a condition to poll

            def warn(self, *args, **kw):
                result = super().warn(*args, **kw)
                if self.slow == "warn":
                    time.sleep(0.2)
                return result

        for slow in ("clear", "warn"):
            with self.subTest(slow=slow):
                self.svc.states._save({})
                desktop = Slow()
                desktop.slow = slow
                with mock.patch.object(watch, "SEND_WAIT", 0.1):
                    self.assertTrue(watch.take_over(self.fx.paths, server.instance, desktop,
                                                   self.fx.log.append))
                self.assertEqual(desktop.cleared, [[]])
                self.assertEqual(len(desktop.warnings), int(slow == "warn"))
                announced = self.svc.states._load()
                self.assertEqual(set(announced), {w["tag"] for w in desktop.warnings})
                nxt = rs.Recorder()
                self.svc.notify_rebase(nxt, "next", server.base_url)
                self.assertEqual({n["proposal"] for n in nxt.notifications},
                                 {s.id for s in states})
                self.assertEqual(sum(not n["quiet"] for n in nxt.notifications),
                                 2 - len(desktop.warnings))


@unittest.skipUnless(review_platform._is_wsl(), "Windows notifications need a WSL kernel")
class Killed(Waiting):
    def setUp(self):
        super().setUp()
        self.fx.stop_server()
        self.shown = os.path.join(self.fx.root, "shown")
        os.mkdir(self.shown)
        self.sending = os.path.join(self.fx.root, "sending")
        self.sent = os.path.join(self.fx.root, "sent")
        exe = os.path.join(self.fx.root, "powershell.exe")
        with open(exe, "w") as fh:
            fh.write(f'#!{sys.executable} -I\n'
                     'import os, time\n'
                     'slow = os.environ.get("BOXA_TEST_SLOW_TOAST") and '
                     'os.environ.get("BOXA_TOAST_LAUNCH")\n'
                     'if slow:\n'
                     f'    with open({self.sending + ".part"!r}, "w") as f: f.write(str(os.getpid()))\n'
                     f'    os.rename({self.sending + ".part"!r}, {self.sending!r})\n'
                     '    time.sleep(2)  # a toast still being sent when the server dies\n'
                     f'path = {self.shown!r} + "/" + str(time.time_ns())\n'
                     'with open(path + ".part", "w") as f:\n'
                     '    for key in ("TAG", "LAUNCH", "QUIET", "BODY"):\n'
                     '        prefix = key.lower() + "=" if key != "BODY" else ""\n'
                     '        f.write(prefix + os.environ.get("BOXA_TOAST_" + key, "") + "\\n")\n'
                     'os.rename(path + ".part", path)\n'
                     'if slow:\n'
                     f'    with open({self.sent!r}, "w") as f: f.write("done")\n')
        os.chmod(exe, 0o755)

    def toasts(self):
        """``(tag, link, quiet, first line)`` of each call; a removal has no tag."""
        found = []
        for name in sorted(n for n in os.listdir(self.shown) if not n.endswith(".part")):
            with open(os.path.join(self.shown, name)) as fh:
                tag, launch, quiet, first = fh.read().split("\n")[:4]
            found.append((tag[4:], launch[7:], quiet != "quiet=", first))
        return found

    def serve(self, announced=True, sender_wait=None):
        """Its own process group, as in the owner's terminal."""
        code = ("import signal, sys; sys.path.insert(0, sys.argv[1]); "
                "signal.signal(signal.SIGHUP, signal.SIG_DFL); "
                "import review.cli as cli; from review import lifecycle; ")
        if sender_wait is not None:
            code += f"lifecycle.SENDER_WAIT = {sender_wait!r}; "
        code += "sys.exit(cli.main(sys.argv[2:]))"
        proc = subprocess.Popen([sys.executable, "-I", "-c", code, rs.SCRIPTS, "serve"],
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        self.addCleanup(proc.wait, 20)
        self.addCleanup(rs.stop_review_servers, self.fx.home)
        if not announced:
            return proc
        gd.wait_for(lambda: len(self.toasts()) == 2, what="the two notifications")
        # A server killed before it wrote this down is
        # test_a_state_nobody_has_announced_is_an_alert.
        gd.wait_for(lambda: self.svc.states._load().get(self.one().id, {}).get("instance"),
                    what="the record of the notification")
        self.assertEqual(len(rs.review_watchers(self.fx.home)), 1)
        return proc

    def ready(self, proc, timeout=1):
        """The server answers while its sweep may still wait for a sender."""
        gd.wait_for(lambda: (lifecycle.running_server(self.svc.store) or {}).get("pid") == proc.pid,
                    timeout=timeout, what="the server reports ready")
        info = lifecycle.running_server(self.svc.store)
        conn = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=0.3)
        self.addCleanup(conn.close)
        conn.request("GET", "/")
        self.assertLess(conn.getresponse().status, 500)
        return info

    def ends(self, how, proc, quiet):
        """Both notifications lost their link, once."""
        how(proc.pid)
        gd.wait_for(lambda: not rs.review_servers(self.fx.home)
                    and not rs.review_watchers(self.fx.home), timeout=30, what="the end of both")
        state, request = self.one().id[:16], self.req_id[:16]
        self.assertEqual(self.toasts()[2:], [("", "", False, ""),
                                             (state, "", quiet, TERMINAL),
                                             (request, "", quiet, TERMINAL)])

    def test_the_link_goes_after_a_kill_and_after_an_orderly_end(self):
        self.fx.plant()
        self.req_id = self.request()
        for signum in (signal.SIGKILL, signal.SIGHUP, signal.SIGTERM):
            with self.subTest(signum):
                for name in os.listdir(self.shown):
                    os.unlink(os.path.join(self.shown, name))
                proc = self.serve()
                self.assertTrue(all(t[1] for t in self.toasts()), self.toasts())
                self.ends(lambda pid: os.killpg(pid, signum), proc,
                          quiet=signum == signal.SIGTERM)

    def test_an_orphaned_sender_finishes_before_the_replacement(self):
        self.fx.plant()
        with mock.patch.dict(os.environ, BOXA_TEST_SLOW_TOAST="1"):
            proc = self.serve(announced=False)
        gd.wait_for(lambda: os.path.exists(self.sending), timeout=5, what="the linked toast starts")
        with open(self.sending) as fh:
            sender = int(fh.read())

        self.addCleanup(self.kill_sender, sender)
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(5)
        gd.wait_for(lambda: os.path.exists(self.sent), timeout=4, what="the orphan finishes")
        gd.wait_for(lambda: not rs.review_watchers(self.fx.home), timeout=4,
                    what="the replacement finishes")
        toasts = [t for t in self.toasts() if t[0] == self.one().id[:16]]
        self.assertTrue(any(t[1] for t in toasts), toasts)
        self.assertEqual(toasts[-1][1:], ("", False, TERMINAL), toasts)

    def test_a_new_server_waits_for_the_sender_even_when_both_old_processes_are_killed(self):
        self.fx.plant()
        with mock.patch.dict(os.environ, BOXA_TEST_SLOW_TOAST="1"):
            old = self.serve(announced=False)
        gd.wait_for(lambda: os.path.exists(self.sending), timeout=2, what="the old sender starts")
        with open(self.sending) as fh:
            sender = int(fh.read())
        self.addCleanup(self.kill_sender, sender)
        gd.wait_for(lambda: rs.review_watchers(self.fx.home), timeout=2, what="the old watcher")
        for pid in rs.review_watchers(self.fx.home) + [old.pid]:
            os.kill(pid, signal.SIGKILL)
        old.wait(2)
        new = self.serve(announced=False)
        info = self.ready(new)
        link = f"http://127.0.0.1:{info['port']}{info['root']}/"
        tag = self.one().id[:16]
        gd.wait_for(lambda: os.path.exists(self.sent)
                    and any(t[0] == tag and t[1].startswith(link) for t in self.toasts()),
                    timeout=3, what="both senders finish")
        toasts = [t for t in self.toasts() if t[0] == tag]
        self.assertEqual(len(toasts), 2, toasts)
        self.assertTrue(toasts[-1][1].startswith(link), toasts)
        self.assertFalse(toasts[0][1].startswith(link), toasts)

    def test_a_held_sender_lock_delays_neither_readiness_nor_notifications_forever(self):
        self.fx.plant()
        fd = lifecycle.acquire_sender_lock(self.fx.paths.state_dir, 0)
        self.addCleanup(os.close, fd)
        proc = self.serve(announced=False, sender_wait=1.0)
        self.ready(proc, timeout=0.6)
        self.assertEqual(self.toasts(), [], "sent before waiting for the sender lock")
        gd.wait_for(lambda: any(t[1] for t in self.toasts()), timeout=2,
                    what="notifications despite the held sender lock")
        self.assertIsNone(lifecycle.acquire_sender_lock(self.fx.paths.state_dir, 0))
        proc.terminate()
        self.assertEqual(proc.wait(2), 0)

    def test_stop_ends_the_sender_wait(self):
        fd = lifecycle.acquire_sender_lock(self.fx.paths.state_dir, 0)
        self.addCleanup(os.close, fd)
        proc = self.serve(announced=False)
        self.ready(proc)
        proc.terminate()
        self.assertEqual(proc.wait(2), 0)

    @staticmethod
    def kill_sender(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


if __name__ == "__main__":
    unittest.main()
