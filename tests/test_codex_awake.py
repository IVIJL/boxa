"""Offline Codex lease tests. No real CLI, daemon, or shared agent config."""
import hashlib
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import tomllib
import unittest
from unittest.mock import Mock, patch, call
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/hooks/boxa-codex-awake.py"
spec = importlib.util.spec_from_file_location("awake", SCRIPT)
awake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(awake)


class Activity(unittest.TestCase):
    def test_delivery(self):
        hooks = tomllib.loads((ROOT / "managed-settings/codex/managed_config.toml").read_text())["hooks"]
        for name in ("Stop", "Interrupt", "SessionEnd", "UserPromptSubmit", "PreToolUse"):
            hook = hooks[name][0]["hooks"][0]
            self.assertEqual(hook["command"], "/usr/bin/python3 -I /usr/local/bin/" + SCRIPT.name)
            self.assertEqual(hook["type"], "command")
        self.assertIn("SessionStart", hooks)
        self.assertIn("PostToolUse", hooks)
        self.assertIn("COPY --chmod=644 scripts/hooks/" + SCRIPT.name + " /usr/local/bin/", (ROOT/"Dockerfile").read_text())

    def test_host_or_app_server_noop(self):
        with patch.object(awake.os, "getppid", return_value=42), \
                patch.object(Path, "read_text", return_value="codex"), \
                patch.object(Path, "read_bytes", return_value=b"codex\x00app-server\x00--listen\x00stdio://"):
            self.assertIsNone(awake.owner())
        with patch.object(awake, "owner") as owner:
            awake.notify("test", {"session_id": "", "hook_event_name":"UserPromptSubmit"})
            awake.notify("test", {"session_id":"x", "hook_event_name":"SessionStart"})
            owner.assert_not_called()

    def test_loopback_only_and_daemon_failure_is_silent(self):
        with patch.object(awake.http.client, "HTTPConnection") as conn:
            conn.return_value.request.side_effect = OSError("down")
            awake.signal_daemon("project & one", True)
            conn.assert_called_once_with("127.0.0.1", 17777, timeout=1)
            method, value = conn.return_value.request.call_args.args
            parts = urlsplit(value)
            self.assertEqual((method,parts.path), ("GET","/v1/busy/codex"))
            self.assertEqual(parse_qs(parts.query)["session"], ["project & one"])
            conn.return_value.close.assert_called_once()

    def test_long_turn_overlap_interrupt_and_owner_exit(self):
        # Drive the monitor's deadlines and process-exit notification explicitly.
        events = [b"+a", None, b"*sub", b"-a", None, b"+b", b"-a", None, b"-b", b"+c", b"!"]
        with patch.object(awake, "signal_daemon") as send:
            inbox, process = Mock(), object()
            inbox.recv.side_effect = [e for e in events if e]
            with patch("select.select", side_effect=[([inbox] if e else [],[],[]) for e in events]) as wait:
                awake.monitor(inbox, process, "test")
            self.assertEqual(send.call_args_list, [call("test", e) for e in
                             [True,True,True,False,True,True,False,True,False]])
            self.assertTrue(all(c.args[-1] == 90 for c in wait.call_args_list))
            send.reset_mock()
            inbox.recv.side_effect = [b"+a"]
            with patch("select.select", side_effect=[([inbox],[],[]),([process],[],[])]):
                awake.monitor(inbox, process, "test")
            self.assertEqual(send.call_args_list,[call("test",True),call("test",False)])

    def test_sessions_have_separate_channels_and_no_prompt_is_sent(self):
        def event(name, session):
            awake.notify("project", {"session_id":session, "turn_id":"turn", "hook_event_name":name,
                                     "prompt":"private text"})
        with patch.object(awake, "owner", return_value=os.getpid()), \
                patch.object(subprocess, "Popen") as start:
            channels = []
            def retain(*args, pass_fds, **kwargs):
                sock = socket.fromfd(pass_fds[0],socket.AF_UNIX,socket.SOCK_DGRAM)
                self.addCleanup(sock.close)
                sock.settimeout(.5)
                channels.append(sock)
            start.side_effect = retain
            event("Stop", "no worker")
            event("UserPromptSubmit", "a")
            event("PreToolUse", "a")
            event("UserPromptSubmit", "b")
            event("Interrupt", "a")
            event("SessionEnd", "b")
            self.assertEqual(start.call_count, 2)
            self.assertNotEqual(*(c.args[0][-1] for c in start.call_args_list))
            digest = hashlib.sha256(b"turn").digest()
            for sock, kinds in zip(channels, ("+*-", "+!")):
                for kind in kinds:
                    self.assertEqual(sock.recv(128), kind.encode() + digest)
            self.assertNotIn("private text", str(start.call_args_list))


if __name__ == "__main__":
    unittest.main()
