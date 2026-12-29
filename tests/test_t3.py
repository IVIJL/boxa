"""Host-side unit tests for the T3 launcher, no Docker or providers required."""

import contextlib
import importlib.util
import json
import signal
import sys
from pathlib import Path
import tempfile
import subprocess
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("boxa_t3", ROOT / "scripts/t3.py")
t3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t3)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.path = "/home/user/Projekty/Two Words"
        self.volume = "boxa-Two-Words-t3"
        self.mounts = {
            self.path: {"Type": "bind", "Source": self.path, "RW": True},
            t3.HOME: {"Name": self.volume},
            "/opt/t3": {"RW": False},
        }

    def test_timeout_stops_launcher_and_its_children(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(t3, "ROOT", Path(tmp)):
            script = Path(tmp)/"docker-run.sh"
            script.write_text("""#!/bin/sh
cd "$3" || exit 1
(trap '' TERM; echo started > ready; sleep 1; echo leaked > leak) &
wait
""")
            script.chmod(0o700)
            with self.assertRaises(subprocess.TimeoutExpired):
                t3.start_container(tmp,tmp,timeout=.25)
            self.assertTrue((Path(tmp)/"ready").exists())
            time.sleep(.65)
            self.assertFalse((Path(tmp)/"leak").exists())

    def test_ctrl_c_stops_launcher_and_its_children(self):
        # Send SIGINT only to a disposable Python caller, never to the test runner.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "docker-run.sh"
            script.write_text("""#!/bin/sh
(trap '' TERM; touch ready; sleep 1; touch leaked) &
wait
""")
            script.chmod(0o700)
            caller = f"""import sys
from pathlib import Path
sys.path.insert(0, {str(ROOT / 'scripts')!r})
import t3
t3.ROOT = Path.cwd()
try:
    t3.start_container('.', '.', timeout=5)
except KeyboardInterrupt:
    sys.exit(42)
"""
            with subprocess.Popen([sys.executable, "-IB", "-c", caller], cwd=root) as proc:
                for _ in range(200):
                    if (root/"ready").exists() or proc.poll() is not None:
                        break
                    time.sleep(.01)
                self.assertTrue((root/"ready").exists())
                proc.send_signal(signal.SIGINT)
                self.assertEqual(proc.wait(timeout=4), 42)
            time.sleep(1.1)
            self.assertFalse((root/"leaked").exists())

    def test_project_uses_boxa_names(self):
        self.assertEqual(t3.project_names(self.path), ("boxa-Two-Words", self.volume))

    def test_native_and_wsl_bind_mounts(self):
        t3.verify_mounts(self.mounts, self.path, self.volume)
        self.mounts[self.path]["Source"] = (
            "/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/Ubuntu-24.04/" + "a" * 64)
        t3.verify_mounts(self.mounts, self.path, self.volume)

    def test_other_project_and_legacy_containers(self):
        for key, replacement in (
            (self.path, {"Source": "/other", "Type": "bind", "RW": True}),
            (self.path, {}), (t3.HOME, {}), (t3.HOME, {"Name": "boxa-another-t3"}),
            ("/opt/t3", {"RW": True}), ("/opt/t3", {}),
        ):
            with self.subTest(key=key, replacement=replacement), self.assertRaises(RuntimeError):
                t3.verify_mounts({**self.mounts, key: replacement}, self.path, self.volume)

    def test_wrong_volume_label_never_restarts_a_container(self):
        with patch.object(t3, "inspect_container", return_value=("cid", False, self.mounts)), \
                patch.object(t3, "runtime", return_value="/opt/release"), \
                patch.object(t3, "output", return_value=json.dumps({t3.LABEL: "another"})), \
                patch.object(t3.sp, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "another path"):
                t3.ensure_container(self.path, "boxa-Two-Words", self.volume)
            run.assert_not_called()

    def test_a_new_container_leaves_the_volume_to_the_launcher(self):
        key = t3.hashlib.sha256(self.path.encode()).hexdigest()
        for volumes, label, starts, error in (
            ("", key, True, None),
            ("boxa-Two-Words-t3-other\n" + self.volume, key, True, None),
            (self.volume, "another", False, "another path"),
            ("", "another", True, "another path"),
        ):
            calls = []

            def output(*args, volumes=volumes, label=label, seen=calls, **_):
                seen.append(args[1:3])
                if args[1:3] == ("volume", "ls"):
                    return volumes
                if args[1:3] == ("volume", "inspect"):
                    return json.dumps({t3.LABEL: label})
                return json.dumps({"projectKey": self.path, "project": "Two-Words"})

            with self.subTest(volumes=volumes, label=label), \
                    patch.object(t3, "inspect_container", side_effect=[None, ("cid", True, self.mounts)]), \
                    patch.object(t3, "runtime", return_value="/opt/release"), \
                    patch.object(t3, "output", side_effect=output), \
                    patch.object(t3, "start_container") as start:
                with self.assertRaisesRegex(RuntimeError, error) if error else contextlib.nullcontext():
                    t3.ensure_container(self.path, "boxa-Two-Words", self.volume)
                self.assertEqual(start.called, starts)
                self.assertNotIn(("volume", "create"), calls)

    def test_a_refused_start_is_told_from_a_failed_one(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(t3, "ROOT", Path(tmp)):
            script = Path(tmp)/"docker-run.sh"
            for status, error in ((75, t3.ProjectBusy), (1, subprocess.CalledProcessError)):
                script.write_text(f"#!/bin/sh\nexit {status}\n")
                script.chmod(0o700)
                with self.subTest(status=status), self.assertRaises(error):
                    t3.start_container(tmp, tmp)

    def test_a_running_container_is_refused_during_a_deletion_of_its_data(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(t3, "ROOT", Path(tmp)):
            lib = Path(tmp)/"lib/project-lock.sh"
            lib.parent.mkdir()
            for body, error in (('[ "$1" = Two-Words ]', "is changing"), ("return 1", None),
                                ("return 2", "Could not check"), ("kill -9 $$", "Could not check"),
                                (None, "Could not check")):
                if body:
                    lib.write_text("boxa::project_lock_deleting() { " + body + "; }\n"
                                   "boxa::project_lock_explain() { :; }\n")
                else:
                    lib.unlink()
                with self.subTest(body=body), \
                        self.assertRaisesRegex(t3.ProjectBusy, error) if error else contextlib.nullcontext():
                    t3.refuse_during_deletion("boxa-Two-Words", self.path)
        for failure in (OSError(), subprocess.TimeoutExpired("bash", 10)):
            with self.subTest(failure=failure), patch.object(t3.sp, "run", side_effect=failure), \
                    self.assertRaisesRegex(t3.ProjectBusy, "Could not check"):
                t3.refuse_during_deletion("boxa-Two-Words", self.path)

    def test_opening_a_running_container_looks_after_the_review_server(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(t3, "lock", return_value=contextlib.nullcontext()), \
                patch.object(t3, "ensure_container", return_value="cid"), \
                patch.object(t3, "ensure_server", return_value="env"), \
                patch.object(t3, "bridge", return_value=1234), \
                patch.object(t3, "ensure_review_server") as review:
            opened = t3.ensure_project(Path(tmp).resolve())
        self.assertEqual(opened, ("cid", "env", "http://127.0.0.1:1234"))
        review.assert_called_once_with()

    def test_settings_use_the_launch_wrappers(self):
        config = t3.settings("boxa-demo")
        self.assertEqual(config["defaultRuntimeMode"], "full-access")
        for provider, binary in (("codex", "codex"), ("claudeAgent", "claude")):
            item = config["providerInstances"][provider]
            self.assertEqual(item["config"]["binaryPath"], "/home/node/.local/bin/" + binary)

    def test_picker_does_not_follow_links_or_list_missing_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            project = home / "Projekty" / "Foo bar"
            project.mkdir(parents=True)
            known = home / "other"
            known.mkdir()
            (project.parent / "link").symlink_to(home)
            registry = home / "projects.json"
            registry.write_text(json.dumps({"projects": {
                str(known): {}, str(project): {}, str(home / "missing"): {}, "/": {}, str(home): {},
            }}))
            self.assertEqual(t3.project_choices(home, registry), [project, known])


if __name__ == "__main__":
    unittest.main()
