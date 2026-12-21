"""Wake authorization without a Docker daemon, T3 sessions or credentials."""
import contextlib
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(1,str(Path(__file__).resolve().parent.parent))
import launch
import projects
import routing as r
import t3
import wake
import web_hooks
from stacks import ControlError


class Wake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.root = home/"project"
        self.root.mkdir()
        home = home/"lab"
        home.mkdir()
        (home/"userdata").mkdir()
        self.route = r.route_key(self.root)
        self.instance = "codex-" + self.route
        self.payload = dict(environment="local",project="one",instance=self.instance,model="test-model")
        self.enterContext(patch.object(r,"LAB",home))
        self.enterContext(patch.object(r,"DATA",home))
        self.enterContext(patch.object(r,"roots",return_value={self.route:self.root}))
        self.enterContext(patch.object(r,"registered",return_value={str(self.root):"one"}))
        self.enterContext(patch.object(r,"node",return_value="/node"))
        self.enterContext(patch.object(projects,"paths",return_value={"opaque":self.root}))
        self.enterContext(patch.object(launch,"environment_id",return_value="local"))
        self.enterContext(patch.object(launch,"ready",return_value=True))
        self.enterContext(patch.object(t3,"lock",side_effect=lambda key:contextlib.nullcontext()))
        self.file=home/"userdata/settings.json"
        self.entry={"driver":"codex","enabled":False,"config":{"binaryPath":str(home/"bin"/self.instance)}}
        self.cfg={"providerInstances":{self.instance:self.entry},
                  "projectSettingsOverrides":{"one":{"providerInstances":{self.instance:{"enabled":True}}}}}
        self.file.write_text(json.dumps(self.cfg))
        self.enterContext(patch.object(wake,"_checked",{}))
        self.enterContext(patch.object(wake,"_needs_refresh",set()))
        self.enterContext(patch.object(wake,"_copied",{}))
        self.container=self.enterContext(patch.object(projects,"regular_container",return_value="cid"))
        self.sync=self.enterContext(patch.object(r,"signal_sync"))
        self.copy=self.enterContext(patch.object(r,"setup_copy"))
        self.run=self.enterContext(patch.object(sp,"run"))

    def test_bad_request_never_starts(self):
        for changes in ({"environment":"remote"},{"project":"two"},{"instance":"codex-host"},
                        {"instance":"codex-p"+"a"*20},{"prompt":"hello"},{"path":"/tmp"},
                        {"project":"../one"},{"project":None},{"instance":"claudeAgent-host"}):
            with self.assertRaises((ValueError, ControlError)):
                wake.prepare({**self.payload,**changes},Mock())
        self.entry["config"]["binaryPath"]="/bin/false"
        self.file.write_text(json.dumps(self.cfg))
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())
        self.container.assert_not_called()
        self.run.assert_not_called()

    def test_cold_then_warm_and_replacement(self):
        def cold(root, wake=False, on_start=None):
            if wake:
                on_start(root,"cid")
            return "cid"
        self.container.side_effect=cold
        auto=Mock()
        self.assertEqual(wake.prepare(self.payload,auto),{"ready":True,"started":True})
        auto.assert_called_once_with(self.root,"cid")
        self.copy.assert_called_once_with("cid",self.root)
        self.sync.assert_called_once_with(self.route)
        self.container.side_effect=None
        self.assertFalse(wake.prepare(self.payload,auto)["started"])
        self.assertEqual(self.run.call_count,1)
        self.container.return_value="different"
        wake.prepare(self.payload,auto)
        self.assertEqual(self.run.call_count,2)
        self.assertEqual(auto.call_count,1)
        self.assertEqual(self.sync.call_count,2)
        self.copy.assert_called_with("different",self.root)
        wake.prepare({**self.payload,"model":"other"},auto)
        self.assertEqual(self.run.call_count,3)

    def test_picker_refresh_survives_preheat_until_each_provider_succeeds(self):
        other = "claudeAgent-" + self.route
        pair = [self.instance, other]
        self.cfg["providerInstances"][other] = {"driver":"claudeAgent", "enabled":False,
            "config":{"binaryPath":str(r.LAB/"bin"/other)}}
        self.cfg["projectSettingsOverrides"]["one"]["providerInstances"][other] = {"enabled":True}
        self.file.write_text(json.dumps(self.cfg))
        wake._copied[self.route] = "cid"
        wake.require_refresh(pair)
        self.run.return_value.stdout = json.dumps({id_:["test-model"] for id_ in pair})
        for instance in pair:
            wake.preload("local",{"one":("cid",pair)})
            self.run.reset_mock()
            payload = {**self.payload,"instance":instance}
            wake.prepare(payload,Mock())
            check = json.loads(self.run.call_args.kwargs["input"])
            self.assertEqual((check["instance"],check["started"]), (instance,True))
            wake.prepare(payload,Mock())
            self.assertEqual(self.run.call_count,1,"Do not refresh again on a warm send")
        self.assertFalse(wake._needs_refresh)

    def test_running_container_first_send_does_not_force_discovery(self):
        wake.prepare(self.payload,Mock())
        self.assertFalse(json.loads(self.run.call_args.kwargs["input"])["started"])

    def test_failed_restart_check_invalidates_preloaded_models_even_for_same_id(self):
        self.run.return_value.stdout=json.dumps({self.instance:["test-model"]})
        wake.preload("local",{"one":("cid",[self.instance])})
        def resume(root, wake=False, on_start=None):
            on_start(root,"cid")
            return "cid"
        self.container.side_effect=resume
        self.run.side_effect=sp.TimeoutExpired("node",10)
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())
        self.container.side_effect=None
        self.run.side_effect=None
        wake.preload("local",{"one":("cid",[self.instance])})
        self.run.side_effect=sp.TimeoutExpired("node",10)
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())
        self.assertTrue(json.loads(self.run.call_args.kwargs["input"])["started"])
        self.run.side_effect=None
        wake.prepare(self.payload,Mock())
        self.assertNotIn(self.instance,wake._needs_refresh)

    def test_hint_never_starts_containers_or_scans_stopped_projects(self):
        with patch.object(wake,"schedule") as schedule:
            wake.sleeping(lambda:({},0),preheat=True)
            schedule.assert_called_once_with("local",{})
            wake.sleeping(lambda:({self.root:("name","cid")},1),preheat=True)
            schedule.assert_called_with("local",{"one":("cid",[self.instance])})
        self.container.assert_not_called()
        self.run.assert_not_called()

    def test_prepared_catalog_does_not_bypass_identity_or_age(self):
        self.run.return_value.stdout=json.dumps({self.instance:["test-model","alias"]})
        with patch.object(wake.time,"monotonic",return_value=100):
            wake.preload("local",{"one":("cid",[self.instance])})
            self.run.reset_mock()
            for name in ("test-model","alias"):
                wake.prepare({**self.payload,"model":name},Mock())
            self.run.assert_not_called()
            self.assertEqual(self.container.call_count,2)
            self.copy.assert_called_once_with("cid",self.root)
            self.entry["enabled"]=True
            self.file.write_text(json.dumps(self.cfg))
            with self.assertRaises(ControlError):
                wake.prepare(self.payload,Mock())
            self.entry["enabled"]=False
            self.file.write_text(json.dumps(self.cfg))
        with patch.object(wake.time,"monotonic",return_value=161):
            wake.prepare(self.payload,Mock())
        self.assertEqual(self.run.call_count,1)
        self.container.return_value="different"
        wake.prepare(self.payload,Mock())
        self.assertTrue(json.loads(self.run.call_args.kwargs["input"])["started"])

    def test_failure_during_preload_never_grants_readiness(self):
        self.run.side_effect=sp.TimeoutExpired("node",10)
        wake.preload("local",{"one":("cid",[self.instance])})
        self.assertFalse(wake._checked)
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())

    def test_journal_blocks_before_start(self):
        (r.LAB/"pending-import.json").touch()
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())
        self.container.assert_not_called()

    def test_retry_after_copy_failure(self):
        self.copy.side_effect=[OSError(),None]
        with self.assertRaises(OSError):
            wake.prepare(self.payload,Mock())
        self.assertTrue(wake.prepare(self.payload,Mock())["ready"])
        self.assertEqual(self.copy.call_count,2)
        self.sync.assert_called_once()

    def test_probe_view_does_not_wake(self):
        data=wake.sleeping(lambda:({},0))
        self.assertEqual(data["projects"],[{"id":"one","instances":[self.instance],"sleeping":True}])
        self.assertNotIn(str(self.root),json.dumps(data))
        self.assertFalse(wake.sleeping(lambda:({self.root:("name","id")},1))["projects"][0]["sleeping"])
        self.container.assert_not_called()
        self.run.assert_not_called()

    def test_control_files_never_go_into_an_automatic_mount(self):
        with patch.object(t3,"ROOT",self.root/"host-control"):
            with self.assertRaises(ControlError):
                wake.prepare(self.payload,Mock())
        self.container.assert_not_called()

    def test_wrong_container_or_unready_agent_blocks(self):
        self.container.side_effect=["cid","other"]
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())
        self.container.side_effect=None
        self.run.side_effect=sp.TimeoutExpired("node",70)
        with self.assertRaises(ControlError):
            wake.prepare(self.payload,Mock())

    def test_changed_release_refused(self):
        file=self.root/web_hooks.CHAT
        file.parent.mkdir()
        file.write_text("changed")
        with self.assertRaises(RuntimeError):
            web_hooks.build(self.root,web_hooks.HEAD)


if __name__=="__main__":
    unittest.main()
