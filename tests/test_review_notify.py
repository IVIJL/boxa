#!/usr/bin/env python3
"""Notifications, opening pending changes and restarts (issue 03, criterion 2).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_notify   # repo root
    python3 tests/test_review_notify.py                               # standalone

The desktop is replaced by a recorder (``review_support.Recorder``); no real
notification is shown and no browser is launched.

What is load-bearing here:

  * one notification per pending proposal; a repeated submission and a
    second sweep add none; a burst coalesces into one summary;
  * the text names the effect and the target from the host policy and holds
    no content, no attribution note and no credential;
  * the link starts a session once, for the page of the proposal or for the
    list, and ends with what it announced, whoever decided it (issue 23);
  * a used link of a proposal that still waits is replaced without an alert
    when no session is left; an undelivered one is void and tried again;
  * opening a page or a link never approves anything;
  * ``boxa review list`` and ``boxa review open`` are the host-only way to
    reach pending changes; ``open`` puts its single-use secret only in the
    URL it hands to the browser seam, never on stdout or stderr;
  * pending proposals and their notification survive a service restart.
"""

from __future__ import annotations

import argparse
import base64
import io
import os
import re
import sys
import threading
import unittest
import urllib.request
import warnings
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402
from review import cli as review_cli  # noqa: E402
from review import platform as review_platform  # noqa: E402
from review import server as review_server  # noqa: E402
from review.platform import safe_review_url  # noqa: E402
from review.service import DecisionError, ReviewService  # noqa: E402
from review.store import since_boot  # noqa: E402


class Notifications(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.rec_platform = rs.Recorder()
        self.instance = "1" * 32
        self.base = "http://127.0.0.1:4567"

    def notify(self, instance=None):
        return self.f.svc.notify(self.rec_platform, instance or self.instance, self.base)

    def test_one_notification_per_proposal_without_secrets(self):
        self.f.submit(note="password = hunter2 UNTRUSTED")
        rec = self.f.svc.sweep()[0]
        self.assertEqual(self.notify(), 1)
        n = self.rec_platform.notifications[0]
        self.assertIn("Replace the fixture note", n["body"])
        self.assertIn("fixture-note", n["body"])
        self.assertIn("app", n["body"])
        for leak in ("hunter2", "UNTRUSTED", "green", "password"):
            self.assertNotIn(leak, n["title"] + n["body"] + n["url"])
        self.assertEqual((n["proposal"], n["quiet"]), (rec["id"], False))
        self.assertRegex(n["url"], f"^{self.base}/auth/[A-Za-z0-9_-]{{43}}$")
        self.assertTrue(safe_review_url(n["url"]))
        self.assertNotIn(n["url"].rsplit("/", 1)[1], n["title"] + n["body"] + n["hint"])
        self.assertEqual(self.notify(), 0, "a second sweep does not notify again")

    def test_repeated_submission_coalesces(self):
        rid1 = self.f.submit()
        self.f.svc.sweep()
        rid2 = self.f.submit()
        self.assertEqual(self.f.svc.sweep(), [])
        self.assertEqual(self.f.status(rid2)["reason"], "coalesced")
        self.assertEqual(self.f.status(rid2)["proposal"], self.f.status(rid1)["proposal"])
        self.assertEqual(self.notify(), 1)
        self.assertEqual(len(self.f.svc.store.pending()), 1)

    def test_burst_coalesces_into_one_summary(self):
        for i in range(4):
            self.f.targets.append(self.f.default_target(
                id=f"t{i}", path=os.path.join(self.f.target_dir, f"t{i}.conf")))
        self.f.write_policy()
        for i in range(4):
            self.f.submit(target=f"t{i}", base=None, new=f"v{i}\n".encode())
        self.assertEqual(len(self.f.svc.sweep()), 4)
        self.assertEqual(self.notify(), 1)
        n = self.rec_platform.notifications[0]
        self.assertIn("4 proposed changes", n["body"])
        self.assertRegex(n["url"], f"^{self.base}/auth/[A-Za-z0-9_-]{{43}}$")

    def test_pending_survives_restart_and_is_announced_once_again(self):
        self.f.submit()
        rec = self.f.svc.sweep()[0]
        self.notify()
        restarted = ReviewService(self.f.paths, log=lambda m: None)
        restarted.start()
        self.assertEqual([r["id"] for r in restarted.store.pending()], [rec["id"]])
        # The old toast's port is dead after a restart: the new instance
        # announces the still-pending proposal once.
        self.assertEqual(restarted.notify(self.rec_platform, "2" * 32, "http://127.0.0.1:9999"), 1)
        self.assertEqual(restarted.notify(self.rec_platform, "2" * 32, "http://127.0.0.1:9999"), 0)

    def test_request_waiting_in_outbox_survives_service_downtime(self):
        rid = self.f.submit()  # the service is not sweeping yet
        restarted = ReviewService(self.f.paths, log=lambda m: None)
        restarted.start()
        self.assertEqual(len(restarted.sweep()), 1)
        self.assertEqual(self.f.status(rid)["state"], "pending")

    def test_safe_review_url(self):
        self.assertTrue(safe_review_url("http://127.0.0.1:1234/p/" + "a" * 32))
        for bad in ("http://localhost:1/", "file:///etc/passwd", "http://127.0.0.1:1/?x=1",
                    "http://127.0.0.1:1/\"&calc", "javascript:alert(1)"):
            self.assertFalse(safe_review_url(bad), bad)


class Links(unittest.TestCase):
    """The link of a proposal's notification (issue 23), over HTTP."""

    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        for i in range(6):
            self.f.targets.append(self.f.default_target(
                id=f"t{i}", path=os.path.join(self.f.target_dir, f"t{i}.conf")))
        self.f.write_policy()
        self.log = []
        self.server = rs.start_server(self.f.svc, self.log.append)
        self.addCleanup(self.server.shutdown)
        self.desktop = rs.Recorder()
        self.later = 0.0
        self.server.clock = lambda: since_boot() + self.later

    def propose(self, *targets) -> list:
        """New proposals, in the order of ``targets``; without one the usual."""
        for target in targets or ("fixture-note",):
            if target == "fixture-note":
                self.f.submit(target=target)
            else:
                self.f.submit(target=target, base=None, new=b"v\n")
        made = {r["target_id"]: r for r in self.f.svc.sweep()}
        return [made[t] for t in targets or ("fixture-note",)]

    def notify(self, desktop=None) -> int:
        return self.f.svc.notify(desktop or self.desktop, self.server.instance,
                                 self.server.base_url, self.server.has_session)

    def sent(self) -> list:
        """What came since the last call."""
        new, self.desktop.notifications = self.desktop.notifications, []
        return new

    def announced(self) -> dict:
        self.notify()
        new = self.sent()
        self.assertEqual(len(new), 1, new)
        return new[0]

    def click(self, note, user=None) -> tuple:
        return (user or rs.Browser(self.server)).get(note["url"][len(self.server.base_url):])

    def leads_to(self, note) -> str:
        """The page a browser without a session gets, from the root."""
        status, headers, _ = self.click(note)
        self.assertEqual(status, 303)
        return headers["location"][len(self.server.root):]

    def assert_void(self, note, words) -> str:
        status, headers, html = self.click(note)
        self.assertEqual(status, 403)
        self.assertNotIn("set-cookie", headers)
        self.assertIn(words, html)
        self.assertIn("See what waits now", html)
        return html

    def assert_ended(self, note) -> None:
        self.assertNotIn("used already", self.assert_void(note, "This link has ended"))

    def decide_elsewhere(self, rec, action="reject") -> None:
        """Another process, such as a command in a terminal."""
        ReviewService(self.f.paths, log=lambda m: None).decide(
            rec["id"], action, rec["digest"], rec["scope"])

    def sessions_end(self) -> None:
        self.later += 31 * 60

    def a_minute_passes(self) -> None:
        self.f.svc._retry_at = {i: at - 61 for i, at in self.f.svc._retry_at.items()}

    def valid(self) -> int:
        tickets = os.listdir(os.path.join(self.f.svc.store.root, "tickets"))
        return len([t for t in tickets if "." not in t])

    def test_a_click_opens_the_page_in_a_browser_without_a_session(self):
        rec, = self.propose()
        note, user = self.announced(), rs.Browser(self.server)
        status, headers, _ = self.click(note, user)
        self.assertEqual((status, headers["location"]),
                         (303, f"{self.server.root}/p/{rec['id']}"))
        status, _, html = user.get(headers["location"], raw_path=True)
        self.assertEqual(status, 200)
        self.assertIn('class="add"', html)
        # The click decided nothing, and the page keeps its rules.
        self.assertEqual(self.f.svc.store.load(rec["id"])["state"], "pending")
        path = f"/p/{rec['id']}/decide"
        form = rs.form_fields(html, path)
        self.assertEqual(form["action"], "approve")
        self.assertEqual(rs.Browser(self.server).post(path, form)[0], 401)
        for change in ({"csrf": "0" * 64}, {"digest": "0" * 64}):
            self.assertEqual(user.post(path, dict(form, **change))[0], 403, change)
        self.assertEqual(user.post(path, form, origin="http://evil.example")[0], 403)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(user.post(path, form)[0], 200)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)

    def test_a_click_on_the_summary_opens_the_list(self):
        recs = self.propose("t0", "t1", "t2")
        note, user = self.announced(), rs.Browser(self.server)
        self.assertEqual(note["proposal"], None)
        status, headers, _ = self.click(note, user)
        self.assertEqual((status, headers["location"]), (303, f"{self.server.root}/"))
        html = user.get("/")[2]
        for rec in recs:
            self.assertIn(rec["id"], html)

    def test_it_works_once_and_only_its_hash_is_kept(self):
        self.propose()
        note = self.announced()
        secret = note["url"].rsplit("/", 1)[1]

        def kept_somewhere():
            for folder, _, names in os.walk(self.f.home):
                for name in names:
                    with open(os.path.join(folder, name), "rb") as fh:
                        if secret in name or secret.encode() in fh.read():
                            return os.path.join(folder, name)
        self.assertEqual(self.valid(), 1)
        self.assertIsNone(kept_somewhere())
        self.assertEqual(self.click(note)[0], 303)
        self.assertIn("The proposal still waits", self.assert_void(note, "used already"))
        self.assertIsNone(kept_somewhere())
        self.assertIn("GET auth 303", self.log)
        self.assertNotIn(secret, "\n".join(self.log + self.f.log))

    def test_a_used_link_leads_a_browser_with_its_session_back_to_the_page(self):
        rec, = self.propose()
        note, user = self.announced(), rs.Browser(self.server)
        self.click(note, user)
        status, headers, _ = self.click(note, user)
        self.assertEqual((status, headers["location"]),
                         (303, f"{self.server.root}/p/{rec['id']}"))
        self.assertNotIn("set-cookie", headers)

    def test_it_belongs_to_the_running_server(self):
        self.propose()
        note = self.announced()
        other = rs.start_server(ReviewService(self.f.paths, log=lambda m: None))
        self.addCleanup(other.shutdown)
        secret = note["url"].rsplit("/", 1)[1]
        self.assertEqual(rs.Browser(other).get(f"/auth/{secret}")[0], 403)
        self.assertFalse(other.has_session())

    def test_it_ends_with_its_proposal_whoever_decided(self):
        def terminal(action):
            return lambda rec: self.decide_elsewhere(rec, action)

        def in_the_browser(rec):
            user, path = rs.Browser(self.server), f"/p/{rec['id']}"
            rs.login(self.server, user, path)
            form = rs.form_fields(user.get(path)[2], path + "/decide")
            self.assertEqual(user.post(path + "/decide", dict(form, action="reject"))[0], 200)

        def replaced(rec):
            self.f.submit(new=b"another\n")
            self.assertEqual(len(self.f.svc.sweep()), 1)

        def stale(rec):
            with open(self.f.target, "ab") as fh:
                fh.write(b"moved\n")
            with self.assertRaises(DecisionError):
                self.decide_elsewhere(rec, "approve")
        for name, end, state in (("a terminal", terminal("reject"), "rejected"),
                                 ("a browser", in_the_browser, "rejected"),
                                 ("a newer one", replaced, "superseded"),
                                 ("a changed target", stale, "stale"),
                                 ("an approval", terminal("approve"), "applied")):
            with self.subTest(name):
                with open(self.f.target, "wb") as fh:
                    fh.write(rs.BASE_TEXT)
                rec, note = self.propose()[0], self.announced()
                end(rec)
                self.assertEqual(self.f.svc.store.load(rec["id"])["state"], state)
                self.notify()
                self.assertEqual(self.desktop.cleared[-1], [rec["id"]])
                self.assert_ended(note)
                for left in self.f.svc.store.pending():
                    self.decide_elsewhere(left)
                self.notify()
                self.sent()
                self.assertEqual(self.valid(), 0)

    def test_before_the_next_look_it_only_shows_what_was_decided(self):
        rec, = self.propose()
        note, user = self.announced(), rs.Browser(self.server)
        self.decide_elsewhere(rec)
        status, headers, _ = self.click(note, user)
        self.assertEqual(status, 303)
        status, _, html = user.get(headers["location"], raw_path=True)
        self.assertEqual(status, 200)
        self.assertIn("rejected", html)
        self.assertNotIn("<form", html)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)

    def test_the_link_of_a_summary_ends_with_its_last_proposal(self):
        recs = self.propose("t0", "t1", "t2")
        note = self.announced()
        for rec in recs[:2]:
            self.decide_elsewhere(rec)
            self.assertEqual(self.notify(), 0)
        self.assertEqual((self.valid(), self.desktop.cleared), (1, []))
        # One that came later has its own link and does not keep this one.
        later, = self.propose("t3")
        own = self.announced()
        self.decide_elsewhere(recs[2])
        self.notify()
        self.assertEqual(self.desktop.cleared, [[""]])
        self.assert_ended(note)
        self.assertEqual(self.leads_to(own), f"/p/{later['id']}")

    def test_a_link_of_its_own_stays_when_a_summary_comes(self):
        first, = self.propose()
        own = self.announced()
        self.propose("t0", "t1", "t2")
        summary = self.announced()
        self.assertIn("3 proposed changes", summary["body"])
        self.assertEqual(self.leads_to(own), f"/p/{first['id']}")
        self.assertEqual(self.leads_to(summary), "/")

    def test_a_newer_summary_takes_the_place_of_the_older(self):
        """Windows shows one of them, so it speaks for all it replaced."""
        old_ones = self.propose("t0", "t1", "t2")
        old = self.announced()
        new_ones = self.propose("t3", "t4", "t5")
        new = self.announced()
        self.assertIn("6 proposed changes", new["body"])
        self.assertFalse(new["quiet"])
        self.assert_ended(old)
        for rec in new_ones + old_ones[:2]:
            self.decide_elsewhere(rec)
        self.notify()
        self.assertEqual(self.leads_to(new), "/")

    def test_a_used_link_without_a_session_gets_a_new_one_without_an_alert(self):
        rec, = self.propose()
        old = self.announced()
        self.later += 3 * 24 * 3600
        self.assertEqual(self.notify(), 0, "it was not used")
        self.assertEqual(self.leads_to(old), f"/p/{rec['id']}")
        self.assertEqual(self.notify(), 0, "the session can still decide")
        self.sessions_end()
        new = self.announced()
        self.assertEqual((new["proposal"], new["quiet"], new["body"]),
                         (rec["id"], True, old["body"]))
        self.assertEqual(self.notify(), 0)
        self.assertEqual(self.desktop.cleared, [])
        self.assert_void(old, "used already")
        self.assertEqual(self.leads_to(new), f"/p/{rec['id']}")
        self.sessions_end()
        self.decide_elsewhere(rec)
        self.assertEqual(self.notify(), 0, "nothing waits")

    def test_a_look_during_the_click_brings_no_second_link(self):
        self.propose()
        note, real, seen = self.announced(), self.f.svc.store.consume_ticket, []
        sweep = threading.Thread(target=lambda: seen.append(self.notify()))

        def consume(*args):
            page = real(*args)
            sweep.start()  # the link is used, and its session is not there yet
            sweep.join(0.5)
            return page
        with mock.patch.object(self.f.svc.store, "consume_ticket", consume):
            self.assertEqual(self.click(note)[0], 303)
        sweep.join(10)
        self.assertEqual((seen, self.valid()), ([0], 0))

    def test_the_link_of_a_summary_is_renewed_for_what_still_waits(self):
        recs = self.propose("t0", "t1", "t2", "t3")
        self.leads_to(self.announced())
        self.decide_elsewhere(recs[0])
        self.assertEqual(self.notify(), 0)
        self.sessions_end()
        note = self.announced()
        self.assertEqual((note["proposal"], note["quiet"]), (None, True))
        self.assertIn("3 proposed changes", note["body"])
        self.assertEqual(self.leads_to(note), "/")
        # Two are no summary any more: each gets its own, and the summary goes.
        self.decide_elsewhere(recs[1])
        self.assertEqual(self.notify(), 0)
        self.sessions_end()
        self.notify()
        notes = self.sent()
        self.assertEqual({(n["proposal"], n["quiet"]) for n in notes},
                         {(r["id"], True) for r in recs[2:]})
        self.assertEqual(self.notify(), 0)
        self.assertEqual(self.desktop.cleared, [[""]])
        self.assertEqual([self.leads_to(n) for n in notes],
                         [f"/p/{n['proposal']}" for n in notes])

    def test_a_notification_that_failed_leaves_no_link_and_is_tried_again(self):
        class Dead(rs.Recorder):
            raises = False

            def notify(self, *args, **kw):
                super().notify(*args, **kw)
                if self.raises:
                    raise OSError
                return False
        dead = Dead()
        rec, = self.propose()
        self.assertEqual(self.notify(dead), 1)
        self.assertEqual(self.valid(), 0)
        self.assertEqual(self.click(dead.notifications[0])[0], 403)
        self.assertEqual(self.notify(dead), 0, "not every second")
        self.a_minute_passes()
        self.assertEqual(self.notify(dead), 1)
        self.assertEqual(len([m for m in self.f.log if "not delivered" in m]), 1)
        self.a_minute_passes()
        dead.raises = True
        with self.assertRaises(OSError):
            self.notify(dead)
        self.assertEqual((self.valid(), self.notify(dead)), (0, 0))
        self.a_minute_passes()
        note = self.announced()  # a backend works again
        self.assertEqual((note["proposal"], note["quiet"]), (rec["id"], False))
        self.leads_to(note)
        self.sessions_end()
        dead.raises = False
        self.assertEqual(self.notify(dead), 1)
        self.assertEqual(self.valid(), 0)
        self.a_minute_passes()
        self.assertTrue(self.announced()["quiet"], "it was announced before")

    def test_a_slow_desktop_holds_up_no_decision(self):
        test = self
        rec, = self.propose()

        class Slow(rs.Recorder):
            def notify(self, *args, **kw):
                other = threading.Thread(target=test.decide_elsewhere, args=(rec,), daemon=True)
                other.start()
                other.join(10)
                test.assertFalse(other.is_alive(), "the decision waits for the desktop")
                return super().notify(*args, **kw)
        slow = Slow()
        self.assertEqual(self.notify(slow), 1)
        self.assertEqual(self.f.svc.store.load(rec["id"])["state"], "rejected")
        self.assertEqual(self.notify(slow), 0)
        self.assertEqual(slow.cleared, [[rec["id"]]])
        self.assert_ended(slow.notifications[0])

    def test_what_each_desktop_gets(self):
        """Linux asks for the server that runs at the click; macOS gets the link."""
        rec, = self.propose()
        for tool, system in (("notify-send", "linux"), ("terminal-notifier", "darwin")):
            argvs = []
            with self.subTest(tool), \
                    mock.patch.object(review_platform.sys, "platform", system), \
                    mock.patch.object(review_platform, "_is_wsl", return_value=False), \
                    mock.patch.dict(os.environ, {"DISPLAY": ":99"}), \
                    mock.patch.object(review_platform.shutil, "which",
                                      side_effect=lambda name: name == tool), \
                    mock.patch.object(review_platform, "_detach",
                                      side_effect=lambda argv: argvs.append(argv) or True):
                svc = ReviewService(self.f.paths, log=lambda m: None)
                self.assertEqual(svc.notify(review_platform.RealPlatform(["boxa-open", "open"]),
                                            self.server.instance, self.server.base_url), 1)
                argv, = argvs
                link = [a for a in argv if "/auth/" in a]
                if system == "linux":
                    self.assertEqual((argv[-3:], link), (["boxa-open", "open", rec["id"]], []))
                else:
                    self.assertEqual(argv[-2:], ["-open"] + link)
                    self.assertEqual(self.leads_to({"url": link[0]}), f"/p/{rec['id']}")


class RealPlatformArgv(unittest.TestCase):
    """The thin real backend, against fake desktop binaries on PATH.

    Nothing is shown: ``powershell.exe``, ``notify-send`` and the open
    command are shell stubs that record what they were given.
    """

    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.bin = os.path.join(self.f.tmp, "bin")
        os.makedirs(self.bin)
        self.rec = os.path.join(self.f.tmp, "rec")
        os.makedirs(self.rec)
        self.old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = self.bin + ":/usr/bin:/bin"
        self.addCleanup(os.environ.__setitem__, "PATH", self.old_path)
        for var in ("DISPLAY", "WAYLAND_DISPLAY"):
            if var in os.environ:
                self.addCleanup(os.environ.__setitem__, var, os.environ[var])
        self.addCleanup(setattr, review_platform, "_is_wsl", review_platform._is_wsl)
        # The real backend detaches its listeners on purpose; their Popen
        # objects outlive the call.
        self.enterContext(warnings.catch_warnings())
        warnings.simplefilter("ignore", ResourceWarning)

    def stub(self, name: str, body: str) -> str:
        path = os.path.join(self.bin, name)
        with open(path, "w") as fh:
            fh.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o755)
        return path

    def wait_for(self, path: str) -> str:
        for _ in range(200):
            if os.path.exists(path) and os.path.getsize(path):
                with open(path) as fh:
                    return fh.read()
            threading.Event().wait(0.05)
        self.fail(f"{path} never appeared")

    def test_wsl_toast_passes_values_by_environment(self):
        self.stub("powershell.exe", f'env | grep -E "^(BOXA_TOAST|WSLENV)" | sort > {self.rec}/env\n'
                                    f'printf "%s\\n" "$@" > {self.rec}/argv\n')
        review_platform._is_wsl = lambda: True
        url = "http://127.0.0.1:5/r/0123456789abcdef/p/" + "a" * 32
        ok = review_platform.RealPlatform(["/unused"]).notify("Title", "Effect", url, "a" * 32)
        self.assertTrue(ok)
        env = self.wait_for(os.path.join(self.rec, "env"))
        self.assertIn(f"BOXA_TOAST_LAUNCH={url}", env)
        self.assertIn("WSLENV=BOXA_TOAST_APPID:BOXA_TOAST_TITLE:BOXA_TOAST_BODY:BOXA_TOAST_LAUNCH",
                      env)
        argv = self.wait_for(os.path.join(self.rec, "argv")).split()
        self.assertEqual(argv[:3], ["-NoProfile", "-NonInteractive", "-EncodedCommand"])
        self.assertNotIn(url, " ".join(argv), "values never go through the command line")

    def test_linux_click_runs_the_host_open_command(self):
        # notify-send answers as if the user clicked the default action.
        self.stub("notify-send", f'printf "%s\\n" "$@" > {self.rec}/notify\necho default\n')
        opener = self.stub("fake-open", f'printf "%s\\n" "$@" > {self.rec}/opened\n')
        review_platform._is_wsl = lambda: False
        os.environ["DISPLAY"] = ":99"
        plat = review_platform.RealPlatform([opener, "open"])
        url = "http://127.0.0.1:5/r/0123456789abcdef/p/" + "b" * 32
        self.assertTrue(plat.notify("Title", "Effect\nTarget: x", url, "b" * 32))
        self.assertEqual(self.wait_for(os.path.join(self.rec, "opened")).split(),
                         ["open", "b" * 32])
        shown = self.wait_for(os.path.join(self.rec, "notify"))
        self.assertIn("default=Open review", shown)
        self.assertIn("boxa review open", shown)

    def test_wsl_warning_has_the_icon_and_no_click_action(self):
        self.stub("powershell.exe", f'env | grep -E "^(BOXA_TOAST|WSLENV)" | sort > {self.rec}/env\n')
        review_platform._is_wsl = lambda: True
        self.assertTrue(review_platform.RealPlatform(["/unused"]).warn("DANGER", "Body"))
        env = self.wait_for(os.path.join(self.rec, "env"))
        self.assertIn("WSLENV=BOXA_TOAST_APPID:BOXA_TOAST_TITLE:BOXA_TOAST_BODY:BOXA_TOAST_ICON",
                      env)
        self.assertNotIn("BOXA_TOAST_LAUNCH", env)
        self.assertNotIn("boxa review open", env)
        icon = re.search(r"^BOXA_TOAST_ICON=(.*)$", env, re.M).group(1)
        self.assertTrue(base64.b64decode(icon).startswith(b"\x89PNG"))

    def test_linux_warning_is_critical_and_runs_nothing_on_click(self):
        self.stub("notify-send", f'printf "%s\\n" "$@" > {self.rec}/notify\necho default\n')
        review_platform._is_wsl = lambda: False
        os.environ["DISPLAY"] = ":99"
        self.assertTrue(review_platform.RealPlatform(["/unused"]).warn("DANGER", "Body"))
        shown = self.wait_for(os.path.join(self.rec, "notify")).split("\n")
        self.assertEqual(shown[:2], ["-u", "critical"])
        self.assertNotIn("-A", shown)
        self.assertNotIn("boxa review open", "\n".join(shown))

    def test_wsl_toasts_replace_and_remove_each_other_by_the_id(self):
        """Issue 20: a link must not outlive the server it leads to."""
        self.stub("powershell.exe", f'env | grep -E "^BOXA_TOAST" | sort > {self.rec}/env\n'
                                    f'printf "%s\\n" "$@" | tail -n 1 | base64 -d | tr -d "\\0" '
                                    f'> {self.rec}/script\n')
        review_platform._is_wsl = lambda: True
        plat, uid = review_platform.RealPlatform(["/unused"]), "0123456789abcdef" * 2
        url = "http://127.0.0.1:5/r/0123456789abcdef/auth/" + "a" * 43

        def last(name):
            with open(os.path.join(self.rec, name)) as fh:
                return fh.read()
        self.assertTrue(plat.notify("T", "B", url, uid, danger=True))
        env = last("env")
        self.assertIn("BOXA_TOAST_TAG=0123456789abcdef\n", env)
        self.assertIn("BOXA_TOAST_GROUP=boxa-review\n", env)
        self.assertIn(f"BOXA_TOAST_LAUNCH={url}\n", env)
        self.assertIn("BOXA_TOAST_ICON=", env)
        self.assertNotIn("BOXA_TOAST_QUIET", env)
        self.assertRegex(last("script"), r"\$toast\.Tag = \$env:BOXA_TOAST_TAG\n"
                                         r"\$toast\.Group = \$env:BOXA_TOAST_GROUP\n"
                                         r"if \(\$env:BOXA_TOAST_QUIET\) .*SuppressPopup")
        self.assertTrue(plat.quiet_hides)
        self.assertTrue(plat.warn("T", "B", uid, quiet=True))
        self.assertIn("BOXA_TOAST_TAG=0123456789abcdef\n", last("env"))
        self.assertIn("BOXA_TOAST_QUIET=1\n", last("env"))
        self.assertNotIn("BOXA_TOAST_LAUNCH", last("env"))
        plat.clear([uid, "danger-summary"])
        self.assertIn("BOXA_TOAST_TAGS=0123456789abcdef danger-summary\n", last("env"))
        self.assertIn("$history.Remove($tag, $env:BOXA_TOAST_GROUP, $env:BOXA_TOAST_APPID)",
                      last("script"))
        plat.clear([])
        self.assertIn("BOXA_TOAST_TAGS=\n", last("env"))
        self.assertIn("$history.RemoveGroup(", last("script"))

    def test_linux_danger_click_opens_the_state_or_says_why_not(self):
        self.stub("notify-send", f'n=$(ls {self.rec} | wc -l)\n'
                                 f'printf "%s\\n" "$@" > {self.rec}/notify$n\necho default\n')
        opener = self.stub("fake-open", 'echo "no review server is running"; exit 1\n')
        review_platform._is_wsl = lambda: False
        os.environ["DISPLAY"] = ":99"
        plat = review_platform.RealPlatform([opener, "open"])
        url = "http://127.0.0.1:5/r/0123456789abcdef/auth/" + "a" * 43
        self.assertFalse(plat.quiet_hides)
        self.assertTrue(plat.notify("T", "B", url, "c" * 32, danger=True, quiet=True))
        threading.Event().wait(0.3)
        self.assertEqual(os.listdir(self.rec), [], "the old one still works")
        self.assertTrue(plat.notify("T", "B", url, "c" * 32, danger=True))
        shown = self.wait_for(os.path.join(self.rec, "notify0"))
        self.assertIn("-u\ncritical\n", shown)
        self.assertNotIn("/auth/", shown)
        why = self.wait_for(os.path.join(self.rec, "notify1"))
        self.assertIn("no page opened\nno review server is running\n", why)

    def test_unsafe_url_is_never_handed_to_the_desktop(self):
        self.stub("powershell.exe", f"touch {self.rec}/ran\n")
        review_platform._is_wsl = lambda: True
        plat = review_platform.RealPlatform(["/unused"])
        self.assertFalse(plat.notify("T", "B", "file:///etc/passwd", None))
        self.assertFalse(plat.open_url("https://evil.example/"))
        self.assertFalse(os.path.exists(os.path.join(self.rec, "ran")))


class OpeningNeverApproves(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.server = rs.start_server(self.f.svc)
        self.addCleanup(self.server.shutdown)
        self.f.submit()
        self.rec = self.f.svc.sweep()[0]

    def test_page_without_session(self):
        status, _, body = rs.Browser(self.server).get(f"/p/{self.rec['id']}")
        self.assertEqual(status, 401)
        self.assertIn("boxa review open", body)
        self.assertEqual(self.f.svc.store.load(self.rec["id"])["state"], "pending")

    def test_page_with_session(self):
        browser = rs.Browser(self.server)
        rs.login(self.server, browser, f"/p/{self.rec['id']}")
        for _ in range(3):
            status, _, body = browser.get(f"/p/{self.rec['id']}")
            self.assertEqual(status, 200)
        self.assertIn('class="add"', body)
        self.assertIn('class="del"', body)
        self.assertEqual(self.f.svc.store.load(self.rec["id"])["state"], "pending")
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)


class HostCommands(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def run_cli(self, *argv, platform=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = review_cli.main(list(argv), platform=platform or rs.Recorder(), env=self.f.env)
        return rc, out.getvalue(), err.getvalue()

    def test_list_shows_pending(self):
        self.f.submit()
        rec = self.f.svc.sweep()[0]
        rc, out, _ = self.run_cli("list")
        self.assertEqual(rc, 0)
        self.assertIn(rec["id"], out)
        self.assertIn("boxa review open", out)

    def test_open_requires_running_server(self):
        rc, _, err = self.run_cli("open")
        self.assertEqual(rc, 1)
        self.assertIn("boxa review serve", err)

    def test_open_launches_a_fresh_single_use_session(self):
        server = rs.start_server(self.f.svc)
        self.addCleanup(server.shutdown)
        self.f.submit()
        rec = self.f.svc.sweep()[0]
        recorder = rs.Recorder()
        rc, out, err = self.run_cli("open", rec["id"], platform=recorder)
        self.assertEqual(rc, 0)
        url = recorder.opened[0]
        secret = url.rsplit("/", 1)[1]
        self.assertTrue(url.startswith(f"{server.base_url}/auth/"))
        self.assertNotIn(secret, out + err)
        browser = rs.Browser(server)
        status, headers, _ = browser.get(url[len(server.origin):], raw_path=True)
        self.assertEqual(status, 303)
        self.assertEqual(headers["location"], f"{server.root}/p/{rec['id']}")
        self.assertEqual(browser.get(f"/p/{rec['id']}")[0], 200)
        self.assertEqual(rs.Browser(server).get(url[len(server.origin):], raw_path=True)[0], 403)
        self.assertEqual(self.f.svc.store.load(rec["id"])["state"], "pending")

    def test_channel_command_creates_private_outbox_for_the_key(self):
        rc, out, err = self.run_cli("channel", self.f.project)
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), self.f.outbox)
        self.assertIn("/run/boxa-review/outbox", err)

    def test_serve_runs_sweeps_notifies_and_cleans_up(self):
        recorder = rs.Recorder()
        stop, ready = threading.Event(), threading.Event()
        args = argparse.Namespace(port=0, no_notify=False)
        err = io.StringIO()
        old_interval = review_cli.SWEEP_INTERVAL
        review_cli.SWEEP_INTERVAL = 0.05
        self.addCleanup(setattr, review_cli, "SWEEP_INTERVAL", old_interval)

        def run():
            with redirect_stderr(err):
                review_cli.cmd_serve(self.f.svc, args, recorder, stop=stop, ready=ready)
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        info = self.f.svc.store.read_server_info()
        self.assertEqual(info["pid"], os.getpid())
        # A second server on the same state is refused.
        with redirect_stderr(io.StringIO()):
            self.assertEqual(review_cli.cmd_serve(ReviewService(self.f.paths, log=lambda m: None),
                                                  args, recorder), 1)
        self.f.submit()
        for _ in range(200):
            if recorder.notifications:
                break
            threading.Event().wait(0.05)
        self.assertEqual(len(recorder.notifications), 1)
        self.assertTrue(recorder.notifications[0]["url"].startswith(
            f"http://127.0.0.1:{info['port']}{info['root']}/auth/"))
        # A browser without a session, against the server as it really runs.
        secret = recorder.notifications[0]["url"].rsplit("/", 1)[1]
        with urllib.request.build_opener(urllib.request.HTTPCookieProcessor()).open(
                recorder.notifications[0]["url"], timeout=10) as page:
            self.assertIn("Approve this version", page.read().decode())
        self.assertNotIn(secret, err.getvalue() + repr(info) + repr(self.f.log))
        self.assertEqual(len(recorder.notifications), 1)
        with mock.patch.object(review_server, "SESSION_IDLE_SECONDS", -1):  # no session is left
            for _ in range(200):
                if len(recorder.notifications) > 1:
                    break
                threading.Event().wait(0.05)
        self.assertTrue(recorder.notifications[1]["quiet"])
        stop.set()
        thread.join(10)
        self.assertIsNone(self.f.svc.store.read_server_info())



class NoClickOnMacOS(unittest.TestCase):
    def test_osascript_does_not_offer_a_click(self):
        """Only terminal-notifier can be clicked there."""
        sent = []
        body = review_platform.way_in("boxa review show", True) + "\nProject app"
        for tool, words in (("osascript", "In a terminal: boxa review show\nProject app"),
                            ("terminal-notifier", body)):
            with self.subTest(tool), \
                    mock.patch.object(review_platform.sys, "platform", "darwin"), \
                    mock.patch.object(review_platform, "_is_wsl", return_value=False), \
                    mock.patch.object(review_platform.shutil, "which",
                                      side_effect=lambda name: name == tool), \
                    mock.patch.object(review_platform, "_detach",
                                      side_effect=lambda argv: sent.append(argv) or True):
                self.assertTrue(review_platform.RealPlatform(["open"]).notify(
                    "t", body, "http://127.0.0.1:1/r/" + "0" * 16 + "/", "a" * 32, hint=""))
                self.assertEqual(sent[-1][0], tool)
                self.assertIn(words, sent[-1])


class BackendMissing(unittest.TestCase):
    """Host test 03, finding 2: a service PATH without Windows tools."""

    def test_undelivered_notification_is_logged_not_silent(self):
        f = rs.Fixture()
        self.addCleanup(f.cleanup)

        class Dead(rs.Recorder):
            def notify(self, *args, **kw):
                super().notify(*args, **kw)
                return False

        f.submit()
        f.svc.sweep()
        f.svc.notify(Dead(), "i" * 32, "http://127.0.0.1:1/r/" + "0" * 16)
        lines = [m for m in f.log if "notification not delivered" in m]
        self.assertEqual(len(lines), 1)
        self.assertIn("boxa review list", lines[0])

    def test_powershell_comes_from_wslpath_with_another_automount_root(self):
        """Issue 14: no Windows directory on PATH (T3, the launched server)
        and an automount root other than /mnt: the path comes from
        `wslpath`. The real `wslpath` cannot exist here; this stand-in
        translates like one with `root = <tmp>/win/` in /etc/wsl.conf."""
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="boxa-review-ps-")
        self.addCleanup(shutil.rmtree, tmp, True)
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        root = os.path.join(tmp, "win")
        ps_dir = os.path.join(root, "c", "Windows", "System32", "WindowsPowerShell", "v1.0")
        os.makedirs(ps_dir)
        record = os.path.join(tmp, "ran")
        fake_ps = os.path.join(ps_dir, "powershell.exe")
        with open(fake_ps, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nprintf '%s\\n' \"$BOXA_TOAST_TITLE\" >> '{record}'\nexit 0\n")
        os.chmod(fake_ps, 0o755)
        wslpath = os.path.join(bindir, "wslpath")
        with open(wslpath, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n"
                     "[ \"$1\" = -u ] || exit 1\n"
                     f"p=$(printf '%s' \"$2\" | {shutil.which('tr')} '\\\\' /)\n"
                     "case \"$p\" in\n"
                     f"  [Cc]:/*) printf '%s\\n' '{root}/c/'\"${{p#?:/}}\" ;;\n"
                     "  *) exit 1 ;;\n"
                     "esac\n")
        os.chmod(wslpath, 0o755)
        env = mock.patch.dict(os.environ, {"PATH": bindir})
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(review_platform._powershell(), fake_ps)
        # The danger notification reaches PowerShell through that path.
        with mock.patch.object(review_platform, "_is_wsl", return_value=True):
            self.assertTrue(review_platform.RealPlatform(["true"]).warn("DANGER title", "body"))
        with open(record, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "DANGER title\n")
        # The command is a paragraph of its own, and no empty last line follows.
        with mock.patch.object(review_platform, "_is_wsl", return_value=True), \
                mock.patch.object(review_platform.RealPlatform, "_ps", return_value=True) as ps:
            review_platform.RealPlatform(["true"]).notify(
                "DANGER title", "the command\nthe rest", "http://127.0.0.1:1/r/x", "1" * 32, hint="")
        self.assertEqual(ps.call_args[0][1]["BOXA_TOAST_BODY"], "the command\nthe rest")
        # Without wslpath there is no guess at /mnt/c.
        os.unlink(wslpath)
        self.assertIsNone(review_platform._powershell())
        with open(review_platform.__file__, encoding="utf-8") as fh:
            self.assertNotIn("/mnt/c", fh.read())

if __name__ == "__main__":
    unittest.main()
