#!/usr/bin/env python3
"""Exact approval, recheck and crash recovery (issue 03, criterion 4).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_apply   # repo root
    python3 tests/test_review_apply.py                               # standalone

What is load-bearing here:

  * the decision binds base, new bytes, destination and scope through the
    displayed digest; approval writes exactly the stored snapshot;
  * a concurrent edit, a swapped symlink or a policy change after the diff
    was shown applies nothing and asks for a new diff;
  * reject and no answer leave the active version intact;
  * a real SIGKILL at every step of the activation, followed by recovery,
    leaves either the whole old or the whole new version, never a mix, no
    temporary file, no journal and a record that says what happened.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402
from review import apply as review_apply  # noqa: E402
from review.apply import CHECKPOINTS  # noqa: E402
from review.service import DecisionError, ReviewService  # noqa: E402
from review.store import RETENTION_SECONDS  # noqa: E402


class ApplyBase(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)
        self.f.submit()
        self.rec = self.f.svc.sweep()[0]

    def approve(self, rec=None):
        rec = rec or self.rec
        return self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])

    def leftovers(self):
        return [n for n in os.listdir(self.f.target_dir) if n.startswith(".boxa-review-")]


class ExactApproval(ApplyBase):
    def test_approve_applies_exactly_the_snapshot(self):
        os.chmod(self.f.target, 0o640)
        shutil.rmtree(self.f.outbox)  # the request is gone; host storage is the source
        rec = self.approve()
        self.assertEqual(rec["state"], "applied")
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        self.assertEqual(stat.S_IMODE(os.stat(self.f.target).st_mode), 0o640)
        self.assertEqual(self.leftovers(), [])

    def test_digest_binds_destination_and_scope(self):
        from review.store import proposal_digest
        r = self.rec
        base = proposal_digest("proposal", r["id"], r["project_key"], r["target_id"],
                               r["destination"], r["scope"], r["base_sha256"], r["new_sha256"])
        self.assertEqual(base, r["digest"])
        for change in ({"destination": "/tmp/x"}, {"scope": "all-containers"},
                       {"new_sha256": "0" * 64}, {"base_sha256": None}):
            args = dict(r, **change)
            self.assertNotEqual(base, proposal_digest(
                "proposal", args["id"], args["project_key"], args["target_id"],
                args["destination"], args["scope"], args["base_sha256"], args["new_sha256"]))

    def test_reject_leaves_target_intact(self):
        rec = self.f.svc.decide(self.rec["id"], "reject", self.rec["digest"], self.rec["scope"])
        self.assertEqual(rec["state"], "rejected")
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(self.f.status(rec["request_id"])["state"], "rejected")

    def test_no_answer_leaves_target_intact_and_expires(self):
        now = [self.f.svc.clock()]
        self.f.svc.store.clock = lambda: now[0]
        now[0] += RETENTION_SECONDS + 1
        self.f.svc.store.gc()
        self.assertIsNone(self.f.svc.store.load(self.rec["id"]))
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)

    def test_concurrent_edit_requires_new_diff(self):
        with open(self.f.target, "wb") as fh:
            fh.write(b"edited by someone else\n")
        with self.assertRaises(DecisionError) as ctx:
            self.approve()
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("new diff", str(ctx.exception))
        self.assertEqual(self.f.read_target(), b"edited by someone else\n")
        self.assertEqual(self.f.svc.store.load(self.rec["id"])["state"], "stale")
        self.assertEqual(self.f.status(self.rec["request_id"])["reason"], "target-changed")
        with self.assertRaises(DecisionError):
            self.approve()

    def test_target_swapped_for_symlink_is_not_written_through(self):
        victim = os.path.join(self.f.tmp, "victim")
        with open(victim, "wb") as fh:
            fh.write(rs.BASE_TEXT)
        os.unlink(self.f.target)
        os.symlink(victim, self.f.target)
        with self.assertRaises(DecisionError):
            self.approve()
        with open(victim, "rb") as fh:
            self.assertEqual(fh.read(), rs.BASE_TEXT)
        self.assertTrue(os.path.islink(self.f.target))

    def test_parent_swapped_for_symlink_is_refused(self):
        moved = self.f.target_dir + ".moved"
        os.rename(self.f.target_dir, moved)
        os.symlink(moved, self.f.target_dir)
        with self.assertRaises(DecisionError):
            self.approve()
        with open(os.path.join(moved, "note.conf"), "rb") as fh:
            self.assertEqual(fh.read(), rs.BASE_TEXT)

    def test_edit_between_temp_and_rename_is_detected(self):
        def edit_at(name):
            if name == "temp-written":
                with open(self.f.target, "wb") as fh:
                    fh.write(b"raced\n")
        original = review_apply._checkpoint
        review_apply._checkpoint = edit_at
        self.addCleanup(setattr, review_apply, "_checkpoint", original)
        with self.assertRaises(DecisionError):
            self.approve()
        self.assertEqual(self.f.read_target(), b"raced\n")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(os.listdir(os.path.join(self.f.paths.state_dir, "journal")), [])

    def test_policy_change_invalidates_pending_decision(self):
        self.f.targets = [self.f.default_target(path=os.path.join(self.f.target_dir, "moved.conf"))]
        self.f.write_policy()
        with self.assertRaises(DecisionError):
            self.approve()
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertFalse(os.path.exists(os.path.join(self.f.target_dir, "moved.conf")))

    def test_new_file_target(self):
        self.f.targets.append(self.f.default_target(
            id="fresh", path=os.path.join(self.f.target_dir, "fresh.conf")))
        self.f.write_policy()
        self.f.submit(target="fresh", base=None, new=b"new file\n")
        rec = self.f.svc.sweep()[0]
        self.approve(rec)
        with open(os.path.join(self.f.target_dir, "fresh.conf"), "rb") as fh:
            self.assertEqual(fh.read(), b"new file\n")


_CRASH_DRIVER = textwrap.dedent("""
    import os, signal, sys
    sys.path.insert(0, sys.argv[1])
    from review import apply
    from review.paths import default_paths
    from review.service import ReviewService
    step, op, rec_id = sys.argv[2], sys.argv[3], sys.argv[4]
    def crash(name):
        if name == step:
            os.kill(os.getpid(), signal.SIGKILL)
    apply._checkpoint = crash
    svc = ReviewService(default_paths({"HOME": sys.argv[5]}), log=lambda m: None)
    if op == "decide":
        rec = svc.store.load(rec_id)
        svc.decide(rec_id, "approve", rec["digest"], rec["scope"])
    else:
        view = svc.restore_view(rec_id)
        svc.restore(rec_id, view["digest"], True)
    sys.exit(3)
""")


class CrashRecovery(ApplyBase):
    def run_crashing(self, step: str, op: str, rec_id: str) -> None:
        proc = subprocess.run([sys.executable, "-I", "-c", _CRASH_DRIVER, rs.SCRIPTS, step, op,
                               rec_id, self.f.home], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, -signal.SIGKILL, proc.stderr)

    def journals(self):
        return os.listdir(os.path.join(self.f.paths.state_dir, "journal"))

    def test_kill_at_each_step_then_recover(self):
        for step in CHECKPOINTS:
            with self.subTest(step=step):
                f = rs.Fixture()
                self.addCleanup(f.cleanup)
                self.f = f
                f.submit()
                rec = f.svc.sweep()[0]
                self.run_crashing(step, "decide", rec["id"])
                # Between the crash and recovery the target is whole: old or new.
                self.assertIn(f.read_target(), (rs.BASE_TEXT, rs.NEW_TEXT))
                svc = ReviewService(f.paths, log=lambda m: None)
                svc.start()  # runs recovery
                after = svc.store.load(rec["id"])
                if CHECKPOINTS.index(step) < CHECKPOINTS.index("renamed"):
                    self.assertEqual(f.read_target(), rs.BASE_TEXT)
                    self.assertEqual(after["state"], "pending")
                    self.assertIn("interrupted", after["outcome"])
                    # A fresh approval still works afterwards.
                    svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])
                    self.assertEqual(f.read_target(), rs.NEW_TEXT)
                else:
                    self.assertEqual(f.read_target(), rs.NEW_TEXT)
                    self.assertEqual(after["state"], "applied")
                self.assertEqual(self.leftovers(), [])
                self.assertEqual(self.journals(), [])

    def test_crash_then_concurrent_edit_marks_stale(self):
        self.run_crashing("temp-written", "decide", self.rec["id"])
        with open(self.f.target, "wb") as fh:
            fh.write(b"edited during the outage\n")
        svc = ReviewService(self.f.paths, log=lambda m: None)
        svc.start()
        self.assertEqual(svc.store.load(self.rec["id"])["state"], "stale")
        self.assertEqual(self.f.read_target(), b"edited during the outage\n")
        self.assertEqual(self.leftovers(), [])

    def test_kill_during_restore_then_recover(self):
        self.approve()
        for step in CHECKPOINTS:
            with self.subTest(step=step):
                before = self.f.read_target()
                self.run_crashing(step, "restore", self.rec["id"])
                svc = ReviewService(self.f.paths, log=lambda m: None)
                svc.start()
                after = self.f.read_target()
                self.assertIn(after, (rs.BASE_TEXT, rs.NEW_TEXT))
                restores = [r for r in svc.store.records() if r.get("kind") == "restore"]
                if CHECKPOINTS.index(step) < CHECKPOINTS.index("renamed"):
                    self.assertEqual(after, before)
                    self.assertEqual(restores, [])
                else:
                    self.assertEqual(after, rs.BASE_TEXT)
                    self.assertEqual(len(restores), 1)
                    # Put the applied version back for the next step.
                    for r in restores:
                        os.unlink(os.path.join(self.f.paths.state_dir, "proposals",
                                               r["id"] + ".json"))
                    with open(self.f.target, "wb") as fh:
                        fh.write(rs.NEW_TEXT)
                self.assertEqual(self.leftovers(), [])
                self.assertEqual(self.journals(), [])


class JournalContent(ApplyBase):
    def test_journal_names_no_content(self):
        captured = []

        def grab(name):
            if name == "temp-written":
                jdir = os.path.join(self.f.paths.state_dir, "journal")
                for n in os.listdir(jdir):
                    with open(os.path.join(jdir, n)) as fh:
                        captured.append(json.load(fh))
        original = review_apply._checkpoint
        review_apply._checkpoint = grab
        self.addCleanup(setattr, review_apply, "_checkpoint", original)
        self.approve()
        self.assertEqual(len(captured), 1)
        self.assertNotIn("green", json.dumps(captured[0]))
        self.assertEqual(captured[0]["expected_sha256"], rs.sha(rs.BASE_TEXT))



class DisplayedDiff(unittest.TestCase):
    """The page must show every byte difference the approval would apply."""

    def diff(self, old, new):
        from review.render import _diff
        return _diff(old, new, "t")

    def test_changes_a_browser_would_hide_are_spelled_out(self):
        cases = [
            (b"first\nsecond\n", b"first\vsecond\n", "\\v"),
            (b"a\nb\n", b"a\r\nb\n", "\\r"),
            (b"a\n", b"a", "(no newline at end of file)"),
            (b"a", b"a\n", "(no newline at end of file)"),
            (b"ab\n", "a\u202eb\n".encode(), "\\u202e"),
            (b"ab\n", "a\u2028b\n".encode(), "\\u2028"),
            (b"ab\n", b"a\x00b\n", "\\x00"),
            (b"ab\n", b"a\xffb\n", "invalid byte 0xff"),
            (b"ab\n", "a\u0085b\n".encode(), "\\u0085"),
            # Invisible marks, an invisible letter and a look-alike letter.
            (b"mode = safe\n", "mode = safe\u034f\n".encode(), "\\u034f"),
            (b"mode = safe\n", "mode = safe\ufe0f\n".encode(), "\\ufe0f"),
            (b"mode = safe\n", "mode = safe\u3164\n".encode(), "non-ASCII: U+3164"),
            (b"mode = safe\n", "mode = s\u0430fe\n".encode(), "non-ASCII: U+0430"),
            # A Latin-1 base against the same text spelled with a backslash.
            (b"caf\xe9\n", b"caf\\xe9\n", "invalid byte 0xe9"),
            # A content line that looks like a diff file or hunk header.
            (b"x\n", b"++safe\r\n", "\\r"),
            (b"x\n", "++a‮b\n".encode(), "\\u202e"),
            (b"x\n", b"@@ fake\r\n", "\\r"),
            (b"x\n", b"++tail", "(no newline at end of file)"),
        ]
        for old, new, marker in cases:
            html = self.diff(old, new)
            self.assertNotIn("No textual difference", html, (old, new))
            self.assertIn(marker, html, (old, new))
            self.assertIn('class="add"', html)

    def test_identical_versions(self):
        self.assertIn("No textual difference", self.diff(b"a\n", b"a\n"))
        self.assertIn("No textual difference", self.diff(b"caf\xe9\n", b"caf\xe9\n"))

    def test_different_bytes_never_render_as_no_difference(self):
        import itertools
        samples = [b"a\n", b"a", b"a\r\n", b"a\xff\n", b"a\\xff\n", b"a\xc3\xa9\n",
                   b"a\xe9\n", b"a\\xe9\n", b"\xed\xb3\xa9\n", b"", b"\n", b"++a\n"]
        for old, new in itertools.permutations(samples, 2):
            html = self.diff(old, new)
            self.assertIn('class="diff"', html, (old, new))
            self.assertTrue('class="add"' in html or 'class="del"' in html, (old, new))

    def test_markup_stays_escaped(self):
        html = self.diff(b"x\n", b"<script>alert(1)</script>\n")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)


if __name__ == "__main__":
    unittest.main()
