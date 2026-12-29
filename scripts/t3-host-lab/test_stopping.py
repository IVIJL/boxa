"""Offline checks for the stops of verified Containers. The CLI is a small
script and `docker` a stand-in. No Docker, no live processes of the user."""
import contextlib
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import picker
import stopping
from stopping import (STOPPED, GONE, ERRORS, RUNNING, CHANGED, UNVERIFIED, SKIPPED, UNTOUCHED,
                      ControlError, Problem)
import t3
import t3_web

ID = "a"*64
START = "2026-12-29T08:00:00.123456789Z"


class Cli(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.enterContext(patch.object(t3, "ROOT", self.home))

    def cli(self, body):
        file = self.home / "docker-run.sh"
        file.write_text(f'#!/bin/bash\nr() {{ printf "boxa-stop 1 {ID} %s\\n" "$*"; }}\n{body}\n')
        file.chmod(0o755)
        return stopping.run_cli("boxa-app", ID, START)

    def test_only_one_valid_last_result_counts(self):
        self.assertEqual(self.cli('printf "%s\\n" "$@" > "${0%/*}/args"; echo noise >&2; r step check; r result stopped'),
                         ("stopped", 0))
        self.assertEqual((self.home / "args").read_text().split(),
                         ["stop", "app", "--expect-id", ID, "--expect-started", START])
        self.assertEqual(self.cli("r result stopped-errors; exit 1"), ("stopped-errors", 1))
        for bad in ("exit 0", "r step check", "r result stopped; r step remove", "r result stopped; r result stopped",
                    "r result fine", "echo hello; r result stopped", "r result stopped; echo",
                    f"echo boxa-stop 1 {'b'*64} result stopped", "r result stopped | tr -d '\\n'",
                    "head -c 5000 /dev/zero; r result stopped", "r long x 1; r result stopped"):
            with self.subTest(bad):
                self.assertIsNone(self.cli(bad)[0])

    def test_what_is_left_of_the_browser_session_is_a_typed_warning(self):
        def run(body):
            with patch.object(stopping, "RECORD", stopping.Record()) as record:
                record.begin("stop", [(Path("/p/app"), ("boxa-app", ID, START))])
                result = self.cli(body)
                record.finish(True)
                with patch.object(stopping, "KEEP", -1):
                    kept = record.view()["operation"] is not None
                return result, record.view()["operation"]["rows"][0]["warnings"], kept
        self.assertEqual(run("r step prepare; r result stopped"), (("stopped", 0), [], False))
        self.assertEqual(run("echo '/secret path' >&2; r browser processes; r browser firewall-rule; "
                             "r browser processes; r step outer; r result stopped"),
                         (("stopped", 0), ["processes", "firewall-rule"], True))
        # Old files are no open access, so their warning ends with the operation.
        for word, kept in (("display-grant", True), ("unknown", True), ("files", False), ("files-unknown", False)):
            self.assertEqual(run(f"r browser {word}; r result stopped"), (("stopped", 0), [word], kept))
        for bad in ("r browser", "r browser /secret", "r browser files x", "r browser files,processes"):
            with self.subTest(bad):
                (word, _), warnings, _ = run(bad + "; r result stopped")
                self.assertEqual((word, warnings), (None, []))
        self.assertIsNone(run("r result stopped; r browser files")[0][0])

    def test_the_end_of_the_cli_counts_and_not_the_end_of_the_pipe(self):
        start = time.monotonic()
        self.assertEqual(self.cli("r result stopped; sleep 3 & exit 0"), ("stopped", 0))
        self.assertLess(time.monotonic() - start, 2)
        # A closed pipe is no result either.
        self.assertEqual(self.cli("exec >&-; sleep .1; exit 0"), (None, 0))

    def test_the_warning_arrives_while_the_cli_still_works(self):
        name = "boxa-app"
        with patch.object(stopping, "RECORD", stopping.Record()) as record:
            record.begin("stop", [(Path("/p/app"), (name, ID, START))])
            results = []
            work = threading.Thread(target=lambda: results.append(self.cli(
                'echo "secret noise" >&2; r step inner; r long 757 500; '
                'while [ ! -e "${0%/*}/go" ]; do sleep .02; done; r result stopped')))
            work.start()
            try:
                limit = time.monotonic() + 5
                while time.monotonic() < limit and not record.view()["operation"]["rows"][0]["long"]:
                    time.sleep(.01)
                row = record.view()["operation"]["rows"][0]
                self.assertEqual((results, row["text"]), ([], "Zastavují se vnitřní služby…"))
                self.assertRegex(row["long"], "až 757 s.*až 500 s.*480 s")
                self.assertNotIn("secret", json.dumps(row))
            finally:
                (self.home / "go").touch()
                work.join()
            self.assertEqual(results, [("stopped", 0)])

    def row_after_a_stop(self):
        with patch.object(stopping, "RECORD", stopping.Record()) as record, \
                patch.object(stopping, "shared") as shared:
            with self.assertRaises(ControlError):
                stopping.stop_many("stop", [(Path("/p/app"), ("boxa-app", ID, START))],
                                   lambda root, expected, gate: stopping.stop(*expected, gate.start), lambda *_: True)
            shared.assert_not_called()
            return record.view()["operation"]["rows"][0]

    def test_a_cli_that_did_not_start_changed_nothing(self):
        row = self.row_after_a_stop()   # there is no docker-run.sh
        self.assertEqual((row["state"], row["text"], row["check"]),
                         (UNTOUCHED, "Příkaz boxa se nepodařilo spustit.", ""))

    def test_an_error_after_the_start_of_the_cli_is_never_untouched(self):
        file = self.home / "docker-run.sh"
        file.write_text('#!/bin/bash\ntouch "${0%/*}/started"\nexec sleep 30\n')
        file.chmod(0o755)
        runs = []
        def broken(*_):
            limit = time.monotonic() + 5
            while time.monotonic() < limit and not (self.home / "started").exists():
                time.sleep(.01)
            raise OSError("no more descriptors")
        def end(proc, real=stopping._end):
            real(proc)
            runs.append(list(stopping._session(proc.pid)))
        with patch.object(stopping.select, "select", side_effect=broken), \
                patch.object(stopping, "_end", side_effect=end):
            row = self.row_after_a_stop()
        self.assertTrue((self.home / "started").exists())
        self.assertEqual(runs, [[]])
        self.assertEqual((row["state"], row["check"]),
                         (UNVERIFIED, "docker inspect -f '{{.State.Status}}' " + ID))

    def test_judge(self):
        same, other = f"{ID} ", "b"*64 + " "
        for word, status, listed, state in (
                ("stopped", 0, "", STOPPED), ("gone", 0, "", GONE), ("stopped-errors", 1, "", ERRORS),
                ("stopped", 1, "", ERRORS), (None, 0, "", UNVERIFIED), (None, None, "", UNVERIFIED),
                ("unknown", 1, "", UNVERIFIED), ("stopped", 0, same + "running", UNVERIFIED),
                ("stopped", 0, OSError(), UNVERIFIED), (None, None, same + "running", UNVERIFIED),
                ("refused", 1, same + "running", RUNNING), ("no-grace", 1, same + "running", RUNNING),
                ("no-helper", 1, same + "running", RUNNING), ("refused", 1, same + "exited", UNVERIFIED),
                ("changed", 1, same + "running", CHANGED), ("changed", 1, OSError(), CHANGED),
                ("stopped", 0, other + "running", CHANGED), (None, None, other + "running", CHANGED)):
            with self.subTest(word=word, status=status, listed=listed), \
                    patch.object(t3, "output", side_effect=[listed]):
                self.assertEqual(stopping.judge("boxa-app", ID, word, status)[0], state)


class Many(unittest.TestCase):
    def setUp(self):
        self.record = self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
        self.shared = self.enterContext(patch.object(stopping, "shared", return_value=True))
        self.targets = [(Path("/p")/name, ("boxa-"+name, str(n)*64, START)) for n, name in enumerate("abcdef")]
        self.done = []

    def stop(self, root, expected):
        self.done.append(root.name)
        return STOPPED

    def run_all(self, stop=None, admit=lambda *_: True, **kwargs):
        stop = stop or self.stop
        return stopping.stop_many("stopAll", self.targets, lambda root, expected, gate: stop(root, expected),
                                  admit, **kwargs)

    def rows(self):
        return [row["state"] for row in self.record.view()["operation"]["rows"]]

    def test_three_at_once_and_one_shared_cleanup(self):
        meet, lock, now, most = threading.Barrier(3, timeout=5), threading.Lock(), [0], [0]
        def stop(root, expected):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            meet.wait()     # passes only when three run together
            time.sleep(.02)
            with lock:
                now[0] -= 1
            return STOPPED
        self.shared.side_effect = lambda: self.assertEqual(now, [0]) or True
        self.assertEqual(set(self.run_all(stop).values()), {STOPPED})
        self.assertEqual(most, [3])
        self.shared.assert_called_once_with()
        view = self.record.view()["operation"]
        self.assertTrue(view["ok"] and view["done"])

    def test_stop_all_goes_on_after_a_problem_and_skips_a_changed_one(self):
        def stop(root, expected):
            if root.name == "a":
                raise Problem(UNVERIFIED)
            if root.name == "b":
                raise RuntimeError("secret /path")
            return ERRORS if root.name == "c" else GONE if root.name == "d" else STOPPED
        with self.assertRaises(ControlError) as error:
            self.run_all(stop, lambda root, _: root.name != "f")
        self.assertEqual(self.rows(), [UNVERIFIED, UNTOUCHED, ERRORS, GONE, STOPPED, SKIPPED])
        self.assertRegex(str(error.exception), "nezdařil u a, b, c.*Vynecháno.*f")
        self.assertNotIn("secret", str(error.exception) + json.dumps(self.record.view()))
        self.shared.assert_called_once_with()

    def test_halt_closes_the_admission_and_lets_started_work_end(self):
        failed, started = threading.Event(), threading.Barrier(3, timeout=5)
        def stop(root, expected):
            started.wait()
            if root.name == "b":
                failed.set()
                raise Problem(RUNNING)
            self.assertTrue(failed.wait(5))
            time.sleep(.05)
            return self.stop(root, expected)
        with self.assertRaisesRegex(ControlError, "nezdařil u b.*Nedotčené Boxy · d, e, f"):
            self.run_all(stop, halt=True)
        self.assertEqual((sorted(self.done), self.rows()),
                         (["a", "c"], [STOPPED, RUNNING, STOPPED, UNTOUCHED, UNTOUCHED, UNTOUCHED]))

    def test_a_failure_during_a_slow_check_of_the_next_target(self):
        real, before = self.record.settle, []
        def run(halt):
            self.done, failed, checking = [], threading.Event(), threading.Event()
            meet = threading.Barrier(3, timeout=5)
            def settle(name, *args):
                real(name, *args)
                if name == "boxa-a":
                    failed.set()
            def admit(root, _):
                if root.name == "b" and not checking.is_set():
                    checking.set()
                    self.assertTrue(failed.wait(5))
                    before.append(self.rows()[:2])
            def stop(root, expected):
                if root.name == "a":
                    self.assertTrue(checking.wait(5))
                    raise Problem(UNVERIFIED)
                if root.name in "bcd":
                    meet.wait()     # three still run together
                return self.stop(root, expected)
            with patch.object(self.record, "settle", side_effect=settle), self.assertRaises(ControlError):
                self.run_all(stop, admit, halt=halt)
        run(halt=True)
        self.assertEqual((self.done, self.rows()), ([], [UNVERIFIED] + [UNTOUCHED]*5))
        run(halt=False)
        self.assertEqual((sorted(self.done), self.rows()), (list("bcdef"), [UNVERIFIED] + [STOPPED]*5))
        self.assertEqual(before, [[UNVERIFIED, "queued"]]*2)

    def test_the_last_look_at_the_gate_is_right_before_the_process(self):
        checked, failed, began = threading.Event(), threading.Event(), []
        real = self.record.settle
        def settle(name, *args):
            real(name, *args)
            if name == "boxa-a":
                failed.set()
        def stop(root, expected, gate):
            gate.check(root, expected)
            if root.name == "a":
                self.assertTrue(checked.wait(5))
                raise Problem(UNVERIFIED)
            checked.set()       # every check of b has passed
            self.assertTrue(failed.wait(5))
            return stopping.stop(*expected, gate.start)
        def popen(*args, **_):
            began.append(args)
            raise OSError()
        with patch.object(self.record, "settle", side_effect=settle), \
                patch.object(stopping.sp, "Popen", side_effect=popen), \
                self.assertRaisesRegex(ControlError, "Nedotčené Boxy · b"):
            stopping.stop_many("quit", self.targets[:2], stop, lambda *_: True, halt=True)
        self.assertEqual((began, self.rows()), ([], [UNVERIFIED, UNTOUCHED]))

    def test_an_unexpected_end_closes_the_record_with_an_error(self):
        self.shared.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_all()
        view = self.record.view()["operation"]
        self.assertEqual((view["done"], view["ok"]), (True, False))
        self.assertIn("nečekaně", view["note"])

    def test_halt_after_an_admission_error(self):
        admit = iter([True, ControlError("Job běží."), True])
        def check(*_):
            answer = next(admit)
            if isinstance(answer, Exception):
                raise answer
        with self.assertRaisesRegex(ControlError, "Job běží.*Nedotčené Boxy · c, d, e, f"):
            self.run_all(admit=check, halt=True)
        self.assertEqual(self.done, ["a"])

    def test_nothing_ended_leaves_the_shared_services(self):
        def stop(*_):
            raise Problem(CHANGED)
        with self.assertRaises(ControlError):
            self.run_all(stop)
        self.shared.assert_not_called()

    def test_unclear_shared_services_are_said(self):
        self.shared.return_value = False
        with self.assertRaisesRegex(ControlError, "Traefik"):
            self.run_all()
        view = self.record.view()["operation"]
        self.assertIn("Traefik", view["note"])
        self.assertFalse(view["ok"])


class Progress(unittest.TestCase):
    def test_the_picker_answers_during_a_stop_without_docker(self):
        entered, release = threading.Event(), threading.Event()
        def stop(name, cid, started):
            stopping.RECORD.running(name, stopping.STEPS["inner"] + "…")
            entered.set()
            release.wait(5)
            return STOPPED
        target = (Path("/p/app"), ("boxa-app", ID, START))
        with ThreadingHTTPServer(("127.0.0.1", 0), picker.Handler) as server, \
                patch.object(stopping, "RECORD", stopping.Record()) as record, \
                patch.object(stopping, "shared", return_value=True), \
                patch.object(t3, "output", side_effect=AssertionError("no Docker here")), \
                patch.object(stopping.sp, "Popen", side_effect=AssertionError("no process here")):
            control = server.control = t3_web.Control(b"test")
            control.sessions = "session"
            serving = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            serving.start()

            def ask(body, **headers):
                fields = {"Origin": picker.ORIGIN, "Content-Type": "application/json", "X-Boxa": "session"}
                with contextlib.closing(http.client.HTTPConnection(*server.server_address, timeout=8)) as conn:
                    conn.request("POST", "/progress", body=json.dumps(body), headers={**fields, **headers})
                    answer = conn.getresponse()
                    return answer.status, json.loads(answer.read())
            try:
                self.assertEqual(ask({"seen": -1}), (200, {"version": 0, "operation": None}))
                self.assertEqual(ask({"seen": 0}, Origin="null")[0], 403)
                self.assertEqual(ask({"seen": 0}, **{"X-Boxa": "other"})[0], 401)
                for bad in ({}, {"seen": True}, {"seen": "1"}, {"seen": 1, "id": 1}):
                    self.assertEqual(ask(bad)[0], 400)
                before = record.id
                with control.maintenance, control.start, control.start:
                    work = threading.Thread(target=stopping.stop_many, args=(
                        "stop", [target], lambda root, expected, gate: stop(*expected), lambda *_: True))
                    work.start()
                    self.assertTrue(entered.wait(5))
                    status, view = ask({"seen": -1})
                    row = view["operation"]["rows"][0]
                    self.assertEqual((status, row["name"], row["container"], row["state"], row["text"]),
                                     (200, "app", ID, "working", "Zastavují se vnitřní služby…"))
                    self.assertNotIn("/p/app", json.dumps(view))
                    # The change itself wakes the waiting request, not a timer.
                    late = threading.Timer(.2, release.set)
                    late.start()
                    start = time.monotonic()
                    while not view["operation"]["done"]:
                        status, view = ask({"seen": view["version"]})
                    self.assertLess(time.monotonic() - start, 3)
                    work.join()
                self.assertTrue(view["operation"]["ok"])
                self.assertNotEqual(record.id, before)
                # No place to wait means an answer at once.
                with patch.object(picker, "WATCH", threading.BoundedSemaphore(1)) as places, places:
                    self.assertEqual(ask({"seen": view["version"]})[0], 200)
            finally:
                release.set()
                server.shutdown()
                serving.join()

    def test_a_problem_names_the_verified_id_and_a_fixed_command(self):
        record = stopping.Record()
        record.begin("stop", [(Path("/p/app"), ("boxa-app", ID, START))])
        record.settle("boxa-app", UNVERIFIED, "x")
        record.finish(False)
        view = record.view()["operation"]
        self.assertEqual(view["rows"][0]["check"], "docker inspect -f '{{.State.Status}}' " + ID)
        self.assertFalse(view["ok"])
        with patch.object(stopping, "KEEP", -1):
            self.assertIsNone(record.view()["operation"])


if __name__ == "__main__":
    unittest.main()
