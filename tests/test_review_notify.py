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
    no content, no attribution note and no credential; the click URL is a
    credential-free loopback page;
  * opening that URL never approves anything, with or without a session;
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
import warnings
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402
from review import cli as review_cli  # noqa: E402
from review import platform as review_platform  # noqa: E402
from review.platform import safe_review_url  # noqa: E402
from review.service import ReviewService  # noqa: E402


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
        self.assertEqual(n["url"], f"{self.base}/p/{rec['id']}")
        self.assertTrue(safe_review_url(n["url"]))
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
        self.assertEqual(n["url"], f"{self.base}/")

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

    def test_click_url_without_session(self):
        status, _, body = rs.Browser(self.server).get(f"/p/{self.rec['id']}")
        self.assertEqual(status, 401)
        self.assertIn("boxa review open", body)
        self.assertEqual(self.f.svc.store.load(self.rec["id"])["state"], "pending")

    def test_click_url_with_session(self):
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
            f"http://127.0.0.1:{info['port']}{info['root']}/p/"))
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
            def notify(self, title, body, url, proposal_id, hint=""):
                super().notify(title, body, url, proposal_id)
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
