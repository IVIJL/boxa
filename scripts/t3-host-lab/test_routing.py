"""Offline routing invariants, no real providers or credentials."""
import contextlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import projects
import routing as r


class Enrollment(unittest.TestCase):
    def test_running_stopped_and_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mount = {str(root): {"Type":"bind","Source":str(root),"RW":True}}
            running = ("id",True,mount)
            stopped = ("id",False,mount)
            identity = json.dumps({"projectKey":str(root),"project":root.name})
            for initial in (running,stopped,None):
                with self.subTest(initial=initial), \
                        patch.object(projects.t3,"lock",return_value=contextlib.nullcontext()), \
                        patch.object(projects.t3,"project_names",return_value=("boxa-"+root.name,"volume")), \
                        patch.object(projects.t3,"inspect_container",side_effect=[initial,running]), \
                        patch.object(projects.t3,"runtime",return_value=Path("/runtime")), \
                        patch.object(projects.t3,"output",return_value=identity), \
                        patch.object(projects.t3,"ensure_container") as create, \
                        patch.object(projects.t3,"ensure_review_server") as review, \
                        patch.object(projects.t3,"refuse_during_deletion") as look, \
                        patch.object(projects.t3,"start_container") as resume:
                    started = []
                    self.assertEqual(projects.regular_container(root, wake=True,
                                     on_start=lambda p,c,events=started: events.append((p,c))), "id")
                    self.assertEqual(started, [] if initial == running else [(root,"id")])
                    self.assertEqual(create.called, initial is None)
                    self.assertEqual(resume.called, initial == stopped)
                    # A start runs the launcher, which looks after the review server.
                    self.assertEqual(review.called, initial == running)
                    # And refuses a start during a deletion itself.
                    self.assertEqual(look.called, initial == running)
                    if resume.called:
                        resume.assert_called_once_with(Path("/runtime"),root)

    def test_a_start_refused_by_the_lock_is_explained(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mount = {str(root): {"Type":"bind","Source":str(root),"RW":True}}
            for initial, call in ((None,"ensure_container"), (("id",False,mount),"start_container"),
                                  (("id",True,mount),"refuse_during_deletion")):
                with self.subTest(call=call), \
                        patch.object(projects.t3,"lock",return_value=contextlib.nullcontext()), \
                        patch.object(projects.t3,"project_names",return_value=("boxa-"+root.name,"volume")), \
                        patch.object(projects.t3,"inspect_container",return_value=initial), \
                        patch.object(projects.t3,"runtime",return_value=Path("/runtime")), \
                        patch.object(projects.t3,"output") as probe, \
                        patch.object(projects.t3,call,side_effect=projects.t3.ProjectBusy("busy")):
                    for wake in (True,False) if call == "refuse_during_deletion" else (True,):
                        with self.assertRaisesRegex(projects.ControlError,"Nic se nespustilo"):
                            projects.regular_container(root, wake=wake, on_start=probe)
                    probe.assert_not_called()

    def test_an_agent_start_does_not_look_for_the_review_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            running = ("id",True,{str(root): {"Type":"bind","Source":str(root),"RW":True}})
            identity = json.dumps({"projectKey":str(root),"project":root.name})
            with patch.object(projects.t3,"lock",return_value=contextlib.nullcontext()), \
                    patch.object(projects.t3,"project_names",return_value=("boxa-"+root.name,"volume")), \
                    patch.object(projects.t3,"inspect_container",return_value=running), \
                    patch.object(projects.t3,"output",return_value=identity), \
                    patch.object(projects.t3,"refuse_during_deletion"), \
                    patch.object(projects.t3,"ensure_review_server") as review:
                self.assertEqual(projects.regular_container(root), "id")
                review.assert_not_called()

    def test_wrong_mount_refused_before_wake(self):
        root = Path("/sample/project")
        for src in ("/another/project", "/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/bogus"):
            mount = {str(root): {"Type":"bind","Source":src,"RW":True}}
            with self.assertRaises(RuntimeError):
                projects.check_mounts(("id",False,mount),root)


class Routing(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(r.preferences, "load", return_value=r.preferences.DEFAULTS.copy()))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(r.reload_routes)
        registry = patch.object(r, "REGISTRY", Path(tmp.name) / "routes.json")
        registry.start()
        self.addCleanup(registry.stop)
        r.reload_routes()

    def test_registration_is_persistent_and_path_scoped(self):
        roots = [Path("/test/first/demo"), Path("/test/second/demo")]
        for root in roots + roots:
            r.remember(root)
        r.reload_routes()
        self.assertEqual(len(r.ROOTS), 2)
        keys = [r.route_key(p) for p in roots]
        self.assertNotEqual(*keys)
        settings = r.configure({}, {keys[0]: "one", keys[1]: "two"})
        for pid, route in zip(("one","two"),keys):
            entry = settings["projectSettingsOverrides"][pid]
            self.assertNotIn("defaultModelSelection", entry)
            self.assertEqual({k for k,v in entry["providerInstances"].items() if v["enabled"]},
                             {"codex-" + route,"claudeAgent-" + route})
        self.assertNotIn("defaultModelSelection", settings)
        projects = settings["projectSettingsOverrides"]
        chosen = {"instanceId": "claudeAgent-" + keys[0], "model": "local-choice"}
        projects["one"]["defaultModelSelection"] = chosen.copy()
        r.configure(settings, {keys[0]:"one", keys[1]:"two"})
        self.assertEqual(projects["one"]["defaultModelSelection"], chosen)
        self.assertNotIn("defaultModelSelection", projects["two"])
        del projects["one"]["defaultModelSelection"]
        r.configure(settings, {keys[0]:"one", keys[1]:"two"})
        self.assertNotIn("defaultModelSelection", projects["one"])

    def test_exact_instance_choices(self):
        self.assertEqual(r.ROOTS,{})
        for name in ("first","second"):
            r.remember(Path("/test")/name)
        r.reload_routes()
        projects = {k:p.name for k,p in r.ROOTS.items()}
        with patch.object(r.preferences, "load", return_value={**r.preferences.DEFAULTS, "offerHost":True}):
            settings = r.configure({}, projects)
        self.assertEqual(len(settings["providerInstances"]), 6)
        self.assertFalse(any(v["enabled"] for v in settings["providerInstances"].values()))
        self.assertIsNone(settings["fallbackModelSelection"])
        for k, pid in projects.items():
            entry = settings["projectSettingsOverrides"][pid]
            providers = {i for i, v in entry["providerInstances"].items() if v["enabled"]}
            suffix = "-" + k
            self.assertEqual(providers, {"codex-host", "claudeAgent-host",
                                         "codex" + suffix, "claudeAgent" + suffix})
            self.assertEqual(entry["defaultRuntimeMode"], "approval-required")
            self.assertNotIn("defaultModelSelection", entry)
            for key in ("textGenerationModelSelection",
                        "sourceControlWriterModelSelection", "reviewGuideModelSelection"):
                self.assertEqual(entry[key]["instanceId"], "codex" + suffix)

    def test_upload_and_claim_isolation(self):
        r.remember(Path("/test/first"))
        r.remember(Path("/test/second"))
        extra = Path("/test/third")
        r.remember(extra)
        r.reload_routes()
        target = r.route_key(extra)
        with tempfile.TemporaryDirectory() as tmp, patch.object(r, "ATTACH", Path(tmp) / "in"), \
                sqlite3.connect(":memory:") as db:
            r.ATTACH.mkdir()
            db.executescript("""
              CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
              CREATE TABLE orchestration_v2_projection_threads(thread_id,project_id,deleted_at);
              CREATE TABLE orchestration_v2_projection_messages(thread_id,payload_json);
            """)
            routes = list(r.ROOTS)
            for k,root in zip(("a","b",target), r.ROOTS.values()):
                db.execute("INSERT INTO projection_projects VALUES (?,?,NULL)", (k, str(root)))
                db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?,?,NULL)", (k, k))
                db.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?,?)",
                           (k, '{"attachments":[{"id":"test-' + k + '"},{"id":"ambiguous"}]}'))
            for name in ("test-a.png", "test-b.csv", "test-b.csv.txt", "ambiguous.txt", "pending-a.png"):
                (r.ATTACH / name).write_text(name)
            (r.ATTACH / "test-a.link").symlink_to(r.ATTACH / "test-b.csv")
            scoped = "test-" + target + ".pdf"
            (r.ATTACH / scoped).write_text("sample")
            state = {}
            delivered = {}
            def capture(key,root,files,wanted,cache):
                self.assertEqual(r.ROOTS[key],root)
                delivered[key] = wanted
                cache[key] = True
            with patch.object(r,"publish_copy",side_effect=capture):
                r.publish(db,state)
                self.assertEqual(delivered,{routes[0]:{"test-a.png"},
                    routes[1]:{"test-b.csv","test-b.csv.txt"},target:{scoped}})
                db.execute("UPDATE orchestration_v2_projection_threads SET deleted_at='gone' WHERE project_id='b'")
                r.publish(db,state)
                self.assertFalse(delivered[routes[1]])
                (r.ATTACH / "test-a.png").unlink()
                r.publish(db,state)
                self.assertFalse(delivered[routes[0]])


if __name__ == "__main__":
    unittest.main()
