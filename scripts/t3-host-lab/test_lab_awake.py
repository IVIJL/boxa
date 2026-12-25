"""Replay a detached T3 0.1.16 turn without network, a real Lab or Windows."""
import contextlib
import io
from pathlib import Path
import sqlite3
import subprocess as sp
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import launch
import lab_activity as activity
import lab_awake
import lab_lease as lease
import lab_daemon
import os
import routing


class Activity(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(routing, "DB", self.home / "db"))
        self.enterContext(patch.object(routing, "DATA", self.home))
        (self.home/"userdata").mkdir()
        self.conf = self.home/"userdata/settings.json"
        self.conf.write_text("{}")
        self.db = sqlite3.connect(routing.DB)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE orchestration_v2_projection_threads (thread_id,deleted_at,archived_at);
            CREATE TABLE orchestration_v2_projection_subagents
                (thread_id,status,completed_at,updated_at);
            CREATE TABLE orchestration_v2_projection_runs (status,completed_at);
            CREATE TABLE orchestration_v2_projection_provider_threads (thread_id,updated_at,payload_json);
            INSERT INTO orchestration_v2_projection_threads VALUES ('boxa',NULL,NULL);
            INSERT INTO orchestration_v2_projection_runs VALUES ('completed','23:08:32');
            INSERT INTO orchestration_v2_projection_subagents
                VALUES ('boxa','running',NULL,datetime('now','-50 seconds'));
        """)

    def test_idle_parent_active_child_then_end(self):
        self.assertTrue(activity.enabled())
        self.assertTrue(activity.lab_work())
        self.db.executescript("UPDATE orchestration_v2_projection_subagents SET status='completed';")
        self.assertFalse(activity.lab_work())
        self.db.executescript("UPDATE orchestration_v2_projection_runs SET status='waiting',completed_at=NULL;")
        self.assertFalse(activity.lab_work())
        self.db.executescript("UPDATE orchestration_v2_projection_runs SET status='running';")
        self.assertTrue(activity.lab_work())
        self.conf.write_text('{"keepAwakeWhileAgentsWork":false}')
        self.assertFalse(activity.enabled())

    def test_provider_only_pending_task_without_an_open_turn(self):
        self.db.executescript("""
            DELETE FROM orchestration_v2_projection_subagents;
            INSERT INTO orchestration_v2_projection_provider_threads
                VALUES ('boxa',datetime('now'),'{"pendingBackgroundTasks":[{"kind":"background_task"}]}');
        """)
        self.assertTrue(activity.lab_work())
        self.db.executescript("""
            UPDATE orchestration_v2_projection_provider_threads
            SET payload_json='{"pendingBackgroundTasks":[{"kind":"subagent","needsUserAction":true}]}';
        """)
        self.assertFalse(activity.lab_work())

    def test_abandoned_and_deleted(self):
        self.db.executescript("""
            UPDATE orchestration_v2_projection_subagents SET updated_at=datetime('now','-16 minutes');
        """)
        self.assertFalse(activity.lab_work())
        self.db.executescript("""
            UPDATE orchestration_v2_projection_subagents SET updated_at=datetime('now');
            UPDATE orchestration_v2_projection_threads SET deleted_at='gone';
        """)
        self.assertFalse(activity.lab_work())

    def test_no_project_data_or_shell_in_worker_check(self):
        with patch.object(sp, "run") as run:
            with self.assertRaises(ValueError):
                activity.has_job("--bad-id")
            run.assert_not_called()
            for rc, expected in ((0, True), (3, False)):
                run.return_value.returncode = rc
                self.assertIs(activity.has_job('a'*64), expected)
            run.return_value.returncode = 125
            with self.assertRaises(RuntimeError):
                activity.has_job('a'*64)
            args = run.call_args.args[0]
            self.assertEqual(args[:9], ["docker","exec","-u","node","-w","/","a"*64,"/usr/bin/python3","-IBS"])
            self.assertIs(run.call_args.kwargs["stdout"],sp.DEVNULL)

    def test_worker_check_matches_exact_module_and_adopted_jobs(self):
        for argv, result in [(b"/usr/bin/python3\0-m\0jobs.worker\0--watch\0",0),
                             (b"/usr/bin/python3.13\0-m\0jobs.worker\0test\0",0),
                             (b"sh\0-c\0python -m jobs.worker\0",3),
                             (b"python3\0-m\0jobs.cli\0",3)]:
            with patch("os.listdir", return_value=["self","18"]), \
                    patch("builtins.open", return_value=io.BytesIO(argv)), \
                    self.assertRaises(SystemExit) as exc:
                exec(activity.WORKER_CHECK, {})
            self.assertEqual(exc.exception.code,result)

    def test_job_in_second_box_after_one_disappears(self):
        with patch.object(sp, "check_output",return_value='a'*64+'\n'+'b'*64+'\n'), \
                patch.object(activity,"has_job",side_effect=[RuntimeError(),True]):
            self.assertTrue(activity.jobs(threading.Event()))


class Guard(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.guard = lab_awake.Guard()
        for module, name, value in [
            (activity, "enabled", True), (activity, "lab_work", True), (activity, "jobs", False),
            (lease, "mode", "terminal"), (lease, "find_daemon", "127.0.0.1"),
            (lease, "start_daemon", Mock(**{"poll.return_value":None})),
            (lease, "close_child", None), (lease, "release_daemon", None),
            (lease, "direct_hold", Mock(**{"poll.return_value":None})), (lease, "request", True),
        ]:
            setattr(self, name, self.enterContext(patch.object(module, name, return_value=value)))

    def test_terminal_owns_daemon_through_idle(self):
        self.guard.tick(0)
        self.guard.tick(10)
        self.guard.tick(30)
        self.lab_work.return_value = False
        self.guard.tick(40)
        self.guard.tick(50)
        self.start_daemon.assert_not_called()
        self.close_child.assert_not_called()
        self.assertEqual([x.args[1] for x in self.request.call_args_list],["busy","busy","idle"])
        self.assertEqual(self.jobs.call_count,1)
        self.assertEqual(len({x.args[2] for x in self.request.call_args_list}),1)

    def test_long_job_renews_until_worker_exits(self):
        self.lab_work.return_value = False
        self.jobs.return_value = True
        for now in range(0,1800,10):
            self.guard.tick(now)
        self.assertEqual(self.request.call_count,60)
        self.assertEqual(self.jobs.call_count,60)
        self.jobs.return_value = False
        self.guard.tick(1800)
        self.assertEqual(self.request.call_args.args[1],"idle")

    def test_owned_daemon_recovers_then_disabled(self):
        self.find_daemon.return_value = None
        self.guard.tick(0)
        self.start_daemon.assert_called_once()
        self.direct_hold.assert_called_once()
        self.find_daemon.return_value = "127.0.0.1"
        self.guard.tick(30)
        self.close_child.assert_called_once_with(self.direct_hold.return_value)
        self.enabled.return_value = False
        self.guard.tick(40)
        self.assertEqual(self.request.call_args.args[1],"idle")
        self.release_daemon.assert_called_once_with(self.start_daemon.return_value,False,False)

    def test_no_global_install_no_network_required(self):
        self.mode.return_value = None
        self.guard.tick(0)
        self.direct_hold.assert_called_once()
        self.start_daemon.assert_not_called()
        self.find_daemon.assert_not_called()
        self.lab_work.return_value = False
        self.guard.tick(15)
        self.close_child.assert_called_once_with(self.direct_hold.return_value)

    def test_short_outage_keeps_direct_hold_but_never_forever(self):
        self.mode.return_value = None
        self.guard.tick(0)
        self.lab_work.side_effect = sqlite3.OperationalError()
        self.jobs.side_effect = sp.TimeoutExpired("docker", 3)
        self.guard.tick(60)
        self.close_child.assert_not_called()
        self.guard.tick(lease.TTL)
        self.close_child.assert_called_once_with(self.direct_hold.return_value)

    def test_transient_probe_failure_never_kills_live_daemon(self):
        self.find_daemon.return_value = None
        for now in [0,60,120]:
            self.guard.tick(now)
        self.start_daemon.assert_called_once()
        self.release_daemon.assert_not_called()
        self.direct_hold.assert_called_once()
        self.start_daemon.return_value.poll.return_value = 1
        self.guard.tick(180)
        self.release_daemon.assert_called_once_with(self.start_daemon.return_value,False,False)
        self.assertEqual(self.start_daemon.call_count,2)

    def test_reacquisition_then_outage_still_expires(self):
        self.mode.return_value = None
        first = Mock(**{"poll.return_value":1})
        second = Mock(**{"poll.return_value":None})
        self.direct_hold.side_effect=[first,second]
        self.guard.tick(0)
        self.guard.tick(10)
        self.close_child.assert_called_once_with(first)
        self.lab_work.side_effect = sqlite3.OperationalError()
        self.guard.tick(10+lease.TTL)
        self.assertEqual(self.close_child.call_args.args,(second,))

    def test_global_mode_change_releases_owned_daemon_after_starting_fallback(self):
        for mode in ("system", "none", None):
            guard = lab_awake.Guard()
            self.mode.return_value = "terminal"
            self.find_daemon.return_value = None
            guard.tick(0)
            self.find_daemon.return_value = "127.0.0.1"
            guard.tick(30)
            self.mode.return_value = mode
            self.release_daemon.side_effect = lambda *_: self.assertIsNotNone(guard.direct)
            guard.tick(40)
            self.assertEqual(self.release_daemon.call_args.args[1:], (False, True))
            guard.tick(50)
            self.assertEqual(guard.direct is None, mode is not None)

    def test_simultaneous_global_and_lab_disable(self):
        self.find_daemon.return_value = None
        self.guard.tick(0)
        self.mode.return_value = None
        self.enabled.return_value = False
        self.guard.tick(10)
        self.release_daemon.assert_called_once_with(self.start_daemon.return_value,False,True)

    def test_waiting_for_an_answer_does_not_claim_a_lease(self):
        self.lab_work.return_value = False
        self.guard.tick(0)
        self.direct_hold.assert_not_called()
        self.request.assert_not_called()

    def test_shutdown_only_closes_owned_child(self):
        for mode, owned in (("system",False), ("none",False), ("terminal",True)):
            self.mode.return_value = mode
            self.find_daemon.return_value = None
            self.lab_work.return_value = False
            self.start_daemon.reset_mock()
            self.release_daemon.reset_mock()
            signal=threading.Event()
            self.jobs.side_effect=lambda *_: signal.set() or False
            with lab_awake.Guard() as guard:
                self.assertTrue(signal.wait(5))
                guard.close()
            self.assertEqual(self.start_daemon.called,owned)
            self.assertEqual(self.release_daemon.called,owned)
            if owned:
                self.assertEqual(self.release_daemon.call_args.args[1],True)


class Helpers(unittest.TestCase):
    def test_install_checks_files_without_starting_or_reconfiguring_anything(self):
        with patch.object(launch.t3, "is_wsl", return_value=True), \
                patch.object(launch, "private_runtime"), \
                patch.object(launch, "DATA", Path(__file__).parent), \
                patch.object(sp, "Popen") as start, patch.object(launch, "setup") as setup:
            launch.prepare()
            with tempfile.TemporaryDirectory() as tmp, patch.object(launch, "HERE", Path(tmp)):
                with self.assertRaises(FileNotFoundError):
                    launch.prepare()
                with self.assertRaises(FileNotFoundError):
                    launch.check_install()
            start.assert_not_called()
            setup.assert_not_called()

    def test_powershell_contract(self):
        with patch.object(lease.t3,"is_wsl",return_value=True), \
                patch.object(sp,"Popen") as run, \
                patch.dict(lease.os.environ,{"WSL_INTEROP":"test","WSLENV":"ignored"}):
            lease.start_daemon()
            args = run.call_args.args[0]
            self.assertEqual(args[0],lease.POWERSHELL)
            self.assertIn("$daemon.Kill()",args[-1])
            self.assertNotIn("Stop-Process",args[-1])
            self.assertIn("$_.SessionId -eq $loginSession",args[-1])
            self.assertIn("$daemon.HasExited",args[-1])
            self.assertIn("ReadToEndAsync",args[-1])
            self.assertIn("$word -ne 'stop'",args[-1])
            self.assertEqual(run.call_args.kwargs["env"],{"WSL_INTEROP":"test"})
            self.assertIs(run.call_args.kwargs["stdin"], sp.PIPE)
            lease.direct_hold()
            self.assertEqual(run.call_args.args[0][-1],lease.HOLD)

    def test_native_no_shell_or_shared_pid_lookup(self):
        with patch.object(lease.t3,"is_wsl",return_value=False), patch.object(sp,"Popen") as run:
            lease.direct_hold()
            self.assertEqual(run.call_args.args[0][0],"/usr/bin/systemd-inhibit")
            proc=Mock(stdin=None, **{"poll.return_value": None})
            lease.close_child(proc)
            proc.terminate.assert_called_once()
            proc=Mock()
            lease.close_child(proc)
            proc.stdin.close.assert_called_once()
            proc.kill.assert_not_called()

    def test_mode(self):
        home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(lease.os.environ,{"XDG_CONFIG_HOME":str(home)}))
        self.assertIsNone(lease.mode())
        (home/"boxa").mkdir()
        for enabled, optout, result in (("true","false","terminal"),("true","true",None),("false","false",None)):
            (home/"boxa/keep-awake.conf").write_text(f"enabled={enabled}\noptout={optout}\nautostart=terminal\n")
            self.assertEqual(lease.mode(),result)

    def test_loopback_service_and_distinct_sessions(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from urllib.parse import urlsplit, parse_qs

        requests = []
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                req = urlsplit(self.path)
                requests.append((req.path,parse_qs(req.query)))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"activeHolders":[],"isInhibited":false}'
                                 if req.path == '/v1/status' else b'{"status":"ok"}')

        with HTTPServer(("127.0.0.1",0), Server) as server, \
                patch.object(lease,"PORT",server.server_port), \
                patch.object(lease,"mode",return_value="terminal"), \
                patch.object(lease,"start_daemon") as start, \
                patch.object(activity,"enabled",return_value=True), \
                patch.object(activity,"lab_work",return_value=True), \
                contextlib.redirect_stdout(io.StringIO()):
            thread = threading.Thread(target=server.serve_forever,args=(.01,),daemon=True)
            thread.start()
            try:
                first,second = lab_awake.Guard(),lab_awake.Guard()
                first.tick(0)
                second.tick(0)
                first.release()
                second.release()
            finally:
                server.shutdown()
                thread.join(2)
            start.assert_not_called()
            own=[(p,q) for p,q in requests if p!="/v1/status"]
            self.assertEqual([p for p,q in own],["/v1/busy/t3-lab"]*2+["/v1/idle/t3-lab"]*2)
            self.assertEqual([q["session"][0] for p,q in own],
                             [first.session,second.session]*2)
            self.assertNotEqual(first.session,second.session)

    def test_no_follow_redirect_or_accept_unrelated_response(self):
        with patch.object(lease.http.client,"HTTPConnection") as ctor:
            conn=ctor.return_value
            response=conn.getresponse.return_value
            response.status=302
            self.assertFalse(lease.request("127.0.0.1","status",""))
            conn.request.assert_called_once_with("GET","/v1/status")
            response.status=200
            response.read.return_value=b'{"version":"example"}'
            self.assertFalse(lease.request("127.0.0.1","status",""))
            self.assertFalse(lease.request("127.0.0.1","busy","test"))


class DaemonLifecycle(unittest.TestCase):
    def follow(self, word, terminals, counts):
        child=Mock(**{"poll.return_value":None})
        child.wait.side_effect=sp.TimeoutExpired("stand-in",5)
        read,write=os.pipe()
        try:
            os.write(write,word)
            os.close(write)
            with patch.object(lab_daemon,"terminal",side_effect=terminals), \
                    patch.object(lab_daemon,"holders",side_effect=counts) as status:
                lab_daemon.follow(child,read)
                return status.call_count
        finally:
            os.close(read)

    def test_quit_or_handoff(self):
        self.assertEqual(self.follow(b"stop\n",[],[]),0)
        self.assertEqual(self.follow(b"quit\n",[False],[]),0)
        self.assertEqual(self.follow(b"quit\n",[True,True,False,False],[1,0]),2)
        self.assertEqual(self.follow(b"",[False,False],[1,0]),2)
        self.assertEqual(self.follow(b"",[False]*24,[None]*24),24)

    def test_lost_bind(self):
        child=Mock(**{"poll.return_value":1})
        lab_daemon.follow(child,-1)
        child.wait.assert_not_called()

    def test_pipe_signal_and_no_kill_on_handoff(self):
        force=Mock()
        lease.release_daemon(force,False,True)
        force.stdin.write.assert_called_once_with(b"stop\n")
        for quitting in (True,False):
            proc=Mock()
            lease.release_daemon(proc,quitting)
            self.assertEqual(proc.stdin.write.called,quitting)
            if quitting:
                proc.stdin.write.assert_called_once_with(b"quit\n")
            proc.stdin.close.assert_called_once()
            proc.kill.assert_not_called()
        proc=Mock()
        proc.stdin.write.side_effect=BrokenPipeError()
        proc.stdin.close.side_effect=BrokenPipeError()
        lease.release_daemon(proc,True)
        proc.kill.assert_not_called()

    def test_eof_from_lost_picker_terminates_only_owned_child(self):
        read,write=os.pipe()
        os.close(write)
        try:
            proc=Mock(**{"poll.return_value":None})
            with patch.object(lab_daemon.sys,"stdin",Mock(**{"fileno.return_value":read})), \
                    patch.object(lab_daemon.sp,"Popen",return_value=proc), \
                    patch.object(lab_daemon,"terminal",return_value=False), \
                    patch.object(lab_daemon,"holders",return_value=0):
                lab_daemon.main()
            proc.terminate.assert_called_once()
            proc.wait.assert_called_once_with(timeout=3)
        finally:
            os.close(read)
