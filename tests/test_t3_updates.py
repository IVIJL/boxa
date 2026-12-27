"""Exercise the controls without real agents, network traffic or a Docker daemon."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import t3_codex as cli
import t3_updates as updates
import t3_web as web


class TestUpdates(unittest.TestCase):
    def test_strict_operation_allowlist(self):
        with patch.object(updates, "targets") as targets:
            for body in [{}, {"tool": "codex", "action": "run"},
                         {"tool": "t3", "action": "refresh"},
                         {"tool": "claude", "action": "update", "command": "ls"},
                         {"tool": "codex", "action": "refresh", "cid": "other"},
                         {"tool": "codex", "action": "update", "version": "latest"},
                         {"tool": "codex", "action": "update", "version": "--prefix=/tmp"},
                         {"tool": "codex", "action": "update", "version": ["1.2.3"]}]:
                with self.subTest(body=body), self.assertRaises(ValueError):
                    updates.maintain(body, None)
            targets.assert_not_called()

    def test_no_project_is_started(self):
        with patch.object(updates, "targets", return_value=[]), \
                patch.object(updates, "codex") as codex, self.assertRaises(updates.MaintenanceError):
            updates.maintain({"tool": "codex", "action": "update", "version": "1.2.3"}, None)
        codex.assert_not_called()

    def test_wrong_volume_excluded(self):
        rows = [("cid", "boxa-example")]
        mounts = {"/opt/t3": {"RW": False}, updates.t3.HOME: {"Name": "boxa-example-t3"},
                  "/usr/local/share/npm-global": {"RW": True, "Name": "other"}}
        with patch.object(updates, "containers", return_value=rows), \
                patch.object(updates.t3, "inspect_container", return_value=("cid", True, mounts)):
            self.assertEqual(updates.targets(), [])
            mounts["/usr/local/share/npm-global"]["Name"] = "boxa-npm-global"
            self.assertEqual(updates.targets(), [("cid", "example")])

    def test_one_upgrade_and_all_providers_refreshed(self):
        def answer(cid, *args, **kwargs):
            if cid == "third":
                raise OSError()
            return {"after": {"status": "ready", "version": "1.2.3" if cid == "first" else "0.9.9",
                              "models": ["gpt-6.3-astra"]}}
        with patch.object(updates, "targets", return_value=[("first", "a"), ("second", "b"), ("third", "c")]), \
                patch.object(updates, "codex", return_value={"current": "1.2.3"}) as codex, \
                patch.object(updates, "inside", side_effect=answer) as inside:
            result = updates.maintain({"tool": "codex", "action": "update", "version": "1.2.3"}, None)
            codex.assert_called_once_with("first", "1.2.3")
            self.assertEqual(inside.call_count, 3)
            self.assertEqual(result["projects"][0]["models"], ["gpt-6.3-astra"])
            self.assertTrue(all(p["error"] for p in result["projects"][1:]))

    def test_refresh_never_installs(self):
        with patch.object(updates, "targets", return_value=[("one", "a")]), \
                patch.object(updates, "codex") as codex, patch.object(updates, "claude") as claude, \
                patch.object(updates, "refresh") as refresh:
            for tool in ("codex", "claude"):
                updates.maintain({"tool": tool, "action": "refresh"}, None)
            codex.assert_not_called()
            claude.assert_not_called()
            self.assertEqual(refresh.call_count, 2)

    def test_claude_runs_only_native_host_update(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            host = home / ".local/bin/claude"
            host.parent.mkdir(parents=True)
            binary = home / ".local/share/claude/versions/2.1.2"
            binary.parent.mkdir(parents=True)
            binary.touch()
            host.symlink_to(binary)
            with patch.object(updates, "CLAUDE", host), patch.object(Path, "home", return_value=home), \
                    patch.object(updates.sp, "run") as run:
                self.assertEqual(updates.claude(), "2.1.2")
                run.assert_not_called()
                self.assertEqual(updates.claude(True), "2.1.2")
                self.assertEqual(run.call_args.args[0], [host, "update"])
                host.unlink()
                host.symlink_to(Path(__file__))
                with self.assertRaises(ValueError):
                    updates.claude(True)
                self.assertEqual(run.call_count, 1)

    def test_codex_preflight_and_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            prefix = Path(root)
            current = prefix / "lib/node_modules/@openai/codex"
            current.mkdir(parents=True)
            (current / "old").touch()
            wrapper = prefix / "wrapper"
            wrapper.write_text("unchanged")
            (prefix / "bin").mkdir()
            (prefix / "bin/codex").write_text("original")
            def fake_run(*args, **kwargs):
                if "install" in args:
                    stage = Path(next(a.split("=", 1)[1] for a in args if a.startswith("--prefix=")))
                    package = stage / current.relative_to(prefix)
                    package.mkdir(parents=True)
                    (package / "new").touch()
                    return ""
                return "codex-cli 1.0.0"
            with patch.object(cli, "PREFIX", prefix), patch.object(cli, "WRAPPER", wrapper), \
                    patch.object(cli, "latest", return_value="1.0.0"), \
                    patch.object(cli, "run", side_effect=fake_run), \
                    patch.object(cli, "installed", return_value="0.9.0"):
                with self.assertRaisesRegex(ValueError, "Stale"):
                    cli.upgrade("0.8.0")
                with self.assertRaisesRegex(ValueError, "Wrapper"):
                    cli.upgrade("1.0.0")
                self.assertTrue((current / "old").is_file())
                self.assertEqual((prefix / "bin/codex").read_text(), "original")
                with patch.object(cli, "installed", side_effect=["0.9.0", "0.9.0", "1.0.0"]):
                    self.assertEqual(cli.upgrade("1.0.0"), "1.0.0")
                self.assertTrue((current / "new").is_file())
                self.assertEqual((prefix / "bin/codex").read_text(), "unchanged")

    def test_t3_rejects_wrong_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "assets").mkdir()
            (root / "index.html").touch()
            asset = root / "assets/diffRendering-new.js"
            release = ("0.1.19", "c" * 64)
            asset.write_text("var x=`https://app.t3.codes`;function newName(){return x}"
                             "var a=`orchestrationProtocol`;t.searchParams.set(a,`3`)")
            with self.assertRaises(RuntimeError):
                web.prepare_client(root, release)
            asset.write_text(asset.read_text().replace("`3`", "`2`"))
            self.assertIn(b"return window.location.origin", web.prepare_client(root, release)[2])

    def test_earlier_and_pinned_clients_stay_separately_selectable(self):
        """A release.json keeps standard Boxa T3 on its own version. The Lab uses only the pin."""
        with tempfile.TemporaryDirectory() as tmp, patch.object(updates.t3, "CACHE", Path(tmp)), \
                patch.object(updates.t3, "ACTIVE", Path(tmp)/"release.json") as active:
            self.assertEqual(updates.t3.active_release(), (updates.t3.VERSION, updates.t3.SHA256))
            self.assertEqual(updates.t3.release_path(updates.t3.active_release()), Path(tmp)/updates.t3.VERSION)
            old = ("0.1.16", "f"*64)
            active.write_text(json.dumps(dict(zip(("version","sha256"), old))))
            self.assertEqual(updates.t3.active_release(), old)
            self.assertEqual(updates.t3.release_path(old).name, "0.1.16-" + "f"*64)

    def test_unreviewed_feed_does_not_authorize_download(self):
        with patch.object(updates, "upstream", return_value=("0.1.19", "d"*64)), \
                patch.object(updates.t3, "runtime") as runtime:
            with self.assertRaises(updates.MaintenanceError):
                updates.install_t3("0.1.19", None)
            runtime.assert_not_called()

    @patch.dict(updates.REVIEWED_RELEASES, {"0.1.19":"a"*64})
    def test_t3_swap_only_after_verification_without_containers(self):
        client = SimpleNamespace(assets="old", prepare=lambda *_: "new")
        with tempfile.TemporaryDirectory() as tmp, patch.object(updates.t3, "STATE", Path(tmp)), \
                patch.object(updates.t3, "ACTIVE", Path(tmp) / "release.json") as active, \
                patch.object(updates, "upstream", return_value=("0.1.19", "a"*64)), \
                patch.object(updates.t3, "runtime", return_value=Path(tmp)) as runtime, \
                patch.object(updates, "containers", side_effect=[[1], [], [1], [], []]):
            with self.assertRaises(updates.MaintenanceError):
                updates.install_t3("0.1.19", client)
            runtime.assert_not_called()
            with self.assertRaises(updates.MaintenanceError):
                updates.install_t3("0.1.19", client)
            self.assertEqual(client.assets, "old")
            self.assertFalse(active.exists())
            updates.install_t3("0.1.19", client)
            self.assertEqual(json.loads(active.read_text())["version"], "0.1.19")
            self.assertEqual(client.assets, "new")


if __name__ == "__main__":
    unittest.main()
