"""Offline lifecycle tests. Never call Docker or the user's T3 server."""
import contextlib
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch, call, ANY

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))
import controls
import wake
import projects
import stacks
import stopping
import t3


class Controls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.a, self.b = home / "my app", home / "second"
        self.a.mkdir()
        (self.b / "docker").mkdir(parents=True)
        (self.a / "docker-compose.yml").touch()
        (self.b / "docker/compose.yml").touch()
        self.id = "a"*64
        self.catalog = {self.id:self.a, "b"*64:self.b}
        self.live = {self.a:("boxa-my-app","first","t1"), self.b:("boxa-second","second","t2")}
        self.busy = set()
        self.m = controls.Manager(b"control")
        self.addCleanup(self.m.stacks.pool.shutdown)
        self.enterContext(patch.object(stacks, "CONFIG", home / "compose-auto.json"))
        self.enterContext(patch.object(projects, "paths", return_value=self.catalog))
        self.enterContext(patch.object(controls, "inventory", side_effect=lambda:(self.live,len(self.live))))
        self.real_targets = controls.targets
        self.enterContext(patch.object(controls, "targets", side_effect=lambda:(self.live,len(self.live))))
        self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
        self.shared = self.enterContext(patch.object(stopping, "shared", return_value=True))
        self.enterContext(patch.object(controls, "active_projects", side_effect=lambda:self.busy))
        self.run = self.enterContext(patch.object(sp, "run"))
        self.run.return_value.stdout = ""
        self.run.return_value.returncode = 0

    def action(self, action, **kwargs):
        return self.m.perform("/control", {"action":action,**kwargs})

    def test_worktrees_only_accepts_catalog_id_and_checks_running_box(self):
        body = {"id": self.id}
        with patch.object(controls, "current", return_value="verified") as check, \
                patch.object(t3, "output", return_value='{"items": [], "more": 0}') as read:
            for bad in [{}, {"id": str(self.a)}, {"id":"f"*64},
                        {**body,"path":"/tmp"}, {**body,"action":"remove"}]:
                with self.assertRaises(ValueError):
                    self.m.perform("/worktrees", bad)
            with patch.object(projects.r, "protected", return_value=True):
                with self.assertRaises(controls.ControlError):
                    self.m.perform("/worktrees", body)
            check.assert_not_called()
            self.assertEqual(self.m.perform("/worktrees", body)["items"], [])
            check.assert_called_once_with(self.a, self.live[self.a])
            self.assertEqual(read.call_args.args[:7], ("docker","exec","-u","node","-w",self.a,"verified"))
            self.live.clear()
            with self.assertRaises(controls.ControlError):
                self.m.perform("/worktrees", body)
            read.assert_called_once()
            self.run.assert_not_called()

    def test_auto_only_on_cold_start(self):
        self.m.perform("/auto", {"id":self.id, "enabled":True})
        self.assertEqual(stacks.preferences(),{str(self.a):"docker-compose.yml"})
        self.run.assert_not_called()
        self.m.stacks.auto(self.b,"other")
        self.run.assert_not_called()
        self.m.stacks.auto(self.a,"first")
        self.m.stacks.tasks[self.a][1].result()
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0],["docker","exec","-u","node","-w",
                         str(self.a),"first","docker","compose","up","-d"])
        self.assertFalse(self.run.call_args.kwargs.get("shell"))
        self.m.perform("/auto", {"id":self.id, "enabled":False})
        self.assertEqual(stacks.preferences(),{})

    def test_reopening_stopped_project_invalidates_both_providers_even_with_same_id(self):
        route = projects.r.route_key(self.a)
        pair = ["codex-"+route, "claudeAgent-"+route]
        cache = dict.fromkeys([*pair,"codex-other","codex-host"],"previous")
        with patch.dict(projects.r.ROOTS,{route:self.a},clear=True), \
                patch.object(wake,"_checked",cache), patch.object(wake,"_needs_refresh",set()), \
                patch.object(self.m.stacks,"auto") as auto:
            with patch.object(projects, "open_project") as launch:
                self.m.perform("/open", {"id":self.id})
                on_start = launch.call_args.kwargs["on_start"]
            on_start(self.a,"same-id")
            auto.assert_called_once_with(self.a,"same-id")
            self.assertEqual(set(cache), {"codex-other","codex-host"})
            self.assertEqual(wake._needs_refresh, set(pair))
            on_start(self.b,"new-id")
            self.assertEqual(wake._needs_refresh, set(pair), "first registration already probes both")

    def test_start_and_open_share_autostart_but_only_open_selects_a_thread(self):
        with patch.object(projects, "open_project") as launch:
            self.m.perform("/open", {"id": self.id})
            self.action("start", id=self.id)
            self.assertEqual(launch.call_args_list, [
                call(self.id, on_start=self.m.open_started),
                call(self.id, manage_only=True, on_start=self.m.stacks.auto)])

    def test_compose_file_change_does_not_run_another_stack(self):
        stacks.save(self.a,True)
        (self.a / "compose.yaml").touch()
        self.m.stacks.auto(self.a,"cid")
        self.run.assert_not_called()
        (self.a / "docker-compose.yml").unlink()
        (self.a / "compose.yaml").unlink()
        (self.a / "compose.yaml").symlink_to(self.b / "docker/compose.yml")
        with self.assertRaises(controls.ControlError):
            stacks.save(self.a,True)

    def test_manual_nested_stack(self):
        with patch.object(controls,"current",return_value="second"):
            self.action("up",id="b"*64)
            self.m.stacks.tasks[self.b][1].result()
            args=self.run.call_args.args[0]
            self.assertEqual(args[-6:],["docker","compose","-f","docker/compose.yml","up","-d"])
            ticket=self.action("stackStop",id="b"*64)
            self.assertEqual(self.run.call_count,1)
            self.action("stackStop",id="b"*64,confirm=ticket["confirm"])
            self.assertEqual(self.run.call_args.args[0],args[:-2]+["stop"])
        self.run.return_value.stdout="running\t"+str(self.b / "docker/compose.yml")+"\tFalse\n"
        self.assertEqual(stacks.observe("second",self.b,"docker/compose.yml"),"on")
        self.run.return_value.stdout+="exited\t"+str(self.b / "docker/compose.yml")+"\tFalse\n"
        self.assertEqual(stacks.observe("second",self.b,"docker/compose.yml"),"partial")

    def test_bulk_requires_same_set_and_activity(self):
        self.live[self.a.parent]=("boxa-unknown","x","t3")
        with patch.object(controls,"stop_box",return_value=stopping.STOPPED) as stop:
            preview=self.action("stopAll")
            self.assertEqual(preview["unmanaged"],1)
            self.assertEqual(len(preview["items"]),2)
            self.assertEqual(preview["items"][0],{"name":"my app","path":str(self.a),"container":"first",
                             "started":"t1","working":False})
            stop.assert_not_called()
            # Another Container, and a new start of the same one.
            for changed in [("boxa-my-app","replacement","t1"),("boxa-my-app","first","t9")]:
                self.live[self.a]=changed
                with self.assertRaises(controls.ControlError):
                    self.action("stopAll",confirm=preview["confirm"])
                preview=self.action("stopAll")
            preview=self.action("stopAll")
            self.busy.add(self.b)
            with self.assertRaises(controls.ControlError):
                self.action("stopAll",confirm=preview["confirm"])
            stop.assert_not_called()
            preview=self.action("stopAll")
            self.assertTrue(any(x["working"] for x in preview["items"]))
            self.assertEqual(self.action("stopAll",confirm=preview["confirm"]),{"stopped":2})
            # They run at the same time, so the order is open.
            self.assertCountEqual(stop.call_args_list,[call(p,self.live[p],ANY) for p in (self.a,self.b)])
            self.shared.assert_called_once_with()
            with self.assertRaises(controls.ControlError):
                self.action("stopAll",confirm=preview["confirm"])

    def test_stop_all_leaves_a_project_whose_activity_changed_after_the_confirmation(self):
        preview=self.action("stopAll")
        def stop(root, expected, gate):
            return stopping.STOPPED
        states=iter([set(),set(),set(),{self.b}])   # two for the snapshot, one for each admission
        with patch.object(controls,"stop_box",side_effect=stop) as stopped, \
                patch.object(controls,"active_projects",side_effect=lambda:next(states)):
            with self.assertRaisesRegex(controls.ControlError,"Vynecháno.*second"):
                self.action("stopAll",confirm=preview["confirm"])
        stopped.assert_called_once_with(self.a,self.live[self.a],ANY)

    def test_a_change_of_activity_while_a_stop_waits_for_its_lock_skips_it(self):
        @contextlib.contextmanager
        def lock(name):
            if name == "boxa-my-app":
                self.busy.add(self.a)
            yield
        with patch.object(t3,"lock",lock), patch.object(controls,"current"), \
                patch.object(projects,"open_project") as launch, \
                patch.object(stopping,"stop",return_value=(stopping.STOPPED,"")) as stop:
            for action, stopped in (("stop",[]), ("restart",[]), ("stopAll",["boxa-second"])):
                self.busy.clear()
                fields={} if action == "stopAll" else {"id":self.id}
                token=self.action(action,**fields)["confirm"]
                stop.reset_mock()
                with self.subTest(action), self.assertRaisesRegex(controls.ControlError,"Vynecháno.*my app"):
                    self.action(action,confirm=token,**fields)
                self.assertEqual([entry.args[0] for entry in stop.call_args_list],stopped)
                states=[row["state"] for row in stopping.RECORD.view()["operation"]["rows"]]
                self.assertEqual(states,[stopping.SKIPPED]+[stopping.STOPPED]*len(stopped))
            launch.assert_not_called()

    def test_a_preview_names_its_own_operation(self):
        first,second=self.action("stopAll"),self.action("stopAll")
        self.assertNotEqual(first["operation"],second["operation"])
        with patch.object(controls,"stop_box",return_value=stopping.STOPPED) as stop:
            for bad in (second["operation"]+first["confirm"][16:], first["confirm"][17:], "", "é.x", 1):
                with self.subTest(bad), self.assertRaises(controls.ControlError):
                    self.action("stopAll",confirm=bad)
            stop.assert_not_called()
            self.action("stopAll",confirm=first["confirm"])
            operation=stopping.RECORD.view()["operation"]
            self.assertEqual((operation["id"],operation["ok"]),(first["operation"],True))
            # The other window sees another ID, and its confirmation is void.
            with self.assertRaises(controls.ControlError):
                self.action("stopAll",confirm=second["confirm"])
            self.assertEqual(stop.call_count,2)

    def test_the_record_of_a_restart_is_done_only_with_the_start(self):
        during=[]
        def start(*_, **__):
            during.append(stopping.RECORD.view()["operation"]["done"])
            return {}
        def restart():
            self.action("restart",id=self.id,confirm=self.action("restart",id=self.id)["confirm"])
        def record():
            operation=stopping.RECORD.view()["operation"]
            self.assertNotIn("secret",str(operation))
            return operation["done"],operation["ok"],operation["note"]
        with patch.object(controls,"stop_box",return_value=stopping.STOPPED) as stop, \
                patch.object(projects,"open_project",side_effect=start) as launch:
            restart()
            self.assertEqual((during,record()),([False],(True,True,"")))
            for error in (controls.ControlError("secret"),RuntimeError("secret")):
                launch.side_effect=error
                with self.assertRaises(type(error)):
                    restart()
                done,good,note=record()
                self.assertEqual((done,good),(True,False))
                self.assertIn("nové spuštění se nedokončilo",note)
            launch.reset_mock()
            stop.return_value=stopping.GONE
            with self.assertRaises(controls.ControlError):
                restart()
            launch.assert_not_called()
            self.assertEqual(record(),(True,False,"Boxa se znovu nespustila."))

    def test_restart_stays_on_thread_and_partial_failure_reported(self):
        with patch.object(controls,"stop_box",return_value=stopping.STOPPED) as stop, \
                patch.object(projects,"open_project") as launch:
            preview=self.action("restart",id=self.id)
            self.action("restart",id=self.id,confirm=preview["confirm"])
            stop.assert_called_once_with(self.a,self.live[self.a],ANY)
            launch.assert_called_once_with(self.id,manage_only=True,on_start=self.m.stacks.auto)
            stop.side_effect=[OSError(),None]
            with self.assertRaisesRegex(controls.ControlError,"my app"):
                self.action("stopAll",confirm=self.action("stopAll")["confirm"])
            self.assertEqual(stop.call_count,3)

    def test_restart_starts_only_after_a_plain_success(self):
        with patch.object(projects,"open_project") as launch:
            for result in (stopping.ERRORS,stopping.GONE,stopping.Problem(stopping.UNVERIFIED),
                           stopping.Problem(stopping.CHANGED)):
                with self.subTest(result), patch.object(controls,"stop_box",side_effect=[result]):
                    with self.assertRaisesRegex(controls.ControlError,"znovu nespustila"):
                        self.action("restart",id=self.id,confirm=self.action("restart",id=self.id)["confirm"])
            self.shared.return_value=False
            with patch.object(controls,"stop_box",return_value=stopping.STOPPED), \
                    self.assertRaisesRegex(controls.ControlError,"Traefik.*znovu nespustila"):
                self.action("restart",id=self.id,confirm=self.action("restart",id=self.id)["confirm"])
            launch.assert_not_called()

    def test_stop_box_never_hides_an_error(self):
        S,gate=stopping,stopping.Gate(lambda *_: True,False)
        with patch.object(t3,"lock",return_value=contextlib.nullcontext()), patch.object(controls,"current"), \
                patch.object(stopping,"stop") as stop:
            for state,relaxed,strict in [(S.STOPPED,True,True),(S.GONE,True,True),(S.ERRORS,True,False),
                                         (S.RUNNING,False,False),(S.CHANGED,False,False),(S.UNVERIFIED,False,False)]:
                stop.return_value=(state,"text")
                for flag,good in ((False,relaxed),(True,strict)):
                    with self.subTest(state=state,strict=flag):
                        if good:
                            self.assertEqual(controls.stop_box(self.a,self.live[self.a],gate,strict=flag),state)
                        else:
                            with self.assertRaises(stopping.Problem) as error:
                                controls.stop_box(self.a,self.live[self.a],gate,strict=flag)
                            self.assertEqual(error.exception.state,state)

    def test_targets_have_the_id_and_the_exact_start(self):
        with patch.object(t3,"output",side_effect=["x\ny",
                'x /boxa-my-app 2026-12-29T08:00:00.123456789Z "BOXA_PROJECT_HOST_PATH=/p/my app"\ny /boxa-old T ']):
            live,total=self.real_targets()
        self.assertEqual((live,total),({Path("/p/my app"):("boxa-my-app","x","2026-12-29T08:00:00.123456789Z")},2))

    def test_stop_cli_and_mismatched_target(self):
        with patch.object(t3,"lock",return_value=contextlib.nullcontext()), \
                patch.object(t3,"project_names",return_value=("boxa-my-app","volume")), \
                patch.object(t3,"inspect_container",return_value=("other",True,{})):
            gate=stopping.Gate(lambda *_: True,False)
            with self.assertRaises(controls.ControlError):
                controls.stop_box(self.a,self.live[self.a],gate)
            self.run.assert_not_called()
        with patch.object(t3,"lock",return_value=contextlib.nullcontext()), \
                patch.object(controls,"current",return_value="first"), \
                patch.object(stopping,"_run",return_value=0) as run:
            # An exit status of 0 alone is no success.
            with self.assertRaises(stopping.Problem):
                controls.stop_box(self.a,self.live[self.a],gate)
            self.assertEqual(run.call_args.args[0],["my-app","--expect-id","first","--expect-started","t1"])

    def test_reject_paths_and_commands(self):
        for endpoint,payload in [("/auto",{"id":self.id,"enabled":1}),
                                 ("/auto",{"id":self.id,"enabled":True,"file":"../other.yml"}),
                                 ("/control",{"id":self.id,"action":"--clean"}),
                                 ("/control",{"id":"../../etc","action":"up"}),
                                 ("/control",{"action":"stopAll","id":self.id}),
                                 ("/control",{"action":"up","id":self.id,"args":["-v"]})]:
            with self.assertRaises(ValueError):
                self.m.perform(endpoint,payload)
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
