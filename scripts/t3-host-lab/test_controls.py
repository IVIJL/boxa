"""Offline lifecycle tests. Never call Docker or the user's T3 server."""
import contextlib
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, call, ANY

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))
import controls
import lab_activity
from test_stopping import Engine, wait_for, window
import wake
import projects
import stacks
import stopping
import t3
import wsl_terminal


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
        self.live = {self.a:("boxa-my-app","1"*64,"t1"), self.b:("boxa-second","2"*64,"t2")}
        self.busy = set()
        self.answers = lambda: "cid"    # what a Boxa says about its identity
        self.jobs, self.job_errors = set(), {}   # by Container ID
        def has_job(cid):
            if cid in self.job_errors:
                raise self.job_errors[cid]
            return cid in self.jobs
        self.has_job = self.enterContext(patch.object(lab_activity, "has_job", side_effect=has_job))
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

    def confirm(self, action, **kwargs):
        """The confirmation from a page that has the dialog of this server."""
        shown={"dialog":controls.DIALOG} | ({} if action == "restart" else {"fallback":120})
        return self.action(action,**shown,**kwargs)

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
            self.assertEqual(preview["items"][0],{"name":"my app","path":str(self.a),"container":"1"*64,
                             "started":"t1","working":False,"job":False})
            stop.assert_not_called()
            # Another Container, and a new start of the same one.
            for changed in [("boxa-my-app","3"*64,"t1"),("boxa-my-app","1"*64,"t9")]:
                self.live[self.a]=changed
                with self.assertRaises(controls.ControlError):
                    self.confirm("stopAll",confirm=preview["confirm"])
                preview=self.action("stopAll")
            preview=self.action("stopAll")
            self.busy.add(self.b)
            with self.assertRaises(controls.ControlError):
                self.confirm("stopAll",confirm=preview["confirm"])
            stop.assert_not_called()
            preview=self.action("stopAll")
            self.assertTrue(any(x["working"] for x in preview["items"]))
            self.assertEqual(self.confirm("stopAll",confirm=preview["confirm"]),{"stopped":2})
            # They run at the same time, so the order is open.
            self.assertCountEqual(stop.call_args_list,[call(p,self.live[p],ANY,last=ANY) for p in (self.a,self.b)])
            self.shared.assert_called_once_with()
            with self.assertRaises(controls.ControlError):
                self.confirm("stopAll",confirm=preview["confirm"])

    def test_stop_all_leaves_a_project_whose_activity_changed_after_the_confirmation(self):
        preview=self.action("stopAll")
        def stop(root, expected, gate):
            return stopping.STOPPED
        states=iter([set(),set(),set(),{self.b}])   # two for the snapshot, one for each admission
        with patch.object(controls,"stop_box",side_effect=stop) as stopped, \
                patch.object(controls,"active_projects",side_effect=lambda:next(states)):
            with self.assertRaisesRegex(controls.ControlError,"Vynecháno.*second"):
                self.confirm("stopAll",confirm=preview["confirm"])
        stopped.assert_called_once_with(self.a,self.live[self.a],ANY,last=ANY)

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
                    self.confirm(action,confirm=token,**fields)
                self.assertEqual([entry.args[0] for entry in stop.call_args_list],stopped)
                states=[row["state"] for row in stopping.RECORD.view()["operation"]["rows"]]
                self.assertEqual(states,[stopping.SKIPPED]+[stopping.STOPPED]*len(stopped))
            launch.assert_not_called()

    @contextlib.contextmanager
    def stops(self, at_lock=lambda: None):
        """Real `stop_box` with a fake CLI run. `at_lock` runs when my app gets its
        lock. Gives the stops that began, each with whether a Job was live."""
        sent=[]
        @contextlib.contextmanager
        def lock(name):
            if name == "boxa-my-app":
                at_lock()
            yield
        def stop(name, cid, started, start, turn=None):
            with start():
                sent.append((name,cid in self.jobs))
            return stopping.STOPPED,""
        with patch.object(t3,"lock",lock), patch.object(controls,"current"), \
                patch.object(stopping,"stop",side_effect=stop), \
                patch.object(projects,"open_project",return_value={"opened":True}) as self.launch:
            yield sent

    def each_action(self):
        for action in ("stop","restart","stopAll"):
            self.jobs.clear()
            self.job_errors.clear()
            self.has_job.reset_mock()
            yield action,{} if action == "stopAll" else {"id":self.id}

    def rows(self):
        return [(row["state"],row["text"]) for row in stopping.RECORD.view()["operation"]["rows"]]

    def test_an_outdated_page_is_refused_before_anything_happens(self):
        right,record=controls.DIALOG,stopping.RECORD.view()
        with self.stops() as sent:
            for action,fields in self.each_action():
                seconds={} if action == "restart" else {"fallback":120}
                bad=[{},seconds,{"dialog":right+1,**seconds},{"dialog":right-1,**seconds}]
                bad+=[{"dialog":right,"fallback":n} for n in (0,119,121)]
                bad.append({"dialog":right,"fallback":120} if action == "restart" else {"dialog":right})
                preview=self.action(action,**fields)
                self.has_job.reset_mock()
                for shown in bad:
                    with self.subTest(action,shown=shown), self.assertRaises(controls.ControlError) as error:
                        self.action(action,confirm=preview["confirm"],**fields,**shown)
                    self.assertEqual(str(error.exception),controls.OUTDATED)
                self.assertEqual((sent,stopping.RECORD.view()),([],record))
                self.launch.assert_not_called()
                self.has_job.assert_not_called()
                self.run.assert_not_called()
            # The refusal did not use up the preview.
            self.confirm("stopAll",confirm=preview["confirm"])
            self.assertEqual(len(sent),2)

    def test_malformed_fields_of_the_dialog_are_no_confirmation(self):
        right={"dialog":controls.DIALOG,"fallback":120}
        with self.stops() as sent:
            token=self.action("stop",id=self.id)["confirm"]
            for bad in [right|{field:value} for field in right for value in (True,None,"1","120",120.0,[1])]:
                with self.subTest(bad), self.assertRaises(ValueError):
                    self.action("stop",id=self.id,confirm=token,**bad)
            with self.assertRaises(ValueError):
                self.action("stop",id=self.id,confirm=token,**right,force=1)
            with self.assertRaises(ValueError):     # a preview
                self.action("stop",id=self.id,**right)
            for action in ("stackStop","start","up"):
                with self.subTest(action), self.assertRaises(ValueError):
                    self.action(action,id=self.id,confirm=token,**right)
            self.assertEqual(sent,[])

    def test_a_token_for_one_window_does_not_fit_another(self):
        with self.stops() as sent:
            token=self.action("stop",id=self.id)["confirm"]
            with patch.object(stopping,"WINDOW",60):
                for seconds,text in ((120,controls.OUTDATED),(60,"potvrď znovu")):
                    with self.subTest(seconds), self.assertRaisesRegex(controls.ControlError,text):
                        self.action("stop",id=self.id,confirm=token,dialog=controls.DIALOG,fallback=seconds)
            self.assertEqual(sent,[])

    def test_a_job_that_begins_while_a_stop_waits_for_its_lock_prevents_it(self):
        cid=self.live[self.a][1]
        with self.stops(lambda: self.jobs.add(cid)) as sent:
            for action,fields in self.each_action():
                with self.subTest(action):
                    sent.clear()
                    preview=self.action(action,**fields)
                    self.assertIs(preview["items"][0]["job"],False)
                    with self.assertRaises(controls.ControlError) as error:
                        self.confirm(action,confirm=preview["confirm"],**fields)
                    bulk=action == "stopAll"
                    self.assertEqual(sent,[("boxa-second",False)] if bulk else [])
                    self.assertEqual(str(error.exception),"Vynecháno, po potvrzení začal Boxa Job · my app."
                                     + (" Boxa se znovu nespustila." if action == "restart" else ""))
                    self.assertEqual(self.rows()[0],(stopping.SKIPPED,"Vynecháno, po potvrzení začal Boxa Job."))
                    self.assertEqual([state for state,_ in self.rows()[1:]],[stopping.STOPPED]*bulk)
                    # Preview, confirmation and worker, once each for every target.
                    self.assertCountEqual([entry.args[0] for entry in self.has_job.call_args_list],
                                          [cid]*3+[self.live[self.b][1]]*3*bulk)
                    self.launch.assert_not_called()

    def test_a_job_in_the_preview_that_was_confirmed_does_not_prevent_the_stop(self):
        with self.stops() as sent:
            for action,fields in self.each_action():
                with self.subTest(action):
                    sent.clear()
                    self.jobs.add(self.live[self.a][1])
                    preview=self.action(action,**fields)
                    self.assertEqual([item["job"] for item in preview["items"]],[True,False][:len(preview["items"])])
                    result=self.confirm(action,confirm=preview["confirm"],**fields)
                    self.assertIn(("boxa-my-app",True),sent)
                    self.assertEqual(len(sent),len(preview["items"]))
                    self.assertEqual(result,{"opened":True} if action == "restart" else {"stopped":len(sent)})
            self.launch.assert_called_once()

    def test_an_unknown_job_state_after_the_confirmation_prevents_a_restart(self):
        cid,text=self.live[self.a][1],"Stav Boxa Jobs nelze ověřit. Boxa zůstala beze změny."
        for error in (OSError("secret"),ValueError("secret"),RuntimeError("secret"),sp.TimeoutExpired("secret",3)):
            with self.stops(lambda: self.job_errors.update({cid:error})) as sent:
                # A stop goes on to its recovery instead, see below.
                self.jobs.add(cid)   # also when a Job was confirmed
                preview=self.action("restart",id=self.id)
                self.assertNotIn("fallback",preview)
                with self.assertRaisesRegex(controls.ControlError,"nezdařil u my app. "+text):
                    self.confirm("restart",id=self.id,confirm=preview["confirm"])
                self.assertEqual(sent,[])
                self.assertEqual(self.rows()[0],(stopping.UNTOUCHED,text))
                self.assertFalse(stopping.RECORD.view()["operation"]["ok"])
                self.assertFalse(stopping.RECORD.view()["operation"]["cancel"])
                self.launch.assert_not_called()
                self.job_errors.clear()

    @contextlib.contextmanager
    def recovery(self, action="stop", stalls="probe-silent"):
        """A confirmed operation with the real checks and a fake CLI. Gives the engine,
        and `self.answer` its result or the text of its error."""
        engine=self.engine=Engine(list(self.live.values())).patched(self)
        if stalls:
            engine.script["my-app","report-stalls"]=Engine.stalls(stalls)
        fields={} if action == "stopAll" else {"id":self.id}
        with patch.object(t3,"lock",return_value=contextlib.nullcontext()), \
                patch.object(controls,"current",side_effect=lambda *_: self.answers()):
            token=self.action(action,**fields)["confirm"]
            self.answer=[]
            def run():
                try:
                    self.answer.append(self.confirm(action,confirm=token,**fields))
                except controls.ControlError as exc:
                    self.answer.append(str(exc))
            work=threading.Thread(target=run,daemon=True)
            work.start()
            yield engine
            work.join(5)
            self.assertFalse(work.is_alive())

    def test_a_job_state_that_got_lost_opens_a_window_and_a_job_is_never_stopped(self):
        cid=self.live[self.a][1]
        def lost():
            self.job_errors[cid]=sp.TimeoutExpired("secret",3)
            return "cid"
        for job in (False,True):
            self.jobs.clear()
            self.job_errors.clear()
            self.answers=lost
            with self.subTest(job=job), self.recovery("stopAll",stalls=None) as engine:
                self.assertIn("Boxa Job",window("my app")["reason"])
                wait_for(lambda: engine.sent == [("stop","second")])    # the healthy one went on
                if job:
                    self.answers=lambda: "cid"
                    self.job_errors.clear()
                    self.jobs.add(cid)
                self.now+=120
            if job:
                self.assertRegex(self.answer[0],"po potvrzení začal Boxa Job · my app")
                self.assertEqual(engine.sent,[("stop","second")])
            else:   # the preview and the window said so
                self.assertEqual(self.answer,[{"stopped":2,"kept":["my app"]}])
                self.assertEqual(engine.sent,[("stop","second"),("force","my-app")])

    def test_the_consent_of_the_preview_covers_a_boxa_that_does_not_answer(self):
        def silent():
            raise sp.TimeoutExpired("secret",8)
        self.answers=silent
        with self.recovery() as engine:
            self.assertEqual(window("my app")["reason"],stopping.STALLS["inside"][1])
            self.now+=120
        self.assertEqual((engine.sent,self.answer),([("force","my-app")],[{"stopped":1,"kept":["my app"]}]))
        self.assertEqual([run[1] for run in engine.runs],["check","emergency"])

    def test_new_work_at_the_commit_prevents_the_emergency_stop(self):
        cid=self.live[self.a][1]
        def run():
            self.busy.add(self.a)
        def job():
            self.jobs.add(cid)
        for begin in (run,job,lambda: None):
            self.busy.clear()
            self.jobs.clear()
            with self.recovery() as engine:
                window("my app")
                begin()
                self.now+=120
            allowed=begin not in (run,job)
            self.assertEqual(engine.sent,[("force","my-app")]*allowed)
            self.assertEqual(self.rows()[0][0],stopping.KEPT if allowed else stopping.SKIPPED)
        # A run that the person saw and confirmed can end with the services inside.
        self.busy.add(self.a)
        with self.recovery() as engine:
            window("my app")
            self.busy.clear()
            self.now+=120
        self.assertEqual(engine.sent,[("force","my-app")])

    def test_the_preview_of_a_stop_expires_and_counts_once(self):
        preview=self.action("stop",id=self.id)
        self.assertEqual(preview["fallback"],120)
        with patch.object(controls,"stop_box",return_value=stopping.STOPPED) as stop:
            end=controls.time.monotonic()+controls.PREVIEW
            with patch.object(controls.time,"monotonic",return_value=end), \
                    self.assertRaisesRegex(controls.ControlError,"vypršelo"):
                self.confirm("stop",id=self.id,confirm=preview["confirm"])
            with self.assertRaisesRegex(controls.ControlError,"vypršelo"):
                self.confirm("stop",id=self.id,confirm=preview["confirm"])
            stop.assert_not_called()

    def test_an_unknown_job_state_in_the_preview_needs_a_clear_check_later(self):
        cid=self.live[self.a][1]
        for job in (False,True):
            def verified():
                self.job_errors.clear()
                self.jobs.update({cid} if job else ())
            with self.stops(verified) as sent:
                for action,fields in self.each_action():
                    with self.subTest(action):
                        sent.clear()
                        self.job_errors[cid]=RuntimeError()
                        preview=self.action(action,**fields)
                        self.assertIsNone(preview["items"][0]["job"])
                        if job:
                            with self.assertRaisesRegex(controls.ControlError,"^Vynecháno, v Boxě běží Boxa Job · my"):
                                self.confirm(action,confirm=preview["confirm"],**fields)
                        else:
                            self.confirm(action,confirm=preview["confirm"],**fields)
                        self.assertEqual(("boxa-my-app",False) in sent,not job)
                self.assertEqual(self.launch.call_count,0 if job else 1)

    def test_a_change_of_the_job_state_voids_the_confirmation(self):
        cid=self.live[self.a][1]
        def set_state(state):
            self.jobs.clear()
            self.job_errors.clear()
            if state is None:
                self.job_errors[cid]=RuntimeError()
            elif state:
                self.jobs.add(cid)
        with self.stops() as sent:
            for action,fields in self.each_action():
                with self.subTest(action):
                    for before,after in ((False,True),(True,False),(False,None),(None,True)):
                        set_state(before)
                        token=self.action(action,**fields)["confirm"]
                        set_state(after)
                        with self.assertRaisesRegex(controls.ControlError,"potvrď znovu"):
                            self.confirm(action,confirm=token,**fields)
            self.assertEqual(sent,[])
            self.launch.assert_not_called()

    def test_job_checks_of_two_targets_run_at_the_same_time(self):
        # Preview, confirmation and workers. One after another would break the barrier.
        meet=threading.Barrier(2,timeout=5)
        def has_job(_):
            meet.wait()
            return False
        self.has_job.side_effect=has_job
        with self.stops() as sent:
            self.confirm("stopAll",confirm=self.action("stopAll")["confirm"])
        self.assertEqual((len(sent),self.has_job.call_count),(2,6))

    def test_the_list_and_a_stop_of_a_stack_never_ask_about_jobs(self):
        with patch.object(controls.r,"registered",return_value=[]), patch.object(controls.r,"roots",return_value={}), \
                patch.object(controls.r,"protected",return_value=False), \
                patch.object(wsl_terminal,"desktop",return_value=None), \
                patch.object(self.m.stacks,"status",return_value="on"):
            self.assertEqual(len(self.m.listing()["projects"]),2)
        with patch.object(controls,"current"), patch.object(self.m.stacks,"stop") as stop:
            preview=self.action("stackStop",id=self.id)
            self.assertNotIn("job",preview["items"][0])
            self.action("stackStop",id=self.id,confirm=preview["confirm"])
            stop.assert_called_once()
        self.has_job.assert_not_called()

    def test_a_preview_names_its_own_operation(self):
        first,second=self.action("stopAll"),self.action("stopAll")
        self.assertNotEqual(first["operation"],second["operation"])
        with patch.object(controls,"stop_box",return_value=stopping.STOPPED) as stop:
            for bad in (second["operation"]+first["confirm"][16:], first["confirm"][17:], "", "é.x", 1):
                with self.subTest(bad), self.assertRaises(controls.ControlError):
                    self.confirm("stopAll",confirm=bad)
            stop.assert_not_called()
            self.confirm("stopAll",confirm=first["confirm"])
            operation=stopping.RECORD.view()["operation"]
            self.assertEqual((operation["id"],operation["ok"]),(first["operation"],True))
            # The other window sees another ID, and its confirmation is void.
            with self.assertRaises(controls.ControlError):
                self.confirm("stopAll",confirm=second["confirm"])
            self.assertEqual(stop.call_count,2)

    def test_the_record_of_a_restart_is_done_only_with_the_start(self):
        during=[]
        def start(*_, **__):
            during.append(stopping.RECORD.view()["operation"]["done"])
            return {}
        def restart():
            self.confirm("restart",id=self.id,confirm=self.action("restart",id=self.id)["confirm"])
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
            self.confirm("restart",id=self.id,confirm=preview["confirm"])
            stop.assert_called_once_with(self.a,self.live[self.a],ANY,last=ANY)
            launch.assert_called_once_with(self.id,manage_only=True,on_start=self.m.stacks.auto)
            stop.side_effect=[OSError(),None]
            with self.assertRaisesRegex(controls.ControlError,"my app"):
                self.confirm("stopAll",confirm=self.action("stopAll")["confirm"])
            self.assertEqual(stop.call_count,3)

    def test_restart_starts_only_after_a_plain_success(self):
        with patch.object(projects,"open_project") as launch:
            for result in (stopping.ERRORS,stopping.GONE,stopping.Problem(stopping.UNVERIFIED),
                           stopping.Problem(stopping.CHANGED)):
                with self.subTest(result), patch.object(controls,"stop_box",side_effect=[result]):
                    with self.assertRaisesRegex(controls.ControlError,"znovu nespustila"):
                        self.confirm("restart",id=self.id,confirm=self.action("restart",id=self.id)["confirm"])
            self.shared.return_value=False
            with patch.object(controls,"stop_box",return_value=stopping.STOPPED), \
                    self.assertRaisesRegex(controls.ControlError,"Traefik.*znovu nespustila"):
                self.confirm("restart",id=self.id,confirm=self.action("restart",id=self.id)["confirm"])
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
            gate=stopping.Turn(stopping.Gate(lambda *_: True,False),self.a,self.live[self.a],False)
            with self.assertRaises(controls.ControlError):
                controls.stop_box(self.a,self.live[self.a],gate)
            self.run.assert_not_called()
        with patch.object(t3,"lock",return_value=contextlib.nullcontext()), \
                patch.object(controls,"current",return_value="first"), \
                patch.object(stopping,"_run",return_value=0) as run:
            # An exit status of 0 alone is no success.
            with self.assertRaises(stopping.Problem):
                controls.stop_box(self.a,self.live[self.a],gate)
            self.assertEqual(run.call_args.args[0],["my-app","--expect-id","1"*64,"--expect-started","t1"])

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
