"""Exercise the actual Lab provider launcher with a stand-in for docker exec."""
import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import launch

ENDPOINT = "http://127.0.0.1:39830/mcp"
T3 = {"url": ENDPOINT, "http_headers": {"Authorization": "Bearer fixture"}}
EXTRA = {"command": "boxa-mcp-run", "args": ["boxa-docs"]}
# T3's own relay keeps the owner's server name but not the server.
RELAY = {"type": "http", "url": ENDPOINT + "/up/~0f3c", "headers": {"Authorization": "Bearer fixture"}}
OTHER = {"type": "http", "url": "http://127.0.0.1:8080/mcp"}
CLAUDE = {"mcpServers": {"t3-code": {"type": "http", "url": ENDPOINT},
                         "boxa-docs": EXTRA}}

# Run in a child because launch.agent replaces the launcher with docker.
DRIVER = """
import sys, os, json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import launch
key,kind="ptest",sys.argv[2]
launch.ROOTS[key]=Path.cwd()
launch.routing.INSTANCES[key,kind]=kind+"-"+key
launch.container=lambda _: "test-container"
launch.agent(key,kind,sys.argv[3:])
"""
FAKE_DOCKER = """#!/usr/bin/python3 -I
import json,sys
print(json.dumps(sys.argv[1:]),flush=True)
if "--version" not in sys.argv:
    for frame in sys.stdin.buffer:
        sys.stdout.buffer.write(frame)
        sys.stdout.buffer.flush()
"""

def frame(data):
    return json.dumps(data).encode()+b"\n"


class LabMcp(unittest.TestCase):
    def run_agent(self, kind, args, data=b""):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/"docker"
            binary.write_text(FAKE_DOCKER)
            binary.chmod(0o700)
            proc = sp.run([sys.executable, "-IBc", DRIVER, str(HERE), kind, *args],
                          input=data, capture_output=True, timeout=8, cwd=tmp, check=False,
                          env={"HOME": tmp, "PATH": tmp + os.pathsep + os.defpath})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            header, output = proc.stdout.split(b"\n", 1)
            argv = json.loads(header)
            self.assertEqual(argv[:4], ["exec","-i","-u","node"])
            index = argv.index("test-container")
            self.assertEqual(argv[index+1], "/home/node/.local/bin/"+kind)
            return argv[index+2:], output

    def test_codex_start_resume_fork_leave_other_tools_and_messages_alone(self):
        args = ["app-server", "-c", "thread_unload_delay_secs=0"]
        keep = {"mcp_servers.boxa-docs": EXTRA, "mcp_servers.t3-code-other": EXTRA,
                "features.async_compaction": True}
        config = {**keep, "mcp_servers.t3-code": T3, "mcp_servers.t3-code-direct": T3}
        methods = ["thread/start","thread/resume","thread/fork"]
        frames = [{"id": i, "method": m, "params": {"config": config, "cwd": "/sample"}}
                  for i,m in enumerate(methods)]
        # A prompt can quote a config. Long frames routinely carry image data.
        tail = frame({"method":"turn/start","params":{"input":["a"*150000,config]}})
        tail += b'{"id": 5, "result":{"value":"t3-code"}}\n'
        given = b"".join(map(frame,frames)) + tail
        argv, output = self.run_agent("codex",args,given)
        self.assertEqual(argv,args)
        first = output.split(b"\n",len(frames))
        for expected, line in zip(frames,first):
            expected["params"]["config"] = keep
            self.assertEqual(json.loads(line),expected)
        self.assertEqual(first[-1],tail)

    def test_claude_sdk_args_and_server_updates(self):
        args = ["--input-format","stream-json","--mcp-config",json.dumps(CLAUDE),
                "--permission-mode","default"]
        update = {"type":"control_request","request_id":"r",
                  "request":{"subtype":"mcp_set_servers","servers":CLAUDE["mcpServers"]}}
        user = frame({"type":"user","message":{"content":"t3-code"}})
        argv, output = self.run_agent("claude", args, frame(update)+user)
        self.assertEqual(argv[:3],args[:3])
        self.assertEqual(json.loads(argv[3]),{"mcpServers":{"boxa-docs":EXTRA}})
        self.assertEqual(argv[4:],args[4:])
        changed, rest = output.split(b"\n",1)
        update["request"]["servers"] = {"boxa-docs":EXTRA}
        self.assertEqual(json.loads(changed),update)
        self.assertEqual(rest,user)

    def test_relayed_owner_servers_never_carry_the_t3_bearer_into_boxa(self):
        keep = {"boxa-docs": EXTRA, "local": OTHER}
        for request, key in [({"subtype":"mcp_set_servers"},"servers"), ({"subtype":"initialize"},"mcpServers")]:
            sent = {"type":"control_request","request_id":"r","request":{**request,key:{"my-tool":RELAY,**keep}}}
            args = ["--input-format=stream-json"]
            _, output = self.run_agent("claude",args,frame(sent))
            self.assertNotIn(b"Bearer",output)
            self.assertEqual(json.loads(output)["request"],{**request,key:keep})
        relay = {"url":RELAY["url"],"http_headers":RELAY["headers"]}
        config = {"mcp_servers.my-tool":relay,"mcp_servers.boxa-docs":EXTRA,"model_reasoning_effort":"high"}
        _, output = self.run_agent("codex",["app-server"],
                                   frame({"id":1,"method":"thread/start","params":{"config":config}}))
        self.assertNotIn(b"Bearer",output)
        del config["mcp_servers.my-tool"]
        self.assertEqual(json.loads(output)["params"]["config"],config)
        text = frame({"type":"user","message":{"content":RELAY["url"]}})
        self.assertEqual(self.run_agent("claude",["--input-format=stream-json"],text)[1],text)

    def test_malformed_registration_stops_the_input_stream(self):
        for kind, args in [("codex", ["app-server"]), ("claude", ["--input-format=stream-json"])]:
            data = b'{"t3-code":\n' + frame({"value": "should not arrive"})
            self.assertEqual(self.run_agent(kind, args, data), (args, b""))

    def test_empty_claude_registration_and_unrelated_flags(self):
        only = json.dumps({"mcpServers":{"t3-code":T3}})
        keep = ["--mcp-config","/tmp/other.json","--version"]
        args = ["--mcp-config="+only,*keep]
        self.assertEqual(self.run_agent("claude",args),(keep,b""))
        raw = frame({"method":"thread/start","params":{"config":{"mcp_servers.t3-code":T3}}})
        self.assertEqual(self.run_agent("codex",["exec","-"],raw),(["exec","-"],raw))

    def test_provider_exit_does_not_wait_for_an_open_input_pipe(self):
        # T3 can keep stdin open after a provider has already exited.
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/"docker"
            binary.write_text("#!/bin/sh\nexit 17\n")
            binary.chmod(0o700)
            with sp.Popen([sys.executable, "-IBc", DRIVER, str(HERE), "codex", "app-server"],
                          stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, cwd=tmp,
                          env={"HOME": tmp, "PATH": tmp + os.pathsep + os.defpath}) as child:
                self.assertEqual(child.wait(timeout=5), 17)
                import select
                self.assertTrue(select.select([child.stderr], [], [], 3)[0])
                self.assertEqual(child.stderr.read(), b"")

    def test_host_launch_is_untouched(self):
        for kind,args in [("claude",["--mcp-config",json.dumps(CLAUDE)]),("codex",["app-server"])]:
            with patch.object(launch,"ROOTS",{"test":Path.cwd()}), \
                 patch.object(launch.preferences,"load",return_value={"offerHost":True}), \
                 patch.object(launch.routing,"host_binary",return_value=Path("/host")/kind), \
                 patch.dict(os.environ), patch.object(os,"execv",side_effect=SystemExit) as exe:
                with self.assertRaises(SystemExit):
                    launch.agent("host",kind,args)
                exe.assert_called_once_with(Path("/host")/kind,["/host/"+kind,*args])


if __name__ == "__main__":
    unittest.main()
