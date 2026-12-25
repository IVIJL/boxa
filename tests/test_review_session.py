#!/usr/bin/env python3
"""Host-authorized browser session (issue 03, criterion 3).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_session   # repo root
    python3 tests/test_review_session.py                               # standalone

Every request goes to a real server on an ephemeral 127.0.0.1 port. The
"agent browser" is modelled as what ADR 0010 lets it be: a client on host
loopback that can send any header, but has no access to the 0700 state
directory and no share of the default browser's cookie jar.

What is load-bearing here:

  * unauthenticated loopback, a foreign (T3) cookie, a forged or expired
    cookie, a wrong Host (another port, ``localhost``, a rebinding name) and
    a wrong Origin get no proposal content and cannot decide;
  * the launch secret works once, only for this server instance and only
    for two minutes; the cookie is HttpOnly and SameSite=Strict;
  * decisions are POST only and need the per-proposal anti-forgery token;
    replayed, stale, wrong-scope and wrong-proposal decisions are refused;
  * no ticket, cookie or content reaches the log.
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402
from review import store as review_store  # noqa: E402
from review.service import DecisionError  # noqa: E402

SECRET_MARKERS = ("color = green", "fixture-note", "Replace the fixture note", "UNTRUSTED-NOTE")


class SessionBase(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.server_log = []
        self.server = rs.start_server(self.f.svc, log=self.server_log.append)
        self.addCleanup(self.server.shutdown)
        self.f.submit(note="UNTRUSTED-NOTE")
        self.rec = self.f.svc.sweep()[0]
        self.user = rs.Browser(self.server)
        rs.login(self.server, self.user)

    def decide_fields(self, rec=None, action="approve"):
        rec = rec or self.rec
        status, _, body = self.user.get(f"/p/{rec['id']}")
        self.assertEqual(status, 200)
        fields = rs.form_fields(body, f"/p/{rec['id']}/decide")
        fields["action"] = action
        return fields

    def assert_no_content(self, body: str):
        for marker in SECRET_MARKERS + (self.rec["id"],):
            self.assertNotIn(marker, body)

    def assert_untouched(self):
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(self.f.svc.store.load(self.rec["id"])["state"], "pending")


class Unauthenticated(SessionBase):
    def test_bind_is_loopback_only(self):
        self.assertEqual(self.server.httpd.server_address[0], "127.0.0.1")

    def test_agent_browser_without_session_reads_nothing(self):
        agent = rs.Browser(self.server)
        for path in ("/", f"/p/{self.rec['id']}", "/history", f"/h/{self.rec['id']}",
                     f"/h/{self.rec['id']}/restore"):
            with self.subTest(path=path):
                status, headers, body = agent.get(path)
                self.assertEqual(status, 401)
                self.assert_no_content(body)
                self.assertIn("boxa review open", body)

    def test_agent_browser_cannot_decide_even_with_a_valid_form(self):
        fields = self.decide_fields()
        agent = rs.Browser(self.server)
        status, _, body = agent.post(f"/p/{self.rec['id']}/decide", fields)
        self.assertEqual(status, 401)
        self.assert_untouched()

    def test_foreign_t3_cookie_is_ignored(self):
        agent = rs.Browser(self.server)
        cookie = "t3_session=eyJhbGciOiJIUzI1NiJ9.x.y; boxa_review_0000000000000000=" + "A" * 43
        status, _, body = agent.get(f"/p/{self.rec['id']}", cookie=cookie)
        self.assertEqual(status, 401)
        self.assert_no_content(body)
        fields = self.decide_fields()
        status, _, _ = agent.post(f"/p/{self.rec['id']}/decide", fields, cookie=cookie)
        self.assertEqual(status, 401)
        self.assert_untouched()

    def test_forged_cookie_with_our_name_is_refused(self):
        agent = rs.Browser(self.server)
        status, _, _ = agent.get("/", cookie=f"{self.server.cookie_name}={'B' * 43}")
        self.assertEqual(status, 401)

    def test_cookie_from_another_instance_is_refused(self):
        other = rs.ReviewServer(self.f.svc, 0, log=lambda m: None)
        self.addCleanup(other.httpd.server_close)
        name, value = next(iter(self.user.cookies.items()))
        agent = rs.Browser(self.server)
        status, _, _ = agent.get("/", cookie=f"{other.cookie_name}={value}")
        self.assertEqual(status, 401)


class CrossOrigin(SessionBase):
    def test_wrong_host_headers_get_no_content_even_with_session(self):
        for host in (f"localhost:{self.server.port}", "127.0.0.1", "127.0.0.1:1",
                     f"evil.example:{self.server.port}", f"127.0.0.1.nip.io:{self.server.port}",
                     f"7f000001.rebind.network:{self.server.port}", ""):
            with self.subTest(host=host):
                status, _, body = self.user.get(f"/p/{self.rec['id']}", host=host)
                self.assertEqual(status, 421)
                self.assert_no_content(body)
                status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide",
                                              self.decide_fields(), host=host)
                self.assertEqual(status, 421)
        self.assert_untouched()

    def test_wrong_or_missing_origin_cannot_decide(self):
        fields = self.decide_fields()
        for origin in (None, "null", "http://evil.example", "http://localhost:%d" % self.server.port,
                       "http://127.0.0.1:1", "https://127.0.0.1:%d" % self.server.port):
            with self.subTest(origin=origin):
                status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide", fields, origin=origin)
                self.assertEqual(status, 403)
        status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide", fields,
                                      headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        self.assert_untouched()

    def test_decisions_are_post_only(self):
        fields = self.decide_fields()
        query = "&".join(f"{k}={v}" for k, v in fields.items())
        for method, path in (("GET", f"/p/{self.rec['id']}/decide?{query}"),
                             ("GET", f"/p/{self.rec['id']}/decide"),
                             ("PUT", f"/p/{self.rec['id']}/decide"),
                             ("DELETE", f"/p/{self.rec['id']}")):
            with self.subTest(method=method, path=path):
                status, _, _ = self.user.request(method, path)
                self.assertIn(status, (404, 405))
        self.assert_untouched()


class Tickets(SessionBase):
    def test_cookie_attributes(self):
        browser = rs.Browser(self.server)
        secret = self.f.svc.store.create_ticket(self.server.instance, "/")
        status, headers, _ = browser.get(f"/auth/{secret}")
        self.assertEqual(status, 303)
        cookie = headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertTrue(cookie.startswith(self.server.cookie_name + "="))
        self.assertIn(f"Path={self.server.root};", cookie)
        self.assertEqual(headers["location"], self.server.root + "/")

    def test_pages_live_only_below_the_instance_root(self):
        # The cookie is path-scoped to the root, so a browser does not send it
        # to other loopback apps; outside the root nothing is served at all.
        for path in ("/", f"/p/{self.rec['id']}", "/history", "/r/0000000000000000/"):
            with self.subTest(path=path):
                status, _, body = self.user.get(path, raw_path=True)
                self.assertEqual(status, 404)
                self.assert_no_content(body)

    def test_replayed_launch_secret_is_refused(self):
        secret = self.f.svc.store.create_ticket(self.server.instance, "/")
        first = rs.Browser(self.server)
        self.assertEqual(first.get(f"/auth/{secret}")[0], 303)
        second = rs.Browser(self.server)
        status, headers, _ = second.get(f"/auth/{secret}")
        self.assertEqual(status, 403)
        self.assertNotIn("set-cookie", headers)
        self.assertEqual(second.get("/")[0], 401)

    def test_ticket_for_another_instance_or_expired_is_refused(self):
        secret = self.f.svc.store.create_ticket("0" * 32, "/")
        self.assertEqual(rs.Browser(self.server).get(f"/auth/{secret}")[0], 403)
        secret = self.f.svc.store.create_ticket(self.server.instance, "/")
        later = review_store.since_boot() + review_store.TICKET_TTL_SECONDS + 1
        with mock.patch.object(review_store, "since_boot", return_value=later):
            self.assertEqual(rs.Browser(self.server).get(f"/auth/{secret}")[0], 403)

    def test_ticket_files_hold_only_hashes(self):
        secret = self.f.svc.store.create_ticket(self.server.instance, "/")
        tdir = os.path.join(self.f.paths.state_dir, "tickets")
        for name in os.listdir(tdir):
            self.assertNotEqual(name, secret)
            with open(os.path.join(tdir, name)) as fh:
                self.assertNotIn(secret, fh.read())

    def test_next_path_cannot_redirect_off_site(self):
        secret = self.f.svc.store.create_ticket(self.server.instance, "//evil.example/")
        status, headers, _ = rs.Browser(self.server).get(f"/auth/{secret}")
        self.assertEqual(status, 303)
        self.assertEqual(headers["location"], self.server.root + "/")

    def test_session_expires_when_idle(self):
        now = [self.server.clock()]
        self.server.clock = lambda: now[0]
        browser = rs.Browser(self.server)
        rs.login(self.server, browser)
        self.assertEqual(browser.get("/")[0], 200)
        now[0] += 31 * 60
        self.assertEqual(browser.get("/")[0], 401)


class SteppedClock(SessionBase):
    """Someone sets the wall clock while a link or a session lives."""

    def setUp(self):
        super().setUp()
        self.wall = self.passed = 0.0  # the step, and the time that really passed
        wall, boot = time.time, time.clock_gettime
        for name, stand_in in (
                ("time", lambda: wall() + self.wall + self.passed),
                ("clock_gettime", lambda clock: boot(clock) + self.passed)):
            patch = mock.patch.object(time, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        self.store = self.f.svc.store
        self.store.clock = lambda: time.time()

    def open(self, secret):
        return rs.Browser(self.server).get(f"/auth/{secret}")[0]

    def test_a_launch_link_lives_two_minutes_whatever_the_clock_says(self):
        for step in (5, -5, 3600, -3600):
            for passed, status in ((118, 303), (122, 403)):
                for gc in (False, True):
                    with self.subTest(step=step, passed=passed, gc=gc):
                        self.wall = self.passed = 0.0
                        secret = self.store.create_ticket(self.server.instance, "/")
                        self.wall, self.passed = step, passed
                        if gc:
                            self.store.prune_tickets()
                        self.assertEqual(self.store.has_ticket(rs.sha(secret.encode())),
                                         not gc or status == 303)
                        self.assertEqual(self.open(secret), status)

    def test_a_server_from_before_an_update_still_reads_the_end_of_a_link(self):
        secret = self.store.create_ticket(self.server.instance, "/")
        doc = self.store._read_json(self.store._p("tickets", rs.sha(secret.encode())))
        self.assertAlmostEqual(doc["expires"], time.time() + 120, delta=10)

    def test_a_session_ends_by_the_time_that_passed(self):
        for step in (3600, -3600):
            with self.subTest(step=step):
                self.wall = self.passed = 0.0
                browser = rs.Browser(self.server)
                rs.login(self.server, browser)
                self.wall = step
                self.assertEqual(browser.get("/")[0], 200)
                self.passed = 31 * 60
                self.assertEqual(browser.get("/")[0], 401)


class Decisions(SessionBase):
    def test_missing_or_foreign_csrf_refused(self):
        fields = self.decide_fields()
        real = fields["csrf"]
        one_off = real[:-1] + ("1" if real.endswith("0") else "0")
        for token in ("", "0" * 64, one_off):
            with self.subTest(token=token):
                status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide",
                                              dict(fields, csrf=token))
                self.assertEqual(status, 403)
        other_browser = rs.Browser(self.server)
        rs.login(self.server, other_browser)
        status, _, _ = other_browser.post(f"/p/{self.rec['id']}/decide", fields)
        self.assertEqual(status, 403, "a token is bound to the session that saw the page")
        self.assert_untouched()

    def test_token_of_another_proposal_refused(self):
        self.f.targets.append(self.f.default_target(id="second", path=os.path.join(
            self.f.target_dir, "second.conf")))
        self.f.write_policy()
        rid = self.f.submit(target="second", base=None)
        second = self.f.svc.sweep()[0]
        self.assertEqual(self.f.status(rid)["state"], "pending")
        fields_second = self.decide_fields(second)
        status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide", fields_second)
        self.assertEqual(status, 403)
        self.assert_untouched()

    def test_wrong_scope_or_digest_refused(self):
        fields = self.decide_fields()
        # A valid token for a different digest is impossible to get, so the
        # wrong-digest path is exercised through the service directly too.
        status, _, body = self.user.post(f"/p/{self.rec['id']}/decide",
                                         dict(fields, scope="all-containers"))
        self.assertEqual(status, 409)
        self.assertIn("different scope", body)
        status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide",
                                      dict(fields, digest="f" * 64))
        self.assertEqual(status, 403)
        with self.assertRaises(DecisionError):
            self.f.svc.decide(self.rec["id"], "approve", "f" * 64, self.rec["scope"])
        self.assert_untouched()

    def test_replayed_decision_refused(self):
        fields = self.decide_fields(action="reject")
        self.assertEqual(self.user.post(f"/p/{self.rec['id']}/decide", fields)[0], 200)
        approve = dict(fields, action="approve")
        status, _, body = self.user.post(f"/p/{self.rec['id']}/decide", approve)
        self.assertEqual(status, 409)
        self.assertIn("no longer pending", body)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)

    def test_stale_decision_for_superseded_proposal_refused(self):
        old_fields = self.decide_fields()
        self.f.submit(new=b"greeting = hello\ncolor = red\nsize = 3\n")
        newer = self.f.svc.sweep()[0]
        status, _, body = self.user.post(f"/p/{self.rec['id']}/decide", old_fields)
        self.assertEqual(status, 409)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(self.f.svc.store.load(self.rec["id"])["state"], "superseded")
        self.assertEqual(self.f.svc.store.load(newer["id"])["state"], "pending")

    def test_security_headers(self):
        status, headers, body = self.user.get(f"/p/{self.rec['id']}")
        self.assertEqual(status, 200)
        csp = headers["content-security-policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertNotIn("<script", body)
        self.assertNotIn("http://", body.replace(self.server.origin, ""))
        for status_page in (rs.Browser(self.server).get("/"),):
            self.assertEqual(status_page[1]["cache-control"], "no-store")

    def test_untrusted_note_and_content_are_escaped(self):
        self.f.targets.append(self.f.default_target(
            id="html", path=os.path.join(self.f.target_dir, "html.conf")))
        self.f.write_policy()
        self.f.submit(target="html", base=None, new=b"<img src=x onerror=alert(1)>\n",
                      note="<script>alert('note')</script>")
        rec = self.f.svc.sweep()[0]
        status, _, body = self.user.get(f"/p/{rec['id']}")
        self.assertEqual(status, 200)
        self.assertNotIn("<script>", body)
        self.assertNotIn("<img", body)
        self.assertIn("&lt;script&gt;", body)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", body)
        self.assertIn("untrusted, written by the agent", body)

    def test_head_does_not_consume_a_ticket(self):
        secret = self.f.svc.store.create_ticket(self.server.instance, "/")
        browser = rs.Browser(self.server)
        self.assertEqual(browser.request("HEAD", f"/auth/{secret}")[0], 405)
        self.assertEqual(browser.get(f"/auth/{secret}")[0], 303)

    def test_logs_hold_no_secret(self):
        secret = self.f.svc.store.create_ticket(self.server.instance, "/")
        browser = rs.Browser(self.server)
        browser.get(f"/auth/{secret}")
        browser.get(f"/auth/{secret}")
        fields = self.decide_fields()
        self.user.post(f"/p/{self.rec['id']}/decide", fields)
        joined = "\n".join(self.server_log + self.f.log)
        self.assertTrue(self.server_log)
        for value in [secret, fields["csrf"], "color = green", "UNTRUSTED-NOTE"] + \
                list(self.user.cookies.values()) + list(browser.cookies.values()):
            self.assertNotIn(value, joined)



class BrowserOrigin(SessionBase):
    """Host test 03: a real browser sent ``Origin: null`` with every form POST.

    The server declared ``Referrer-Policy: no-referrer``. Tests that set the
    Origin header by hand cannot see that, so ``rs.Browser`` now derives
    the Origin of a form POST from the policy of the page it loaded, and
    this class checks the policy of every kind of response.
    """

    def responses(self):
        rid = self.rec["id"]
        anon = rs.Browser(self.server)
        fields = self.decide_fields()
        yield "index", self.user.get("/")
        yield "proposal", self.user.get(f"/p/{rid}")
        yield "history", self.user.get("/history")
        yield "unauthenticated", anon.get("/")
        yield "unauthenticated proposal", anon.get(f"/p/{rid}")
        yield "not found", self.user.get("/p/" + "0" * 32)
        yield "wrong host", self.user.get("/", host="localhost:1")
        yield "bad launch link", anon.get("/auth/" + "0" * 64)
        yield "refused decision", self.user.post(f"/p/{rid}/decide", fields, origin="null")
        yield "decision", self.user.post(f"/p/{rid}/decide", fields)
        yield "record", self.user.get(f"/h/{rid}")
        yield "restore", self.user.get(f"/h/{rid}/restore")
        yield "replayed decision", self.user.post(f"/p/{rid}/decide", fields)

    def test_no_response_makes_a_browser_send_origin_null(self):
        seen = 0
        for name, (status, headers, body) in self.responses():
            with self.subTest(response=name, status=status):
                policies = rs.referrer_policies(headers, body)
                if "text/html" in headers.get("content-type", ""):
                    self.assertTrue(policies, "an HTML response declares a referrer policy")
                    seen += 1
                for policy in policies:
                    self.assertNotIn(policy, rs.NULL_ORIGIN_POLICIES)
                    self.assertEqual(policy, "same-origin")
        self.assertGreaterEqual(seen, 8)

    def test_forms_work_from_the_pages_a_browser_loaded(self):
        # Approve from the loaded proposal page, with the Origin a browser
        # would send for that page's referrer policy.
        fields = self.decide_fields()
        status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide", fields)
        self.assertLess(status, 400)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        # Restore from the loaded restore page.
        status, _, body = self.user.get(f"/h/{self.rec['id']}/restore")
        self.assertEqual(status, 200)
        restore = rs.form_fields(body, f"/h/{self.rec['id']}/restore")
        status, _, _ = self.user.post(f"/h/{self.rec['id']}/restore",
                                      dict(restore, confirm="restore"))
        self.assertLess(status, 400)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        # Reject a new proposal from its loaded page.
        self.f.submit(new=b"other\n", base=rs.BASE_TEXT)
        newer = self.f.svc.sweep()[0]
        status, _, _ = self.user.post(f"/p/{newer['id']}/decide",
                                      self.decide_fields(newer, action="reject"))
        self.assertLess(status, 400)
        self.assertEqual(self.f.svc.store.load(newer["id"])["state"], "rejected")

    def test_origin_null_is_still_refused(self):
        fields = self.decide_fields()
        status, _, body = self.user.post(f"/p/{self.rec['id']}/decide", fields, origin="null")
        self.assertEqual(status, 403)
        self.assert_untouched()

    def test_the_model_browser_reproduces_the_host_failure(self):
        # With the old policy on the loaded page the model browser sends
        # Origin: null, exactly what the real browser did on the host.
        fields = self.decide_fields()
        self.user.page_policies = ["no-referrer"]
        status, _, _ = self.user.post(f"/p/{self.rec['id']}/decide", fields)
        self.assertEqual(status, 403)
        self.assert_untouched()

if __name__ == "__main__":
    unittest.main()
