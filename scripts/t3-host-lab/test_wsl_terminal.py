"""WezTerm action with fake desktop, registration and Docker."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import controls
import projects
import routing
import wsl_terminal as term


class Terminal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home/"Test s mezerami"
        self.root.mkdir()
        self.key = "a"*64
        self.cid = "f"*64
        self.exe = self.home/"Programs/WezTerm/wezterm.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.manager = controls.Manager(b"test")
        self.addCleanup(self.manager.stacks.pool.shutdown)
        term.desktop.cache_clear()
        self.addCleanup(term.desktop.cache_clear)
        self.enterContext(patch.dict(os.environ, {"WSL_DISTRO_NAME":"Ubuntu-24.04",
                          "WSL_INTEROP":"/run/WSL/example", "WSLENV":"TEST"}, clear=True))
        self.enterContext(patch.object(term.wsl_open, "local_app_data", return_value=self.home))
        self.enterContext(patch.object(projects, "paths", return_value={self.key:self.root}))
        self.enterContext(patch.object(routing, "roots", return_value={"route":self.root}))
        self.enterContext(patch.object(routing, "registered", return_value={str(self.root):"project"}))
        self.verify = self.enterContext(patch.object(projects, "regular_container", return_value=self.cid))
        self.spawn = self.enterContext(patch.object(subprocess, "Popen"))
        self.spawn.return_value.wait.return_value = 0
        self.enterContext(patch.object(os, "isatty", return_value=True))
        self.enterContext(patch.object(os, "geteuid", return_value=1000))
        self.execute = self.enterContext(patch.object(os, "execvp"))
        # Simulate the host even inside a Boxa: redirect only the Container marker.
        self.marker = self.home/"identity.json"
        self.enterContext(patch.object(term, "Path", lambda value: self.marker
                          if value == "/etc/boxa/identity.json" else Path(value)))

    def click(self, **args):
        return self.manager.perform("/control", {"id": self.key, "action":"wezterm", **args})

    def test_only_identifiers_cross_into_wezterm(self):
        self.assertEqual(self.click(), {})
        self.verify.assert_called_once_with(self.root, wake=False)
        argv, = self.spawn.call_args.args
        self.assertEqual(argv,[self.exe, "start", "--new-tab", "--domain", "WSL:Ubuntu-24.04",
                              "--", "/usr/bin/python3", "-I", Path(term.__file__).resolve(),
                              self.key, self.cid])
        self.assertEqual(self.spawn.call_args.kwargs["env"], {"WSL_INTEROP":"/run/WSL/example"})
        term.attach(*argv[-2:])
        self.assertEqual(self.verify.call_count, 2)
        self.execute.assert_called_once_with("docker", ["docker","exec","-it","-u","node",
                                             "-w",str(self.root),self.cid,"zsh"])

    def test_wrong_project_or_container_cannot_launch(self):
        for args in ({"path":str(self.root)}, {"id":str(self.root)}, {"id":"b"*64},
                     {"command":"other"}, {"confirm":"ticket"}):
            with self.assertRaises(ValueError):
                self.click(**args)
        for field in ("registered","roots"):
            with patch.object(routing,field,return_value={}), self.assertRaises(controls.ControlError):
                self.click()
        self.verify.assert_not_called()
        self.verify.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            self.click()
        self.spawn.assert_not_called()

    def test_attach_never_falls_back(self):
        with self.assertRaises(controls.ControlError):
            term.attach(self.key,"e"*64)
        self.verify.assert_called_once_with(self.root, wake=False)
        self.verify.reset_mock()
        with patch.object(os,"isatty",return_value=False), self.assertRaises(controls.ControlError):
            term.attach(self.key,self.cid)
        self.verify.assert_not_called()
        self.execute.assert_not_called()

    def test_attach_rejects_container(self):
        self.marker.touch()
        with self.assertRaises(controls.ControlError):
            term.attach(self.key,self.cid)
        self.verify.assert_not_called()
        self.execute.assert_not_called()

    def test_unavailable_or_failed_launcher(self):
        with patch.dict(os.environ,{"SSH_CONNECTION":"remote"}), self.assertRaises(controls.ControlError):
            self.click()
        self.spawn.assert_not_called()
        term.desktop.cache_clear()
        self.spawn.return_value.wait.return_value = 1
        with self.assertRaises(controls.ControlError):
            self.click()
        self.spawn.return_value.wait.side_effect = subprocess.TimeoutExpired("wezterm", .35)
        self.assertEqual(self.click(), {})


if __name__ == "__main__":
    unittest.main()
