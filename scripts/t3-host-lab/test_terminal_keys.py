"""Exercise the local terminal controls without launching a real terminal."""
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import controls
import launch
import projects
import routing
import t3
import wake
import wsl_terminal


class ThreadTerminal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)/"A project"
        root.mkdir()
        self.manager = controls.Manager(b"test")
        self.addCleanup(self.manager.stacks.pool.shutdown)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("""CREATE TABLE orchestration_v2_projection_threads
                     (thread_id TEXT, project_id TEXT, deleted_at TEXT)""")
        db.executemany("INSERT INTO orchestration_v2_projection_threads VALUES(?,?,?)",
                       [("current","one",None), ("gone","one","yesterday"), ("other","two",None)])
        def mock(obj, name, value=None):
            return self.enterContext(patch.object(obj, name, return_value=value))
        mock(launch,"ready",True)
        mock(launch,"environment_id","local")
        mock(routing,"open_db",db)
        mock(projects,"paths",{"catalog-key":root})
        mock(wake,"routes",{"one":(root,"route",[])})
        mock(controls.stacks,"preferences",{str(root):"compose.yml"})
        mock(t3,"project_names",("boxa-test","vol"))
        self.info = mock(t3,"inspect_container",None)
        self.start = mock(projects,"regular_container","verified")
        self.available = mock(wsl_terminal,"desktop",True)
        self.open = mock(wsl_terminal,"open_tab")

    def request(self, **kw):
        body = dict(action="terminal",environment="local",thread="current",project="one",
                    step="check",external=True)
        return self.manager.perform("/control", {**body,**kw})

    def test_explicit_cold_start(self):
        self.assertEqual(self.request(),dict(sleeping=True,name="A project",compose=True))
        self.start.assert_not_called()
        self.open.assert_not_called()
        self.assertTrue(self.request(step="start")["ready"])
        self.assertTrue(self.start.call_args.kwargs["wake"])
        self.assertTrue(callable(self.start.call_args.kwargs["on_start"]))
        self.open.assert_not_called()
        self.request(step="open")
        self.open.assert_called_once_with("catalog-key")

    def test_internal_and_draft(self):
        self.info.return_value=("verified",True,{})
        self.available.return_value=None
        self.assertTrue(self.request(external=False)["ready"])
        self.assertTrue(self.request(external=False,thread=None)["ready"])
        with self.assertRaises(controls.ControlError):
            self.request(step="open")
        self.start.assert_not_called()
        self.open.assert_not_called()

    def test_ambiguous_mismatched_and_extra_input_rejected(self):
        for bad in (dict(environment="remote"),dict(project="two"),dict(thread="other"),
                    dict(thread="gone"),dict(thread="missing"),dict(thread=""),
                    dict(external=1),dict(path="/tmp"),dict(command="echo"),dict(step="new")):
            with self.subTest(bad=bad), self.assertRaises((ValueError,controls.ControlError)):
                self.request(**{"step":"start",**bad})
        with self.assertRaises(ValueError):
            self.request(step="open",external=False)
        self.start.assert_not_called()
        self.open.assert_not_called()
