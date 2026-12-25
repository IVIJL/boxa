"""Offline checks for independent Job leases. No real relay or daemon."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from jobs import worker


class Lease(unittest.TestCase):
    def test_unreachable_then_recovers_and_stops(self):
        stop = Mock()
        stop.is_set.side_effect = [False,False,True]
        with patch.object(worker.http.client, "HTTPConnection") as server:
            conn = server.return_value
            conn.request.side_effect = [OSError(), None]
            worker._awake_lease(stop)
        self.assertEqual(conn.request.call_count,2)
        self.assertEqual(conn.request.call_args_list[0],conn.request.call_args_list[1])
        self.assertEqual(conn.close.call_count,2)
        server.assert_called_with("127.0.0.1",17777,timeout=0.5)
        self.assertEqual(conn.request.call_args.args[0],"GET")
        self.assertRegex(conn.request.call_args.args[1],r"^/v1/busy/job\?session=[a-f0-9]{24}&ttl=120&src=worker$")
        self.assertLess(stop.wait.call_args.args[0],120)

    def test_concurrent_workers_get_different_leases(self):
        with patch.object(worker.http.client,"HTTPConnection") as server:
            stop=Mock()
            stop.is_set.side_effect=[False,True,False,True]
            worker._awake_lease(stop)
            worker._awake_lease(stop)
            first,second=server.return_value.request.call_args_list
            self.assertNotEqual(first,second)

    def test_only_installed_container_store_starts_client(self):
        for root,container,expected in [("/tmp/fixture", True, False),
                ("/home/node/.local/state/boxa/jobs",False,False),
                ("/home/node/.local/state/boxa/jobs",True,True)]:
            monitor = worker._Monitor(Mock(root=root),"test",123)
            monitor.stop.set()
            with patch.object(worker.os.path,"isfile",return_value=container), \
                    patch.object(worker.threading,"Thread") as thread:
                monitor.run()
                self.assertEqual(thread.called,expected)
                if expected:
                    thread.assert_called_once_with(target=worker._awake_lease,
                                                   args=(monitor.stop,),daemon=True)
