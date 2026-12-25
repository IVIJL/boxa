"""Offline checks for a confirmed, ordered Lab shutdown. No live processes."""
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import exit_lab
import controls
import projects
import routing
import stacks


class Shutdown(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        self.enterContext(patch.object(routing, "LAB", home))
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE orchestration_v2_projection_runs (completed_at);
            CREATE TABLE orchestration_v2_projection_provider_threads (thread_id,payload_json);
            CREATE TABLE orchestration_v2_projection_threads (thread_id,deleted_at,archived_at);
            CREATE TABLE orchestration_v2_projection_subagents
                (thread_id,status,completed_at,updated_at);
        """)
        self.enterContext(patch.object(routing, "open_db", return_value=self.db))
        self.app = self.enterContext(patch.object(exit_lab, "app_close_tag", return_value=None))
        self.check = self.enterContext(patch.object(exit_lab, "verify_server"))
        self.a, self.b = home/"a", home/"b"
        self.live = {self.a:("boxa-a","123"),self.b:("boxa-b","456")}
        self.job = self.enterContext(patch.object(exit_lab.lab_activity,"has_job",return_value=False))
        self.log = []
        self.enterContext(patch.object(controls, "inventory", side_effect=lambda:(self.live,len(self.live))))
        self.enterContext(patch.object(projects, "paths", return_value={"a":self.a,"b":self.b}))
        self.enterContext(patch.object(projects, "check_root"))
        self.current = self.enterContext(patch.object(controls, "current"))
        def stop(root, expected, *, strict):
            self.assertTrue(strict)
            self.assertEqual(self.live.pop(root), expected)
            self.log.append(root)
        self.stop = self.enterContext(patch.object(controls, "stop_box", side_effect=stop))
        self.lab = self.enterContext(patch.object(exit_lab, "stop_server", side_effect=lambda:self.log.append("lab")))
        self.worker = stacks.Stacks()
        self.addCleanup(self.worker.pool.shutdown)
        self.shutdown = exit_lab.Shutdown(123,self.worker)

    def plan(self):
        return {"confirm":self.shutdown.request({})["confirm"]}

    def test_confirm_then_exit_in_order(self):
        token = self.plan()
        self.assertEqual(self.log,[])
        result = self.shutdown.request(token)
        self.assertEqual(result, {"stopped":2,"closed":True})
        self.assertEqual(self.log,[self.a,self.b,"lab"])
        self.assertTrue(self.shutdown.closed)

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
        self.job.side_effect = RuntimeError()
        with self.assertRaises(controls.ControlError):
            self.plan()
        self.assertEqual(self.log, [])
        self.job.side_effect = None
        self.job.return_value = False
        self.shutdown.request(self.plan())
        self.assertEqual(self.log, [self.a,self.b,"lab","guard"])

    def test_lab_only(self):
        self.live.clear()
        self.app.return_value = "b"*32
        self.assertEqual(self.shutdown.request(self.plan())["windowTag"], "b"*32)
        self.assertEqual(self.log,["lab"])

    def test_changed_targets_expiry_and_unmanaged(self):
        token = self.plan()
        self.live[self.a] = ("boxa-a","changed")
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        token = self.plan()
        with patch.object(exit_lab.time,"monotonic",return_value=1e15), self.assertRaises(controls.ControlError):
            self.shutdown.request(token)
        with self.assertRaises(ValueError):
            self.shutdown.request({"confirm":"x","pid":123})
        self.live[self.a.parent] = ("boxa-other","outside")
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

    def test_stop_failure_or_late_work_preserves_lab(self):
        self.current.side_effect = [None, controls.ControlError("mismatch")]
        with self.assertRaises(controls.ControlError):
            self.shutdown.request(self.plan())
        self.stop.assert_not_called()
        self.current.side_effect = None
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
