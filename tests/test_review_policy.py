#!/usr/bin/env python3
"""Policy, storage location and untrusted requests (issue 03, criterion 1).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_policy   # repo root
    python3 tests/test_review_policy.py                               # standalone

What is load-bearing here:

  * the Project key comes from the channel a request arrived in, never from
    request content; a target of another Project is unknown in this channel;
  * the request names a target by policy id; there is no field for a host
    path, a Project key or a command, and unknown or duplicate keys fail;
  * size limits, text-only content, regular files only, no symlink is
    followed and nothing of the host target is disclosed to the caller;
  * state refuses to live under a Project root, a profile or another mount;
  * the synthetic ``file`` kind refuses real protected locations.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_support as rs  # noqa: E402
from review import fsops  # noqa: E402
from review.paths import LocationError, Paths, check_locations  # noqa: E402
from review.policy import POLICY_SCHEMA, PolicyError, load_policy, parse_policy  # noqa: E402
from review.request import RequestError, build_request, parse_request  # noqa: E402
from review.service import ReviewService  # noqa: E402


def raw_request(**over) -> dict:
    doc = {"schema": "boxa.review.request/1", "request_id": "a" * 32,
           "target": "fixture-note", "base": {"sha256": rs.sha(rs.BASE_TEXT)},
           "content_b64": base64.b64encode(rs.NEW_TEXT).decode()}
    doc.update(over)
    return doc


class RequestParsing(unittest.TestCase):
    def test_valid_request_round_trips(self):
        raw = build_request("b" * 32, "fixture-note", None, b"x\n", "project", "note")
        req = parse_request(raw)
        self.assertEqual((req.target, req.base_sha256, req.content, req.scope),
                         ("fixture-note", None, b"x\n", "project"))

    def assert_refused(self, raw: bytes, code: str = "schema"):
        with self.assertRaises(RequestError) as ctx:
            parse_request(raw)
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception

    def test_no_field_for_host_path_project_or_command(self):
        for extra in ({"path": "/etc/passwd"}, {"project": "/home/x/other"},
                      {"command": "rm -rf /"}, {"destination": "/tmp/x"}, {"read": "/etc/shadow"}):
            with self.subTest(extra=extra):
                self.assert_refused(json.dumps(raw_request(**extra)).encode())

    def test_target_must_be_an_id_not_a_path(self):
        for target in ("/etc/passwd", "../x", "a/b", "UPPER", "", "x" * 65, "~/.bashrc"):
            with self.subTest(target=target):
                self.assert_refused(json.dumps(raw_request(target=target)).encode())

    def test_duplicate_keys_refused(self):
        raw = json.dumps(raw_request())[:-1] + ', "target": "other"}'
        self.assert_refused(raw.encode())

    def test_base_shape_is_strict(self):
        for base in ({"absent": 1}, {"absent": False}, {"sha256": "x"}, {"sha256": "A" * 64},
                     {"sha256": "a" * 64, "absent": True}, "a" * 64, None):
            with self.subTest(base=base):
                self.assert_refused(json.dumps(raw_request(base=base)).encode())

    def test_size_limits(self):
        self.assert_refused(b" " * (256 * 1024 + 1), "too-large")
        big = base64.b64encode(b"a" * (128 * 1024 + 1)).decode()
        self.assert_refused(json.dumps(raw_request(content_b64=big)).encode(), "too-large")
        self.assert_refused(json.dumps(raw_request(note="n" * 501)).encode())
        self.assert_refused(json.dumps(raw_request(note="\ud800")).encode())

    def test_text_only(self):
        for content in (b"\xff\xfe", b"a\0b"):
            with self.subTest(content=content):
                self.assert_refused(json.dumps(raw_request(
                    content_b64=base64.b64encode(content).decode())).encode(), "binary")

    def test_malformed(self):
        for raw in (b"\xff", b"[]", b"{", b'{"schema": NaN}', b"null",
                    json.dumps(raw_request(content_b64="not base64!")).encode(),
                    json.dumps(raw_request(schema="boxa.review.request/2")).encode(),
                    json.dumps(raw_request(scope="everything")).encode()):
            with self.subTest(raw=raw[:40]):
                self.assert_refused(raw)

    def test_error_messages_do_not_echo_content(self):
        exc = self.assert_refused(json.dumps(raw_request(target="/etc/SECRET-PATH")).encode())
        self.assertNotIn("SECRET-PATH", str(exc))


class ChannelAndTargets(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def write_raw(self, name: str, data: bytes, outbox=None) -> str:
        path = os.path.join(outbox or self.f.outbox, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_project_key_comes_from_the_channel(self):
        rid = self.f.submit()
        rec = self.f.svc.sweep()[0]
        self.assertEqual(rec["project_key"], self.f.project)
        self.assertEqual(rec["request_id"], rid)
        # A target of the other Project is unknown when submitted through
        # this Project's channel, whatever the request says.
        rid2 = self.f.submit(target="other-only", base=None)
        self.f.svc.sweep()
        self.assertEqual(self.f.status(rid2)["reason"], "unknown-target")

    def test_unregistered_channel_is_ignored(self):
        stray = os.path.join(self.f.paths.inbox_root, "f" * 32)
        os.makedirs(stray)
        rid = self.f.submit(outbox=stray)
        self.assertEqual(self.f.svc.sweep(), [])
        self.assertTrue(os.path.exists(os.path.join(stray, f"{rid}.json")))

    def test_destination_comes_from_policy(self):
        self.f.submit()
        rec = self.f.svc.sweep()[0]
        self.assertEqual(rec["destination"], self.f.target)
        self.assertEqual(rec["effect"], "Replace the fixture note")

    def test_symlinked_request_is_not_followed(self):
        secret = os.path.join(self.f.tmp, "host-secret")
        with open(secret, "w") as fh:
            fh.write(json.dumps(raw_request(request_id="c" * 32)))
        os.symlink(secret, os.path.join(self.f.outbox, "c" * 32 + ".json"))
        self.assertEqual(self.f.svc.sweep(), [])
        self.assertEqual(self.f.status("c" * 32)["reason"], "not-a-regular-file")
        self.assertTrue(os.path.exists(secret), "the symlink target must be untouched")

    def test_fifo_and_directory_requests_refused_without_blocking(self):
        os.mkfifo(os.path.join(self.f.outbox, "d" * 32 + ".json"))
        os.mkdir(os.path.join(self.f.outbox, "e" * 32 + ".json"))
        self.assertEqual(self.f.svc.sweep(), [])
        self.assertEqual(self.f.status("d" * 32)["reason"], "not-a-regular-file")

    def test_oversized_request_file_refused(self):
        self.write_raw("1" * 32 + ".json", b" " * (256 * 1024 + 10))
        self.f.svc.sweep()
        self.assertEqual(self.f.status("1" * 32)["reason"], "too-large")

    def test_request_id_must_match_file_name(self):
        self.write_raw("2" * 32 + ".json", json.dumps(raw_request(request_id="3" * 32)).encode())
        self.f.svc.sweep()
        self.assertEqual(self.f.status("2" * 32)["reason"], "request-id-mismatch")

    def test_policy_max_bytes_and_scope_enforced(self):
        self.f.targets = [self.f.default_target(max_bytes=10, scopes=["project"])]
        self.f.write_policy()
        rid = self.f.submit()
        rid2 = self.f.submit(new=b"tiny\n", scope="all-containers-and-host")
        self.f.svc.sweep()
        self.assertEqual(self.f.status(rid)["reason"], "too-large")
        self.assertEqual(self.f.status(rid2)["reason"], "scope-not-allowed")

    def test_stale_base_reveals_nothing_about_the_target(self):
        rid = self.f.submit(base=b"some guess\n")
        self.f.svc.sweep()
        status = self.f.status(rid)
        self.assertEqual(status["reason"], "stale-base")
        blob = json.dumps(status)
        self.assertNotIn(rs.sha(rs.BASE_TEXT), blob)
        self.assertNotIn("color", blob)

    def test_target_symlink_is_not_read(self):
        os.unlink(self.f.target)
        secret = os.path.join(self.f.tmp, "host-secret")
        with open(secret, "wb") as fh:
            fh.write(rs.BASE_TEXT)
        os.symlink(secret, self.f.target)
        rid = self.f.submit()
        self.f.svc.sweep()
        self.assertEqual(self.f.status(rid)["reason"], "target-unavailable")

    def test_status_write_replaces_planted_symlink_instead_of_following(self):
        victim = os.path.join(self.f.tmp, "victim")
        with open(victim, "w") as fh:
            fh.write("keep")
        rid = "4" * 32
        os.symlink(victim, os.path.join(self.f.outbox, f"{rid}.status.json"))
        self.write_raw(f"{rid}.json", json.dumps(raw_request(request_id=rid)).encode())
        self.f.svc.sweep()
        with open(victim) as fh:
            self.assertEqual(fh.read(), "keep")
        self.assertFalse(os.path.islink(os.path.join(self.f.outbox, f"{rid}.status.json")))

    def test_flood_is_bounded(self):
        for i in range(40):
            rid = f"{i:032x}"
            self.write_raw(f"{rid}.json", json.dumps(raw_request(request_id=rid)).encode())
        self.f.svc.sweep()
        left = [n for n in os.listdir(self.f.outbox) if n.endswith(".json")
                and not n.endswith(".status.json")]
        self.assertEqual(len(left), 40 - 16, "one sweep consumes at most 16 requests")


class Locations(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def paths(self, **over) -> Paths:
        values = dict(home=self.f.paths.home, state_dir=self.f.paths.state_dir,
                      inbox_root=self.f.paths.inbox_root, policy_path=self.f.paths.policy_path)
        values.update(over)
        return Paths(**values)

    def test_state_inside_project_root_refused(self):
        p = self.paths(state_dir=os.path.join(self.f.project, ".boxa-review"))
        with self.assertRaises(LocationError):
            check_locations(p, [self.f.project])

    def test_state_inside_profile_refused(self):
        for rel in (".claude/review", ".codex/state", ".agents/x", ".config/boxa/mcp/r"):
            with self.subTest(rel=rel):
                with self.assertRaises(LocationError):
                    check_locations(self.paths(state_dir=os.path.join(self.f.home, rel)), [])

    def test_state_containing_a_mount_refused(self):
        with self.assertRaises(LocationError):
            check_locations(self.paths(state_dir=self.f.home), [])

    def test_state_and_inbox_must_not_overlap(self):
        with self.assertRaises(LocationError):
            check_locations(self.paths(inbox_root=os.path.join(self.f.paths.state_dir, "in")), [])

    def test_symlinked_state_resolving_into_project_refused(self):
        link = os.path.join(self.f.tmp, "state-link")
        os.symlink(self.f.project, link)
        with self.assertRaises(LocationError):
            check_locations(self.paths(state_dir=link), [self.f.project])

    def test_service_refuses_to_start(self):
        env = dict(self.f.env, BOXA_REVIEW_STATE_DIR=os.path.join(self.f.project, "state"))
        from review.paths import default_paths
        svc = ReviewService(default_paths(env))
        with self.assertRaises(LocationError):
            svc.start()
        self.assertFalse(os.path.exists(os.path.join(self.f.project, "state")))

    def test_state_is_private(self):
        mode = stat.S_IMODE(os.stat(self.f.paths.state_dir).st_mode)
        self.assertEqual(mode, 0o700)
        self.f.submit()
        self.f.svc.sweep()
        for root, _dirs, files in os.walk(self.f.paths.state_dir):
            for name in files:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(root, name)).st_mode) & 0o077, 0,
                                 name)


class PolicyValidation(unittest.TestCase):
    def setUp(self):
        self.f = rs.Fixture()
        self.addCleanup(self.f.cleanup)

    def doc(self, **target_over) -> bytes:
        t = self.f.default_target(**target_over)
        return json.dumps({"schema": POLICY_SCHEMA,
                           "projects": [{"key": self.f.project, "targets": [t]}]}).encode()

    def test_file_kind_refuses_real_targets(self):
        for rel in (".claude/settings.json", ".codex/config.toml", ".gitconfig", ".bashrc",
                    ".config/git/config", ".ssh/config"):
            with self.subTest(rel=rel):
                with self.assertRaises(PolicyError):
                    parse_policy(self.doc(path=os.path.join(self.f.home, rel)), self.f.paths)
        with self.assertRaises(PolicyError):
            parse_policy(self.doc(path=os.path.join(self.f.project, ".git", "config")),
                         self.f.paths)

    def test_strict_policy_schema(self):
        bad = [self.doc(kind="exec"), self.doc(path="relative/x"), self.doc(scopes=[]),
               self.doc(scopes=["world"]), self.doc(max_bytes=10 ** 9), self.doc(id="A/B"),
               self.doc(command="x"), self.doc(effect="")]
        for raw in bad:
            with self.subTest(raw=raw[-120:]):
                with self.assertRaises(PolicyError):
                    parse_policy(raw, self.f.paths)

    def test_policy_file_must_be_private_regular_file(self):
        os.chmod(self.f.paths.policy_path, 0o666)
        with self.assertRaises(PolicyError):
            load_policy(self.f.paths)
        os.chmod(self.f.paths.policy_path, 0o600)
        real = self.f.paths.policy_path + ".real"
        os.rename(self.f.paths.policy_path, real)
        os.symlink(real, self.f.paths.policy_path)
        with self.assertRaises(PolicyError):
            load_policy(self.f.paths)


class FsOps(unittest.TestCase):
    def test_open_dir_refuses_symlink_component(self):
        f = rs.Fixture()
        self.addCleanup(f.cleanup)
        link = os.path.join(f.tmp, "link")
        os.symlink(f.target_dir, link)
        with self.assertRaises(fsops.FsError):
            fsops.open_dir_nofollow(link)

    def test_an_interrupt_right_after_a_close_is_not_hidden(self):
        """The guard's signal handler raises, and Python runs it right after
        ``os.close`` returned. A second close of that number would fail with
        EBADF, and the caller would take the interrupt for a file error."""
        class Interrupt(Exception):
            pass

        real, closed = os.close, []

        def close(fd):
            real(fd)
            closed.append(fd)
            if len(closed) == 1:
                raise Interrupt
        before = len(os.listdir("/proc/self/fd"))
        with mock.patch.object(fsops.os, "close", close), self.assertRaises(Interrupt):
            fsops.open_dir_nofollow("/usr/lib")
        self.assertEqual(len(closed), len(set(closed)), "one number was closed twice")
        self.assertEqual(len(os.listdir("/proc/self/fd")), before, "nothing is left open")


if __name__ == "__main__":
    unittest.main()
