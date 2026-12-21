#!/usr/bin/env python3
"""Decision history, restore and secret-bearing changes (issue 03, criterion 5).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_history   # repo root
    python3 tests/test_review_history.py                               # standalone

What is load-bearing here:

  * decisions and the versions around an applied non-secret change are kept
    and restorable for 30 days, then deleted together with their snapshots;
  * a secret-bearing change (policy flag or content heuristic) keeps only
    digests after its decision, never appears in a notification or in the
    history page, and the page explains why restore is unavailable;
  * restore needs the authorized session, the anti-forgery token, explicit
    confirmation and a fresh conflict check against the active version.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402
from review.classify import classify  # noqa: E402
from review.service import DecisionError  # noqa: E402
from review.store import RETENTION_SECONDS  # noqa: E402

SECRET_TEXT = b"greeting = hello\napi_key = sk-live-0123456789abcdef0123\n"


class Clocked(unittest.TestCase):
    def setUp(self):
        self.now = [1_800_000_000.0]
        self.f = rs.Fixture(clock=lambda: self.now[0])
        self.addCleanup(self.f.cleanup)

    def approved(self, new=rs.NEW_TEXT):
        self.f.submit(new=new, base=self.f.read_target())
        rec = self.f.svc.sweep()[0]
        return self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])

    def blobs(self):
        return sorted(os.listdir(os.path.join(self.f.paths.state_dir, "blobs")))


class History(Clocked):
    def test_decisions_are_recorded(self):
        applied = self.approved()
        self.f.submit(new=b"other\n", base=rs.NEW_TEXT)
        rec = self.f.svc.sweep()[0]
        self.f.svc.decide(rec["id"], "reject", rec["digest"], rec["scope"])
        states = sorted(r["state"] for r in self.f.svc.history())
        self.assertEqual(states, ["applied", "rejected"])
        self.assertIn(rs.sha(rs.BASE_TEXT), self.blobs())
        self.assertIn(applied["new_sha256"], self.blobs())

    def test_expiry_after_30_days_deletes_records_and_snapshots(self):
        applied = self.approved()
        self.now[0] += RETENTION_SECONDS - 60
        self.f.svc.store.gc()
        self.assertIsNotNone(self.f.svc.store.load(applied["id"]))
        self.assertTrue(self.f.svc.restore_view(applied["id"])["available"])
        self.now[0] += 120
        removed = self.f.svc.store.gc()
        self.assertEqual(removed, [applied["id"]])
        self.assertEqual(self.blobs(), [])
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT, "expiry never touches the target")

    def test_restore_refused_after_policy_revokes_the_target(self):
        applied = self.approved()
        view = self.f.svc.restore_view(applied["id"])
        self.assertTrue(view["available"])
        # The owner narrows the policy after the restore page was shown.
        self.f.targets[0]["scopes"] = ["all-containers"]
        self.f.write_policy()
        with self.assertRaises(DecisionError) as ctx:
            self.f.svc.restore(applied["id"], view["digest"], confirmed=True)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        after = self.f.svc.restore_view(applied["id"])
        self.assertFalse(after["available"])
        self.assertIn("policy", after["reason"])
        self.f.targets.clear()
        self.f.write_policy()
        self.assertFalse(self.f.svc.restore_view(applied["id"])["available"])

    def test_restore_with_fresh_conflict_check(self):
        applied = self.approved()
        view = self.f.svc.restore_view(applied["id"])
        self.assertTrue(view["available"])
        with self.assertRaises(DecisionError) as ctx:
            self.f.svc.restore(applied["id"], view["digest"], confirmed=False)
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        # The target moves on after the restore page was shown.
        with open(self.f.target, "wb") as fh:
            fh.write(b"newer edit\n")
        with self.assertRaises(DecisionError) as ctx:
            self.f.svc.restore(applied["id"], view["digest"], confirmed=True)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.f.read_target(), b"newer edit\n")
        self.assertFalse(self.f.svc.restore_view(applied["id"])["available"])
        with open(self.f.target, "wb") as fh:
            fh.write(rs.NEW_TEXT)
        view = self.f.svc.restore_view(applied["id"])
        restored = self.f.svc.restore(applied["id"], view["digest"], confirmed=True)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(restored["kind"], "restore")
        with self.assertRaises(DecisionError):
            self.f.svc.restore(applied["id"], view["digest"], confirmed=True)


class SecretBearing(Clocked):
    def test_heuristic(self):
        for text in (b"password: x", b"-----BEGIN OPENSSH PRIVATE KEY-----", b"token=abc",
                     b"url = https://user:pw@host/x", b"ghp_" + b"a" * 30, b"AKIA" + b"A" * 16,
                     b"Authorization: Bearer x"):
            self.assertTrue(classify(False, text)[0], text)
        self.assertFalse(classify(False, rs.BASE_TEXT, rs.NEW_TEXT)[0])
        self.assertTrue(classify(True, b"anything")[0])

    def test_secret_content_is_withheld_after_decision(self):
        rec = self.approved(new=SECRET_TEXT)
        self.assertTrue(rec["secret"])
        self.assertEqual(self.blobs(), [], "no snapshot of a secret-bearing change is kept")
        view = self.f.svc.restore_view(rec["id"])
        self.assertFalse(view["available"])
        self.assertIn("secret-bearing", view["reason"])

    def test_policy_flag_marks_target_secret(self):
        self.f.targets = [self.f.default_target(secret=True)]
        self.f.write_policy()
        rec = self.approved()
        self.assertTrue(rec["secret"])
        self.assertIn("policy", rec["secret_reason"])
        self.assertEqual(self.blobs(), [])

    def test_rejected_secret_is_purged_too(self):
        self.f.submit(new=SECRET_TEXT)
        rec = self.f.svc.sweep()[0]
        self.assertTrue(self.blobs(), "pending changes keep their snapshot to apply from")
        self.f.svc.decide(rec["id"], "reject", rec["digest"], rec["scope"])
        self.assertEqual(self.blobs(), [])

    def test_secret_never_in_notification(self):
        self.f.submit(new=SECRET_TEXT)
        self.f.svc.sweep()
        recorder = rs.Recorder()
        self.f.svc.notify(recorder, "1" * 32, "http://127.0.0.1:1")
        n = recorder.notifications[0]
        self.assertNotIn("sk-live", n["title"] + n["body"] + n["url"])
        self.assertNotIn("api_key", n["title"] + n["body"])


class HistoryPages(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.server = rs.start_server(self.f.svc)
        self.addCleanup(self.server.shutdown)
        self.user = rs.Browser(self.server)
        rs.login(self.server, self.user)

    def approve_via_page(self, new=rs.NEW_TEXT):
        self.f.submit(new=new, base=self.f.read_target())
        rec = self.f.svc.sweep()[0]
        _, _, body = self.user.get(f"/p/{rec['id']}")
        fields = rs.form_fields(body, f"/p/{rec['id']}/decide")
        fields["action"] = "approve"
        self.assertEqual(self.user.post(f"/p/{rec['id']}/decide", fields)[0], 200)
        return rec

    def test_restore_through_the_session_with_confirmation(self):
        rec = self.approve_via_page()
        status, _, body = self.user.get(f"/h/{rec['id']}")
        self.assertEqual(status, 200)
        self.assertIn("Restore the version before", body)
        status, _, body = self.user.get(f"/h/{rec['id']}/restore")
        self.assertEqual(status, 200)
        self.assertIn('class="del"', body)
        fields = rs.form_fields(body, f"/h/{rec['id']}/restore")
        # Without the confirmation box nothing happens.
        status, _, _ = self.user.post(f"/h/{rec['id']}/restore", fields)
        self.assertEqual(status, 400)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        # Another browser without the session cannot restore.
        status, _, _ = rs.Browser(self.server).post(f"/h/{rec['id']}/restore",
                                                    dict(fields, confirm="restore"))
        self.assertEqual(status, 401)
        status, _, _ = self.user.post(f"/h/{rec['id']}/restore",
                                      dict(fields, confirm="restore", csrf="0" * 64))
        self.assertEqual(status, 403)
        status, _, _ = self.user.post(f"/h/{rec['id']}/restore", dict(fields, confirm="restore"))
        self.assertEqual(status, 200)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        status, _, _ = self.user.post(f"/h/{rec['id']}/restore", dict(fields, confirm="restore"))
        self.assertEqual(status, 409, "a replayed restore finds a changed target")

    def test_secret_history_page_withholds_and_explains(self):
        rec = self.approve_via_page(new=SECRET_TEXT)
        status, _, body = self.user.get("/history")
        self.assertIn("secret-bearing, not stored", body)
        status, _, body = self.user.get(f"/h/{rec['id']}")
        self.assertEqual(status, 200)
        self.assertNotIn("sk-live", body)
        self.assertIn("Content withheld", body)
        self.assertIn("Restore unavailable", body)
        self.assertIn("cannot be restored", body)
        status, _, body = self.user.get(f"/h/{rec['id']}/restore")
        self.assertEqual(status, 409)



class AgentNote(Clocked):
    """Host test 03, finding 3: the agent's note may hold a secret."""

    def note_of(self, rec_id):
        return self.f.svc.store.load(rec_id)["note"]

    def test_note_is_kept_only_while_pending(self):
        self.f.submit(new=b"one\n", base=self.f.read_target(), note="password=hunter2")
        first = self.f.svc.sweep()[0]
        self.assertEqual(self.note_of(first["id"]), "password=hunter2")
        # Superseded by a different proposal for the same target.
        self.f.submit(new=b"two\n", base=self.f.read_target(), note="token=abc")
        second = self.f.svc.sweep()[0]
        self.assertEqual(self.note_of(first["id"]), "")
        self.assertEqual(self.note_of(second["id"]), "token=abc")
        self.f.svc.decide(second["id"], "approve", second["digest"], second["scope"])
        self.assertEqual(self.note_of(second["id"]), "")
        self.f.submit(new=b"three\n", base=self.f.read_target(), note="key=xyz")
        third = self.f.svc.sweep()[0]
        self.f.svc.decide(third["id"], "reject", third["digest"], third["scope"])
        self.assertEqual(self.note_of(third["id"]), "")
        state = self.f.paths.state_dir
        for root, _dirs, files in os.walk(state):
            for name in files:
                with open(os.path.join(root, name), "rb") as fh:
                    data = fh.read()
                for marker in (b"hunter2", b"token=abc", b"key=xyz"):
                    self.assertNotIn(marker, data, os.path.join(root, name))


if __name__ == "__main__":
    unittest.main()
