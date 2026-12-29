"""Offline checks for a confirmed, ordered Lab shutdown. No live processes."""
from contextlib import closing, contextmanager, nullcontext
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import ANY, patch, Mock

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import exit_lab
import controls
import picker
import projects
import routing
import stacks
import stopping
import t3
import t3_web
from test_stopping import Engine, wait_for, window


class Shutdown(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        self.enterContext(patch.object(routing, "LAB", home))
        # A file, because each thread opens the database itself, as in production.
        self.db = sqlite3.connect(home/"db", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE orchestration_v2_projection_runs (completed_at);
            CREATE TABLE orchestration_v2_projection_provider_threads (thread_id,payload_json);
            CREATE TABLE orchestration_v2_projection_threads (thread_id,deleted_at,archived_at);
            CREATE TABLE orchestration_v2_projection_subagents
                (thread_id,status,completed_at,updated_at);
        """)
        self.enterContext(patch.object(routing, "open_db", side_effect=lambda: sqlite3.connect(home/"db")))
        self.app = self.enterContext(patch.object(exit_lab, "app_close_tag", return_value=None))
        self.check = self.enterContext(patch.object(exit_lab, "verify_server"))
        self.a, self.b = home/"a", home/"b"
        self.live = {self.a:("boxa-a","123","t1"),self.b:("boxa-b","456","t2")}
        self.job = self.enterContext(patch.object(exit_lab.lab_activity,"has_job",return_value=False))
        self.log = []
        self.enterContext(patch.object(controls, "inventory", side_effect=lambda:(self.live,len(self.live))))
        self.enterContext(patch.object(controls, "targets", side_effect=lambda:(self.live,len(self.live))))
        self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
        self.shared = self.enterContext(patch.object(stopping, "shared", return_value=True))
        self.enterContext(patch.object(projects, "paths", return_value={"a":self.a,"b":self.b}))
        self.enterContext(patch.object(projects, "check_root"))
        self.enterContext(patch.object(controls, "current"))
        def stop(root, expected, gate, *, strict):
            self.assertTrue(strict)
            self.assertEqual(self.live.pop(root), expected)
            self.log.append(root)
            return stopping.STOPPED
        self.real_stop_box = controls.stop_box
        self.stop = self.enterContext(patch.object(controls, "stop_box", side_effect=stop))
        self.lab = self.enterContext(patch.object(exit_lab, "stop_server", side_effect=lambda:self.log.append("lab")))
        self.worker = stacks.Stacks()
        self.addCleanup(self.worker.pool.shutdown)
        self.shutdown = exit_lab.Shutdown(123,self.worker)

    def agree(self, preview):
        """The confirmation from a page that has the dialog of this server."""
        return {key:preview[key] for key in ("confirm","fallback") if key in preview} | {"dialog":controls.DIALOG}

    def plan(self):
        return self.agree(self.shutdown.request({}))

    def test_confirm_then_exit_in_order(self):
        self.assertEqual([item["job"] for item in self.shutdown.request({})["items"]],[False,False])
        token = self.plan()
        self.assertEqual(self.log,[])
        result = self.shutdown.request(token)
        self.assertEqual(result, {"stopped":2,"closed":True})
        self.assertCountEqual(self.log[:2],[self.a,self.b])     # at the same time
        self.assertEqual(self.log[2:],["lab"])
        self.assertTrue(self.shutdown.closed)
        self.shared.assert_called_once_with()

    def test_an_outdated_page_is_refused_before_anything_happens(self):
        plan, record = self.plan(), stopping.RECORD.view()
        token, right = {"confirm":plan["confirm"]}, controls.DIALOG
        self.assertEqual(plan["fallback"], 120)
        self.check.reset_mock()
        for shown in ({}, {"fallback":120}, {"dialog":right+1,"fallback":120}, {"dialog":right-1,"fallback":120},
                      {"dialog":right}, {"dialog":right,"fallback":0}, {"dialog":right,"fallback":121}):
            with self.subTest(shown), self.assertRaises(controls.ControlError) as error:
                self.shutdown.request(token | shown)
            self.assertEqual(str(error.exception), controls.OUTDATED)
        for bad in ({"dialog":True}, {"dialog":"1"}, {"dialog":1.0}, {"fallback":True}, {"fallback":None}, {"force":1}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.shutdown.request(plan | bad)
        with self.assertRaises(ValueError):
            self.shutdown.request({"dialog":right,"fallback":120})
        self.check.assert_not_called()
        self.assertEqual((self.log, stopping.RECORD.view(), len(self.live)), ([], record, 2))
        self.assert_lab_runs()
        # The refusal did not use up the preview.
        self.assertTrue(self.shutdown.request(plan)["closed"])

    def test_without_a_boxa_there_is_no_window_to_confirm(self):
        self.live.clear()
        plan = self.plan()
        self.assertNotIn("fallback", plan)
        with self.assertRaisesRegex(controls.ControlError, controls.OUTDATED):
            self.shutdown.request(plan | {"fallback":120})
        self.assertEqual(self.log, [])
        # A preview from another tab is only void. Its page is not outdated.
        with self.assertRaisesRegex(controls.ControlError, "vypršelo"):
            self.shutdown.request(plan | {"confirm":"0"*64,"fallback":120})
        self.assertTrue(self.shutdown.request(self.plan())["closed"])

    def test_the_old_page_gets_a_message_that_it_can_show(self):
        self.a.mkdir()
        self.enterContext(patch.object(projects, "paths", return_value={"a"*64:self.a, "b"*64:self.b}))
        with ThreadingHTTPServer(("127.0.0.1", 0), picker.Handler) as server:
            control = server.control = t3_web.Control(b"test")
            control.sessions, control.shutdown = "session", self.shutdown
            control.boxes = controls.Manager(b"test")
            self.addCleanup(control.boxes.stacks.pool.shutdown)
            threading.Thread(target=server.serve_forever, args=(.01,), daemon=True).start()
            def ask(path, body):
                fields = {"Origin":picker.ORIGIN, "Content-Type":"application/json", "X-Boxa":"session"}
                with closing(http.client.HTTPConnection(*server.server_address, timeout=8)) as conn:
                    conn.request("POST", path, body=json.dumps(body), headers=fields)
                    answer = conn.getresponse()
                    return answer.status, json.loads(answer.read())
            try:
                for path, body in (("/control", {"action":"stop","id":"a"*64}), ("/control", {"action":"stopAll"}),
                                   ("/control", {"action":"restart","id":"a"*64}), ("/quit", {})):
                    with self.subTest(path, body=body):
                        status, preview = ask(path, body)
                        self.assertEqual(status, 200)
                        self.assertEqual(ask(path, body | {"confirm":preview["confirm"]}),
                                         (409, {"error":controls.OUTDATED}))
            finally:
                server.shutdown()
        self.assertEqual(self.log, [])
        self.assertIsNone(self.operation())
        self.assert_lab_runs()

    def test_detached_agent_or_job_blocks_quit_and_keeps_daemon(self):
        self.shutdown.stop_guard = Mock(side_effect=lambda: self.log.append("guard"))
        token = self.plan()
        self.db.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('a',NULL,NULL)")
        self.db.execute("""INSERT INTO orchestration_v2_projection_subagents
                         VALUES ('a','running',NULL,datetime('now'))""")
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        self.db.execute("UPDATE orchestration_v2_projection_subagents SET status='completed'")
        token = self.plan()
        self.job.return_value = True
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        # An unknown state is said in the preview, and only that preview allows it.
        self.job.return_value = False
        token = self.plan()
        self.job.side_effect = RuntimeError()
        with self.assertRaisesRegex(controls.ControlError, "Jobs"):
            self.shutdown.request(token)
        preview = self.shutdown.request({})
        self.assertEqual(([item["job"] for item in preview["items"]], preview["fallback"]), ([None, None], 120))
        self.assertEqual(self.log, [])
        self.shutdown.request(self.agree(preview))
        self.assertCountEqual(self.log[:2],[self.a,self.b])
        self.assertEqual(self.log[2:], ["lab","guard"])

    def test_lab_only(self):
        self.live.clear()
        self.app.return_value = "b"*32
        self.assertEqual(self.shutdown.request(self.plan())["windowTag"], "b"*32)
        self.assertEqual(self.log,["lab"])
        self.shared.assert_not_called()

    def test_changed_targets_expiry_and_unmanaged(self):
        token = self.plan()
        self.live[self.a] = ("boxa-a","changed","t1")
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        token = self.plan()
        with patch.object(exit_lab.time,"monotonic",return_value=1e15), self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        with self.assertRaises(ValueError):
            self.shutdown.request({"confirm":"x","pid":123})
        self.live[self.a] = ("boxa-a","123","t1")
        token = self.plan()
        self.live[self.a] = ("boxa-a","123","t9")       # the same Container, started again
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        self.live[self.a.parent] = ("boxa-other","outside","t3")
        with self.assertRaises(controls.ControlError):
            self.plan()
        self.assertEqual(self.log,[])

    def test_active_host_pending_tasks_unknown_state_and_compose(self):
        token = self.plan()
        self.db.execute("INSERT INTO orchestration_v2_projection_runs VALUES(NULL)")
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        self.db.execute("DELETE FROM orchestration_v2_projection_runs")
        self.db.execute("""INSERT INTO orchestration_v2_projection_provider_threads
                           VALUES('t','{"pendingBackgroundTasks":[{}]}')""")
        with self.assertRaises(controls.ControlError):
            self.plan()
        self.db.execute("DELETE FROM orchestration_v2_projection_provider_threads")
        self.worker.tasks[self.a] = ("123",Mock(**{"done.return_value":False}))
        with self.assertRaises(controls.ControlError):
            self.plan()
        self.worker.tasks.clear()
        self.db.execute("DROP TABLE orchestration_v2_projection_runs")
        with self.assertRaises(controls.ControlError):
            self.plan()
        self.assertEqual(self.log,[])

    def test_any_problem_keeps_the_lab_and_the_window(self):
        def broken(state):
            def stop(root, expected, gate, *, strict):
                raise stopping.Problem(state)
            return stop
        for state in (stopping.ERRORS, stopping.RUNNING, stopping.CHANGED, stopping.UNVERIFIED):
            with self.subTest(state), patch.object(controls, "stop_box", side_effect=broken(state)):
                with self.assertRaisesRegex(controls.ControlError, "nezdařil"):
                    self.shutdown.request(self.plan())
        self.shared.assert_called_once_with()   # only the cleanup error had an end
        # Another Boxa that appeared during the operation, then unclear services.
        def stop(root, expected, gate, *, strict):
            self.live.pop(root)
            self.live[self.a.parent] = ("boxa-other","outside","t3")
            return stopping.STOPPED
        with patch.object(controls, "stop_box", side_effect=stop), \
                self.assertRaisesRegex(controls.ControlError, "stále|ještě"):
            self.shutdown.request(self.plan())
        self.assertEqual(self.live, {self.a.parent:("boxa-other","outside","t3")})
        self.live = {self.a:("boxa-a","123","t1")}
        self.shared.return_value = False
        with self.assertRaisesRegex(controls.ControlError, "Traefik"):
            self.shutdown.request(self.plan())
        self.lab.assert_not_called()
        self.app.assert_not_called()
        self.assertFalse(self.shutdown.closed)

    def assert_lab_runs(self):
        self.lab.assert_not_called()
        self.app.assert_not_called()
        self.assertFalse(self.shutdown.closed)

    def operation(self):
        return stopping.RECORD.view()["operation"]

    def when_settled(self, name):
        """An event for the moment when the row of this Container is final."""
        settled, real = threading.Event(), stopping.RECORD.settle
        def settle(row, *args):
            real(row, *args)
            if row == name:
                settled.set()
        self.enterContext(patch.object(stopping.RECORD, "settle", side_effect=settle))
        return settled

    def test_work_that_begins_while_a_stop_waits_for_its_lock_prevents_it(self):
        del self.live[self.b]
        self.stop.side_effect = self.real_stop_box
        def job():
            self.job.return_value = True
        def run():
            with closing(routing.open_db()) as db, db:   # in the thread of the worker
                db.execute("INSERT INTO orchestration_v2_projection_runs VALUES(NULL)")
        for begin, text in ((job, "Job"), (run, "pracuje")):
            self.job.return_value = False
            token = self.plan()
            @contextmanager
            def lock(name):
                begin()
                yield
            with self.subTest(text), patch.object(t3, "lock", lock), patch.object(stopping, "stop") as stop:
                with self.assertRaisesRegex(controls.ControlError, text):
                    self.shutdown.request(token)
                stop.assert_not_called()
                self.assertEqual(self.operation()["rows"][0]["state"], stopping.UNTOUCHED)
        self.assert_lab_runs()

    def test_the_failure_of_one_leaves_a_worker_at_its_lock_alone(self):
        self.stop.side_effect = self.real_stop_box
        token, waiting = self.plan(), threading.Event()
        failed, stopped = self.when_settled("boxa-a"), []
        @contextmanager
        def lock(name):
            if name == "boxa-b":
                waiting.set()
                self.assertTrue(failed.wait(5))
            yield
        def stop(name, *_, **__):
            stopped.append(name)
            if name == "boxa-b":
                return stopping.STOPPED, ""
            self.assertTrue(waiting.wait(5))
            raise stopping.Problem(stopping.UNVERIFIED)
        with patch.object(t3, "lock", lock), patch.object(stopping, "stop", side_effect=stop), \
                self.assertRaisesRegex(controls.ControlError, "nezdařil u a. [^·]*$"):
            self.shutdown.request(token)
        self.assertEqual(stopped, ["boxa-a", "boxa-b"])
        self.assert_lab_runs()

    def test_a_failure_during_a_slow_check_leaves_the_next_stop_alone(self):
        token, checking = self.plan(), threading.Event()
        failed, during = self.when_settled("boxa-a"), []
        def job(cid):
            if cid == "456" and self.operation():     # after the checks of the confirmation
                checking.set()
                self.assertTrue(failed.wait(5))
                during.append(self.operation()["rows"][0]["state"])
            return False
        self.job.side_effect = job
        def stop(root, expected, gate, *, strict):
            self.log.append(root)
            if root == self.b:
                return stopping.STOPPED
            self.assertTrue(checking.wait(5))
            raise stopping.Problem(stopping.UNVERIFIED)
        self.stop.side_effect = stop
        with self.assertRaisesRegex(controls.ControlError, "nezdařil u a. [^·]*$"):
            self.shutdown.request(token)
        self.assertEqual((self.log, during), ([self.a, self.b], [stopping.UNVERIFIED]))
        self.assert_lab_runs()

    def test_a_fault_of_one_before_the_first_stop_leaves_the_others_alone(self):
        self.stop.side_effect = self.real_stop_box
        def fault(root, *_):
            if root == self.a:
                raise controls.ControlError("Jen tahle.")
        # It ended or changed after the confirmation, or its Project may not be stopped here.
        for module, name in ((controls, "current"), (projects, "check_root")):
            self.shared.reset_mock()
            token = self.plan()
            with self.subTest(name), patch.object(module, name, side_effect=fault), \
                    patch.object(t3, "lock", side_effect=lambda _: nullcontext()), \
                    patch.object(stopping, "stop", return_value=(stopping.STOPPED, "")) as stop:
                with self.assertRaisesRegex(controls.ControlError, "nezdařil u a. Jen tahle.$"):
                    self.shutdown.request(token)
                self.assertEqual([call.args for call in stop.call_args_list], [("boxa-b", "456", "t2", ANY)])
                self.assertEqual([row["state"] for row in self.operation()["rows"]],
                                 [stopping.UNTOUCHED, stopping.STOPPED])
                self.assertFalse(self.operation()["ok"])
                self.shared.assert_called_once_with()
        self.assert_lab_runs()

    # --- The recovery of a stalled stop -------------------------------------------

    def recovery(self, **stalls):
        """Real stops with a fake CLI in which these Boxas stall."""
        self.stop.side_effect = self.real_stop_box
        self.live = {root: (name, str(n)*64, start) for n, (root, (name, _, start)) in enumerate(self.live.items(), 1)}
        engine = Engine(list(self.live.values())).patched(self)
        for name, reason in stalls.items():
            engine.script[name, "report-stalls"] = Engine.stalls(reason)
        self.enterContext(patch.object(t3, "lock", side_effect=lambda _: nullcontext()))
        self.enterContext(patch.object(controls, "inventory", side_effect=lambda: (
            {}, list(engine.boxes.values()).count("running"))))
        self.shutdown.stop_guard = lambda: self.log.append("guard")
        self.answer = []
        token = self.plan()
        def run():
            try:
                self.answer.append(self.shutdown.request(token))
            except controls.ControlError as exc:
                self.answer.append(str(exc))
        threading.Thread(target=run, daemon=True).start()
        return engine

    def test_a_quit_ends_by_itself_in_order_after_the_countdown(self):
        self.shared.side_effect = lambda: self.log.append("shared") or True
        self.app.side_effect = lambda: self.log.append("window") or "b"*32
        engine = self.recovery(a="cleanup-silent")
        window("a")
        wait_for(lambda: engine.sent == [("stop", "b")])
        self.assertEqual(self.log, [])
        self.now += 120
        result = wait_for(lambda: self.answer)[0]
        self.assertEqual(result, {"closed": True, "stopped": 2, "windowTag": "b"*32})
        self.assertEqual(engine.sent, [("stop", "b"), ("force", "a")])
        self.assertEqual(self.log, ["shared", "lab", "guard", "window"])
        self.assertTrue(self.shutdown.closed)

    def test_a_quit_with_a_busy_lab_a_new_job_or_a_cancel_leaves_the_lab(self):
        def run():
            self.db.execute("INSERT INTO orchestration_v2_projection_runs VALUES(NULL)")
        def job():
            self.job.side_effect = lambda _: True
        def cancel():
            stopping.RECORD.choose({"choice": "cancel", "operation": self.operation()["id"]})
        for what, text in ((run, "T3 ještě pracuje"), (job, "ještě běží Job"), (cancel, "zrušené.*T3 Lab běží dál")):
            with self.subTest(text):
                self.live = {self.a: ("boxa-a", "123", "t1"), self.b: ("boxa-b", "456", "t2")}
                self.db.execute("DELETE FROM orchestration_v2_projection_runs")
                self.job.side_effect = None
                engine = self.recovery(a="probe-lost", b="probe-lost")
                window("a"), window("b")
                what()
                if what is not cancel:
                    self.now += 120
                answer = wait_for(lambda: self.answer)[0]
                self.assertRegex(" ".join([answer] + [row["text"] for row in self.operation()["rows"]]), text)
                self.assertEqual({row["state"] for row in self.operation()["rows"]}, {stopping.CANCELLED})
                self.assertEqual(engine.sent, [])
                self.assertEqual(self.log, [])
        self.shared.assert_not_called()
        self.assert_lab_runs()

    def test_a_quit_with_an_uncertain_emergency_stop_leaves_the_lab(self):
        engine = self.recovery(a="probe-silent")
        engine.script["a", "emergency"] = Engine.says(None, "emergency sent")
        window("a")
        self.now += 120
        self.assertRegex(wait_for(lambda: self.answer)[0], "nezdařil u a. Nouzové zastavení bylo odeslané")
        self.assertEqual([run[1] for run in engine.runs].count("emergency"), 1)
        self.assertEqual(self.log, [])
        self.assert_lab_runs()

    def test_an_open_access_keeps_the_window_after_a_quit(self):
        self.app.return_value = "b"*32
        def warns(root, expected, gate, *, strict):
            stopping.RECORD.warn(expected[0], gate.gate, ["display-grant"])
            self.live.pop(root)
            return stopping.STOPPED
        self.stop.side_effect = warns
        del self.live[self.b]
        result = self.shutdown.request(self.plan())
        self.assertEqual((result["closed"], result["cleanup"][0]["name"], result["cleanup"][0]["kinds"]),
                         (True, "a", ["display-grant"]))
        self.assertNotIn("windowTag", result)
        self.app.assert_not_called()

    def test_any_operation_since_the_preview_voids_the_confirmation(self):
        self.shutdown.stop_guard = Mock()
        token = self.plan()
        def unknown(*_):
            raise stopping.Problem(stopping.UNVERIFIED)
        with self.assertRaises(controls.ControlError):
            stopping.stop_many("stop", [(self.a, self.live[self.a])], unknown, lambda *_: True)
        with self.assertRaisesRegex(controls.ControlError, "Potvrzení"):
            self.shutdown.request(token)
        self.stop.assert_not_called()
        self.shutdown.stop_guard.assert_not_called()
        self.assert_lab_runs()
        self.assertTrue(self.shutdown.request(self.plan())["closed"])

    def test_the_record_is_done_only_with_the_end_of_the_lab(self):
        during = []
        def server():
            during.append((self.operation()["done"], [row["state"] for row in self.operation()["rows"]]))
        self.lab.side_effect = server
        preview = self.shutdown.request({})
        self.shutdown.request(self.agree(preview))
        self.assertEqual(during, [(False, [stopping.STOPPED]*2)])
        operation = self.operation()
        self.assertEqual((operation["id"], operation["done"], operation["ok"], operation["note"]),
                         (preview["operation"], True, True, ""))

    def test_a_failure_after_the_stops_is_in_the_record(self):
        def secret():
            raise RuntimeError("secret")
        for name, failure, note in (("stop_server", controls.ControlError("T3 stále odpovídá."), "Ukončení T3 Lab"),
                                    ("stop_server", OSError("secret"), "Ukončení T3 Lab"),
                                    ("verify_server", [None, controls.ControlError("x")], "Kontrola před"),
                                    ("guard", secret, "Ukončení T3 Lab")):
            self.live = {self.a:("boxa-a","123","t1"), self.b:("boxa-b","456","t2")}
            self.shutdown.stop_guard = failure if name == "guard" else None
            token = self.plan()
            broken = patch.object(exit_lab, name, side_effect=failure) if name != "guard" else self.subTest()
            with self.subTest(name, failure=failure), broken:
                with self.assertRaises(Exception):
                    self.shutdown.request(token)
                operation = self.operation()
                self.assertEqual((operation["done"], operation["ok"]), (True, False))
                self.assertIn(note, operation["note"])
                self.assertNotIn("secret", str(operation))
                self.assertEqual({row["state"] for row in operation["rows"]}, {stopping.STOPPED})
            self.assertFalse(self.shutdown.closed)

    def test_stop_failure_or_late_work_preserves_lab(self):
        self.stop.side_effect = controls.ControlError("still running")
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(self.plan())
        self.stop.side_effect = None
        token = self.plan()
        with patch.object(exit_lab,"require_idle",side_effect=[None,None,controls.ControlError("busy")]):
            with self.assertRaises(controls.ControlError):
                self.shutdown.request(token)
        self.lab.assert_not_called()
        self.app.assert_not_called()
        self.assertFalse(self.shutdown.closed)
