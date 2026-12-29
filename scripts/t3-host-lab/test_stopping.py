"""Offline checks for the stops of verified Containers. The CLI is a small
script and `docker` a stand-in. No Docker, no live processes of the user."""
import contextlib
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import controls
import picker
import stopping
from stopping import (STOPPED, GONE, ERRORS, RUNNING, CHANGED, UNVERIFIED, SKIPPED, UNTOUCHED,
                      ControlError, Problem)
import t3
import t3_web

ROOT = Path(__file__).resolve().parents[2]
ID = "a"*64
START = "2026-12-29T08:00:00.123456789Z"
OWNER = stopping.Gate(lambda *_: True, False)   # of a record that a test fills itself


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
        return stopping.run_cli("boxa-app", ID, START, stopping.LIMIT, contextlib.nullcontext,
                                stopping.Report("boxa-app", ID, OWNER))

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
                record.begin("stop", [(Path("/p/app"), ("boxa-app", ID, START))], None, OWNER)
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
            record.begin("stop", [(Path("/p/app"), (name, ID, START))], None, OWNER)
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
                                   lambda root, expected, gate: stopping.stop(*expected, gate.start, turn=gate),
                                   lambda *_: True)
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
        failed, started, busy = threading.Event(), threading.Barrier(3, timeout=5), []
        def admit(*_):
            if busy:
                raise ControlError("T3 pracuje.")
        def stop(root, expected, gate):
            started.wait()
            if root.name == "b":
                busy.append(1)
                try:
                    gate.check(root, expected)
                finally:
                    failed.set()
            self.assertTrue(failed.wait(5))
            time.sleep(.05)
            return self.stop(root, expected)
        with self.assertRaisesRegex(ControlError, "nezdařil u b. T3 pracuje. Nedotčené Boxy · d, e, f"):
            stopping.stop_many("quit", self.targets, stop, admit, halt=True)
        self.assertEqual((sorted(self.done), self.rows()),
                         (["a", "c"], [STOPPED, UNTOUCHED, STOPPED, UNTOUCHED, UNTOUCHED, UNTOUCHED]))

    def test_a_failure_during_a_slow_check_of_the_next_target(self):
        real, before = self.record.settle, []
        def run(halt, busy=False):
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
                elif root.name == "a" and checking.is_set():
                    raise ControlError("T3 pracuje.")
            def stop(root, expected, gate):
                if root.name == "a":
                    self.assertTrue(checking.wait(5))
                    if busy:
                        gate.check(root, expected)
                    raise Problem(UNVERIFIED)
                if root.name in "bcd":
                    meet.wait()     # three still run together
                return self.stop(root, expected)
            with patch.object(self.record, "settle", side_effect=settle), self.assertRaises(ControlError):
                stopping.stop_many("quit", self.targets, stop, admit, halt=halt)
        run(halt=True, busy=True)
        self.assertEqual((self.done, self.rows()), ([], [UNTOUCHED]*6))
        # A fault of one Project is no reason to leave the others, also in a quit.
        for halt in (True, False):
            run(halt)
            self.assertEqual((sorted(self.done), self.rows()), (list("bcdef"), [UNVERIFIED] + [STOPPED]*5))
        self.assertEqual(before, [[UNTOUCHED, "queued"]] + [[UNVERIFIED, "queued"]]*2)

    def test_the_last_look_at_the_gate_is_right_before_the_process(self):
        checked, failed, began, busy = threading.Event(), threading.Event(), [], []
        real = self.record.settle
        def settle(name, *args):
            real(name, *args)
            if name == "boxa-a":
                failed.set()
        def admit(*_):
            if busy:
                raise ControlError("T3 pracuje.")
        def stop(root, expected, gate):
            gate.check(root, expected)
            if root.name == "a":
                self.assertTrue(checked.wait(5))
                busy.append(1)
                gate.check(root, expected)
            checked.set()       # every check of b has passed
            self.assertTrue(failed.wait(5))
            return stopping.stop(*expected, gate.start, turn=gate)
        def popen(*args, **_):
            began.append(args)
            raise OSError()
        with patch.object(self.record, "settle", side_effect=settle), \
                patch.object(stopping.sp, "Popen", side_effect=popen), \
                self.assertRaisesRegex(ControlError, "Nedotčené Boxy · b"):
            stopping.stop_many("quit", self.targets[:2], stop, admit, halt=True)
        self.assertEqual((began, self.rows()), ([], [UNTOUCHED, UNTOUCHED]))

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


class Engine:
    """The CLI and Docker without a process. A Boxa is in `boxes` with its state while it
    exists. `script` replaces what one step of the CLI does for one Project."""

    def __init__(self, targets):
        self.ids = {name: cid for name, cid, _ in targets}
        self.starts = {cid: started for _, cid, started in targets}
        self.boxes = dict.fromkeys(self.ids, "running")
        self.script, self.runs, self.sent, self.limits = {}, [], [], []

    def run(self, args, line, limit, start=contextlib.nullcontext, abort=None):
        project, cid = args[0], args[2]
        step = (args[5:] or ["ordinary"])[0].removeprefix("--").removeprefix("recovery-")
        def say(*lines):
            for text in lines:
                line(f"boxa-stop 1 {cid} {text}")
        with start():
            self.runs.append((project, step, *args[6:]))
        result = (self.script.get((project, step)) or getattr(self, step.replace("-", "_")))(project, say, abort)
        self.limits.append(limit() if callable(limit) else limit)
        return result

    def report_stalls(self, project, say, _=None):
        say("step check", "step prepare")
        return self.resume(project, say)

    def resume(self, project, say, _=None):
        say("step inner", "step outer")
        self.sent.append(("stop", project))
        del self.boxes["boxa-" + project]
        say("step remove", "result stopped")
        return 0

    def check(self, project, say, _=None):
        say("eligible direct")
        return 0

    def look(self, project, say, _=None):
        say("recheck same")
        return 0

    def emergency(self, project, say, _=None):
        self.sent.append(("force", project))
        say("emergency sent")
        self.boxes["boxa-" + project] = "exited"
        say("emergency stopped")
        return 0

    @staticmethod
    def stalls(reason="probe-silent", rest=0):
        def run(project, say, _=None):
            say("step check", "step prepare")
            if reason.startswith("cleanup"):
                say("step inner")
            say(f"stalled {reason} 10 {rest} 123", "result unknown")
            return 1
        return run

    @staticmethod
    def says(code, *lines):
        def run(project, say, _=None):
            say(*lines)
            return code
        return run

    def output(self, *args, **_):
        if args[1] == "ps":
            name = re.search("name=\\^/(.*)\\$", " ".join(args))[1]
            return f"{self.ids[name]} {self.boxes[name]}" if name in self.boxes else ""
        name = next(name for name, cid in self.ids.items() if cid == args[-1])
        if name not in self.boxes:
            raise OSError("no such object")
        return f"{self.starts[args[-1]]} {self.boxes[name]}"

    def patched(self, case):
        """Install it, with a clock in `case.now` and short waits."""
        case.now = 1000
        for target, name, value in ((stopping, "_run", self.run), (stopping, "clock", lambda: case.now),
                                    (stopping, "GAP", 1e9), (stopping, "TICK", .005), (stopping, "OBSERVE", 0),
                                    (t3, "output", self.output)):
            case.enterContext(patch.object(target, name, value))
        return self


def wait_for(check):
    limit = time.monotonic() + 5
    while not (value := check()):
        if time.monotonic() > limit:
            raise AssertionError("nothing happened: " + json.dumps(stopping.RECORD.view(), ensure_ascii=False))
        time.sleep(.003)
    return value


def window(name="a", left=120):
    """The window of a Project once it shows this time."""
    def find():
        operation = stopping.RECORD.view()["operation"]
        for row in operation["rows"] if operation else ():
            if row["name"] == name and row["recovery"] and row["recovery"]["left"] == left:
                return row["recovery"]
    return wait_for(find)


class Recovery(unittest.TestCase):
    """A stalled stop with a window. No process, no Docker and no real wait."""

    def setUp(self):
        self.record = self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
        self.shared = self.enterContext(patch.object(stopping, "shared", return_value=True))
        self.prepare("a")

    def prepare(self, names):
        self.targets = [(Path("/p")/name, ("boxa-"+name, f"{number:x}"*64, START))
                        for number, name in enumerate(names, 1)]
        self.engine = Engine([entry for _, entry in self.targets]).patched(self)
        self.ended, self.result, self.new_work = [], [], None
        self.looks = lambda *_: None

    def start(self, first=None):
        """Run the operation in another thread, as a request does."""
        @contextlib.contextmanager
        def rescue(root, expected, gate):
            if self.new_work:
                raise self.new_work
            yield
        def stop(root, expected, gate):
            if first and not self.engine.runs:
                raise stopping.Stall(first)
            return stopping.stop(*expected, gate.start, turn=gate)[0]
        def run():
            try:
                self.result.append(stopping.stop_many("quit", self.targets, stop, lambda *_: True, halt=True,
                                                      rescue=rescue, look=lambda *args: self.looks(*args),
                                                      then=lambda states: self.ended.append("then") or states))
            except ControlError as exc:
                self.result.append(str(exc))
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        wait_for(self.operation)

    def finish(self):
        return wait_for(lambda: self.result)[0]

    def operation(self):
        return self.record.view()["operation"]

    def rows(self):
        return {row["name"]: row["state"] for row in self.operation()["rows"]}

    def choose(self, choice, view=None, **other):
        body = {"choice": choice, "operation": self.operation()["id"]}
        if view:
            body["window"] = view["window"]
        return self.record.choose(body | other)

    def test_the_numbers_are_those_of_the_cli(self):
        text = (ROOT/"lib/deadline.sh").read_text()
        for name, value in (("RECOVERY_MS", stopping.WINDOW), ("RECOVERY_RECHECK_MS", stopping.RECHECK),
                            ("RECOVERY_GAP_MS", 5), ("CALLER_WAIT_MS", stopping.LIMIT)):
            self.assertEqual(int(re.search(rf"^ *BOXA_STOP_{name}=(\d+)", text, re.M)[1]), value*1000)
        total = int(re.search(r"^ *BOXA_STOP_FORCE_TOTAL_MS=(\d+)", text, re.M)[1])
        self.assertLess(total + 20000, stopping.STEP_LIMIT*1000)

    def test_the_end_of_the_countdown_sends_one_emergency_stop(self):
        self.engine.script["a", "report-stalls"] = Engine.stalls()
        self.start()
        view = window()
        self.assertEqual((view["stage"], view["reason"], view["risk"]),
                         ("Příprava zastavení", "Docker uvnitř Boxy neodpověděl včas.", stopping.RISK))
        self.assertTrue(view["next"])
        self.now += 119
        window(left=1)
        self.assertEqual(self.engine.sent, [])
        self.now += 1
        root = self.targets[0][0]
        self.assertEqual(self.finish(), {root: stopping.KEPT})
        self.assertEqual((self.engine.sent, self.ended), ([("force", "a")], ["then"]))
        self.assertEqual(self.engine.runs[-1], ("a", "emergency", "direct"))
        self.shared.assert_called_once_with()
        operation = self.operation()
        self.assertEqual((operation["ok"], operation["cancel"], operation["rows"][0]["text"]), (True, False, stopping.FORCED))

    def test_three_that_wait_leave_place_for_three_healthy_ones(self):
        self.prepare("abcdef")
        for name in "abc":
            self.engine.script[name, "report-stalls"] = Engine.stalls()
        self.start()
        views = {name: window(name) for name in "abc"}
        wait_for(lambda: [self.rows()[name] for name in "def"] == [STOPPED]*3)
        self.assertCountEqual(self.engine.sent, [("stop", name) for name in "def"])
        self.assertTrue(self.operation()["cancel"])
        # The same choice from two tabs, and one with the window of nobody.
        for _ in range(2):
            with contextlib.suppress(ControlError):
                self.choose("now", views["b"])
        with self.assertRaisesRegex(ControlError, "neplatí"):
            self.choose("now", {"window": "0"*16})
        wait_for(lambda: self.rows()["b"] == stopping.KEPT)
        self.now += 60
        window("a", 60)     # its own countdown went on
        self.choose("cancel")
        text = self.finish()
        self.assertRegex(text, "zrušené.*Zastavené Boxy · b, d, e, f.*Nezastavené Boxy · a, c.*T3 Lab běží dál")
        self.assertEqual(self.engine.sent.count(("force", "b")), 1)
        self.assertEqual(len(self.engine.sent), 4)
        self.assertEqual((self.ended, self.operation()["ok"], self.shared.call_count), ([], False, 0))
        self.assertIn("Vypnutí je zrušené. Boxa běží dál.", self.operation()["rows"][0]["text"])
        self.assertEqual([row["recovery"] for row in self.operation()["rows"]], [None]*6)
        for choice, view in (("cancel", None), ("now", views["a"]), ("check", views["a"])):
            with self.subTest(choice), self.assertRaisesRegex(ControlError, "skončila"):
                self.choose(choice, view)

    def test_an_old_choice_never_reaches_another_operation(self):
        self.engine.script["a", "report-stalls"] = Engine.stalls()
        self.start()
        old = {"choice": "now", "operation": self.operation()["id"], "window": window()["window"]}
        self.choose("cancel")
        self.finish()
        self.result.clear()
        self.start()
        view = wait_for(lambda: self.operation()["id"] != old["operation"] and window())
        for body in (old, old | {"operation": self.operation()["id"]}, {"choice": "cancel", "operation": old["operation"]}):
            with self.assertRaises(ControlError):
                self.record.choose(body)
        self.assertEqual((self.engine.sent, window()["window"]), ([], view["window"]))
        for bad in ({}, {"choice": "now"}, old | {"window": "../x"}, old | {"operation": 1}, old | {"container": ID},
                    {"choice": ["now"]}, old | {"choice": "force"}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.record.choose(bad)
        self.choose("cancel")
        self.finish()

    def test_a_late_end_of_the_cleanup_goes_on_without_force(self):
        self.engine.script["a", "report-stalls"] = Engine.stalls("cleanup-lost", 300)
        self.start()
        view = window(left=420)     # the configured grace first
        self.choose("check", view)
        wait_for(lambda: window(left=420)["looks"] == 2)
        self.assertEqual(self.engine.runs[-1], ("a", "look", "cleanup-lost", "123", "true"))
        self.engine.script["a", "look"] = Engine.says(0, "recheck done-0")
        self.now += 15
        self.assertEqual(list(self.finish().values()), [STOPPED])
        self.assertEqual(self.engine.runs[-2:], [("a", "look", "cleanup-lost", "123", "false"), ("a", "resume", "done-0")])
        self.assertEqual(self.engine.sent, [("stop", "a")])

    def test_what_is_left_of_a_countdown_is_not_given_again(self):
        self.engine.script["a", "report-stalls"] = Engine.stalls()
        self.start()
        window()
        self.engine.script["a", "look"] = Engine.says(0, "recheck ready")
        self.engine.script["a", "resume"] = Engine.stalls("helper-lost")
        self.now += 50
        wait_for(lambda: window(left=70)["reason"] == stopping.STALLS["helper-lost"][1])
        self.engine.script.pop(("a", "look"))
        self.now += 70
        self.finish()
        self.assertEqual(self.engine.sent, [("force", "a")])

    def test_a_blocked_look_ends_neither_the_countdown_nor_a_cancel(self):
        for choice in ("now", "cancel", "expiry"):
            with self.subTest(choice):
                self.prepare("a")
                left_behind = threading.Event()
                def hangs(project, say, abort):
                    wait_for(abort)
                    left_behind.set()
                self.engine.script.update({("a", "report-stalls"): Engine.stalls(), ("a", "look"): hangs})
                self.start()
                self.choose("check", window())
                view = wait_for(lambda: window()["looking"] and window())
                if choice == "expiry":
                    self.now += 120
                else:
                    self.choose(choice, view if choice == "now" else None)
                self.finish()
                self.assertTrue(left_behind.wait(5))
                self.assertEqual(self.engine.sent, [] if choice == "cancel" else [("force", "a")])

    def test_a_cancel_wins_until_the_stop_is_sent_and_then_only_watches(self):
        for moment in ("prepare", "emergency", "sent"):
            with self.subTest(moment):
                self.prepare("a")
                reached = threading.Event()
                def late(project, say, abort):
                    if moment == "sent":
                        self.engine.sent.append(("force", project))
                        say("emergency sent")
                    elif moment == "prepare":
                        say("step prepare")
                    reached.set()
                    wait_for(lambda: self.operation()["cancel"] is False)
                    if abort():
                        return None
                    self.engine.boxes["boxa-a"] = "exited"
                    say("emergency stopped")
                    return 0
                self.engine.script["a", "report-stalls"] = late if moment == "prepare" else Engine.stalls()
                self.engine.script["a", "emergency"] = late
                self.start()
                if moment != "prepare":
                    self.choose("now", window())
                self.assertTrue(reached.wait(5))
                self.choose("cancel")
                text = self.finish()
                sent = moment == "sent"
                self.assertEqual(self.engine.sent, [("force", "a")] * sent)
                self.assertEqual(self.rows()["a"], stopping.KEPT if sent else stopping.CANCELLED)
                self.assertRegex(text, "Zastavené Boxy · a" if sent else "Nezastavené Boxy · a")
                self.assertEqual(self.ended, [])

    def test_a_worker_that_is_late_after_a_cancel_brings_no_window_back(self):
        # It is held right before it opens its window, or right before it takes it away.
        for moment, names in (("close", "a"), ("close", "ab"), ("open", "a"), ("open", "ab")):
            with self.subTest(moment, names=names):
                self.record = self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
                self.prepare(names)
                held, release, through, sent, end = (threading.Event() for _ in range(5))
                def row(name, owner, real=self.record.row, **values):
                    closing = values == {"window": None}
                    if name == "boxa-a" and (closing if moment == "close" else values.get("window")):
                        held.set()
                        release.wait(5)
                    real(name, owner, **values)
                    if closing:
                        through.set()
                def slow(project, say, _):
                    say("step outer")
                    sent.set()
                    end.wait(5)
                    return self.engine.resume(project, say)
                def look():
                    operation = self.operation()
                    first, *others = operation["rows"]
                    self.assertEqual((operation["done"], operation["ok"], operation["cancel"]), (names == "a", False, False))
                    self.assertEqual((first["state"], first["sent"], first["recovery"]), (stopping.CANCELLED, False, None))
                    self.assertIn("Příprava už ale začala", first["text"])
                    self.assertEqual([(other["state"], other["sent"], other["recovery"]) for other in others],
                                     [("working", True, None)] * (names == "ab"))
                self.engine.script.update({("a", "report-stalls"): Engine.stalls(), ("b", "report-stalls"): slow})
                self.enterContext(patch.object(self.record, "row", row))
                self.start()
                try:
                    view = window() if moment == "close" else {"window": "0"*16}
                    self.assertTrue(moment == "close" or held.wait(5))
                    self.assertTrue(names == "a" or sent.wait(5))
                    self.choose("cancel")
                    self.assertTrue(held.wait(5))
                    if names == "a":
                        self.finish()
                    else:
                        wait_for(lambda: self.rows()["a"] == stopping.CANCELLED)
                    look()
                    release.set()
                    self.assertTrue(through.wait(5))
                    look()
                    with self.assertRaisesRegex(ControlError, "skončila" if names == "a" else "neplatí"):
                        self.choose("now", view)
                finally:
                    release.set()
                    end.set()
                    text = self.finish()
                self.assertRegex(text, "Nezastavené Boxy · a")
                self.assertEqual(self.rows(), {"a": stopping.CANCELLED} | ({"b": STOPPED} if names == "ab" else {}))
                self.assertEqual(self.engine.sent, [("stop", "b")] * (names == "ab"))

    def test_a_row_that_is_over_takes_nothing_but_a_warning(self):
        def begin():
            self.record.begin("stop", self.targets, None, OWNER)
            self.record.row("boxa-a", OWNER, state="working", window=shown)
            self.assertTrue(self.operation()["rows"][0]["recovery"])
        shown = stopping.Window(stopping.Stall("job"), 120)
        begin()
        self.record.settle("boxa-a", OWNER, stopping.CANCELLED, "x")
        self.record.row("boxa-a", OWNER, state="working", text="y", window=shown)
        self.record.running("boxa-a", OWNER, "y")
        self.record.warn("boxa-a", OWNER, ["files"])
        row = self.operation()["rows"][0]
        self.assertEqual((row["state"], row["text"], row["recovery"], row["warnings"]),
                         (stopping.CANCELLED, "x", None, ["files"]))
        begin()
        self.record.finish(False)   # the action broke off while one still waited
        self.assertIsNone(self.operation()["rows"][0]["recovery"])

    def test_a_closed_gate_shows_no_window_before_the_row_is_over(self):
        for how in ("cancel", "halt"):
            with self.subTest(how):
                self.record = self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
                self.prepare("a")
                self.engine.script["a", "report-stalls"] = Engine.stalls()
                release = threading.Event()
                # Neither the main loop nor the worker gets on with the row.
                def settle(*args, real=self.record.settle):
                    release.wait(5)
                    real(*args)
                def row(name, owner, real=self.record.row, **values):
                    if values == {"window": None}:
                        release.wait(5)
                    real(name, owner, **values)
                self.enterContext(patch.object(self.record, "settle", settle))
                self.enterContext(patch.object(self.record, "row", row))
                self.start()
                try:
                    window()    # an open gate shows it
                    if how == "cancel":
                        answer = self.choose("cancel")
                    else:
                        self.record.gate.close()
                        answer = self.record.view()
                    operation = answer["operation"]
                    self.assertEqual((operation["done"], operation["rows"][0]["state"], operation["rows"][0]["recovery"]),
                                     (False, "working", None))
                finally:
                    release.set()
                    self.finish()
                self.assertEqual((self.rows()["a"], self.engine.sent), (stopping.CANCELLED, []))

    def test_a_window_that_outlives_its_operation_sends_nothing(self):
        self.prepare("ab")
        self.engine.script["a", "report-stalls"] = Engine.stalls()
        workers, seen, real = [], [], threading.Thread.start
        def begin(thread):
            if thread.name == "stop":
                if workers:
                    seen.append((window(), self.record.gate, self.operation()["id"]))
                    raise RuntimeError("can't start new thread")
                workers.append(thread)
            real(thread)
        with patch.object(threading.Thread, "start", begin), self.assertRaisesRegex(RuntimeError, "new thread"):
            stopping.stop_many("stop", self.targets, lambda _, expected, gate: stopping.stop(*expected, gate.start, turn=gate)[0],
                               lambda *_: True, rescue=lambda *_: contextlib.nullcontext(), look=lambda *_: None)
        (view, gate, ident), = seen
        self.now += 120
        workers[0].join(5)
        self.assertFalse(workers[0].is_alive())
        self.assertEqual((self.engine.sent, [run[:2] for run in self.engine.runs]),
                         ([], [("a", "report-stalls"), ("a", "check")]))
        operation = self.operation()
        self.assertEqual((operation["done"], operation["ok"], [row["recovery"] for row in operation["rows"]]),
                         (True, False, [None]*2))
        self.assertIn("nečekaně", operation["note"])
        self.assertEqual((gate.closed, gate.cancelled), (True, False))
        with self.assertRaisesRegex(ControlError, "neplatí"):   # one that had come just before the end
            gate.choose(view["window"], "now")
        with self.assertRaisesRegex(ControlError, "skončila"):
            self.record.choose({"choice": "now", "operation": ident, "window": view["window"]})

    # --- Two operations one after the other on the same Boxa, a worker of the first is late ---

    def first(self):
        """A new record and one Boxa that stalls. `threads` gets every worker and every look."""
        self.record = self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
        self.prepare("a")
        self.engine.script["a", "report-stalls"] = Engine.stalls()
        threads, broken, real = [], [], threading.Thread.start
        self.threads, self.broken = threads, broken
        def begin(thread):
            if thread.name in ("stop", "look"):
                threads.append(thread)
            real(thread)
        self.enterContext(patch.object(threading.Thread, "start", begin))
        self.enterContext(patch.object(threading, "excepthook", broken.append))

    def hold(self, which):
        """Hold the first write to a row whose values fit. Only the first operation gets there."""
        held, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def row(*args, real=self.record.row, **values):
            if not held.is_set() and which(values):
                held.set()
                release.wait(5)
            real(*args, **values)
        self.enterContext(patch.object(self.record, "row", row))
        return held, release

    def is_cancelled(self, held):
        """Cancel the first operation while its worker is held. Returns its random numbers."""
        old = {"operation": self.operation()["id"], "window": next(iter(self.record.gate.windows), "0"*16)}
        self.choose("cancel")
        self.assertTrue(held.wait(5))
        self.finish()
        self.assertEqual((self.operation()["done"], self.rows()), (True, {"a": self.rows()["a"]}))
        self.assertIn(self.rows()["a"], (stopping.CANCELLED, UNTOUCHED))
        return old

    def breaks_off(self, stop, reached, **recovery):
        """The first operation ends with an error while its only worker goes on."""
        def begin(thread, real=threading.Thread.start):
            real(thread)
            if thread.name == "stop":
                self.assertTrue(reached.wait(5))
                raise RuntimeError("broken off")
        with patch.object(threading.Thread, "start", begin), self.assertRaisesRegex(RuntimeError, "broken off"):
            stopping.stop_many("stop", self.targets, stop, lambda *_: True, **recovery)
        self.assertEqual((self.operation()["done"], self.operation()["ok"]), (True, False))
        return {"operation": self.operation()["id"], "window": "0"*16}

    def second(self):
        before = self.operation()["id"]
        self.result.clear()
        self.start()
        wait_for(lambda: self.operation()["id"] != before)
        self.addCleanup(self.record.gate.close)

    def let_go(self, release, thread=None):
        """The late thread writes what it has and comes to its end."""
        thread = thread or self.threads[0]
        self.assertTrue(thread.is_alive())
        release.set()
        thread.join(5)
        self.assertEqual((thread.is_alive(), self.broken), (False, []))

    def waits(self, ident, left):
        """The row of the second operation is as its own worker has left it."""
        with self.record.gate.cond:     # not in the middle of a sample of the clock
            operation = self.operation()
        row, = operation["rows"]
        seen = {key: (row["recovery"] or {}).get(key) for key in ("window", "left", "risk")}
        seen |= {key: row[key] for key in ("state", "text", "sent", "long", "warnings")}
        self.assertEqual(seen | {"cancel": operation["cancel"], "done": operation["done"]}, {
            "window": ident, "left": left, "risk": stopping.RISK, "state": "working",
            "text": "Řádné zastavení nepokračuje.", "sent": False, "long": "", "warnings": [],
            "cancel": True, "done": False})

    def goes_on(self, old, late=lambda: None, how="now"):
        """The second operation keeps its window, before and after `late`, and ends its own way."""
        ident = self.ident = window()["window"]
        self.assertNotIn(ident, old.values())
        self.now += 5
        self.waits(ident, 115)
        late()
        self.waits(ident, 115)
        self.now += 5
        self.waits(ident, 110)
        for choice in ("check", "now"):
            with self.assertRaisesRegex(ControlError, "skončila"):
                self.choose(choice, old, operation=old["operation"])
            with self.assertRaisesRegex(ControlError, "neplatí"):
                self.choose(choice, old)
        self.waits(ident, 110)
        self.assertEqual(self.engine.sent, [])
        if how == "now":
            self.assertEqual(window(left=110)["looks"], 1)
            self.choose("check", {"window": ident})
            wait_for(lambda: window(left=110)["looks"] == 2)
            self.waits(ident, 110)
            self.choose("now", {"window": ident})
        elif how == "cancel":
            self.choose("cancel")
        else:
            self.now += 109
            self.waits(ident, 1)
            self.assertEqual(self.engine.sent, [])
            self.now += 1
        self.finish()
        self.assertEqual(self.engine.sent, [("force", "a")] * (how != "cancel"))
        self.assertEqual(self.rows(), {"a": stopping.CANCELLED if how == "cancel" else stopping.KEPT})

    def test_a_late_close_of_a_window_leaves_the_one_of_the_next_operation(self):
        for how in ("now", "cancel", "expiry"):
            with self.subTest(how):
                self.first()
                held, release = self.hold(lambda values: values == {"window": None})
                self.start()
                window()
                old = self.is_cancelled(held)
                self.second()
                self.goes_on(old, lambda: self.let_go(release), how)

    def test_a_late_window_never_gets_into_the_next_operation(self):
        for moment in ("before its window", "after its window"):
            with self.subTest(moment):
                self.first()
                held, release = self.hold(lambda values: values.get("window"))
                self.start()
                self.assertTrue(held.wait(5))
                old = self.is_cancelled(held)
                if moment == "after its window":
                    self.second()
                    self.goes_on(old, lambda: self.let_go(release))
                    continue
                reached, go = threading.Event(), threading.Event()
                def slow(project, say, _):
                    say("step prepare")
                    reached.set()
                    go.wait(5)
                    return Engine.stalls()(project, say)
                self.engine.script["a", "report-stalls"] = slow
                self.second()
                self.addCleanup(go.set)
                self.assertTrue(reached.wait(5))
                self.let_go(release)
                row, = self.operation()["rows"]
                self.assertEqual((row["state"], row["text"], row["recovery"], self.operation()["cancel"]),
                                 ("working", stopping.STEPS["prepare"] + "…", None, True))
                go.set()
                self.goes_on(old)

    def test_a_late_step_after_a_cancel_never_gets_into_the_next_operation(self):
        # Right at its begin, or on the way from its window to the emergency stop.
        for moment, which in (("begin", lambda values: "from" in values),
                              ("force", lambda values: values.get("text", "").startswith("Čeká se na volné"))):
            with self.subTest(moment):
                self.first()
                held, release = self.hold(which)
                self.start()
                if moment == "force":
                    self.choose("now", window())
                self.assertTrue(held.wait(5))
                old = self.is_cancelled(held)
                self.second()
                self.goes_on(old, lambda: self.let_go(release))

    def outlives(self, stop, step, **recovery):
        """A run of the CLI that goes on after its action broke off. It says more, then it ends."""
        for lines in (("long 757 500", "browser display-grant", "step outer"), ()):
            with self.subTest(lines=lines):
                self.first()
                reached, go, said, end = (threading.Event() for _ in range(4))
                def late(project, say, _):
                    say("step prepare")
                    reached.set()
                    go.wait(5)
                    say(*lines)
                    said.set()
                    end.wait(5)
                    say("result refused")
                    return 1
                self.addCleanup(end.set)
                self.addCleanup(go.set)
                self.engine.script["a", step] = late
                old = self.breaks_off(stop, reached, **recovery)
                self.assertEqual(self.engine.runs, [("a", step)])
                self.engine.script["a", "report-stalls"] = Engine.stalls()
                self.second()
                def writes():
                    go.set()
                    self.assertTrue(said.wait(5))
                    self.waits(self.ident, 115)
                    self.let_go(end)
                self.goes_on(old, writes)
                self.assertEqual([(entry["name"], entry["kinds"]) for entry in self.record.view().get("cleanup", [])],
                                 [("a", ["display-grant"])] * bool(lines))

    def test_a_run_that_outlives_its_action_never_gets_into_the_next_operation(self):
        self.outlives(lambda _, expected, gate: stopping.stop(*expected, gate.start, turn=gate)[0], "report-stalls",
                      rescue=lambda *_: contextlib.nullcontext(), look=lambda *_: None)

    def test_a_stop_without_a_recovery_never_gets_into_the_next_operation(self):
        self.enterContext(patch.object(controls, "ready_box"))
        with patch.object(t3, "lock", lambda _: contextlib.nullcontext()):
            self.outlives(controls.stop_box, "ordinary")
        # The same for one that still waited for the lock of its Container.
        self.first()
        reached, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        @contextlib.contextmanager
        def lock(_):
            reached.set()
            release.wait(5)
            yield
        with patch.object(t3, "lock", lock):
            old = self.breaks_off(controls.stop_box, reached)
        self.second()
        self.goes_on(old, lambda: self.let_go(release))

    def test_a_late_look_keeps_its_open_access_on_record_and_leaves_the_next_row(self):
        self.first()
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/"left.json"
            self.record.load(file)
            reached, release = threading.Event(), threading.Event()
            self.addCleanup(release.set)
            def late(project, say, _):
                reached.set()
                release.wait(5)
                say("browser display-grant", "eligible direct")
                return 0
            self.engine.script["a", "check"] = late
            self.start()
            self.assertTrue(reached.wait(5))
            old = self.is_cancelled(reached)
            self.engine.script.pop(("a", "check"))
            self.second()
            look = next(thread for thread in self.threads if thread.name == "look")
            self.goes_on(old, lambda: self.let_go(release, look))
            entry, = self.record.cleanup()
            self.assertEqual((entry["name"], entry["kinds"], self.operation()["rows"][0]["warnings"]),
                             ("a", ["display-grant"], []))
            self.assertEqual(self.record.view()["cleanup"], [entry])
            self.assertEqual(list(json.loads(file.read_text())), ["a"])

    def test_a_late_result_for_a_boxa_that_the_next_operation_does_not_have(self):
        self.first()
        self.prepare("ab")
        both, reached, release = self.targets, threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def late(project, say, _):
            reached.set()
            release.wait(5)
            say("result refused")
            return 1
        self.engine.script["a", "report-stalls"] = late
        self.targets = both[:1]
        self.breaks_off(lambda _, expected, gate: stopping.stop(*expected, gate.start, turn=gate)[0], reached,
                        rescue=lambda *_: contextlib.nullcontext(), look=lambda *_: None)
        self.targets = both[1:]
        self.start()
        self.finish()
        self.let_go(release)
        self.assertEqual((self.rows(), self.engine.sent), ({"b": STOPPED}, [("stop", "b")]))

    def test_a_worker_that_hangs_before_the_cli_does_not_hold_up_a_cancel(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        def stop(root, expected, gate):
            hold.wait(5)    # the lock of the Container, or Docker
            return stopping.stop(*expected, gate.start, turn=gate)[0]
        def cancel():
            wait_for(lambda: self.operation() and self.operation()["cancel"])
            self.choose("cancel")
        other = threading.Thread(target=cancel)
        other.start()
        with self.assertRaisesRegex(ControlError, "Nezastavené Boxy · a"):
            stopping.stop_many("stop", self.targets, stop, lambda *_: True, rescue=contextlib.nullcontext)
        other.join()
        hold.set()
        time.sleep(.05)
        self.assertEqual((self.engine.runs, self.rows()), ([], {"a": UNTOUCHED}))

    def test_a_lost_answer_to_the_emergency_stop_is_never_sent_again(self):
        for lines, code, after, state in (
                (["emergency sent"], None, "running", UNVERIFIED), (["emergency sent"], None, "exited", stopping.KEPT),
                (["emergency sent", "emergency pending"], 1, "running", UNVERIFIED),
                (["emergency sent", "emergency refused"], 1, "running", RUNNING),
                (["emergency sent", "hello"], 1, "running", UNVERIFIED), (["hello"], 1, "running", UNVERIFIED),
                ([], 1, "running", UNVERIFIED), (["result changed"], 1, "running", CHANGED)):
            with self.subTest(lines=lines, after=after):
                self.prepare("a")
                def answer(project, say, _):
                    self.engine.boxes["boxa-a"] = after
                    say(*lines)
                    return code
                self.engine.script.update({("a", "report-stalls"): Engine.stalls(), ("a", "emergency"): answer})
                self.start()
                self.choose("now", window())
                self.finish()
                self.assertEqual(self.rows()["a"], state)
                self.assertEqual([run[1] for run in self.engine.runs].count("emergency"), 1)
                self.assertEqual(self.ended, ["then"] * (state == stopping.KEPT))

    def test_without_the_proof_from_outside_there_is_no_countdown(self):
        for word in ("docker", "state", "owner"):
            with self.subTest(word):
                self.prepare("a")
                self.engine.script.update({("a", "report-stalls"): Engine.stalls(),
                                           ("a", "check"): Engine.says(1, "blocked " + word)})
                self.start()
                view = wait_for(lambda: window(left=None)["looks"] and window(left=None))
                self.assertEqual((view["next"], view["risk"]), (stopping.BLOCKED[word], ""))
                with self.assertRaisesRegex(ControlError, "bezpečně"):
                    self.choose("now", view)
                if word == "docker":    # it answers again: only now the 120 s begin
                    self.engine.script.pop(("a", "check"))
                    self.choose("check", view)
                    window()
                    self.now += 120
                    self.finish()
                    self.assertEqual(self.engine.sent, [("force", "a")])
                else:
                    self.now += 120
                    self.assertIn("Nouzové zastavení se neposlalo.", self.finish())
                    self.assertEqual((self.engine.sent, self.rows()["a"]), ([], UNVERIFIED))

    def test_a_run_over_its_limit_gets_a_window_only_before_its_outer_stop(self):
        self.engine.script["a", "report-stalls"] = Engine.says(None, "step prepare", "step inner", "long 757 500")
        self.start()
        self.assertEqual(window()["reason"], stopping.STALLS["run-silent"][1])
        self.assertEqual(self.engine.limits[0], 757 + stopping.RESERVE)
        self.choose("cancel")
        self.finish()
        for line in ("step outer", "hello"):
            self.prepare("a")
            self.engine.script["a", "report-stalls"] = Engine.says(None, "step inner", line)
            self.start()
            self.finish()
            self.assertEqual((self.rows()["a"], len(self.engine.runs)), (UNVERIFIED, 1))

    def test_a_stall_before_the_cli_goes_on_when_the_checks_pass(self):
        self.looks = lambda *_: (_ for _ in ()).throw(stopping.Stall("job"))
        self.start(first="job")
        self.assertEqual(window()["stage"], "Ověření před zastavením")
        self.now += 15
        wait_for(lambda: window(left=105)["looks"] == 2)
        self.looks = lambda *_: None
        self.now += 15
        self.finish()
        self.assertEqual(self.engine.sent, [("stop", "a")])
        self.assertEqual([run[1] for run in self.engine.runs], ["check", "report-stalls"])

    def test_new_work_at_the_last_moment_prevents_the_emergency_stop(self):
        self.engine.script["a", "report-stalls"] = Engine.stalls()
        self.start()
        window()
        self.new_work = Problem(SKIPPED)
        self.now += 120
        self.finish()
        self.assertEqual((self.engine.sent, self.rows()["a"], self.ended), ([], SKIPPED, []))

    def test_time_that_nobody_could_see_counts_only_a_little(self):
        with patch.object(stopping, "GAP", 5):
            view = stopping.Window(stopping.Stall("job"), 120)
            view.place = "direct"
            self.now += 3600
            self.assertEqual(view.view()["left"], 115)
            view.charge()
            self.now -= 50      # back is no time at all
            view.charge()
            self.assertEqual(view.left, 115)

    def test_an_open_access_stays_until_it_is_acknowledged(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/"left.json"
            self.record.load(file)
            self.record.begin("stop", self.targets, None, OWNER)
            self.record.warn("boxa-a", OWNER, ["files"])
            self.assertNotIn("cleanup", self.record.view())
            self.record.warn("boxa-a", OWNER, ["files", "firewall-rule"])
            self.record.finish(True)
            self.record.begin("stop", [(Path("/p/b"), ("boxa-b", ID, START))], None, OWNER)     # another stop
            again = stopping.Record()                                               # and another start of the Lab
            again.load(file)
            entry = again.view()["cleanup"][0]
            self.assertEqual((entry["name"], entry["kinds"]), ("a", ["files", "firewall-rule"]))
            self.assertEqual(self.record.view()["cleanup"], [entry])
            again.choose({"choice": "acknowledge", "cleanup": "0"*16})
            self.assertEqual(len(again.cleanup()), 1)
            self.assertNotIn("cleanup", again.choose({"choice": "acknowledge", "cleanup": entry["id"]}))
            self.assertEqual(json.loads(file.read_text()), {})
            file.write_text('{"/x": {"id": "1", "kinds": ["secret"]}, "b": 1}')
            broken = stopping.Record()
            broken.load(file)
            self.assertEqual(broken.cleanup(), [])


class Progress(unittest.TestCase):
    def test_two_tabs_decide_once_while_the_action_has_its_lock(self):
        target = (Path("/p/app"), ("boxa-app", ID, START))
        self.enterContext(patch.object(stopping, "RECORD", stopping.Record()))
        self.enterContext(patch.object(stopping, "shared", return_value=True))
        engine = Engine([target[1]]).patched(self)
        engine.script["app", "report-stalls"] = Engine.stalls()
        with ThreadingHTTPServer(("127.0.0.1", 0), picker.Handler) as server:
            control = server.control = t3_web.Control(b"test")
            control.sessions = "session"
            threading.Thread(target=server.serve_forever, args=(.01,), daemon=True).start()

            def ask(path, body, **headers):
                fields = {"Origin": picker.ORIGIN, "Content-Type": "application/json", "X-Boxa": "session"}
                with contextlib.closing(http.client.HTTPConnection(*server.server_address, timeout=8)) as conn:
                    conn.request("POST", path, body=json.dumps(body), headers={**fields, **headers})
                    answer = conn.getresponse()
                    return answer.status, json.loads(answer.read())
            try:
                with control.maintenance, control.start, control.start:
                    results = []
                    work = threading.Thread(target=lambda: results.append(stopping.stop_many(
                        "stop", [target], lambda root, expected, gate: stopping.stop(*expected, gate.start, turn=gate)[0],
                        lambda *_: True, rescue=lambda *_: contextlib.nullcontext())))
                    work.start()
                    view = window("app")
                    # A page that was loaded again reads the same window and the same time.
                    self.now += 30
                    operation = ask("/progress", {"seen": -1})[1]["operation"]
                    self.assertEqual(operation["rows"][0]["recovery"]["window"], view["window"])
                    self.assertEqual(operation["rows"][0]["recovery"]["left"], 90)
                    self.assertNotIn("/p/app", json.dumps(operation))
                    body = {"choice": "now", "operation": operation["id"], "window": view["window"]}
                    self.assertEqual(ask("/recovery", body, Origin="null")[0], 403)
                    self.assertEqual(ask("/recovery", body, **{"X-Boxa": "other"})[0], 401)
                    self.assertEqual(ask("/recovery", body | {"container": ID})[0], 400)
                    self.assertEqual(ask("/recovery", body | {"operation": "0"*16})[0], 409)
                    self.assertEqual(engine.sent, [])
                    codes, meet = [], threading.Barrier(2, timeout=5)
                    def tab():
                        meet.wait()
                        codes.append(ask("/recovery", body)[0])
                    tabs = [threading.Thread(target=tab) for _ in range(2)]
                    for one in tabs:
                        one.start()
                    for one in tabs:
                        one.join()
                    work.join(5)
                self.assertIn(200, codes)
                self.assertLessEqual(set(codes), {200, 409})
                self.assertEqual((engine.sent, list(results[0].values())), ([("force", "app")], [stopping.KEPT]))
                self.assertEqual(ask("/recovery", body)[0], 409)
            finally:
                server.shutdown()

    def test_the_picker_answers_during_a_stop_without_docker(self):
        entered, release = threading.Event(), threading.Event()
        def stop(name, cid, started, turn):
            stopping.RECORD.running(name, turn.gate, stopping.STEPS["inner"] + "…")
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
                        "stop", [target], lambda root, expected, gate: stop(*expected, gate), lambda *_: True))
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
        record.begin("stop", [(Path("/p/app"), ("boxa-app", ID, START))], None, OWNER)
        record.settle("boxa-app", OWNER, UNVERIFIED, "x")
        record.finish(False)
        view = record.view()["operation"]
        self.assertEqual(view["rows"][0]["check"], "docker inspect -f '{{.State.Status}}' " + ID)
        self.assertFalse(view["ok"])
        with patch.object(stopping, "KEEP", -1):
            self.assertIsNone(record.view()["operation"])


if __name__ == "__main__":
    unittest.main()
