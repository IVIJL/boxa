"""Windows menu integration without a desktop, real Projects or Windows programs."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch
import routing
import wsl_open as win


class WindowsOpen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home/"pokus číslo 2"
        self.root.mkdir()
        self.doc = self.root/"a'b.txt"
        self.doc.touch()
        self.routes = self.home/"routes.json"
        self.routes.write_text(json.dumps([str(self.root)]))
        self.distro = "Ubuntu-24.04"
        self.local = self.home/"AppData/Local"
        self.enterContext(patch.object(win, "local_app_data", return_value=self.local))
        self.enterContext(patch.object(win, "windows_path", side_effect=self.unc))

    def unc(self, path):
        return r"\\wsl.localhost" + "\\" + self.distro + str(path).replace("/", "\\")

    def command(self, name, *args):
        return win.arguments(name, "fake", self.distro, list(args), self.routes)

    def test_project_and_position(self):
        self.assertEqual(self.command("code", "--new-window", str(self.root)),
                         ["fake", "--new-window", self.unc(self.root)])
        self.assertEqual(self.command("code", "--goto", str(self.doc)+":2:3"),
                         ["fake", "--goto", self.unc(self.doc)+":2:3"])
        zed = self.command("zeditor", str(self.doc)+":2")
        self.assertEqual(zed[:2], ["fake", "--wsl"])
        self.assertTrue(zed[2].endswith("@Ubuntu-24.04"))
        self.assertEqual(zed[3], str(self.doc)+":2")

    def test_with_remote_wsl(self):
        manifest = self.home/".vscode/extensions/ms-vscode-remote.remote-wsl-1.0/package.json"
        manifest.parent.mkdir(parents=True)
        manifest.touch()
        self.assertEqual(self.command("code", "--new-window", str(self.root)),
                         ["fake", "--remote", "wsl+Ubuntu-24.04", "--new-window", str(self.root)+"/"])
        self.assertEqual(self.command("code", "--goto", str(self.doc)+":2"),
                         ["fake", "--remote", "wsl+Ubuntu-24.04", "--goto", str(self.doc)+":2"])
        makefile = self.root/"Makefile"
        makefile.touch()
        self.assertEqual(self.command("code", str(makefile)),
                         ["fake", "--remote", "wsl+Ubuntu-24.04", "--goto", str(makefile)])

    def test_explorer_selects_instead_of_launching_files(self):
        self.assertEqual(self.command("explorer.exe", self.unc(self.root)), ["fake", self.unc(self.root)])
        self.assertEqual(self.command("explorer.exe", self.unc(self.doc)), ["fake", "/select,", self.unc(self.doc)])
        with patch.object(win, "reveal_target", return_value=self.unc(self.doc)):
            self.assertEqual(self.command("explorer.exe", "--reveal", "payload"),
                             ["fake", "/select,", self.unc(self.doc)])

    def test_only_real_registered_paths_and_expected_t3_flags(self):
        link = self.root/"outside"
        link.symlink_to(self.home)
        for args in [("code", "--new-window", str(self.doc)), ("code", "/"),
                     ("code", "--goto", "relative:1"), ("code", str(link)),
                     ("code", "--other", str(self.doc)), ("zeditor", "--wsl", "somewhere"),
                     ("zeditor", str(self.root)+":1"), ("explorer.exe", self.unc(link)),
                     ("explorer.exe", self.unc(self.root).replace(self.distro, "another")),
                     ("explorer.exe", "--reveal", "YQBiAGMA"), ("explorer.exe", "https://example.org")]:
            with self.subTest(args=args), self.assertRaises((ValueError, OSError)):
                self.command(*args)

    def test_only_lab_server_gets_adapters_and_stale_entries_disappear(self):
        apps = {name: ("/dummy/"+name, self.distro) for name in win.NAMES}
        with patch.object(launch, "LAB", self.home), patch.object(launch.t3, "is_wsl", return_value=True), \
                patch.object(win, "discover", side_effect=[apps, {}, {}]):
            folder = self.home/"wsl-sleep"
            env = launch.server_environment()
            self.assertEqual({p.name for p in folder.iterdir()}, {"powershell.exe", *win.NAMES})
            self.assertEqual(env["PATH"].split(os.pathsep)[0], str(folder))
            self.assertNotIn(str(folder), routing.trusted_environment()["PATH"])
            launch.server_environment()
            self.assertEqual([p.name for p in folder.iterdir()], ["powershell.exe"])
            (folder/"unexpected").touch()
            with self.assertRaises(RuntimeError):
                launch.server_environment()

    def test_discovery_ignores_path_and_ssh(self):
        windows = self.home/"Windows"
        windows.mkdir()
        (windows/"explorer.exe").touch()
        for item in ("Microsoft VS Code/Code.exe", "Zed/bin/zed.exe"):
            file = self.local/"Programs"/item
            file.parent.mkdir(parents=True)
            file.touch()
        with patch.object(win, "WINDOWS", windows), patch.dict(os.environ,
                {"WSL_DISTRO_NAME":self.distro, "PATH":str(self.root)}, clear=True):
            self.assertEqual(set(win.discover()), win.NAMES)
            os.environ["SSH_CONNECTION"] = "remote"
            self.assertEqual(win.discover(), {})


if __name__ == "__main__":
    unittest.main()
