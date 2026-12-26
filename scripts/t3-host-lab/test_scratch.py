"""Provider routing for T3's built-in No project chats, without running a CLI."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch
import preferences
import routing


class Scratch(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        home = Path(temp).resolve()
        self.home = home
        home = self.home / ".local/state/boxa/t3-host-lab"
        data = home / "data"
        self.root = data / "scratch"
        self.cwd = self.root / "2026-12-26-example"
        self.cwd.mkdir(parents=True)
        self.db = data / "userdata/statev2.sqlite"
        self.db.parent.mkdir()
        for module, name, value in [
            (launch, "LAB", home), (launch, "DATA", data), (routing, "DATA", data),
            (launch, "ATTACH", self.db.parent / "attachments"), (routing, "DB", self.db),
            (routing, "REGISTRY", home / "routes.json"), (preferences, "FILE", home / "preferences.json"),
        ]:
            self.enterContext(patch.object(module, name, value))
        self.enterContext(patch.dict(routing.ROOTS, {}, clear=True))
        self.enterContext(patch.dict(routing.LABELS, {}, clear=True))
        self.enterContext(patch.dict(routing.INSTANCES, {}, clear=True))
        routing.reload_routes()
        preferences.FILE.write_text('{"offerHost":true}')
        self.container = self.enterContext(patch.object(launch, "container"))
        self.native = self.enterContext(patch.object(os, "execv", side_effect=SystemExit))
        self.docker = self.enterContext(patch.object(os, "execvp"))
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.object(routing, "host_binary", side_effect=lambda kind: home / "bin" / kind))
        self.enterContext(patch.object(launch, "wrappers"))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("""
                CREATE TABLE projection_projects(project_id,workspace_root,deleted_at,archived_at);
                CREATE TABLE orchestration_v2_projection_threads(
                    project_id,payload_json,deleted_at,archived_at);
            """)
            db.execute("INSERT INTO projection_projects VALUES('pid',?,NULL,NULL)", (str(self.root),))
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES('pid',?,NULL,NULL)",
                       (json.dumps({"worktreePath":str(self.cwd)}),))

    def test_entrypoint_from_no_project_with_standin_clis(self):
        folder = self.home / ".local/bin"
        folder.mkdir(parents=True)
        for kind in ("claude", "codex"):
            exe = folder / kind
            exe.write_text('#!/bin/sh\necho "$0"\npwd -P\necho "$1"\n')
            exe.chmod(0o700)
            result = subprocess.run(
                [sys.executable, "-IB", launch.__file__, "--exec", "host", kind, "--version"],
                cwd=self.cwd, env={"HOME":str(self.home)}, text=True,
                capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [str(exe), str(self.cwd), "--version"])

    def test_explicit_native_providers_only(self):
        for kind in ("claude", "codex"):
            with self.subTest(kind=kind), patch.object(Path, "cwd", return_value=self.cwd):
                with self.assertRaises(SystemExit):
                    launch.agent("host", kind, ["--version"])
                binary = launch.LAB / "bin" / kind
                self.native.assert_called_once_with(binary, [str(binary), "--version"])
                self.native.reset_mock()
                with patch.dict(routing.INSTANCES, {("p", kind):kind + "-p"}), \
                        self.assertRaises(RuntimeError):
                    launch.agent("p", kind, [])
        with patch.object(Path, "cwd", return_value=self.cwd), self.assertRaises(ValueError):
            launch.agent("auto", "terminal", [])
        self.container.assert_not_called()
        self.docker.assert_not_called()
        self.native.assert_not_called()

    def test_only_active_thread_directory(self):
        def refused(path):
            with patch.object(Path, "cwd", return_value=path), self.assertRaises(RuntimeError):
                launch.agent("host", "claude", [])
            self.native.assert_not_called()
        for path in (self.root, self.root / "unknown", self.cwd / "nested", self.root.parent / "unregistered"):
            path.mkdir(exist_ok=True)
            refused(path)
        with closing(sqlite3.connect(self.db)) as db:
            for stmt in (
                "UPDATE projection_projects SET workspace_root='/other'",
                "UPDATE projection_projects SET deleted_at='gone'",
                "UPDATE orchestration_v2_projection_threads SET archived_at='old'",
                "UPDATE orchestration_v2_projection_threads SET deleted_at='gone'",
            ):
                db.execute(stmt)
                db.commit()
                refused(self.cwd)
                db.execute("UPDATE projection_projects SET workspace_root=?,deleted_at=NULL",(str(self.root),))
                db.execute("UPDATE orchestration_v2_projection_threads SET archived_at=NULL,deleted_at=NULL")
                db.commit()
        (self.cwd / "nested").rmdir()
        self.cwd.rmdir()
        self.cwd.symlink_to(self.root / "unknown", target_is_directory=True)
        refused(self.cwd)
        refused(self.cwd.resolve())

    def test_host_preference_still_required(self):
        preferences.FILE.write_text('{"offerHost":false}')
        with patch.object(Path, "cwd", return_value=self.cwd), self.assertRaisesRegex(RuntimeError, "disabled"):
            launch.agent("host", "codex", [])
        self.native.assert_not_called()

    def test_restart_scopes_choices_to_scratch(self):
        config = self.db.parent / "settings.json"
        def restart():
            launch.setup(running=False)
            return json.loads(config.read_text())
        result = restart()
        self.assertFalse(any(p["enabled"] for p in result["providerInstances"].values()))
        self.assertFalse(routing.ROOTS)
        entry = result["projectSettingsOverrides"]["pid"]
        self.assertNotIn("defaultModelSelection", entry)
        self.assertEqual(entry["defaultRuntimeMode"], "approval-required")
        self.assertEqual({k for k,v in entry["providerInstances"].items() if v["enabled"]},
                         {"codex-host","claudeAgent-host"})
        entry["providerInstances"]["codex-host"]["enabled"] = False
        config.write_text(json.dumps(result))
        entry = restart()["projectSettingsOverrides"]["pid"]
        self.assertFalse(entry["providerInstances"]["codex-host"]["enabled"])
        preferences.FILE.write_text('{"offerHost":false}')
        entry = restart()["projectSettingsOverrides"]["pid"]
        self.assertFalse(any(p["enabled"] for p in entry["providerInstances"].values()))
        self.assertFalse((launch.LAB / "routes.json").exists())


if __name__ == "__main__":
    unittest.main()
