"""Shared web tests. No browser, Docker daemon or live credentials needed."""

import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import t3_web as web


class TestControl(unittest.TestCase):
    def test_tickets_expire_and_cannot_be_replayed(self):
        control = web.Control(b"a" * 32)
        with patch.object(web.time, "time", return_value=1800000000):
            code = web.ticket(control.key)
            self.assertFalse(control.redeem(web.ticket(b"b" * 32)))
            self.assertTrue(control.redeem(code))
            self.assertFalse(control.redeem(code))
            another = web.ticket(control.key)
        with patch.object(web.time, "time", return_value=1800000120):
            self.assertFalse(control.redeem(another))

    def test_unknown_ids_cannot_select_paths_or_issue_credentials(self):
        with patch.object(web, "catalog", return_value={}), \
                patch.object(web.t3, "ensure_project") as ensure:
            for bad in [None, "..", "/home/user", "x" * 64, "0" * 64, ["test"]]:
                with self.assertRaises(ValueError):
                    web.open_project({"id": bad})
            ensure.assert_not_called()

    def test_only_the_catalog_path_is_used(self):
        project = Path(__file__).resolve().parent
        key = hashlib.sha256(str(project).encode()).hexdigest()
        address = "http://127.0.0.1:19000"
        with patch.object(web, "catalog", return_value={key: project}), \
                patch.object(web.t3, "ensure_project", return_value=("cid", "env", address)) as ensure, \
                patch.object(web.t3, "issue_pairing_code", return_value="example") as issue, \
                patch.object(web.t3, "output", return_value='[{"threadId":"mcp:42"}]'):
            first = web.open_project({"id": key, "path": "/tmp/ignore", "address": "https://invalid"})
            ensure.assert_called_once_with(project)
            issue.assert_called_once_with("cid", str(project))
            self.assertEqual(first["pairing"], "example")
            self.assertEqual(first["address"], address)
            again = web.open_project({"id": key, "known": "env", "address": address})
            self.assertEqual(again["thread"], "mcp:42")
            self.assertNotIn("pairing", again)
            self.assertEqual(issue.call_count, 1)
            changed = web.open_project({"id": key, "known": "old", "address": address})
            self.assertIn("pairing", changed)

    def test_listing_does_not_start_a_container(self):
        with patch.object(web, "catalog", return_value={"key": Path("/foo")}), \
                patch.object(web.t3, "output", return_value="") as docker, \
                patch.object(web.t3, "ensure_project") as ensure:
            self.assertFalse(web.project_list()["projects"][0]["running"])
            self.assertEqual(docker.call_count, 1)
            ensure.assert_not_called()

    def test_unrecognized_web_build_is_not_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / web.BUNDLE
            bundle.parent.mkdir()
            bundle.write_bytes(web.ORIGINAL)
            with self.assertRaises(RuntimeError):
                web.hosted_bundle(root)
            self.assertEqual(bundle.read_bytes(), web.ORIGINAL)

    def test_the_key_is_for_its_user_alone(self):
        self.addCleanup(os.umask, os.umask(0o022))
        with tempfile.TemporaryDirectory() as root:
            key = Path(root) / "web.key"
            with patch.object(web, "KEY", key), patch.object(web, "WebServer"), \
                    patch.object(web, "prepare_client"), patch.object(web.t3, "runtime"), \
                    patch.object(web.t3, "active_release"), patch.object(web.threading, "Thread"):
                web.serve()
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
