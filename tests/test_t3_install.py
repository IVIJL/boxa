"""Installer tests use isolated XDG paths and never launch a real browser."""

import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import t3_install as installer


class TestInstall(unittest.TestCase):
    def test_check_web_never_downloads(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(installer.t3,"CACHE",Path(tmp)), \
                patch.object(installer.t3,"active_release",return_value=(installer.t3.VERSION,installer.t3.SHA256)), \
                patch.object(installer.t3,"runtime") as runtime, patch.object(installer.t3_web,"prepare_client") as prepare:
            with self.assertRaises(RuntimeError):
                installer.check_web()
            root = Path(tmp)/installer.t3.VERSION
            root.mkdir()
            (root/"t3").touch(mode=0o755)
            installer.check_web()
            prepare.assert_called_once()
            runtime.assert_not_called()

    def test_uninstall_partial_shutdown_keeps_state_and_attempts_both_shortcuts(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)), \
                patch.object(installer.t3,"STATE",Path(tmp)/"web"), patch.object(installer.t3,"CACHE",Path(tmp)/"cache"), \
                patch.object(installer.t3,"is_wsl",return_value=False), patch.object(installer,"launcher",return_value="/bin/boxa"), \
                patch.object(installer,"linux") as shortcuts, patch.object(installer,"clean_web") as clean, \
                patch.object(sp,"run",side_effect=[sp.TimeoutExpired("lab",25),None]) as run:
            lab=Path(tmp)/".local/state/boxa/t3-host-lab"
            lab.mkdir(parents=True)
            (lab/"host.pid").touch()
            installer.t3.STATE.mkdir()
            (installer.t3.STATE/"web.key").touch()
            self.assertFalse(installer.uninstall())
            self.assertEqual([x.args[0][-1] for x in run.call_args_list],["--stop-lab","--stop-web"])
            self.assertEqual([x.kwargs for x in shortcuts.call_args_list],
                             [{"lab":False,"remove":True},{"lab":True,"remove":True}])
            clean.assert_not_called()

    def test_uninstall_preserves_private_data_unmanaged_and_linked_paths(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)), \
                patch.object(installer.t3,"STATE",Path(tmp)/"web"), patch.object(installer.t3,"CACHE",Path(tmp)/"cache"), \
                patch.object(installer.t3,"is_wsl",return_value=False), patch.object(installer,"launcher",return_value="/bin/boxa"), \
                patch.dict(os.environ, {"XDG_DATA_HOME":tmp}):
            lab=Path(tmp)/".local/state/boxa/t3-host-lab"
            lab.mkdir(parents=True)
            (lab/"preferences.json").write_text("{}")
            state=installer.t3.STATE
            state.mkdir()
            (state/"web-installed").write_text("Boxa T3 web\n")
            (state/"boxa-user.json").write_text("{}")
            (state/"boxa-test.json").write_text(json.dumps({"cid":"a"*64,"port":2345}))
            (state/"web.key").symlink_to(Path(tmp)/"missing")
            root=installer.t3.CACHE/installer.t3.VERSION
            (root/"client").mkdir(parents=True)
            (root/"client/index.html").touch()
            (root/"t3").touch()
            (root.parent/("1.2.3-"+"a"*64)).symlink_to(lab)
            previous=root.parent/"0.1.16"
            (previous/"client").mkdir(parents=True)
            (previous/"client/index.html").touch()
            (previous/"t3").touch()
            installer.linux("/bin/boxa")
            installer.linux("/bin/boxa",lab=True)
            self.assertTrue(installer.uninstall())
            self.assertFalse(list((Path(tmp)/"applications").glob("*.desktop")))
            self.assertTrue(root.exists(), "A Container may still mount the release until removed")
            installer.clean_cache()
            self.assertFalse(root.exists())
            self.assertFalse(previous.exists(), "The release pinned before an update")
            self.assertFalse((state/"boxa-test.json").exists())
            self.assertFalse((state/"web-installed").exists())
            self.assertTrue((state/"boxa-user.json").exists())
            self.assertTrue((state/"web.key").is_symlink())
            self.assertTrue((lab/"preferences.json").exists())

    def test_cache_cleanup_requires_shutdown_and_confirmed_removal(self):
        # Exercise only the two T3 blocks with shell stubs. Never invoke uninstall.
        build = (installer.t3.ROOT/"build.sh").read_text()
        start = build.index("    t3_stopped=false")
        end = build.index('    if [ -x "$SCRIPT_PARENT/scripts/dns-install.sh"', start)
        remove = build.index("    remove_all_boxa_containers\n",end)
        finish = build.index("    remove_all_boxa_volumes\n",remove)
        stubs = """
SCRIPT_PARENT="$1"
BOXA_CONTAINER_PATTERN='^boxa-'
host_python() { echo "$3"; return "$shutdown_status"; }
host_python::resolve() { :; }
remove_all_boxa_containers() { echo removed; }
docker() { echo "$remaining_names"; return "$docker_status"; }
"""
        for stop, docker, names, expected in [
            (0,0,"other",True), (1,0,"",False), (0,1,"",False), (0,0,"boxa-app",False),
        ]:
            with self.subTest(stop=stop, docker=docker, names=names):
                result = sp.run(["bash","-eu","-c",stubs+build[start:end]+build[remove:finish],
                                 "fixture",installer.t3.ROOT], capture_output=True, check=True, text=True,
                                env={"PATH":"/usr/bin:/bin", "shutdown_status":str(stop),
                                     "docker_status":str(docker),"remaining_names":names})
                self.assertEqual(result.stdout.splitlines(),
                                 ["--uninstall","removed"]+(["--clean-cache"] if expected else []))

    def test_xdg_install_repeat_and_preserve_unmanaged(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_DATA_HOME": tmp}):
            command = Path("/opt/Boxa folder/bin/boxa")
            installer.linux(command)
            entry = Path(tmp) / "applications/boxa-t3.desktop"
            self.assertIn('Exec="/opt/Boxa folder/bin/boxa" t3 --web', entry.read_text())
            self.assertNotIn("#launch", entry.read_text())
            if shutil.which("desktop-file-validate"):
                sp.run(["desktop-file-validate", entry], check=True)
            stamp = entry.stat().st_mtime_ns
            installer.linux(command)
            self.assertEqual(stamp, entry.stat().st_mtime_ns)
            entry.write_text("custom")
            with self.assertRaises(RuntimeError):
                installer.linux(command)
            self.assertEqual(entry.read_text(), "custom")
            entry.unlink()
            entry.symlink_to(Path(tmp) / "other")
            with self.assertRaises(RuntimeError):
                installer.linux(command)
            self.assertTrue(entry.is_symlink())

    def test_linux_exec_is_one_argument(self):
        with self.assertRaises(ValueError):
            installer.desktop_exec("/a\nExec=b")
        self.assertEqual(installer.desktop_exec('/bin/100%'), '"/bin/100%%" t3 --web')
        self.assertEqual(installer.desktop_exec('/a$b'), r'"/a\\$b" t3 --web')

    def test_distribution_as_data_not_as_powershell(self):
        distro = "Boxa workstation $env:USERNAME"
        with patch.dict(os.environ, {"WSL_DISTRO_NAME": distro}), \
                patch.object(shutil, "which", return_value="powershell.exe"), \
                patch.object(sp, "run", return_value=sp.CompletedProcess([], 0, stdout=b"")) as run:
            installer.windows(Path("/usr/local/bin/boxa"))
            command = run.call_args.args[0]
            args = json.loads(run.call_args.kwargs["input"])["arguments"]
            self.assertNotIn(distro, command[-1])
            self.assertIn('--distribution "' + distro + '" --user ', args)
            self.assertTrue(args.endswith("--exec /usr/local/bin/boxa t3 --web"))
            self.assertNotIn("#launch", args)

    def test_missing_interop(self):
        with patch.dict(os.environ, {"WSL_DISTRO_NAME": "Ubuntu"}), \
                patch.object(shutil, "which", return_value=None), self.assertRaises(RuntimeError):
            installer.windows(Path("/usr/local/bin/boxa"))

    def test_lab_has_distinct_entry_points(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_DATA_HOME": tmp}):
            installer.linux(Path("/bin/boxa"), lab=True)
            entry = Path(tmp) / "applications/boxa-t3-lab.desktop"
            self.assertIn('Exec="/bin/boxa" t3 --lab', entry.read_text())
            self.assertFalse((entry.parent / "boxa-t3.desktop").exists())
            self.assertIn("icon-192x192.png", entry.read_text())
            self.assertIn("StartupWMClass=boxa-t3-lab", entry.read_text())

    def test_lab_windows_data(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"WSL_DISTRO_NAME": "Lab"}), \
                patch.object(shutil, "which", return_value="powershell.exe"), \
                patch.object(installer, "lab_dir", return_value=Path(tmp)), \
                patch.object(sp, "run", return_value=sp.CompletedProcess([],0,stdout=b"")) as run:
            client = Path(tmp) / ("runtime-" + installer.t3.VERSION) / "client"
            client.mkdir(parents=True)
            for name in ("favicon-16x16", "favicon-32x32", "icon-192x192"):
                (client / (name + ".png")).write_bytes(b"\x89PNG\r\n\x1a\n" + name.encode())
            for mode in ("chrome-app", "system"):
                (Path(tmp) / "desktop.json").write_text(json.dumps({"windowsBrowser":mode}))
                installer.windows(Path("/bin/boxa"), lab=True)
                data = json.loads(run.call_args.kwargs["input"])
                self.assertTrue(data["lab"])
                self.assertEqual(data["chrome"], mode == "chrome-app")
                self.assertTrue(data["icon"].startswith("AAABAAMA"))
                self.assertNotIn(data["icon"], run.call_args.args[0][-1])
                self.assertTrue(data["arguments"].endswith("--exec /bin/boxa t3 --lab"))

    def test_lab_linux_desktop(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_DATA_HOME":tmp}):
            home = Path(tmp)
            desktop = home / "My Desktop"
            desktop.mkdir()
            command = Path("/opt/Boxa folder/bin/boxa")
            with patch.object(installer, "desktop_directory", return_value=desktop):
                installer.linux(command, lab=True, desktop=True)
                entry = desktop / "boxa-t3-lab.desktop"
                self.assertEqual(entry.read_bytes(), (home / "applications" / entry.name).read_bytes())
                self.assertTrue(os.access(entry, os.X_OK))
                if shutil.which("desktop-file-validate"):
                    sp.run(["desktop-file-validate", entry], check=True)
                before = entry.stat().st_mtime_ns
                installer.linux(command, lab=True, desktop=True)
                self.assertEqual(before, entry.stat().st_mtime_ns)
                installer.linux(command, lab=True, remove=True)
                self.assertFalse(entry.exists())
                entry.write_text("custom")
                installer.linux(command, lab=True, remove=True)
                self.assertEqual(entry.read_text(), "custom")
                with self.assertRaises(RuntimeError):
                    installer.linux(command, lab=True, desktop=True)

    def test_lab_no_shortcut_repair_does_not_set_browser(self):
        with patch.object(os, "geteuid", return_value=1000), patch.object(shutil, "which", return_value="/bin"), \
                patch.object(sp, "run") as prepare, patch.object(installer, "launcher") as launcher, \
                patch.object(installer.t3, "is_wsl", return_value=False), patch.object(installer, "linux") as linux:
            installer.install(["--lab","--no-shortcut"])
            self.assertEqual(prepare.call_args.args[0][-1],"--prepare")
            launcher.assert_not_called()
            for flags,mode in [([], "auto"), (["--browser","system"], "system")]:
                installer.install(["--lab","--desktop", *flags])
                self.assertEqual(prepare.call_args.args[0][-3:],["--prepare","--browser",mode])
                self.assertEqual(linux.call_args.kwargs, {"lab":True,"desktop":True})

    def test_desktop_browser_selection(self):
        for wsl, binary in ((True, "powershell.exe"), (True, "wslview"),
                            (False, "xdg-open"), (False, "gio")):
            with tempfile.TemporaryDirectory() as tmp, patch.object(installer.t3,"redirect_dir",return_value=Path(tmp)), \
                    self.subTest(binary=binary), patch.object(installer.t3, "is_wsl", return_value=wsl), \
                    patch.object(shutil, "which", side_effect=lambda exe, name=binary: exe == name), \
                    patch.object(sp, "run", return_value=sp.CompletedProcess([], 0)) as run:
                self.assertTrue(installer.t3.open_url("http://127.0.0.1:39730/#launch=example"))
                self.assertEqual(run.call_args.args[0][0], binary)

    def test_native_folder_fallback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(installer.t3, "is_wsl", return_value=False):
            home = Path(tmp)
            (home / "projects/demo").mkdir(parents=True)
            self.assertEqual(installer.t3.project_choices(home, home / "registry"), [home / "projects/demo"])
            (home / "Projekty/test").mkdir(parents=True)
            self.assertEqual(installer.t3.project_choices(home, home / "registry"), [home / "Projekty/test"])

    def test_modes_prepare_client_before_installing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(installer.t3, "STATE", Path(tmp)), \
                patch.object(installer.t3, "runtime", return_value=Path(tmp)), \
                patch.object(installer.t3, "active_release", return_value=("1.0.0", "sha")), \
                patch.object(installer.t3_web, "prepare_client") as prepare, \
                patch.object(installer, "launcher", return_value=Path("/bin/boxa")), \
                patch.object(installer.t3, "is_wsl", side_effect=[True, False]), \
                patch.object(installer, "windows") as windows, patch.object(installer, "linux") as linux, \
                patch.object(os, "geteuid", return_value=1000), patch.object(shutil, "which", return_value="/bin"):
            binary = Path(tmp) / "t3"
            binary.touch(mode=0o755)
            installer.install(["--no-shortcut"])
            windows.assert_not_called()
            linux.assert_not_called()
            installer.install([])
            installer.install([])
            windows.assert_called_once()
            linux.assert_called_once()
            self.assertEqual(prepare.call_count, 3)


if __name__ == "__main__":
    unittest.main()
