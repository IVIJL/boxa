"""Tests of enrolled.py and limit.py against the fake engine (issue 09). Start them with run.sh.

usage: enrolled_test.py [CASE...]

The harness is the one of issue 08, imported from `trial-08/admit_test.py` and pointed
at the program and the fake of this directory. The clock of the supervisor and the wall
time of the client are one file of the test. Everything else runs on the real clock.

Every case names the complete list of signals that a supervisor may give its own child,
in `box.marks`. Without an entry there must be none. No client may ever send a request
that ends work, `close` checks that for every case.
"""

import contextlib
import copy
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trial-08")]
import admit_test as old  # noqa: E402
import enrolled  # noqa: E402
import limit  # noqa: E402
from admit_test import G, INFO, SERVICE, STAT, case, read, until, write  # noqa: E402

spec = importlib.util.spec_from_file_location("fake_docker_09", os.path.join(HERE, "fake_docker.py"))
fake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)

# The harness of 08 reads these names when a case runs.
old.CASES.clear()
old.HERE, old.FakeEngine = HERE, fake.FakeEngine
old.ADMIT = [sys.executable, "-IB", os.path.join(HERE, "enrolled_under_test.py")]

SEC = 10**9
T0 = 1000 * SEC
WALL = 1798452000  # 2026-12-28T10:00:00Z, as the fake engine says for every start
FACTS = "{{.Id}}\t{{.Created}}\t{{.State.Status}}\t{{.State.StartedAt}}\t{{.State.ExitCode}}"
CONTRACT = ("--max-runtime", "100", "--grace", "10", "--after-grace", "kill")
LEAVE = ("--after-grace", "leave")
TERMS = {"maxRuntime": 100, "grace": 10, "afterGrace": "kill"}
FAR = 10**6  # seconds, past every deadline


class Box(old.Box):
    """The Box of 08 with a clock file and a list of expected signals."""

    def __init__(self, name, **options):
        super().__init__(name, **options)
        self.marks, self.neighbours = [], []
        self.contract_path = os.path.join(os.path.dirname(self.slot_path), "enrolled.json")
        self.clock = self.engine.path("clock")
        self.at(0)

    def at(self, seconds, steps=0):
        """Sets the clock, `steps` are nanoseconds."""
        write(self.clock, f"{T0 + seconds * SEC + steps} {WALL + seconds}\n")

    def judged(self, cid, number=1):
        """Waits until the supervisor of this start has made a whole step at the present time."""
        path, now = self.engine.path(f"judged-{cid}-{number}"), read(self.clock)
        until("the supervisor judges this moment", lambda: os.path.exists(path) and read(path) == now)

    def start(self, client, verb, *args, plain=False, contract=CONTRACT, env=(), **options):
        if plain:
            contract, env = (), {"ENROLLED_TEST_PLAIN": "1", **dict(env)}
        env = {"ENROLLED_TEST_CLOCK": self.clock, **dict(env)}
        return super().start(client, verb, *(contract if verb == "run" else ()), *args, env=env, **options)

    def recheck(self, code, outcome, slot, *texts, client="R", wait="0.2", **options):
        return self.start(client, "recheck", "--wait", wait, **options).end(code, outcome, slot, *texts)

    def file_data(self):
        return json.loads(read(self.contract_path))

    def run_data(self):
        with contextlib.suppress(FileNotFoundError):
            return self.file_data()["run"]
        return None

    def folder(self, token):
        return os.path.join(os.path.dirname(self.slot_path), token)

    def supervisor(self, token):
        """The report of the supervisor."""
        return json.loads(read(os.path.join(self.folder(token), "report.json")))

    def touch(self, name):
        write(self.engine.path(name), "")

    def ignore(self, cid):
        self.touch(f"ignore-{cid}")

    def open(self, verb):
        self.touch(f"gate-{verb}")

    def signals(self):
        return sorted(name for name in os.listdir(self.engine.base) if name.startswith(("TERM-", "KILL-")))

    def worked(self):
        return self.data().get("worked", [])

    def count(self, client, args):
        return self.log(client).count(args)

    def verbs(self, client):
        return [args[1] if args[0] == "container" else args[0] for args in self.log(client)]

    def passes(self, client):
        """Waits until one whole look has begun and ended after this moment."""
        seen = self.count(client, INFO)
        until(f"{client} looks again", lambda: self.count(client, INFO) >= seen + 3)

    def works(self, cid):
        box = self.data()["containers"][cid]
        assert box["state"] == "running" and enrolled.admit.procs.is_running(box["pid"]), box

    def ended(self, cid):
        until("the work ends", lambda: self.data()["containers"][cid]["state"] == "exited")

    def restart(self, cid, plain=False):
        """Somebody else ends the work and starts the same container again."""
        self.finish(cid)
        os.unlink(self.engine.path(f"finish-{cid}"))
        if plain:
            self.touch("unsupervised")
        with self.engine.state() as data:
            assert self.engine.apply(data, {"verb": "start", "id": cid}) is None

    def alter(self, cid, **fields):
        with self.engine.state() as data:
            data["containers"][cid].update(fields)

    def person_removes(self, cid):
        with self.engine.state() as data:
            del data["containers"][cid]

    def calls(self, client, *expected):
        """The whole list of engine calls of one client, repeated equal looks count once."""

        def folded(calls):
            looks = []
            for args in calls:
                looks.append(args)
                for size in (1, 2, 3):
                    tail = looks[-size:]
                    if len(looks) >= 2 * size and looks[-2 * size : -size] == tail and all(
                            args[0] == "info" or args[1] == "ls" or args[1:4] == ["inspect", "--format", FACTS]
                            for args in tail):  # fmt: skip
                        del looks[-size:]
                        break
            return looks

        seen, want = folded(self.log(client)), folded([args for group in expected for args in group])
        assert seen == want, f"calls of {client}\n seen {json.dumps(seen)}\n want {json.dumps(want)}"
        self.checked.append(client)

    def close(self):
        """What holds in every case: the signals, the bystanders, the Jobs store."""
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.engine.path("hold"))
        assert self.data()["containers"][SERVICE] == {
            "name": "shop-db-1", "state": "running", "labels": {"com.docker.compose.project": "shop"}}  # fmt: skip
        assert self.jobs_snapshot() == self.jobs, "the Jobs store changed"
        assert set(os.listdir(os.path.join(self.home, ".local/state/boxa"))) <= {"jobs", "admit-trial"}
        lines = [json.loads(line) for line in read(self.engine.path("calls")).splitlines()]
        for _, args in lines:
            verb = args[1] if args[0] == "container" else args[0]
            assert verb not in ("kill", "stop", "restart", "pause", "unpause", "update"), f"a client sent {args}"
            assert verb in ("info", "ls", "create", "start", "inspect", "logs", "rm"), args
            assert not {"-f", "--force", SERVICE, "shop-db-1", *self.neighbours} & set(args), args
        assert self.signals() == sorted(self.marks), f"signals {self.signals()}, expected {self.marks}"
        starts = [args[-1] for _, args in lines if args[:2] == ["container", "start"]]
        assert len(starts) == len(set(starts)), "one container was started twice by a client"
        return {client for client, _ in lines} - set(self.checked)


# The calls, written out here on purpose, not taken from enrolled.py.
def facts(cid):
    return [["container", "inspect", "--format", FACTS, cid]]


def look(cid):
    """One look and the verification of the start after it."""
    return [*old.look(cid), *facts(cid)]


def needs(cid):
    """The question whether this container needs a contract, for a run without one on file."""
    return [["container", "inspect", "--format", '{{.Id}}\t{{index .Config.Labels "boxa.admit.contract"}}', cid]]


def finish(cid):
    """The start is verified before the result is read and again before the removal."""
    return [*look(cid), ["container", "inspect", "--format", "{{.State.ExitCode}}", cid],
            ["container", "logs", "--tail", "200", cid], *look(cid), *old.remove(cid), *old.look(cid)]  # fmt: skip


def create(box, token):
    (*options, image, make, test), = old.create(box, token)
    return [[*options, "--label", "boxa.admit.contract=required", "--volume", f"{box.folder(token)}:/run/boxa-limit", image,
             "/usr/local/libexec/boxa-limit", *CONTRACT, "--", make, test]]  # fmt: skip


def to_work(box, token, cid):
    """Every call until the start is bound to the contract."""
    return [*old.preflight(box), *create(box, token), *facts(cid), *old.start(cid), *look(cid)]


def bound(box, client="A", args=(), **options):
    """A run that works, with its start in the contract, followed by its launcher."""
    box.hold()
    process = box.start(client, "run", *args, **options)
    run = until("the start is bound", lambda: (box.run_data() or {}).get("startedAt") and box.run_data())
    box.judged(run["id"])
    return process, run["token"], run["id"]


def left(box, *args):
    """The same, but its launcher has ended after a short `--follow`."""
    box.hold()
    box.start("A", "run", "--follow", "0.2", *args).end(82, "RUNNING", "held", "no client is needed for it")
    run = box.run_data()
    assert run["startedAt"] == box.data()["containers"][run["id"]]["startedAt"] and run["graceful"] is None, run
    box.judged(run["id"])
    box.checked.append("A")
    return run["token"], run["id"]


def next_run(box, client="next"):
    """The slot is free, so the next enrolled run is admitted and ends normally."""
    box.plan()
    box.at(0)
    before = box.run_data()["token"]
    box.hold()
    process = box.start(client, "run")
    run = until("the next start is bound", lambda: box.run_data()["token"] != before and box.run_data()["startedAt"]
                and box.run_data())  # fmt: skip
    box.finish(run["id"])
    process.end(0, "FINISHED", "free", "work output", "command-exit=0")
    box.calls(client, to_work(box, run["token"], run["id"]), finish(run["id"]))
    assert box.slot()["phase"] == "free" and box.own() == {}


HELD = ("No output is read, no exit code is taken over, nothing is sent, removed or released",
        "read only: docker container inspect --format", "no built-in way out")  # fmt: skip


def stays_held(box, cid, token, text, *shown):
    """Two more looks and `withdraw` say the same and change nothing. Only a person ends it."""
    files = (read(box.slot_path), read(box.contract_path))
    for client, verb, args in (("H1", "recheck", ()), ("H2", "recheck", ()), ("H3", "withdraw", ("--token", token))):
        done = box.start(client, verb, "--wait", "5", *args).end(80, "UNCERTAIN", "held", text, *HELD, *shown)
        assert "command-exit" not in done.text and "SECOND-START-ONLY" not in done.text, done.text
        assert set(box.verbs(client)) <= {"ls", "info", "inspect"}, box.log(client)
        box.checked.append(client)
    assert (read(box.slot_path), read(box.contract_path)) == files
    status = box.start("H4", "status").end(75, "BUSY", "held", token)
    assert "command-exit" not in status.text and cid in box.own(), status.text
    box.person_removes(cid)
    box.recheck(86, "RESULT-UNKNOWN", "free", "command-exit=unknown", client="H5")
    box.calls("H5", old.look(cid))
    assert box.run_data()["outcome"] == {"word": "RESULT-UNKNOWN", "exitCode": None}


# --------------------------------------------------------- the supervisor alone


class Parts:
    """The clock, the child and the report of one supervisor, all in memory."""

    def __init__(self, contract=TERMS, exists=False):
        self.time, self.code, self.writable, self.exists = 5 * SEC, None, True, exists
        self.events = []
        self.supervisor = limit.Supervisor(contract, lambda: self.time, lambda: WALL, self, self)

    def start(self):
        self.events.append("start")

    def poll(self):
        return self.code

    def signal(self, name):
        self.events.append(name)

    def create(self, data):
        if self.exists:
            raise FileExistsError
        self.write(data)

    def write(self, data):
        if not self.writable:
            raise OSError
        event = next((key for key in ("end", "fault", "forced", "graceful") if data[key] is not None), "begin")
        self.events.append(f"{event} sent" if event in limit.STAGES and data[event]["sent"] is not None else event)
        self.data = copy.deepcopy(data)

    def again(self):
        self.events.append("again")

    def step(self, elapsed):
        """One step at this time after the beginning. Returns what happened in it."""
        before = len(self.events)
        self.time = 5 * SEC + elapsed if type(elapsed) is int else elapsed
        self.supervisor.step()
        return self.events[before:]


END, LAST = 100 * SEC, 110 * SEC


def stop(elapsed, sent=None):
    """A stop on file, by default sent in the same moment as its intent was made."""
    return {"elapsed": elapsed, "at": WALL, "sent": elapsed if sent is None else sent}


class Slow(Parts):
    """Things happen while a record is written, and it keeps the model time of every real act."""

    def __init__(self, contract=TERMS, **during):
        super().__init__(contract)
        self.during, self.real, self.fails = during, [], None

    def start(self):
        super().start()
        self.real.append(("start", self.time // SEC))

    def signal(self, name):
        if self.fails:
            self.fails(self)
        super().signal(name)
        self.real.append((name, self.time // SEC))

    def write(self, data):
        super().write(data)
        self.during.pop(self.events[-1], lambda part: None)(self)

    def later(self, seconds):
        self.time += seconds * SEC

    def when(self, seconds, steps=0):
        """One step at this time of the model clock, not since the beginning."""
        self.time = seconds * SEC + steps
        self.supervisor.step()
        return self.real[1:]


@case
def decision_table_of_the_supervisor():
    leave = {**TERMS, "afterGrace": "leave"}
    term, later, meant, kill = stop(END), stop(END, END + 1), {**stop(END), "sent": None}, stop(LAST)
    for contract, elapsed, graceful, forced, want in (
            (TERMS, 0, None, None, None), (TERMS, END - 1, None, None, None), (TERMS, END, None, None, "graceful"),
            (TERMS, 9 * END, None, None, "graceful"), (TERMS, END, term, None, None), (TERMS, LAST - 1, term, None, None),
            (TERMS, LAST, term, None, "forced"), (TERMS, LAST, later, None, None), (TERMS, LAST + 1, later, None, "forced"),
            (TERMS, 9 * END, meant, None, None), (TERMS, 9 * END, term, kill, None),
            (TERMS, 9 * END, term, {**kill, "sent": None}, None),
            (leave, END, None, None, "graceful"), (leave, 9 * END, term, None, None)):  # fmt: skip
        assert limit.decide(contract, elapsed, graceful, forced) == want, (contract, elapsed, graceful, forced)


@case
def supervisor_records_first_and_signals_each_stage_once():
    one = Parts()
    assert one.supervisor.begin() is None and one.events == ["begin", "start"]
    assert [one.step(at) for at in (0, END - 1, END, END, LAST - 1, LAST, LAST, 9 * END)] == [
        [], [], ["graceful", "TERM", "graceful sent"], [], [], ["forced", "KILL", "forced sent"], [], []]  # fmt: skip
    assert one.data["graceful"] == stop(END) and one.data["forced"] == stop(LAST)
    one.code = 137
    assert one.step(9 * END) == ["end"] and one.data["end"] == 137
    assert limit.check(one.data, TERMS) == one.data

    leave = Parts({**TERMS, "afterGrace": "leave"})
    leave.supervisor.begin()
    assert [leave.step(at) for at in (END, LAST, FAR * SEC)] == [["graceful", "TERM", "graceful sent"], [], []]

    ended = Parts()  # the child ended just before, only its end is recorded
    ended.supervisor.begin()
    ended.code = 0
    assert ended.step(9 * END) == ["end"] and ended.data["graceful"] is None

    silent = Parts()  # an intent that cannot be written signals nothing, a later step may try again
    silent.supervisor.begin()
    silent.writable = False
    assert silent.step(END) == [] == silent.step(9 * END)
    silent.writable = True
    assert silent.step(9 * END + 1) == ["graceful", "TERM", "graceful sent"] and silent.data["graceful"]["elapsed"] == 9 * END + 1
    silent.writable = False
    assert silent.step(20 * END) == []
    silent.writable = True
    assert silent.step(20 * END) == ["forced", "KILL", "forced sent"]


@case
def a_slow_first_record_does_not_shorten_the_run():
    one = Slow(begin=lambda part: part.later(103))
    one.supervisor.begin()
    assert one.events == ["begin", "start"] and one.real == [("start", 108)]
    assert one.when(108) == [] == one.when(208, -1)
    assert one.when(208) == [("TERM", 208)] and one.data["graceful"] == stop(END)
    assert one.when(218, -1) == [("TERM", 208)] and one.when(218) == [("TERM", 208), ("KILL", 218)]
    assert limit.check(one.data, TERMS)


@case
def a_slow_intent_does_not_shorten_the_grace():
    for after in limit.AFTER:
        contract = {**TERMS, "afterGrace": after}
        one = Slow(contract, graceful=lambda part: part.later(12))
        one.supervisor.begin()
        assert one.when(105, -1) == [] and one.when(105) == [("TERM", 117)]
        assert one.data["graceful"] == stop(END, 112 * SEC)
        assert one.when(117) == one.when(127, -1) == [("TERM", 117)]
        want = [("TERM", 117), ("KILL", 127)][: 2 if after == "kill" else 1]
        assert one.when(127) == want == one.when(FAR), one.real
        assert limit.check(one.data, contract)


@case
def a_child_that_ended_during_the_write_gets_no_signal():
    def ends(part):
        part.code = 0

    one = Slow(graceful=ends)
    one.supervisor.begin()
    assert one.when(105) == [] and one.events == ["begin", "start", "graceful", "end"]
    assert one.data["graceful"] == {**stop(END), "sent": None} and one.data["end"] == 0 and limit.check(one.data, TERMS)
    two = Slow(forced=ends)
    two.supervisor.begin()
    assert two.when(105) == [("TERM", 105)] == two.when(115)
    assert two.data["forced"] == {**stop(LAST), "sent": None} and two.data["end"] == 0 and limit.check(two.data, TERMS)


@case
def an_unclear_signal_is_never_followed_by_a_harder_one():
    def refuse(part):
        raise ProcessLookupError

    def stop_clock(part):
        part.time = None

    def go_back(part):
        part.later(-1)

    def lock_file(part):
        part.writable = False

    for broken in (stop_clock, go_back):  # between the intent and the signal
        one = Slow(graceful=broken)
        one.supervisor.begin()
        assert one.when(105) == [] == one.when(115) == one.when(FAR), one.real
        assert one.events == ["begin", "start", "graceful", "fault"] and one.data["graceful"]["sent"] is None
    failed = Slow()  # nobody knows whether it arrived
    failed.fails = refuse
    failed.supervisor.begin()
    assert failed.when(105) == []
    failed.fails = None
    assert failed.when(115) == [] == failed.when(FAR) and failed.events == ["begin", "start", "graceful"]
    after = Slow()  # sent, but the time after it is not known
    after.supervisor.begin()
    after.signal = lambda name: (after.events.append(name), stop_clock(after))
    after.when(105)
    after.when(FAR)
    assert after.events == ["begin", "start", "graceful", "TERM", "graceful sent", "fault"]
    unsaid = Slow()  # the file cannot say yet that TERM was sent, the memory of this start knows it
    unsaid.fails = lock_file
    unsaid.supervisor.begin()
    assert unsaid.when(105) == [("TERM", 105)] == unsaid.when(115, -1) and unsaid.data["graceful"]["sent"] is None
    unsaid.fails, unsaid.writable = None, True
    assert unsaid.when(115) == [("TERM", 105), ("KILL", 115)] and unsaid.data["graceful"] == stop(END)


@case
def clock_fault_ends_every_decision():
    for bad in (None, "x", 1.5, True, 5 * SEC - 1):  # the last one is before the beginning
        one = Parts()
        one.supervisor.begin()
        one.time = bad
        one.supervisor.step()
        assert one.events == ["begin", "start", "fault"], (bad, one.events)
        assert one.step(9 * END) == [] and one.data["fault"] == "clock"
    back = Parts()  # lower than the reading before, although after the beginning
    back.supervisor.begin()
    assert [back.step(at) for at in (END, LAST - 1, LAST - 2, 9 * END)] == [["graceful", "TERM", "graceful sent"], [], ["fault"], []]
    late = Parts()  # the fault cannot be recorded at once
    late.supervisor.begin()
    late.writable = False
    late.step(-1)
    late.writable = True
    assert late.step(9 * END) == ["fault"] and late.step(9 * END) == []
    first = Parts()
    first.time = None
    assert first.supervisor.begin() is None and first.events == ["fault", "start"] and first.step(9 * END) == []


@case
def one_report_permits_one_start():
    second = Parts(exists=True)
    assert second.supervisor.begin() == 125 and second.events == ["again"]
    blocked = Parts()
    blocked.writable = False
    assert blocked.supervisor.begin() == 125 and blocked.events == []
    folder = os.path.join(old.TMP, "cases", "reports")
    assert limit.read(folder, TERMS) == (None, False)
    os.makedirs(folder)
    files = limit.ReportFile(folder)
    parts = Parts()
    parts.supervisor.report = files
    assert parts.supervisor.begin() is None and parts.events == ["start"] and os.listdir(folder) == ["report.json"]
    report, again = limit.read(folder, TERMS)
    assert report["began"] == WALL and not again
    other = Parts()
    other.supervisor.report = files
    assert other.supervisor.begin() == 125 and other.events == []
    assert limit.read(folder, TERMS) == (report, True) and sorted(os.listdir(folder)) == ["again", "report.json"]
    limit.clean(folder)
    assert not os.path.exists(folder)


@case
def arguments_of_the_supervisor_are_strict():
    good = [*CONTRACT, "--", "make", "--", "test"]
    assert limit.arguments(good) == (TERMS, ["make", "--", "test"])
    assert limit.invocation(TERMS) == ["/usr/local/libexec/boxa-limit", *CONTRACT, "--"]
    bad = [[], good[:7], good[2:], ["--grace", "10", "--max-runtime", "100", *good[4:]], ["--", *good], ["-v", "1", *good],
           [*good[:6], "make", "test"], [*good[:5], "stop", *good[6:]]]  # fmt: skip
    bad += [["--max-runtime", value, *good[2:]] for value in ("", "0", "-1", "+5", "1.5", "1_0", " 5", "05", "5s", "604801", "9" * 30)]
    for words in bad:
        try:
            limit.arguments(words)
        except ValueError:
            continue
        raise AssertionError(f"accepted {words}")


@case
def times_of_the_engine():
    never = ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00.000000000Z", "0001-01-01T00:00:00+00:00", "0001-01-01T00:00:00.0+01:00",
             "0001-01-01T01:00:00+01:00", "0001-01-01T00:00:00-05:00")  # fmt: skip
    assert {enrolled.moment(text) for text in never} == {enrolled.NEVER} and not any(map(enrolled._stamp, never))
    for text in ("2026-02-31T12:00:00Z", "2026-13-01T12:00:00Z", "2025-02-29T12:00:00Z", "2026-02-01T24:00:00Z", "2026-02-01T12:00:60Z",
                 "2026-02-01T12:00:00", "2026-02-01T12:00:00.1234567890Z", "2026-02-01T12:00:00+24:00", "2026-02-01T12:00:00+01:60",
                 "0001-01-01T00:00:00.000000001Z", "0001-01-02T00:00:00Z", "0000-01-01T00:00:00Z", "", " 2026-02-01T12:00:00Z",
                 "2026-02-01T12:00:00Z\n", "\u0662026-02-01T12:00:00Z", None, 5):  # fmt: skip
        assert enrolled.moment(text) is None and not enrolled._stamp(text), text
    exact = enrolled.moment("2026-12-28T10:00:00.123456789Z")
    assert exact.second - enrolled.YEAR_1970 == WALL and exact.fraction == "123456789"
    assert exact == enrolled.moment("2026-12-28T12:30:00.123456789+02:30") != enrolled.moment("2026-12-28T10:00:00.123456788Z")
    assert enrolled.moment("2028-02-29T12:00:00.5Z") == enrolled.moment("2028-02-29T12:00:00.500Z")


# ------------------------------------------------------------ contract and time


@case
def cancellation_on_the_exact_boundary_and_the_next_run():
    box = Box("valid")
    client, token, cid = bound(box)
    box.at(100, -1)
    box.judged(cid)
    box.passes("A")
    assert box.signals() == [] and box.supervisor(token)["graceful"] is None
    box.works(cid)
    box.at(100)
    client.end(88, "CANCELLED", "free", f"token={token} container={cid} stop=graceful command-exit=143", "work output",
               "sent a graceful stop (TERM) after 100.0 s", "cannot be told whether the command had finished")  # fmt: skip
    box.marks = [f"TERM-{cid}-1"]
    box.calls("A", to_work(box, token, cid), finish(cid))
    run = box.run_data()
    assert run["outcome"] == {"word": "CANCELLED", "exitCode": 143}
    assert run["graceful"] == {"elapsed": 100 * SEC, "at": WALL + 100, "sent": 100 * SEC} and run["forced"] is None
    assert not os.path.exists(box.folder(token)), "its report directory is gone after the outcome is on file"
    next_run(box)
    return box


@case
def ignored_term_gets_one_kill_on_the_grace_boundary():
    box = Box("escalate")
    client, token, cid = bound(box)
    box.ignore(cid)
    box.at(100)
    box.judged(cid)  # with the time after TERM on record, so the clock may go on
    box.at(110, -1)
    box.judged(cid)
    assert box.signals() == [f"TERM-{cid}-1"] and box.supervisor(token)["forced"] is None
    box.works(cid)
    box.at(110)
    client.end(88, "CANCELLED", "free", "stop=forced command-exit=137")
    box.marks = [f"TERM-{cid}-1", f"KILL-{cid}-1"]
    box.calls("A", to_work(box, token, cid), finish(cid))
    assert box.run_data()["forced"]["elapsed"] - box.run_data()["graceful"]["elapsed"] == 10 * SEC
    next_run(box)
    return box


@case
def ignored_term_is_left_to_a_person():
    box = Box("leave")
    client, token, cid = bound(box, args=LEAVE)
    box.ignore(cid)
    box.marks = [f"TERM-{cid}-1"]
    box.at(100)
    box.judged(cid)  # with the time after TERM on record, so the clock may go on
    box.at(109)
    box.passes("A")
    assert client.process.poll() is None
    box.at(110)
    client.end(82, "RUNNING", "held", "It ignored that, its grace is over", "a person decides")
    box.at(FAR)
    box.judged(cid)
    box.recheck(82, "RUNNING", "held", "a person decides", wait="300", client="B")
    box.calls("B", look(cid))
    box.works(cid)
    box.finish(cid)
    box.recheck(88, "CANCELLED", "free", "stop=graceful command-exit=0", "cannot be told whether", client="C")
    box.calls("C", finish(cid))
    box.checked.append("A")
    next_run(box)
    return box


@case
def the_supervisor_acts_without_any_client():
    box = Box("alone")
    token, cid = left(box)
    box.at(100)
    box.ended(cid)
    assert box.supervisor(token)["end"] == 143 and box.slot()["phase"] == "running"
    box.recheck(88, "CANCELLED", "free", "stop=graceful command-exit=143")
    box.marks = [f"TERM-{cid}-1"]
    box.calls("R", finish(cid))
    next_run(box)
    return box


@case
def interrupted_clients_stop_nothing_and_the_deadline_stays():
    box = Box("interrupt")
    launcher, token, cid = bound(box)
    clients = {name: box.start(name, "recheck", "--wait", "60") for name in ("HUP", "TERM", "group")}
    clients["INT"] = launcher
    for name in clients:
        until(f"{name} looks", lambda name=name: box.count("A" if name == "INT" else name, facts(cid)[0]) >= 2)
    os.killpg(clients["group"].process.pid, signal.SIGTERM)  # as T3 does with a tool call
    for name in ("INT", "TERM", "HUP"):
        clients[name].process.send_signal(getattr(signal, f"SIG{name}"))
    for name, code in (("INT", 130), ("TERM", 143), ("HUP", 129), ("group", 143)):
        clients[name].end(code, "INTERRUPTED", "held", token, "The interruption itself stops nothing",
                          "its own supervisor keeps the deadline without any client")  # fmt: skip
    box.checked += ["A", "HUP", "TERM", "group"]
    box.judged(cid)
    box.works(cid)
    assert box.signals() == [] and box.slot()["phase"] == "running"
    box.at(100)
    box.ended(cid)
    box.marks = [f"TERM-{cid}-1"]
    box.recheck(88, "CANCELLED", "free", "stop=graceful command-exit=143")
    box.calls("R", finish(cid))
    return box


@case
def work_that_ends_just_before_the_deadline_is_finished():
    box = Box("just-before")
    client, token, cid = bound(box)
    box.at(100, -1)
    box.judged(cid)
    box.change(exit=7)
    box.finish(cid)
    box.at(FAR)
    client.end(7, "FINISHED", "free", "command-exit=7")
    box.calls("A", to_work(box, token, cid), finish(cid))
    assert box.run_data()["graceful"] is None and box.run_data()["outcome"] == {"word": "FINISHED", "exitCode": 7}
    return box


@case
def a_hung_supervisor_gets_one_warning_only():
    box = Box("hung")
    client, token, cid = bound(box)
    box.touch("hung")
    time.sleep(0.3)  # its last step may still run
    box.at(140 - 1)
    box.passes("A")
    assert "WARNING" not in read(client.file + ".err")
    box.at(140)
    client.says("WARNING the time of this run is over by the wall clock, but its supervisor has not acted")
    box.passes("A")
    assert read(client.file + ".err").count("WARNING") == 1 and client.process.poll() is None
    box.works(cid)
    os.unlink(box.engine.path("hung"))
    client.end(88, "CANCELLED", "free", "stop=graceful")
    box.marks = [f"TERM-{cid}-1"]
    box.calls("A", to_work(box, token, cid), finish(cid))
    assert box.run_data()["graceful"]["elapsed"] == 140 * SEC
    return box


@case
def waiting_setup_and_a_late_start_are_not_runtime():
    box = Box("not-runtime")
    box.hold()
    box.memory("cgroup", 10 * G, 9 * G, 0)
    client = box.start("A", "run", "--wait", "30", "--settle", "20")
    client.says("WAITING NO-CAPACITY")
    box.at(10000)
    box.plan(create={"reply": "gate"}, start={"effect": "pending", "reply": "eof"})
    box.memory("cgroup", 10 * G, 2 * G, G)
    until("the container", box.own)
    box.at(20000)
    box.open("create")
    client.says("LOST-REPLY `start`")
    box.at(30000)
    box.passes("A")
    assert box.run_data()["startedAt"] is None
    assert box.engine.land("start") is None
    run = until("the start is bound", lambda: box.run_data()["startedAt"] and box.run_data())
    box.judged(run["id"])
    box.at(30100, -1)
    box.judged(run["id"])
    assert box.signals() == []
    box.at(30100)
    client.end(88, "CANCELLED", "free")
    box.marks = [f"TERM-{run['id']}-1"]
    box.calls("A", old.preflight(box), create(box, run["token"]), facts(run["id"]), old.start(run["id"]), old.look(run["id"]),
              finish(run["id"]))  # fmt: skip
    return box


@case
def work_that_ended_before_the_first_look_is_bound():
    box = Box("quick")
    box.plan(start={"reply": "gate"})
    client = box.start("A", "run")
    cid = until("the start", lambda: box.data()["started"])[0]
    box.ended(cid)
    assert box.run_data()["startedAt"] is None
    box.open("start")
    client.end(0, "FINISHED", "free", "work output", "command-exit=0")
    run = box.run_data()
    assert run["startedAt"].startswith("2026-12-28T10:00:00.") and run["outcome"]["word"] == "FINISHED"
    box.calls("A", to_work(box, run["token"], cid), finish(cid))
    return box


@case
def plain_run_of_08_is_never_stopped():
    box = Box("plain")
    client, _, cid = bound(box, "first")
    box.finish(cid)
    client.end(0, "FINISHED", "free")
    box.start("A", "run", "--follow", "0.2", plain=True).end(82, "RUNNING", "held")
    cid = box.slot()["id"]
    create_call = next(args for args in box.log("A") if args[1] == "create")
    assert create_call[-3:] == ["img:1", "make", "test"] and "--volume" not in create_call
    box.at(FAR)
    seen = box.recheck(82, "RUNNING", "held", wait="0")
    assert "contract" not in seen.text and "supervisor" not in seen.text, seen.text
    box.works(cid)
    box.start("S", "status").end(75, "BUSY", "held", "the run that holds the slot has none")
    box.finish(cid)
    box.recheck(0, "FINISHED", "free")
    done = old.finish(cid)
    box.calls("R", old.look(cid), needs(cid), done[:2], needs(cid), done[2:])
    return box


@case
def the_contract_has_no_defaults_and_the_same_bounds_everywhere():
    box = Box("usage")
    for name in ("--max-runtime", "--grace", "--after-grace"):
        cut = CONTRACT.index(name)
        box.start("U", "run", contract=CONTRACT[:cut] + CONTRACT[cut + 2 :]).end(2, "USAGE", "unchanged", name)
    for name, value in (("--max-runtime", "0"), ("--max-runtime", "604801"), ("--grace", "0"), ("--grace", "0.5"), ("--grace", "3601"),
                        ("--after-grace", "stop")):  # fmt: skip
        box.start("U", "run", name, value).end(2, "USAGE", "unchanged", name)
    box.calls("U")
    assert not os.path.exists(box.slot_path)
    client, token, cid = bound(box, args=("--max-runtime", "604800", "--grace", "3600"))
    contract = {"maxRuntime": 604800, "grace": 3600, "afterGrace": "kill"}
    assert box.run_data()["contract"] == contract == box.supervisor(token)["contract"]
    data, report = box.file_data(), box.supervisor(token)
    box.finish(cid)
    client.end(0, "FINISHED", "free")
    words = ["--max-runtime", "604800", "--grace", "3600", "--after-grace", "kill", "--", "x"]
    assert limit.arguments(words)[0] == contract
    assert enrolled.check(data) and limit.check(report, contract)
    for field, index in (("maxRuntime", 1), ("grace", 3)):
        over = {**contract, field: contract[field] + 1}
        for check, args in ((enrolled.check, ({**data, "run": {**data["run"], "contract": over}},)),
                            (limit.check, ({**report, "contract": over}, over)),
                            (limit.arguments, ([*words[:index], str(over[field]), *words[index + 1 :]],))):  # fmt: skip
            try:
                check(*args)
            except ValueError:
                continue
            raise AssertionError(f"accepted {args}")
    box.checked.append("A")
    return box


@case
def no_start_without_a_stored_contract_and_a_verified_target():
    box = Box("no-contract")
    client = box.start("A", "run", "--settle", "20", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    box.phase("reserved")
    reading = box.blocked("gauge")
    with box.locked():
        box.feed("gauge", last=True, blocked=reading)
        client.says("the contract was not stored")
    client.end(83, "NOT-STARTED", "free", "in use by another client")
    box.calls("A", old.preflight(box))
    assert box.run_data() is None
    box.plan(inspect={"reply": "down"})
    box.start("B", "run").end(80, "UNCERTAIN", "held", "no verified target: no answer to `inspect`")
    assert "rm" not in box.verbs("B"), "what cannot be verified is not removed either"
    box.plan()
    box.recheck(0, "NOT-STARTED", "free", client="B2")
    box.plan(create={"reply": "gate"})
    client = box.start("C", "run")
    cid = until("the container", lambda: next(iter(box.own()), None))
    box.alter(cid, startedAt="2026-12-28T09:00:00Z")
    box.open("create")
    client.end(80, "UNCERTAIN", "held", "no verified target", "one that has been started", *HELD)
    assert "rm" not in box.verbs("C")
    box.person_removes(cid)
    box.recheck(86, "RESULT-UNKNOWN", "free", client="C2")
    assert box.data()["started"] == []
    box.checked += ["B", "B2", "C", "C2"]
    next_run(box)
    return box


# ------------------------------------------------------- identity of one start


@case
def second_start_before_the_first_look_is_not_adopted():
    """A1 of the review: the reply to `start` is late, and the container was started again."""
    box = Box("a1")
    box.hold()
    box.plan(start={"reply": "gate"})
    client = box.start("A", "run", timeout=20)
    cid = until("the start", lambda: box.data()["started"])[0]
    token = box.run_data()["token"]
    until("the first start works", lambda: box.worked())
    box.restart(cid)
    until("the second start leaves its marker", lambda: os.path.exists(os.path.join(box.folder(token), "again")))
    box.ended(cid)
    assert box.data()["containers"][cid]["exit"] == 125 and box.worked() == [[cid, 1]], "the second start did no work"
    box.at(100)
    box.open("start")
    done = client.end(80, "UNCERTAIN", "held", "another start", *HELD)
    assert "work output" not in done.text and "command-exit" not in done.text, done.text
    box.calls("A", to_work(box, token, cid))
    stays_held(box, cid, token, "another start")
    next_run(box)
    return box


@case
def second_start_without_a_marker_is_not_adopted_either():
    box = Box("a1-no-marker")
    box.hold()
    box.plan(start={"reply": "gate"})
    client = box.start("A", "run", timeout=20)
    cid = until("the start", lambda: box.data()["started"])[0]
    token = box.run_data()["token"]
    until("the first start works", lambda: box.worked())
    box.finish(cid)
    os.chmod(box.folder(token), 0o500)
    box.restart(cid)
    until("the second start ends", lambda: box.data()["containers"][cid].get("exit") == 125)
    assert os.listdir(box.folder(token)) == ["report.json"] and box.worked() == [[cid, 1]]
    os.chmod(box.folder(token), 0o700)
    box.open("start")
    done = client.end(80, "UNCERTAIN", "held", "another start", *HELD)
    assert "work output" not in done.text, done.text
    box.calls("A", to_work(box, token, cid))
    stays_held(box, cid, token, "another start")
    return box


@case
def second_start_gets_no_signal_of_the_first_contract():
    """A2 of the review in this design: nothing of start 1 can reach start 2."""
    box = Box("a2")
    token, cid = left(box)
    box.at(50)
    box.judged(cid)
    box.restart(cid, plain=True)  # so that there is work which a late signal could hit
    until("the second start works", lambda: box.worked() == [[cid, 1], [cid, 2]])
    for seconds in (100, 110, FAR):
        box.at(seconds)
        box.recheck(80, "UNCERTAIN", "held", "another start", *HELD, client=f"R{seconds}")
        box.checked.append(f"R{seconds}")
    box.works(cid)
    assert box.signals() == []
    stays_held(box, cid, token, "another start")
    return box


@case
def result_of_a_second_start_is_not_taken_over():
    """A3 of the review, with both clients: the look at the working and at the ended second start."""
    for name, early in (("a3", True), ("a3-late", False)):
        box = Box(name)
        token, cid = left(box)
        box.restart(cid, plain=True)
        until("the second start works", lambda box=box: len(box.worked()) == 2)
        box.at(FAR)
        if early:
            box.recheck(80, "UNCERTAIN", "held", "another start", *HELD, client="E", wait="300")
            box.calls("E", look(cid))
        box.change(exit=29, output="SECOND-START-ONLY\n")
        box.finish(cid)
        assert box.data()["containers"][cid]["exit"] == 29
        done = box.recheck(80, "UNCERTAIN", "held", "another start", *HELD)
        assert "SECOND-START-ONLY" not in done.text and "command-exit" not in done.last, done.text
        box.calls("R", old.look(cid) if early else look(cid))
        stays_held(box, cid, token, "another start")
        if early:
            assert box.close() == set()
    box.change(exit=0, output="work output\n")
    os.unlink(box.engine.path("unsupervised"))
    next_run(box)
    return box


@case
def start_that_changes_between_the_result_and_the_removal():
    box = Box("window")
    token, cid = left(box)
    box.finish(cid)
    box.plan(**{"B:logs": {"reply": "gate"}})
    client = box.start("B", "recheck", "--wait", "20", timeout=20)
    until("the output is read", lambda: box.verbs("B")[-1:] == ["logs"])
    time.sleep(0.3)  # the call is on file just before the fake takes the output
    box.restart(cid, plain=True)
    until("the second start works", lambda: len(box.worked()) == 2)
    box.change(exit=29, output="SECOND-START-ONLY\n")
    box.finish(cid)
    box.open("logs")
    done = client.end(80, "UNCERTAIN", "held", "work output", "another start", "the output that was shown and the exit code on record "
                      "cannot be trusted", *HELD)  # fmt: skip
    assert "command-exit" not in done.last and "SECOND-START-ONLY" not in done.text, done.text
    box.calls("B", finish(cid)[:-3])
    assert box.slot()["exitCode"] == 0 and box.run_data()["startChanged"] is True
    stays_held(box, cid, token, "cannot be trusted")
    return box


@case
def unbound_start_is_not_taken_over():
    box = Box("unbound")
    box.hold()
    box.plan(start={"reply": "gate"})
    client = box.start("A", "run")
    until("the start", lambda: box.data()["started"])
    client.kill()  # after the start took effect, before its answer
    box.open("start")
    cid, = box.own()
    token = box.run_data()["token"]
    assert box.slot()["phase"] == "starting" and box.run_data()["startedAt"] is None
    seen = box.recheck(82, "RUNNING", "held", "never bound to the contract", wait="0.6")
    assert seen.text.count("WARNING") == 1, seen.text
    box.calls("R", look(cid))
    box.finish(cid)
    done = box.recheck(80, "UNCERTAIN", "held", "never bound to the contract", *HELD, client="S", wait="300")
    assert "work output" not in done.text and box.run_data()["startedAt"] is None, done.text
    box.calls("S", look(cid))
    box.checked.append("A")
    stays_held(box, cid, token, "never bound")
    next_run(box)
    return box


@case
def unusable_times_bind_and_start_nothing():
    for index, bad in enumerate(("0001-01-01T00:00:00.000000000Z", "2026-02-31T12:00:00Z")):
        box = Box(f"started-{index}")
        box.hold()
        box.plan(start={"reply": "gate"})
        client = box.start("A", "run", timeout=20)
        cid = until("the start", lambda box=box: box.data()["started"])[0]
        until("it works", box.worked)
        box.alter(cid, startedAt=bad)
        box.open("start")
        done = client.end(80, "UNCERTAIN", "held", "its start could not be verified")
        assert bad not in done.text and box.run_data()["startedAt"] is None, done.text
        box.calls("A", to_work(box, box.run_data()["token"], cid))
        assert box.close() == set()

        box = Box(f"created-{index}")
        box.plan(create={"reply": "gate"})
        client = box.start("A", "run")
        cid = until("the container", lambda box=box: next(iter(box.own()), None))
        real = box.data()["containers"][cid]["created"]
        box.alter(cid, created=bad)
        box.open("create")
        client.end(80, "UNCERTAIN", "held", "no start was requested")
        assert box.data()["started"] == [] and "rm" not in box.verbs("A")
        box.alter(cid, created=real, startedAt="0001-01-01T01:00:00.000+01:00")  # never started, said in another way
        box.recheck(0, "NOT-STARTED", "free")
        box.calls("R", look(cid), old.remove(cid), old.look(cid))
        box.checked.append("A")
        if index == 0:
            assert box.close() == set()
    return box


@case
def changed_target_gets_nothing():
    box = Box("target")
    token, cid = left(box)
    box.state(cid, "paused")
    box.recheck(82, "RUNNING", "held", "is paused")
    box.state(cid, "running")
    box.calls("R", look(cid))
    box.label(cid, "token", "0" * 32)
    box.recheck(80, "UNCERTAIN", "held", "not the recorded target", client="L")
    box.label(cid, "token", token)
    box.change(id="engine-2")
    box.recheck(80, "UNCERTAIN", "held", "engine is 'engine-2'", client="L")
    box.change(id="engine-1")
    box.calls("L", old.look(cid))
    box.finish(cid)
    box.alter(cid, created="2026-12-28T11:00:00Z")
    done = box.recheck(80, "UNCERTAIN", "held", "another identity", *HELD, client="S")
    assert "work output" not in done.text
    box.calls("S", look(cid))
    other = "ab" * 32  # another container under the same name
    with box.engine.state() as data:
        data["containers"][other] = data["containers"].pop(cid)
    box.neighbours = [other]
    box.recheck(86, "RESULT-UNKNOWN", "free", "is gone", "command-exit=unknown", client="T")
    box.calls("T", old.look(cid))
    assert other in box.own()
    return box


@case
def launcher_pid_of_an_unrelated_process():
    box = Box("pid")
    client, token, cid = bound(box)
    client.kill()
    stranger = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        start = enrolled.admit.procs.process_start_time(stranger.pid)
        write(box.slot_path, json.dumps({**box.slot(), "launcher": {"pid": stranger.pid, "startTime": start}}))
        box.at(100)
        box.recheck(88, "CANCELLED", "free", wait="20")
        assert stranger.poll() is None, "a PID on record is not a target"
    finally:
        stranger.kill()
        stranger.wait()
    box.marks = [f"TERM-{cid}-1"]
    box.calls("R", finish(cid))
    box.checked.append("A")
    return box


# ------------------------------------------------- reports and files that lie


@case
def a_forged_report_grants_no_stop():
    box = Box("forged")
    token, cid = left(box)
    box.ignore(cid)
    path = os.path.join(box.folder(token), "report.json")
    box.at(50)
    box.judged(cid)
    true = box.supervisor(token)
    # Valid in itself, and it claims both stages long ago. The clock says 50 s.
    stage = {"elapsed": 100 * SEC, "at": WALL - 1000, "sent": 100 * SEC}
    write(path, json.dumps({**true, "graceful": stage, "forced": {**stage, "elapsed": 110 * SEC, "sent": 110 * SEC}}))
    box.recheck(82, "RUNNING", "held", "It still works, a person decides", wait="300", client="F")
    write(path, json.dumps({**true, "graceful": stage}))
    box.at(100, -1)
    box.judged(cid)
    assert box.signals() == []
    box.at(100)
    box.judged(cid)  # with the time after TERM on record, so the clock may go on
    box.marks = [f"TERM-{cid}-1"]
    true = box.supervisor(token)
    # The tampering of the review: at the same time the TERM looks 12 s older.
    write(path, json.dumps({**true, "graceful": {**true["graceful"], "elapsed": 88 * SEC}}))
    files = (read(box.slot_path), read(box.contract_path))
    box.recheck(84, "STATE", "held", "graceful.elapsed", "nothing is read, removed or released", client="F")
    box.at(110, -1)
    box.judged(cid)
    assert box.signals() == box.marks, "12 s in a file are not a grace"
    good, contract = {**true, "forced": stop(LAST)}, true["contract"]
    assert limit.check(good, contract)
    bad = [{**good, "forced": {**good["forced"], "elapsed": 110 * SEC - 1}}, {**good, "graceful": None}, {**good, "version": True},
           {**good, "graceful": {**good["graceful"], "sent": None}}, {**good, "graceful": {**good["graceful"], "sent": 100 * SEC + 1}},
           {**good, "graceful": {**good["graceful"], "sent": 100 * SEC - 1}}, {**good, "forced": {**good["forced"], "sent": 0}},
           {**good, "graceful": {**good["graceful"], "elapsed": 100 * SEC - 1}}, {**good, "fault": "x"}, {**good, "end": 256},
           {**good, "contract": {**contract, "grace": 9}}, {**good, "MARK": 1}, {**good, "contract": {**contract, "afterGrace": "leave"}},
           {key: value for key, value in good.items() if key != "end"}, [], None]  # fmt: skip
    for data in bad:
        try:
            limit.check(data, contract)
        except ValueError as exc:
            assert "MARK" not in str(exc)
            continue
        raise AssertionError(f"accepted {data}")
    box.touch("hung")  # the files below must stay as they are
    time.sleep(0.3)
    write(box.engine.path(f"finish-{cid}"), "")
    for text in (json.dumps(bad[0]), json.dumps(bad[10]), '{"MARK', " " * 5000, None):
        if text is None:
            os.unlink(path)
            os.mkfifo(path)
        else:
            write(path, text)
        done = box.recheck(84, "STATE", "held", "is not usable", client="F")
        assert "MARK" not in done.text, done.text
    assert files == (read(box.slot_path), read(box.contract_path)) and set(box.verbs("F")) == {"ls", "info", "inspect"}
    os.unlink(path)
    os.unlink(box.engine.path("hung"))
    box.ended(cid)  # its supervisor writes what it knows itself
    box.recheck(88, "CANCELLED", "free", "stop=graceful command-exit=0", client="G")
    box.calls("G", finish(cid))
    box.checked.append("F")
    return box


@case
def unusable_report_of_a_container_that_is_gone():
    box = Box("no-report")
    token, cid = left(box)
    box.finish(cid)
    write(os.path.join(box.folder(token), "report.json"), "{")
    box.recheck(84, "STATE", "held", "is not usable")
    box.calls("R", look(cid))
    box.person_removes(cid)
    box.recheck(86, "RESULT-UNKNOWN", "free", "the result is not known", client="S")
    box.calls("S", old.look(cid))
    next_run(box)
    return box


@case
def lost_removal_reply_keeps_the_proven_result():
    box = Box("rm-lost")
    token, cid = left(box)
    box.at(100)
    box.ended(cid)
    box.marks = [f"TERM-{cid}-1"]
    box.plan(rm={"effect": "pending", "reply": "eof"})
    box.recheck(80, "UNCERTAIN", "held", "is in progress", "command-exit=143")
    box.calls("R", finish(cid))
    assert box.engine.land("rm") is None
    box.recheck(88, "CANCELLED", "free", "stop=graceful command-exit=143", client="S")
    box.calls("S", old.look(cid))
    next_run(box)
    return box


@case
def container_that_vanished_has_an_unknown_result():
    """No client verified its start at the end, so not even a requested stop makes it CANCELLED."""
    box = Box("vanished")
    token, cid = left(box)
    box.at(100)
    box.ended(cid)
    box.marks = [f"TERM-{cid}-1"]
    box.person_removes(cid)
    box.recheck(86, "RESULT-UNKNOWN", "free", "sent a graceful stop", "command-exit=unknown")
    box.calls("R", old.look(cid))
    assert box.run_data()["graceful"]["elapsed"] == 100 * SEC
    next_run(box)
    return box


@case
def clock_fault_is_one_warning_and_no_stop():
    box = Box("fault")
    client, token, cid = bound(box)
    write(box.clock, f"x {WALL}\n")
    client.says("WARNING the supervisor of this run cannot read its clock")
    box.at(FAR)
    box.judged(cid)
    box.passes("A")
    box.works(cid)
    assert box.supervisor(token)["fault"] == "clock" and box.signals() == []
    box.finish(cid)
    done = client.end(0, "FINISHED", "free", "command-exit=0")
    assert done.text.count("WARNING") == 1, done.text
    box.calls("A", to_work(box, token, cid), finish(cid))
    return box


@case
def work_that_returns_125_differs_from_a_start_without_a_report():
    """The container ends with 125 both times. Only the first one ever ran its command."""
    for name, ran in (("worked-125", True), ("never-ran", False)):
        box = Box(name)
        box.change(exit=125)
        box.plan(**{"create": {"reply": "gate"}, "start": {"reply": "gate"}, "rm": {"reply": "gate"}, "X:info": {"reply": "gate"}})
        client = box.start("A", "run", timeout=20)
        cid = until("the container", lambda box=box: next(iter(box.own()), None))
        token = box.run_data()["token"]
        if not ran:
            os.chmod(box.folder(token), 0o500)
        box.open("create")
        until("the start", lambda box=box: box.data()["started"])
        box.ended(cid)
        assert box.data()["containers"][cid]["exit"] == 125 and box.worked() == ([[cid, 1]] if ran else [])
        late = box.start("X", "recheck", "--wait", "60", timeout=30)
        until("the listing is done and the look is held", lambda box=box: box.log("X") == old.look(cid))
        box.open("start")
        until("the removal is requested", lambda box=box: "rm" in box.verbs("A"))
        assert box.slot()["phase"] == "cleaning" and box.slot().get("exitCode") == (125 if ran else None)
        status = box.start("S", "status").end(75, "BUSY", "held", token)
        assert ("command-exit" in status.text) == ("command-exit=125" in status.last) == ran, status.text
        box.open("rm")
        word, shown, code = ("FINISHED", "125", 125) if ran else ("RESULT-UNKNOWN", "unknown", None)
        done = client.end(125 if ran else 86, word, "free", f"container={cid} command-exit={shown}")
        assert box.run_data()["outcome"] == {"word": word, "exitCode": code}
        box.open("info")
        seen = late.end(0 if ran else 86, word, "unchanged", f"container={cid} command-exit={shown}")
        status = box.start("S", "status").end(0, "FREE", "free", f"OUTCOME run {token}: {word}, exit code {shown}")
        for text in (done.text, seen.text, status.text):
            assert ran or not any(part in text for part in ("FINISHED", "exit=125", "code 125", "did not run")), text
        box.calls("A", to_work(box, token, cid), finish(cid))
        box.checked.append("X")
        assert not {"rm", "logs"} & set(box.verbs("X"))
        if ran:
            assert box.close() == set()
    box.change(exit=0)
    next_run(box)
    return box


@case
def an_intent_alone_is_no_cancellation():
    box = Box("intent")
    token, cid = left(box)
    path = os.path.join(box.folder(token), "report.json")
    box.touch("hung")  # the files below must stay as they are
    time.sleep(0.3)
    meant = {**stop(END), "sent": None}
    write(path, json.dumps({**box.supervisor(token), "graceful": meant}))
    box.recheck(82, "RUNNING", "held", "recorded the intent of a graceful stop (TERM)", "but not that it was sent",
                "Its end is not verified yet")  # fmt: skip
    box.at(10)
    seen = box.recheck(82, "RUNNING", "held", "It may not act any more, a person decides", wait="300")
    assert "sent a" not in seen.text and "It ignored that" not in seen.text, seen.text
    box.calls("R", look(cid))
    os.unlink(box.engine.path("hung"))
    box.finish(cid)
    write(path, json.dumps({**box.supervisor(token), "graceful": meant}))
    done = box.recheck(0, "FINISHED", "free", "but not that it was sent", "command-exit=0", client="S")
    assert "CANCELLED" not in done.text and "sent a" not in done.text, done.text
    box.calls("S", finish(cid))
    assert box.run_data()["graceful"] == meant and box.run_data()["outcome"] == {"word": "FINISHED", "exitCode": 0}
    next_run(box)
    assert box.file_data()["lastStop"] is None
    return box


@case
def a_failed_logs_call_is_no_output_of_the_run():
    for reply, text in (("refuse", "the engine refused `logs`"), ("down", "no answer to `logs`")):
        box = Box(f"logs-{reply}")
        token, cid = left(box)
        box.change(exit=7)
        box.finish(cid)
        box.plan(logs={"reply": reply, "text": "MARK-logs /sample/unused"})
        done = box.recheck(0, "FINISHED", "free", text, "command-exit=7")
        assert "MARK" not in done.text and "daemon" not in done.text and "work output" not in done.text, done.text
        box.calls("R", finish(cid))
        if reply == "refuse":
            assert box.close() == set()
    return box


# ------------------------------------------ a missing contract, a lost `create`


@case
def a_missing_contract_never_means_the_rules_of_08():
    for name in ("missing", "of-another"):
        box = Box(f"contract-{name}")
        token, cid = left(box)
        box.restart(cid, plain=True)
        until("the second start works", lambda box=box: len(box.worked()) == 2)
        box.change(exit=29, output="SECOND-START-ONLY\n")
        box.finish(cid)
        if name == "missing":
            os.unlink(box.contract_path)
        else:
            data = box.file_data()
            write(box.contract_path, json.dumps({**data, "run": {**data["run"], "token": "0" * 32}}))
        slot, folder, aside = read(box.slot_path), box.folder(token), box.file("aside")

        def held(sign, code, outcome, text, verbs, box=box, slot=slot, token=token):
            for step, verb, args in ((1, "recheck", ()), (2, "recheck", ()), (3, "withdraw", ("--token", token))):
                client = f"{sign}-{step}"
                done = box.start(client, verb, "--wait", "0.2", *args).end(code, outcome, "held", f"token={token}", text)
                assert "SECOND-START-ONLY" not in done.text and "command-exit" not in done.text, done.text
                assert set(box.verbs(client)) == verbs and read(box.slot_path) == slot, box.log(client)
                box.checked.append(client)

        lacks = f"the run in the slot was enrolled, but {box.contract_path} has no contract for it"
        held("both", 84, "STATE", lacks, set())  # it needs no answer of the engine
        status = box.start("status", "status").end(75, "BUSY", "held", "was enrolled, but its contract is not on file")
        assert "nothing here ends it" not in status.text and "command-exit" not in status.text, status.text
        os.rename(folder, aside)
        held("label", 84, "STATE", lacks, {"ls", "info", "inspect"})
        box.start("status", "status").end(75, "BUSY", "held", "Whether it needs one only the engine can say")
        for reply in ("down", "refuse"):
            box.plan(inspect={"reply": reply, "text": "MARK"})
            held(reply, 80, "UNCERTAIN", "the engine did not say whether it needs one", {"ls", "info", "inspect"})
        box.plan()
        os.rename(aside, folder)
        assert cid in box.own()
        box.person_removes(cid)
        held("directory", 84, "STATE", lacks, set())
        if name == "missing":
            assert box.close() == set()
    return box


@case
def a_late_create_is_cleaned_up_by_its_verified_id():
    box = Box("create-lost")
    box.plan(create={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run", settle=0.1).end(80, "UNCERTAIN", "held", "a late one is possible")
    token = box.run_data()["token"]
    box.calls("A", old.preflight(box), create(box, token), old.search(token))
    box.plan()
    assert box.engine.land("create") is None
    cid, = box.own()

    def withdraw(name, *expected):
        done = box.start(name, "withdraw", "--token", token, "--wait", "0").end(*expected)
        assert "Traceback" not in done.text and done.text.count("admit: RESULT ") == 1, done.text
        return done

    box.label(cid, "generation", "run-9")  # not in every part the container of this run
    withdraw("foreign", 80, "UNCERTAIN", "held", "not the recorded target")
    box.calls("foreign", old.search(token))
    box.label(cid, "generation", "run-1")
    box.plan(inspect={"reply": "down"})
    withdraw("silent", 80, "UNCERTAIN", "held", "no answer to `inspect`", f"container={cid}", f"--filter id={cid}")
    box.calls("silent", old.search(token), facts(cid))
    box.plan()
    assert box.slot()["phase"] == "withdrawn" and cid in box.own()
    withdraw("W", 0, "NOT-STARTED", "free", f"token={token} container={cid}")
    box.calls("W", old.search(token), facts(cid), old.remove(cid), old.look(cid))
    assert box.own() == {} and box.data()["started"] == [] and "Traceback" not in client.text
    assert box.run_data()["outcome"] == {"word": "NOT-STARTED", "exitCode": None}
    next_run(box)
    return box


@case
def a_refused_create_that_made_its_container_is_cleaned_up():
    box = Box("create-refused")
    box.plan(create={"reply": "gate", "text": "fixture refusal"})
    client = box.start("A", "run")
    cid = until("the container", lambda: next(iter(box.own()), None))
    token = box.run_data()["token"]
    box.open("create")
    done = client.end(83, "NOT-STARTED", "free", "fixture refusal", f"token={token} container={cid}")
    assert "Traceback" not in done.text and done.text.count("admit: RESULT ") == 1, done.text
    box.calls("A", old.preflight(box), create(box, token), old.listing(box), old.search(token), facts(cid), old.remove(cid),
              old.look(cid))  # fmt: skip
    assert box.own() == {} and box.data()["started"] == [] and not os.path.exists(box.folder(token))
    next_run(box)
    return box


@case
def text_of_the_engine_stays_out_of_09():
    box = Box("engine-text")
    marks = ("MARK-fixture", "/sample/unused", "MARK-run-arg")
    refusal = {"reply": "refuse", "text": " ".join(marks)}

    def clean(*texts):
        for root, _, files in os.walk(os.path.dirname(box.slot_path)):
            texts += tuple(read(os.path.join(root, name)) for name in files)
        assert not [mark for mark in marks for text in texts if mark in text], texts

    box.plan(inspect=refusal)
    first = box.start("B", "run").end(80, "UNCERTAIN", "held", "the engine refused `inspect`")
    clean(first.text)
    box.plan()
    box.recheck(0, "NOT-STARTED", "free", client="C")
    token, cid = left(box)
    for state in ("working", "ended"):
        box.plan(inspect=refusal)
        seen = box.recheck(80, "UNCERTAIN", "held", "the engine refused `inspect`")
        clean(seen.text, box.start("S", "status").end(75, "BUSY", "held", token).text)
        if state == "working":
            box.change(output="MARK-output of the run\n")
            box.finish(cid)
    box.calls("R", look(cid))
    box.plan()
    done = box.recheck(0, "FINISHED", "free", "MARK-output of the run", client="D")  # replayed on purpose
    box.calls("D", finish(cid))
    clean(done.text, box.start("S", "status").end(0, "FREE", "free", "FINISHED, exit code 0").text)
    box.checked += ["B", "C"]
    return box


@case
def a_late_client_repeats_the_outcome_on_file():
    for name, code, word in (("late-cancelled", 143, "CANCELLED"), ("late-finished", 7, "FINISHED")):
        box = Box(name)
        launcher, token, cid = bound(box)
        box.plan(**{"X:info": {"reply": "gate"}, "Z:inspect": {"reply": "gate"}})
        late = [box.start("X", "recheck", "--wait", "60", timeout=30), box.start("Z", "recheck", "--wait", "0", timeout=30)]
        until("the listing is done and the look is held", lambda box=box: box.log("X") == old.look(cid))
        until("the verification is held", lambda box=box: box.log("Z") == look(cid))
        if word == "CANCELLED":
            box.at(100)
            box.marks = [f"TERM-{cid}-1"]
            launcher.end(88, word, "free", f"command-exit={code}")
        else:
            box.change(exit=code)
            box.finish(cid)
            launcher.end(code, word, "free", f"command-exit={code}")
        files = (read(box.slot_path), read(box.contract_path))
        assert box.run_data()["outcome"] == {"word": word, "exitCode": code}
        box.open("info")
        box.open("inspect")
        for client in late:
            client.end(88 if word == "CANCELLED" else 0, word, "unchanged", token, f"command-exit={code}")
        assert ("stop=graceful" in late[0].last) == (word == "CANCELLED") and late[0].last == late[1].last
        box.start("S", "status").end(0, "FREE", "free", f"run {token}: {word}, exit code {code}")
        assert files == (read(box.slot_path), read(box.contract_path))
        assert not {"rm", "logs"} & {*box.verbs("X"), *box.verbs("Z")}
        box.checked += ["A", "X", "Z"]
        if word == "CANCELLED":
            assert box.close() == set()
    return box


@case
def a_late_client_leaves_a_newer_run_alone():
    box = Box("moved")
    launcher, token, cid = bound(box)
    box.plan(**{"W:info": {"reply": "gate"}})
    watcher = box.start("W", "recheck", "--wait", "60", timeout=30)
    until("the listing is done and its look is held", lambda: box.log("W") == old.look(cid))
    box.at(100)
    launcher.end(88, "CANCELLED", "free", "command-exit=143")
    box.marks = [f"TERM-{cid}-1"]
    newer = box.start("B", "run")
    run = until("the newer run is bound", lambda: box.run_data()["token"] != token and box.run_data()["startedAt"]
                and box.run_data())  # fmt: skip
    data = box.file_data()
    assert data["lastStop"]["token"] == token and data["lastStop"]["outcome"]["word"] == "CANCELLED", data
    box.open("info")
    watcher.end(88, "CANCELLED", "unchanged", f"token={token}", "stop=graceful command-exit=143")
    box.calls("W", old.look(cid))
    box.passes("B")
    box.works(run["id"])
    assert box.file_data() == data, "the watcher changed nothing on file"
    box.finish(run["id"])
    newer.end(0, "FINISHED", "free", "work output", "command-exit=0")
    box.checked += ["A", "B"]
    return box


# ---------------------------------------------------- warn only and bystanders


@case
def pressure_warns_once_and_refuses_new_work():
    box = Box("pressure")
    client, token, cid = bound(box)
    for name in ("memory.pressure", "cpu.pressure"):
        write(box.file(f"cgroup/{name}"), "some avg10=99.00 avg60=99.00 avg300=99.00 total=9\nfull avg10=99.00 avg60=99.00 "
              "avg300=99.00 total=9\n")  # fmt: skip
    box.at(99)
    box.memory("cgroup", 10 * G, 10 * G, 0)
    client.says("WARNING the reserve of this Project is in use")
    box.passes("A")
    box.works(cid)
    box.start("B", "run").end(75, "BUSY", "unchanged", token)
    box.memory("cgroup", 10 * G, 2 * G, G)
    client.says("CALM the reserve of this Project is free again")
    box.passes("A")
    box.finish(cid)
    done = client.end(0, "FINISHED", "free")
    assert done.text.count("WARNING") == 1 and done.text.count("CALM") == 1, done.text
    box.calls("A", to_work(box, token, cid), finish(cid))
    box.memory("cgroup", 10 * G, 10 * G, 0)
    box.start("B", "run").end(76, "NO-CAPACITY", "unchanged")
    box.calls("B")
    box.memory("cgroup", 10 * G, 2 * G, G)
    next_run(box)
    return box


@case
def unusable_reading_warns_and_stops_nothing():
    box = Box("blind")
    client, token, cid = bound(box)
    box.at(99)
    os.unlink(box.file("cgroup/memory.stat"))
    client.says("MEASUREMENT-MISSING")
    box.passes("A")
    write(box.file("cgroup/memory.stat"), STAT.format(9 * G, 0, 0))
    client.says("MEASUREMENT-INCONSISTENT")
    box.passes("A")
    write(box.file("cgroup/memory.max"), "max\n")
    client.says("UNLIMITED")
    box.passes("A")
    box.works(cid)
    box.finish(cid)
    done = client.end(0, "FINISHED", "free")
    assert done.text.count("WARNING") == 3 and "in use" not in done.text, done.text
    box.calls("A", to_work(box, token, cid), finish(cid))
    return box


@case
def silent_engine_changes_nothing():
    box = Box("engine")
    token, cid = left(box)
    box.plan(ls={"reply": "down"})
    box.recheck(80, "UNCERTAIN", "held", "Cannot connect")
    box.calls("R", old.look(cid)[:1])
    box.plan(inspect={"reply": "silent"})
    box.recheck(80, "UNCERTAIN", "held", "could not be verified: no answer to `inspect`", client="S", wait="0", timeout=1.5)
    box.calls("S", look(cid))
    box.works(cid)
    box.at(100)  # the supervisor needs no engine
    box.ended(cid)
    box.recheck(80, "UNCERTAIN", "held", client="S2", wait="0", timeout=1.5)
    box.calls("S2", look(cid))
    box.plan()
    box.recheck(88, "CANCELLED", "free", client="T")
    box.marks = [f"TERM-{cid}-1"]
    box.calls("T", finish(cid))
    next_run(box)
    return box


@case
def bystanders_survive_a_valid_cancellation():
    box = Box("bystanders")
    other = Box("bystanders-two", project="/projects/two", share=box)
    shared = "5f" * 32
    with box.engine.state() as data:
        data["containers"][shared] = {"name": "shared-1", "state": "running", "labels": {"boxa.admit.project": "other"}}
    eater = subprocess.Popen(["sleep", "60"], start_new_session=True)
    job = subprocess.Popen(["sleep", "60"], env={"PATH": "/usr/bin:/bin", "BOXA_JOB_ID": "job-1"}, start_new_session=True)
    write(os.path.join(box.home, ".local/state/boxa/jobs/x/job-1/record.json"),
          json.dumps({"state": "running", "pid": job.pid}))  # fmt: skip
    box.jobs = other.jobs = box.jobs_snapshot()
    try:
        neighbour, other_token, other_id = bound(other, "B", args=("--max-runtime", "600000"))
        client, token, cid = bound(box)
        box.neighbours = [shared]
        before = box.data()["containers"]
        box.memory("cgroup", 10 * G, 10 * G, 0)
        client.says("WARNING the reserve of this Project is in use")
        box.passes("A")
        assert box.signals() == [], "the reserve is no trigger"
        box.at(100)
        client.end(88, "CANCELLED", "free")
        box.marks = other.marks = [f"TERM-{cid}-1"]
        after = box.data()["containers"]
        assert {key: after[key] for key in (shared, SERVICE, other_id)} == {
            key: before[key] for key in (shared, SERVICE, other_id)}  # fmt: skip
        other.judged(other_id)
        other.works(other_id)
        assert eater.poll() is None and job.poll() is None
        assert other.slot()["phase"] == "running" and other.supervisor(other_token)["graceful"] is None
        other.finish(other_id)
        neighbour.end(0, "FINISHED", "free")
        box.calls("A", to_work(box, token, cid), finish(cid))
        box.checked.append("B")
    finally:
        for process in (eater, job):
            process.kill()
            process.wait()
    other.close()
    return box


# ------------------------------------------------------------------- the files


@case
def the_files_are_closed_bounded_and_without_content():
    box = Box("diagnostic")
    os.mkdir(box.file("MARK-bind"))
    box.change(output="MARK-output\n", errors="MARK-errors\n")
    secret = {"MARK_NAME": "MARK-value"}
    client, token, cid = bound(box, args=("--image", "mark-image:1", "--bind", f"{box.file('MARK-bind')}:/MARK-target",
                                          "--workdir", "/MARK-workdir"), command=("MARK-command", "MARK-argument"), env=secret)  # fmt: skip
    box.ignore(cid)
    box.at(100)
    box.judged(cid)  # with the time after TERM on record, so the clock may go on
    report = read(os.path.join(box.folder(token), "report.json"))
    assert os.listdir(box.folder(token)) == ["report.json"] and os.stat(box.folder(token)).st_mode & 0o777 == 0o700
    assert set(json.loads(report)) == {"version", "contract", "began", "graceful", "forced", "fault", "end"}
    box.at(110)
    client.end(88, "CANCELLED", "free", "MARK-output", "MARK-errors")
    box.marks = [f"TERM-{cid}-1", f"KILL-{cid}-1"]
    text = read(box.contract_path)
    for content in (text, report):
        assert "mark-" not in content.lower() and "mark_" not in content.lower() and box.base not in content, content
    assert os.stat(box.contract_path).st_mode & 0o777 == 0o600
    data = json.loads(text)
    assert set(data) == {"version", "run", "lastStop"} and data["lastStop"] is None
    assert set(data["run"]) == {"token", "project", "generation", "engine", "id", "created", "contract", "startedAt", "startChanged",
                                "graceful", "forced", "outcome"}  # fmt: skip
    box.checked.append("A")
    box.start("S", "status").end(0, "FREE", "free", "an earlier run", "at most 100 s, then TERM", "sent a forced stop",
                                 "CANCELLED, exit code 137")  # fmt: skip
    box.change(output="work output\n", errors="")
    for name in ("next-1", "next-2"):  # only the last stop survives, however many runs follow
        next_run(box, name)
        data = box.file_data()
        assert data["lastStop"]["token"] == token and data["run"]["graceful"] is None
        assert set(data["lastStop"]) == {"token", "contract", "graceful", "forced", "outcome"}
        assert len(read(box.contract_path)) < 4096
    box.start("S", "status").end(0, "FREE", "free", f"LAST-STOP run {token}: CANCELLED, exit code 137")
    box.calls("S")
    assert sorted(os.listdir(os.path.dirname(box.contract_path))) == ["enrolled.json", "lock", "slot.json"]
    return box


@case
def shapes_of_the_contract_file():
    top, word = 1 << 63, "b" * 64
    stamp = "2026-12-28T10:00:00.123456789+01:00"
    contract = {"maxRuntime": 604800, "grace": 3600, "afterGrace": "kill"}
    graceful, forced = ({"elapsed": at, "at": 1 << 40, "sent": at} for at in (top - 3600 * SEC, top))
    unknown = {"word": "RESULT-UNKNOWN", "exitCode": None}
    last = {"token": "a" * 32, "contract": contract, "graceful": graceful, "forced": forced,
            "outcome": {"word": "CANCELLED", "exitCode": 255}}  # fmt: skip
    run = {**last, "project": word, "generation": word, "engine": word, "id": "c" * 64, "created": stamp, "startedAt": stamp,
           "startChanged": False}  # fmt: skip
    largest = {"version": 3, "run": run, "lastStop": last}
    assert enrolled.check(copy.deepcopy(largest)) == largest
    assert len(json.dumps(largest, indent=1)) < limit.FILE_LIMIT == 4096
    bare = {**run, **dict.fromkeys(("engine", "id", "created", "startedAt", "graceful", "forced", "outcome"))}
    small = {"version": 3, "run": bare, "lastStop": None}
    assert enrolled.check(small) == small

    def with_run(**fields):
        return {**largest, "run": {**run, **fields}}

    assert enrolled.check(with_run(startChanged=True, outcome=unknown))
    bad = [None, [], "x", {}, {**largest, "version": True}, {**largest, "version": 2}, {**largest, "more": 1}, {**largest, "run": []}]
    bad += [{**largest, "run": {key: value for key, value in run.items() if key != name}} for name in run]
    bad += [with_run(**fields) for fields in (
        {"command": "make"}, {"token": "A" * 32}, {"id": "c" * 12}, {"id": None}, {"engine": None}, {"startChanged": 1},
        {"created": "0001-01-01T00:00:00Z"}, {"created": "2026-02-31T12:00:00Z"}, {"startedAt": "0001-01-01T00:00:00.000Z"},
        {"startedAt": "2026-02-31T12:00:00Z"}, {"startChanged": True}, {"contract": {**contract, "afterGrace": "leave"}},
        {"contract": {**contract, "grace": 3601}}, {"contract": {**contract, "maxRuntime": True}}, {"graceful": None},
        {"graceful": {**graceful, "elapsed": 604800 * SEC - 1}}, {"graceful": {**graceful, "elapsed": top - 3600 * SEC + 1}},
        {"graceful": {**graceful, "sent": None}, "forced": None}, {"forced": {**forced, "sent": top - 1}},
        {"outcome": {"word": "FINISHED", "exitCode": None}},
        {"graceful": {**graceful, "elapsed": 1.5}}, {"forced": {**forced, "error": "x"}}, {"outcome": {"word": "FINISHED"}},
        {"outcome": {"word": "STOPPED", "exitCode": 1}}, {"outcome": {"word": "FINISHED", "exitCode": 256}},
        {"outcome": {**unknown, "exitCode": 0}}, {"graceful": None, "forced": None})]  # fmt: skip
    for data in bad:
        try:
            enrolled.check(data)
        except ValueError:
            continue
        raise AssertionError(f"accepted {data}")


@case
def damaged_contract_file_stops_every_client():
    box = Box("damaged")
    token, cid = left(box)
    good = read(box.contract_path)
    data = json.loads(good)
    client = box.start("W", "recheck", "--wait", "60")
    box.passes("W")
    write(box.contract_path, "{")
    client.end(84, "STATE", "held", "is not usable")
    box.finish(cid)
    run = data["run"]
    for text in ("{", "[]", json.dumps({**data, "run": {**run, "more": 1}}), json.dumps({**data, "run": {**run, "id": None}})):
        write(box.contract_path, text)
        box.recheck(84, "STATE", "held", "is not usable", "nothing is read, removed or released")
    for verb, args in (("status", ()), ("withdraw", ("--token", token)), ("run", ())):
        box.start("R", verb, *args).end(84, "STATE", "held")
    box.calls("R")
    # A file that fits its shape but not the slot record.
    write(box.contract_path, json.dumps({**data, "run": {**run, "engine": "engine-9"}}))
    box.recheck(84, "STATE", "held", "differ in engine", client="S")
    box.calls("S", old.look(cid))
    assert box.slot()["phase"] == "running" and cid in box.own()
    write(box.contract_path, good)
    box.recheck(0, "FINISHED", "free", "work output", client="T")
    box.calls("T", finish(cid))
    write(box.contract_path, "{")
    box.start("U", "run").end(84, "STATE", "unchanged")
    box.calls("U")
    assert box.slot()["phase"] == "free" and read(box.contract_path) == "{"
    box.checked.append("W")
    return box


if __name__ == "__main__":
    sys.exit(old.main())
