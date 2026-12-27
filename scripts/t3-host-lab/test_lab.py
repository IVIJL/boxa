"""Offline tests for host controls, installation and the loopback protocol."""
import contextlib
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor, wait
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import controls
import deliver
import launch
import picker
import preferences
import projects
import routing
import t3
import t3_web


class Lab(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.enterContext(patch.object(preferences,"FILE",self.home/"preferences.json"))

    def test_settings_install_and_reinstall(self):
        self.assertEqual(preferences.load(install=True)["boxaRuntimeMode"], "full-access")
        self.assertEqual(preferences.load()["claudeContextDisplayLimit"], 400000)
        self.assertFalse(preferences.load()["offerHost"])
        preferences.FILE.write_text('{"offerHost":true}')
        self.assertTrue(preferences.load(install=True)["offerHost"])
        preferences.FILE.write_text('{"showUsageLimits":false, "offerHost":false}')
        self.assertFalse(preferences.load(install=True)["showUsageLimits"])
        with patch.dict(routing.INSTANCES,{("test","codex"):"codex-test"}), \
                patch.dict(routing.LABELS,{"test":"Boxa test"}):
            config = routing.configure({}, {"test":"one"})
        project = config["projectSettingsOverrides"]["one"]
        self.assertFalse(project["providerInstances"]["claudeAgent-host"]["enabled"])
        self.assertEqual(project["defaultRuntimeMode"],"approval-required")
        for raw in ['{"hostRuntimeMode":"full-access"}','{"boxaRuntimeMode":"other"}',
                    '{"showBranch":1}','{"binaryPath":"/other"}',
                    '{"claudeContextDisplayLimit":-1}', '{"claudeContextDisplayLimit":true}']:
            preferences.FILE.write_text(raw)
            with self.assertRaises(ValueError):
                preferences.load()

    def test_wsl_inhibitor_server_only(self):
        # Exercise the actual server launch without touching the live port or a user's Lab.
        with patch.object(launch, "LAB", self.home), patch.object(launch, "PID", self.home/"pid"), \
                patch.object(t3, "is_wsl", return_value=True), patch.object(launch, "setup"), \
                patch("wsl_open.discover", return_value={}), \
                patch.object(launch, "ready", side_effect=[False, True, True]), \
                patch.object(t3, "descriptor", return_value={"serverVersion":t3.VERSION}), \
                patch.object(launch.socket, "socket"), patch.object(launch.sp, "Popen") as popen:
            popen.return_value.pid = 42
            launch.start("test-t3")
            launch.start("test-t3")
            popen.assert_called_once()
            env = popen.call_args.kwargs["env"]
        folder = self.home/"wsl-sleep"
        self.assertEqual(env["PATH"], str(folder) + ":" + routing.trusted_environment()["PATH"])
        self.assertEqual([p.name for p in folder.iterdir()], ["powershell.exe"])
        self.assertNotIn(str(folder), routing.trusted_environment()["PATH"])
        for args in (["-NoProfile", "-NonInteractive", "-Command", "Write-Output ignored"],
                     ["-File", "ignored.ps1"], []):
            result = subprocess.run(["powershell.exe", *args], env=env, cwd=self.home,
                                    input=b"", capture_output=True, timeout=4)
            self.assertEqual(result.returncode, 64)
            self.assertEqual(result.stdout, b"")

    def test_previous_server_is_never_joined_by_the_new_release(self):
        with patch.object(launch, "ready", return_value=True), patch.object(launch, "setup") as setup, \
                patch.object(t3, "descriptor", return_value={"serverVersion":"0.1.16"}), \
                patch.object(launch.sp, "Popen") as popen, \
                self.assertRaisesRegex(RuntimeError, "--stop-lab"):
            launch.start("test-t3")
        setup.assert_not_called()
        popen.assert_not_called()

    def test_data_is_copied_once_before_another_release_opens_it(self):
        data = self.home/"data"
        (data/"userdata/attachments").mkdir(parents=True)
        with patch.object(launch, "LAB", self.home), patch.object(launch, "DATA", data), \
                contextlib.redirect_stderr(io.StringIO()):
            launch.back_up_data()  # A fresh Lab has nothing to lose.
            self.assertEqual(list(self.home.glob("data-before-*")), [])
            (data/"userdata/statev2.sqlite").write_bytes(b"old")
            (data/"userdata/statev2.sqlite-wal").write_bytes(b"uncommitted")
            (data/"userdata/attachments/one").write_bytes(b"image")
            launch.back_up_data()
            copy, = self.home.glob("data-before-" + t3.VERSION + "-*")
            self.assertEqual((copy/"userdata/statev2.sqlite").read_bytes(), b"old")
            self.assertEqual((copy/"userdata/statev2.sqlite-wal").read_bytes(), b"uncommitted")
            self.assertEqual((copy/"userdata/attachments/one").read_bytes(), b"image")
            (data/"boxa-t3-version").write_text(t3.VERSION)
            launch.back_up_data()
            self.assertEqual(len(list(self.home.glob("data-before-*"))), 1)
            with patch.object(launch.sp, "run", side_effect=OSError("no space")):
                (data/"boxa-t3-version").write_text("0.1.16")
                with self.assertRaises(OSError):
                    launch.back_up_data()

    def test_sleep_command_pinned_to_t3_wsl(self):
        import wsl_keep_awake as hold
        self.assertEqual(t3.VERSION, "0.1.18", "Review the WSL inhibitor invocation on T3 upgrade")
        args = ["-NoProfile", "-NonInteractive", "-Command", hold.T3_COMMAND]
        with patch.object(hold.os, "execve") as run, patch.object(hold.os, "chdir"), \
                patch.dict(os.environ, {"WSLENV":"CUSTOM", "WSL_INTEROP":"/run/WSL/test"}):
            self.assertEqual(hold.main([*args, "extra"]), 64)
            self.assertEqual(hold.main([*args[:-1], args[-1] + " "]), 64)
            run.assert_not_called()
            hold.main(args)
            run.assert_called_once_with(hold.POWERSHELL,
                [hold.POWERSHELL, *args[:3], hold.HOLD], {"WSL_INTEROP":"/run/WSL/test"})

    def test_native_server_uses_normal_path_and_wsl_rejects_redirect(self):
        with patch.object(launch, "LAB", self.home), patch.object(t3, "is_wsl", return_value=False):
            self.assertEqual(launch.server_environment()["PATH"], routing.trusted_environment()["PATH"])
            self.assertFalse((self.home/"wsl-sleep").exists())
            (self.home/"wsl-sleep").symlink_to(self.home)
            with patch.object(t3, "is_wsl", return_value=True), self.assertRaises(RuntimeError):
                launch.server_environment()
            self.assertFalse((self.home/"powershell.exe").exists())

    def test_lab_browser_access_is_seeded_once_and_editable_in_t3(self):
        data = self.home/"data"
        config = data/"userdata/settings.json"
        key = "enableAgentBrowserAccess"
        with patch.object(launch, "LAB", self.home), patch.object(launch, "DATA", data), \
                patch.object(launch, "ATTACH", config.parent/"attachments"), \
                patch.object(launch, "wrappers"), patch.object(routing, "reload_routes"), \
                patch.object(routing, "DB", self.home/"missing"):
            launch.setup(running=False)
            fresh = json.loads(config.read_text())
            self.assertIs(fresh.get(key), False)
            self.assertNotIn(key, t3.settings("Container"))
            self.assertFalse(any(key in value for value in fresh["projectSettingsOverrides"].values()))
            for saved in (True, False, None):
                # An omitted key in an existing file can mean reset to T3's upstream default.
                settings = {"projectSettingsOverrides":{"one":{key:True}, "two":{key:False}}}
                if saved is not None:
                    settings[key] = saved
                config.write_text(json.dumps(settings))
                launch.setup(running=False)
                result = json.loads(config.read_text())
                self.assertIs(result.get(key), saved)
                self.assertIs(result["projectSettingsOverrides"]["one"][key], True)
                self.assertIs(result["projectSettingsOverrides"]["two"][key], False)

    def test_lab_prepare_seeds_only_fresh_data_without_starting_the_server(self):
        data = self.home/"data"
        config = data/"userdata/settings.json"
        with patch.object(launch, "LAB", self.home), patch.object(launch, "DATA", data), \
                patch.object(launch, "ATTACH", config.parent/"attachments"), \
                patch.object(launch, "wrappers"), patch.object(routing, "reload_routes"), \
                patch.object(routing, "DB", self.home/"missing"), \
                patch.object(launch, "private_runtime"), patch.object(launch, "start") as start:
            launch.prepare()
            self.assertIs(json.loads(config.read_text())["enableAgentBrowserAccess"], False)
            choice = '{"enableAgentBrowserAccess":true}'
            config.write_text(choice)
            launch.prepare()
            self.assertEqual(config.read_text(), choice)
            start.assert_not_called()

    def test_browser_install_and_update_keep_owner_choices(self):
        file = self.home / "desktop.json"
        probe = Mock(return_value=True)
        preferences.select_browser("windowsBrowser", "auto", probe)
        self.assertEqual(preferences.desktop()["windowsBrowser"], "chrome-app")
        self.assertFalse(preferences.desktop()["offerHost"])
        self.assertEqual(preferences.desktop()["hostComposerMode"], "approval-required")
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        file.write_text('{"hostComposerMode":"auto","windowsBrowser":"system"}')
        before = file.read_bytes()
        preferences.select_browser("windowsBrowser", "auto", probe)
        preferences.desktop(install=True)
        self.assertEqual(file.read_bytes(), before)
        probe.assert_called_once()
        preferences.select_browser("linuxBrowser", "chrome-app", probe)
        self.assertEqual(preferences.desktop()["hostComposerMode"], "auto")
        self.assertEqual(preferences.desktop()["windowsBrowser"], "system")
        self.assertEqual(preferences.desktop()["linuxBrowser"], "chrome-app")
        self.assertNotIn("linuxBrowser", preferences.load())

    def test_missing_browser_and_legacy_install(self):
        file = self.home / "desktop.json"
        preferences.select_browser("linuxBrowser", "auto", lambda:False)
        self.assertEqual(preferences.desktop()["linuxBrowser"], "system")
        with self.assertRaises(RuntimeError):
            preferences.select_browser("linuxBrowser", "chrome-app", lambda:False)
        file.unlink()
        preferences.load(install=True)
        preferences.select_browser("windowsBrowser", "auto", lambda:True)
        self.assertEqual(preferences.desktop()["windowsBrowser"], "system")

    def test_linux_app_uses_private_profile_and_redirect(self):
        preferences.select_browser("linuxBrowser", "chrome-app", lambda:True)
        url = "http://127.0.0.1:39831/#launch=" + t3_web.ticket(b"test")
        with patch.object(t3, "is_wsl", return_value=False), patch.object(launch, "LAB", self.home), \
                patch.object(t3, "redirect_dir", return_value=self.home), \
                patch.object(launch, "linux_chrome", return_value=Path("/usr/bin/chromium")), \
                patch.object(launch.sp, "Popen") as process:
            self.assertTrue(launch.open_picker(url))
            args = process.call_args.args[0]
            self.assertIn("--class=boxa-t3-lab", args)
            self.assertIn("--user-data-dir=" + str(self.home/"chromium"), args)
            link = self.home/"open-lab.html"
            self.assertIn("--app=" + link.as_uri(), args)
            self.assertIn(url, link.read_text())
            self.assertEqual(link.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("#launch", str(process.call_args))
            self.assertNotIn("--remote-debugging", str(process.call_args))
            with self.assertRaises(ValueError):
                launch.open_picker("http://example.invalid/")

    def test_private_host_and_browser_preferences(self):
        self.assertEqual(preferences.load()["hostRuntimeMode"], "approval-required")
        desktop = preferences.FILE.with_name("desktop.json")
        self.assertEqual(preferences.desktop()["windowsBrowser"], "system")
        for bad in [{"hostComposerMode":"auto-accept-edits"},{"windowsBrowser":"custom.exe"},{"linuxBrowser":"custom"}]:
            desktop.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                preferences.desktop()
        desktop.write_text(json.dumps({"hostComposerMode":"auto",
                                                 "windowsBrowser":"chrome-app"}))
        self.assertEqual(preferences.desktop()["hostComposerMode"],"auto")
        self.assertEqual(preferences.load()["hostRuntimeMode"], "approval-required")
        self.assertNotIn("hostComposerMode", preferences.load())
        config = routing.configure({}, {})
        self.assertEqual(config["defaultRuntimeMode"],"approval-required")
        url = "http://127.0.0.1:39831/#launch=" + t3_web.ticket(b"test")
        with patch.object(t3, "is_wsl", return_value=True), patch.object(t3,"open_url") as browser, \
                patch.object(launch.shutil, "which", return_value="/system/powershell.exe"), \
                patch.object(launch.sp, "run") as process:
            process.return_value.returncode = 0
            self.assertTrue(launch.open_picker(url))
            browser.assert_not_called()
            self.assertEqual(process.call_args.kwargs["input"],url.encode("ascii"))
            self.assertNotIn(url, str(process.call_args.args[0]))
            with self.assertRaises(ValueError):
                launch.open_picker("http://example.invalid/#launch=wrong")
            desktop.write_text("{}")
            launch.open_picker(url)
            browser.assert_called_once_with(url,lab=True)

    def test_custom_labels_survive_restart_without_enabling_host_fallback(self):
        settings = {"providerInstances":{"codex":{"displayName":"Mine","accentColor":"#abcdef"}},
                    "fallbackModelSelection":{"instanceId":"codex-host"}}
        config = routing.configure(settings, {})
        item = config["providerInstances"]["codex"]
        self.assertEqual((item["displayName"],item["accentColor"]),("Mine","#abcdef"))
        self.assertIsNone(config["fallbackModelSelection"])

    def test_private_protected_checkouts(self):
        checkout = self.home/"custom"/"source"
        preferences.FILE.write_text(json.dumps({"protectedCheckouts":[str(checkout)]}))
        for path in (checkout,checkout/"lib",checkout.parent):
            self.assertTrue(routing.protected(path))
        self.assertFalse(routing.protected(self.home/"separate"))
        for bad in (["relative"], ["/data/../control"], [123]):
            preferences.FILE.write_text(json.dumps({"protectedCheckouts":bad}))
            with self.assertRaises(ValueError):
                preferences.load()

    def test_migration_disables_obsolete_overrides_and_saves_global_fallback(self):
        data = self.home/"data"
        attachment = data/"userdata/attachments"
        attachment.mkdir(parents=True)
        config = attachment.parent/"settings.json"
        previous = {"instanceId":"codex-host","model":"test"}
        config.write_text(json.dumps({"providerInstances":{"codex":{"enabled":True}},
            "projectSettingsOverrides":{"old":{"providerInstances":{"codex-b":{"enabled":True}}}},
            "fallbackModelSelection":previous}))
        with patch.object(launch,"LAB",self.home), patch.object(launch,"DATA",data), \
                patch.object(launch,"ATTACH",attachment), patch.object(launch,"wrappers"), \
                patch.object(routing,"DB",self.home/"missing"):
            launch.setup(running=False)
            launch.setup(running=False)
        settings=json.loads(config.read_text())
        self.assertIsNone(settings["fallbackModelSelection"])
        self.assertFalse(settings["providerInstances"]["codex"]["enabled"])
        self.assertFalse(settings["projectSettingsOverrides"]["old"]["providerInstances"]["codex-b"]["enabled"])
        self.assertEqual(json.loads((self.home/"previous-fallback.json").read_text()),previous)

    def test_failed_history_recovery_leaves_picker_available(self):
        journal = self.home/"pending-import.json"
        journal.touch()
        with patch.object(launch,"LAB",self.home), patch.object(t3,"lock",return_value=contextlib.nullcontext()), \
                patch.object(routing,"node",return_value="node"), \
                patch.object(launch.sp,"run",side_effect=subprocess.TimeoutExpired("node",120)), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            launch.recover_history()
        self.assertIn("history recovery failed",log.getvalue())
        self.assertTrue(journal.exists())

    def test_protected_paths_block_open_start_restart_and_agent(self):
        root = self.home/"project"
        root.mkdir()
        key = "a"*64
        manager = controls.Manager(b"test")
        self.addCleanup(manager.stacks.pool.shutdown)
        with patch.object(projects,"paths",return_value={key:root}), \
                patch.object(controls,"inventory",return_value=({root:("name","cid")},1)), \
                patch.object(controls,"stop_box") as stop, patch.object(t3,"inspect_container") as inspect:
            for name in ("ROOT","CACHE","STATE"):
                with patch.object(t3,name,root/"protected"):
                    for action in ("start","restart","up"):
                        with self.assertRaises(controls.ControlError):
                            manager.perform("/control", {"id":key,"action":action})
                    with self.assertRaises(controls.ControlError):
                        manager.perform("/open",{"id":key})
                    with self.assertRaises(controls.ControlError):
                        projects.regular_container(root)
            stop.assert_not_called()
            inspect.assert_not_called()

    def test_embedded_terminal_matches_boxa_attach_only_for_interactive_tabs(self):
        cwd = self.home/"project subdir"
        with patch.object(launch, "ROOTS", {"test":self.home}), \
                patch.object(Path, "cwd", return_value=cwd), \
                patch.object(launch, "container", return_value="verified") as container, \
                patch.dict(os.environ, {"TERM":"xterm-256color"}, clear=True), \
                patch.object(os, "execvp") as execute:
            for tty, args, expected in [(True, [], "zsh"), (False, [], "/bin/bash"),
                                        (True, ["-c", "true"], "/bin/bash"),
                                        (False, ["-lc", "pwd"], "/bin/bash")]:
                with self.subTest(tty=tty, args=args), patch.object(os, "isatty", return_value=tty):
                    launch.agent("auto", "terminal", args)
                    container.assert_called_with(self.home)
                    execute.assert_called_once_with("docker", [
                        "docker", "exec", "-i", "-u", "node", "-w", str(cwd),
                        *(["-t"] if tty else []), "-e", "TERM", "verified", expected, *args])
                    execute.reset_mock()
            with patch.object(launch, "container", side_effect=RuntimeError("stopped")), \
                    self.assertRaises(RuntimeError):
                launch.agent("auto", "terminal", [])
            execute.assert_not_called()

    def test_agent_cannot_fall_back_to_host(self):
        with patch.object(launch,"ROOTS",{"test":self.home}), \
                patch.dict(routing.INSTANCES,{("test","claude"):"claudeAgent-test"}), \
                patch.object(Path,"cwd",return_value=self.home), \
                patch.object(launch,"container",side_effect=RuntimeError("stopped")), \
                patch.object(os,"execv") as native, patch.object(os,"execvp") as docker:
            with self.assertRaises(RuntimeError):
                launch.agent("test","claude",[])
            with self.assertRaises(ValueError):
                launch.agent("unknown","claude",[])
            native.assert_not_called()
            docker.assert_not_called()

    def test_linux_launch_ticket_is_private(self):
        url = "http://127.0.0.1:39831/#launch=test-ticket"
        with patch.object(t3,"STATE",self.home), patch.object(Path,"home",return_value=self.home), \
                patch.object(t3.shutil,"which",return_value=True), \
                patch.object(t3,"is_wsl",return_value=False), patch.object(t3.sp,"run") as process:
            process.return_value.returncode = 0
            self.assertTrue(t3.open_url(url))
            file = self.home/"open-web.html"
            self.assertEqual(process.call_args.args[0],["xdg-open",file.as_uri()])
            self.assertEqual(file.stat().st_mode & 0o777,0o600)
            self.assertIn(url,file.read_text())
            (self.home/"snap").mkdir()
            self.assertTrue(launch.open_picker(url))
            private = self.home/"Boxa Links/open-lab.html"
            self.assertEqual(private.stat().st_mode & 0o777,0o600)
            self.assertEqual(process.call_args.args[0],["xdg-open",private.as_uri()])
            private.write_text("unmanaged")
            with self.assertRaises(RuntimeError):
                launch.open_picker(url)
            self.assertEqual(private.read_text(),"unmanaged")

    def test_stop_removes_only_managed_lab_redirects(self):
        folder = self.home/"Boxa Links"
        lab = self.home/"lab"
        lab.mkdir()
        (lab/"open-picker.html").write_text("unmanaged")
        url = "http://127.0.0.1:39831/#launch=" + t3_web.ticket(b"test")
        with patch.object(launch,"PID",lab/"host.pid"), patch.object(launch,"LAB",lab), \
                patch.object(t3,"STATE",self.home), patch.object(t3,"redirect_dir",return_value=folder):
            for dest in (folder,self.home):
                t3.private_redirect(url,dest/"open-lab.html")
            other = self.home/"open-web.html"
            t3.private_redirect(url,other)
            launch.stop()
            self.assertFalse((folder/"open-lab.html").exists())
            self.assertFalse((self.home/"open-lab.html").exists())
            self.assertTrue(other.is_file())
            self.assertEqual((lab/"open-picker.html").read_text(),"unmanaged")
            (folder/"open-lab.html").symlink_to(other)
            (self.home/"open-lab.html").write_text("user file")
            launch.stop()
            self.assertTrue((folder/"open-lab.html").is_symlink())
            self.assertEqual((self.home/"open-lab.html").read_text(),"user file")
            self.assertTrue(other.is_file())
            (folder/"open-lab.html").unlink()
            (folder/"open-lab.html").symlink_to("open-lab.html")
            launch.stop()
            self.assertTrue((folder/"open-lab.html").is_symlink())

    def test_git_host_defaults(self):
        with patch.dict(os.environ, {"PATH":".::/tmp","GIT_CONFIG_COUNT":"9"}):
            env = routing.trusted_environment()
        self.assertNotIn(".",env["PATH"].split(os.pathsep))
        self.assertNotIn("",env["PATH"].split(os.pathsep))
        for key,expected in [("core.hooksPath","/dev/null"),("core.fsmonitor","false")]:
            value = subprocess.check_output(["git","config","--get",key],text=True,
                                            cwd=self.home,env=env)
            self.assertEqual(value.strip(),expected)

    def test_watch_retries_after_replacement(self):
        state = {}
        source = self.home/"file.txt"
        source.write_text("test")
        with patch.object(routing,"LAB",self.home), \
             patch.object(projects,"regular_container",side_effect=["old","new","new"]), \
             patch.object(routing,"transfer",side_effect=[None,OSError(),None]) as send:
            def publish():
                routing.publish_copy("k",self.home,{source.name:source},{source.name},state)
            publish()
            routing.signal_sync("k")
            publish()
            self.assertIsNone(state["k"][2])
            with patch.object(routing.time,"monotonic",return_value=1e12):
                publish()
            self.assertEqual(send.call_args.args[0],"new")
            self.assertEqual(send.call_args.args[3],[(source,4)])

    def test_delivery_refuses_wrong_owner_and_unmanaged_files(self):
        target = self.home/".local/state/boxa/t3-host-lab/data/userdata/attachments"
        target.mkdir(parents=True)
        marker = target/".boxa-attachment-owner"
        marker.write_text("other")
        read = Path.read_text
        def fake(path):
            return '{"projectKey":"one"}' if path==Path("/etc/boxa/identity.json") else read(path)
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        with patch.object(Path,"home",return_value=self.home), patch.object(Path,"read_text",fake), \
             patch.object(sys,"stdin",Mock(buffer=io.BytesIO(b'{"file.txt":0}\n'))):
            with self.assertRaises(ValueError):
                deliver.deliver(target,"one")
            marker.write_text("one")
            (target/"file.txt").write_text("keep")
            with self.assertRaises(ValueError):
                deliver.deliver(target,"one")
            self.assertEqual((target/"file.txt").read_text(),"keep")
            marker.unlink()
            marker.symlink_to(target/"file.txt")
            with self.assertRaises(ValueError):
                deliver.deliver(target,"one")

    def test_full_local_browser_session_only(self):
        (self.home/"userdata").mkdir(exist_ok=True)
        (self.home/"userdata/environment-id").write_text("expected")
        self.enterContext(patch.object(picker,"DATA",self.home))
        get=self.enterContext(patch.object(http.client,"HTTPConnection"))
        client=get.return_value
        cookie="t3_session_39830_123456abcdef=test.only"
        state={"authenticated":True, "sessionMethod":"browser-session-cookie",
               "auth":{"policy":"loopback-browser","sessionCookieName":cookie.split("=")[0]},
               "permissions":sorted(picker.OWNER)}
        for invalid in [None,["unrelated=x"],[cookie,cookie],[cookie+"; "+cookie],[cookie+"\r\nX-Test: bad"]]:
            self.assertFalse(picker.browser_owner(invalid))
        get.assert_not_called()
        def verify(identity="expected", **kwargs):
            desc=Mock(status=200,will_close=False)
            desc.read.return_value=json.dumps({"environmentId":identity})
            reply=Mock(status=200)
            reply.read.return_value=json.dumps({**state,**kwargs})
            client.getresponse.side_effect=[desc,reply]
            return picker.browser_owner(["other=hidden; "+cookie])
        self.assertFalse(verify("wrong"))
        self.assertEqual(client.request.call_count,1)
        self.assertFalse(verify(authenticated=False))
        self.assertFalse(verify(sessionMethod="bearer-access-token"))
        self.assertFalse(verify(auth={**state["auth"],"policy":"remote-reachable"}))
        self.assertFalse(verify(permissions=["orchestration:read"]))
        self.assertTrue(verify())
        get.assert_called_with("127.0.0.1",39830,timeout=3)
        client.request.assert_called_with("GET","/api/auth/session",headers={"Cookie":cookie})

    def test_picker_http(self):
        with ThreadingHTTPServer(("127.0.0.1",0),picker.Handler) as server:
            control=server.control=t3_web.Control(b"test")
            control.sessions="test-session"
            control.boxes=Mock()
            control.boxes.perform.return_value={}
            thread=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True)
            thread.start()
            def post(path="/open",**headers):
                fields={"Origin":picker.ORIGIN,"Content-Type":"application/json","X-Boxa":"test-session"}
                with contextlib.closing(http.client.HTTPConnection(*server.server_address,timeout=4)) as conn:
                    conn.request("POST",path,body=b"{}",headers={**fields,**headers})
                    resp=conn.getresponse()
                    resp.read()
                    return resp.status
            try:
                self.assertEqual(post(Origin="null"),403)
                self.assertEqual(post(Host="other.invalid"),403)
                self.assertEqual(post(**{"X-Boxa":"different"}),401)
                self.assertEqual(post("/worktrees",**{"X-Boxa":"other"}),401)
                self.assertEqual(post("/worktrees",Origin="null"),403)
                self.assertEqual(post(**{"Content-Length":"2000"}),400)
                control.boxes.perform.assert_not_called()
                with patch.object(picker,"browser_owner",return_value=True) as owner:
                    self.assertEqual(post(Origin="null",**{"X-Boxa":"t3-browser"}),403)
                    self.assertEqual(post(**{"X-Boxa":""}),401)
                    owner.assert_not_called()
                    self.assertEqual(post(**{"X-Boxa":"stale","Cookie":"test"}),200)
                    owner.assert_called_once_with(["test"])
                    control.boxes.perform.assert_called_once()
                with control.start,control.start:
                    self.assertEqual(post("/projects"),409)
                    self.assertEqual(post("/worktrees"),409)
                    self.assertEqual(post(),200)
                with control.maintenance:
                    self.assertEqual(post(),409)
                    self.assertEqual(post("/worktrees"),200)
                entered,release = threading.Event(),threading.Event()
                def slow(*args):
                    entered.set()
                    release.wait(2)
                    return {"ready": True}
                with patch.object(picker.wake,"prepare",side_effect=slow), ThreadPoolExecutor(2) as pool:
                    first = pool.submit(post,"/wake")
                    self.assertTrue(entered.wait(1))
                    second = pool.submit(post,"/wake")
                    try:
                        self.assertFalse(wait([second], timeout=.10).done)
                    finally:
                        release.set()
                    self.assertEqual((first.result(),second.result()),(200,200))
            finally:
                server.shutdown()
                thread.join()


if __name__=="__main__":
    unittest.main()
