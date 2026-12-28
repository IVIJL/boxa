"""Tests of enrolled.py against the fake engine (issue 09). Start them with run.sh.

usage: enrolled_test.py [CASE...]

The harness is the one of issue 08, imported from `trial-08/admit_test.py` and
pointed at the program and the fake of this directory. The contract clock and the
boot ID are files of the test. Everything else runs on the real clock.

Every case names the complete list of stop requests that the engine may get, in
`box.stops`. Without an entry there must be none.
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
FACTS = "{{.Id}}\t{{.Created}}\t{{.State.Status}}\t{{.State.StartedAt}}"
CONTRACT = ("--max-runtime", "100", "--grace", "10", "--after-grace", "kill")
LEAVE = ("--after-grace", "leave")
FAR = 10**6  # seconds, past every deadline


class Box(old.Box):
    """The Box of 08 with a contract clock, a boot ID and a list of expected stops."""

    def __init__(self, name, **options):
        super().__init__(name, **options)
        self.stops, self.neighbours = [], []
        self.contract_path = os.path.join(os.path.dirname(self.slot_path), "enrolled.json")
        self.at(0)
        write(self.file("boot"), "boot-1\n")

    def at(self, seconds, steps=0):
        """Sets the contract clock, `steps` are nanoseconds."""
        write(self.file("clock"), f"{T0 + seconds * SEC + steps}\n")

    def start(self, client, verb, *args, plain=False, contract=CONTRACT, env=(), **options):
        if plain:
            contract, env = (), {"ENROLLED_TEST_PLAIN": "1", **dict(env)}
        clock = {"ENROLLED_TEST_CLOCK": self.file("clock"), "ENROLLED_TEST_BOOT": self.file("boot")}
        return super().start(client, verb, *(contract if verb == "run" else ()), *args, env={**clock, **dict(env)}, **options)

    def recheck(self, code, outcome, slot, *texts, client="R", wait="0.2", **options):
        return self.start(client, "recheck", "--wait", wait, **options).end(code, outcome, slot, *texts)

    def file_data(self):
        return json.loads(read(self.contract_path))

    def run_data(self):
        with contextlib.suppress(FileNotFoundError):
            return self.file_data()["run"]
        return None

    def ignore(self, cid):
        write(self.engine.path(f"ignore-{cid}"), "")

    def open(self, verb):
        write(self.engine.path(f"gate-{verb}"), "")

    def shut(self, *verbs):
        for verb in verbs:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.engine.path(f"gate-{verb}"))

    def sent(self, client=None):
        return [args[3:] for args in self.log(client) if args[1] == "kill"]

    def count(self, client, args):
        return self.log(client).count(args)

    def passes(self, client):
        """Waits until one whole look has begun and ended after this moment."""
        seen = self.count(client, INFO)
        until(f"{client} looks again", lambda: self.count(client, INFO) >= seen + 3)

    def works(self, cid):
        box = self.data()["containers"][cid]
        assert box["state"] == "running" and enrolled.admit.procs.is_running(box["pid"]), box

    def ended(self, cid):
        until("the work ends", lambda: self.data()["containers"][cid]["state"] == "exited")

    def restart(self, cid):
        """Somebody else ends the work and starts the same container again."""
        self.finish(cid)
        os.unlink(self.engine.path(f"finish-{cid}"))
        with self.engine.state() as data:
            assert self.engine.apply(data, {"verb": "start", "id": cid}) is None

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
        """What holds in every case: the stops, the bystanders, the Jobs store."""
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.engine.path("hold"))
        assert self.data()["containers"][SERVICE] == {
            "name": "shop-db-1", "state": "running", "labels": {"com.docker.compose.project": "shop"}}  # fmt: skip
        assert self.jobs_snapshot() == self.jobs, "the Jobs store changed"
        assert set(os.listdir(os.path.join(self.home, ".local/state/boxa"))) <= {"jobs", "admit-trial"}
        lines = [json.loads(line) for line in read(self.engine.path("calls")).splitlines()]
        for _, args in lines:
            verb = args[1] if args[0] == "container" else args[0]
            assert verb in ("info", "ls", "create", "start", "inspect", "logs", "rm", "kill"), args
            assert not {"-f", "--force", SERVICE, "shop-db-1", *self.neighbours} & set(args), args
            assert verb != "kill" or (args[:3] == ["container", "kill", "--signal"] and len(args) == 5), args
        assert self.sent() == self.stops, f"stops sent {self.sent()}, expected {self.stops}"
        starts = [args[-1] for _, args in lines if args[:2] == ["container", "start"]]
        assert len(starts) == len(set(starts)), "one container was started twice"
        return {client for client, _ in lines} - set(self.checked)


# The calls, written out here on purpose, not taken from enrolled.py.
def facts(cid):
    return [["container", "inspect", "--format", FACTS, cid]]


def stop(name, cid):
    """One stop and the verification right before it."""
    return [*old.look(cid), *facts(cid), ["container", "kill", "--signal", name, cid]]


def create(box, token):
    (verb, *rest), = old.create(box, token)
    return [[verb, rest[0], "--init", *rest[1:]]]


def to_work(box, token, cid):
    """Every call until the start is bound to the contract."""
    return [*old.preflight(box), *create(box, token), *facts(cid), *old.start(cid), *old.look(cid), *facts(cid)]


def bound(box, client="A", args=(), **options):
    """A run that works, with its start in the contract, followed by its launcher."""
    box.hold()
    process = box.start(client, "run", *args, **options)
    run = until("the start is bound", lambda: (box.run_data() or {}).get("start") and box.run_data())
    return process, run["token"], run["id"]


def left(box, *args):
    """The same, but its launcher has ended after a short `--follow`."""
    box.hold()
    box.start("A", "run", "--follow", "0.2", *args).end(82, "RUNNING", "held", "nobody watches the deadline")
    run = box.run_data()
    assert run["start"]["mark"] == T0 and run["graceful"] is None, run
    box.checked.append("A")
    return run["token"], run["id"]


def next_run(box, client="next"):
    """The slot is free, so the next enrolled run is admitted and ends normally."""
    box.plan()
    box.at(0)
    before = box.run_data()["token"]
    box.hold()
    process = box.start(client, "run")
    run = until("the next start is bound", lambda: box.run_data()["token"] != before and box.run_data()["start"]
                and box.run_data())  # fmt: skip
    box.finish(run["id"])
    process.end(0, "FINISHED", "free", "work output", "command-exit=0")
    box.calls(client, to_work(box, run["token"], run["id"]), old.finish(run["id"]))
    assert box.slot()["phase"] == "free" and box.own() == {}


# ------------------------------------------------------------ contract and time


@case
def the_decision_uses_only_contract_start_and_clock():
    start = {"startedAt": "2026-12-28T10:00:00Z", "mark": T0, "boot": "b"}
    run = {"generation": "g", "contract": {"maxRuntime": 100, "grace": 10, "afterGrace": "kill"}, "start": start,
           "graceful": None, "forced": None}  # fmt: skip
    leave = {**run, "contract": {**run["contract"], "afterGrace": "leave"}}

    def said(run, clock, boot="b", generation="g"):
        return enrolled.decide(run, enrolled.Now(clock, boot, generation))

    end = T0 + 100 * SEC
    assert [said(run, at) for at in (T0, end - 1, end, 10 * end)] == ["early", "early", "graceful", "graceful"]
    assert said({**run, "start": None}, 10 * end) == "unbound"
    assert [said(run, end, "other"), said(run, end, ""), said(run, end, "b", "h"), said(run, T0 - 1)] == ["stale"] * 4
    for reply, word in ((None, "unanswered"), ("unanswered", "unanswered"), ("refused", "refused")):
        assert said({**run, "graceful": {"reply": reply, "graceMark": None}}, 10 * end) == word
        forced = {"graceful": {"reply": "accepted", "graceMark": end}, "forced": {"reply": reply}}
        assert said({**run, **forced}, 10 * end) == word
    asked = {"graceful": {"reply": "accepted", "graceMark": end}}
    late = end + 10 * SEC
    assert [said({**run, **asked}, at) for at in (end - 1, end, late - 1, late)] == ["stale", "grace", "grace", "forced"]
    assert said({**leave, **asked}, late) == "ignored" and said({**run, **asked}, late, "other") == "stale"
    assert said({**run, **asked, "forced": {"reply": "accepted"}}, 10 * end) == "ending"


@case
def valid_cancellation_and_the_next_run():
    box = Box("valid")
    client, token, cid = bound(box)
    box.plan(kill={"reply": "gate"})
    box.at(100)
    until("the request", box.sent)
    entry = box.run_data()["graceful"]
    assert (entry["reason"], entry["reply"], entry["runtime"]) == ("deadline", None, 100 * SEC), "recorded before it was sent"
    box.open("kill")
    client.end(88, "CANCELLED", "free", f"container={cid} stop=graceful stop-reply=accepted command-exit=143",
               "cannot be told from here", "work output")  # fmt: skip
    box.stops = [["TERM", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.finish(cid))
    run = box.run_data()
    assert run["outcome"] == {"word": "CANCELLED", "exitCode": 143} and run["graceful"]["reply"] == "accepted"
    assert run["graceful"]["graceMark"] == T0 + 100 * SEC and run["forced"] is None
    next_run(box)
    return box


@case
def one_step_before_the_deadline_nothing_happens():
    box = Box("boundary")
    client, token, cid = bound(box)
    box.at(100, -1)
    box.passes("A")
    assert box.sent() == [] and box.run_data()["graceful"] is None
    box.works(cid)
    box.at(100)
    client.end(88, "CANCELLED", "free")
    box.stops = [["TERM", cid]]
    assert box.run_data()["graceful"]["runtime"] == 100 * SEC
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.finish(cid))
    return box


@case
def work_that_ends_just_before_the_deadline_is_finished():
    box = Box("just-before")
    client, token, cid = bound(box)
    box.at(100, -1)
    box.finish(cid)
    box.at(FAR)
    client.end(0, "FINISHED", "free", "command-exit=0")
    box.calls("A", to_work(box, token, cid), old.finish(cid))
    assert box.run_data()["graceful"] is None and box.run_data()["outcome"]["word"] == "FINISHED"
    return box


@case
def work_that_ends_between_the_check_and_the_request():
    box = Box("between")
    client, token, cid = bound(box)
    box.plan(kill={"ended": True})
    box.at(100)
    done = client.end(0, "FINISHED", "free", "command-exit=0", "is not running", "So it did not end the run")
    assert "CANCELLED" not in done.text
    box.stops = [["TERM", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.finish(cid))
    run = box.run_data()
    assert run["graceful"]["reply"] == "refused" and "is not running" in run["graceful"]["error"]
    assert run["outcome"] == {"word": "FINISHED", "exitCode": 0}
    next_run(box)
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
    assert box.run_data()["start"] is None
    assert box.engine.land("start") is None
    run = until("the start is bound", lambda: box.run_data()["start"] and box.run_data())
    assert run["start"]["mark"] == T0 + 30000 * SEC
    box.at(30100, -1)
    box.passes("A")
    assert box.sent() == []
    box.at(30100)
    client.end(88, "CANCELLED", "free")
    box.stops = [["TERM", run["id"]]]
    box.calls("A", to_work(box, run["token"], run["id"]), stop("TERM", run["id"]), old.finish(run["id"]))
    return box


@case
def waiting_for_the_slot_is_not_runtime():
    box = Box("slot-wait")
    first, token, cid = bound(box, args=("--max-runtime", "600000"))
    waiter = box.start("B", "run", "--wait", "30")
    waiter.says("WAITING BUSY")
    box.at(50000)
    box.finish(cid)
    first.end(0, "FINISHED", "free")
    run = until("the waiter is bound", lambda: box.run_data()["token"] != token and box.run_data()["start"] and box.run_data())
    assert run["start"]["mark"] == T0 + 50000 * SEC
    box.passes("B")
    box.works(run["id"])
    box.finish(run["id"])
    waiter.end(0, "FINISHED", "free")
    box.calls("A", to_work(box, token, cid), old.finish(cid))
    box.calls("B", to_work(box, run["token"], run["id"]), old.finish(run["id"]))
    return box


@case
def after_the_follow_time_only_a_later_recheck_acts():
    box = Box("follow")
    token, cid = left(box)
    box.at(99)
    box.recheck(82, "RUNNING", "held", "It has run 99.0 s", client="B")
    box.at(500)
    time.sleep(0.3)  # nobody is there to act
    assert box.sent() == []
    box.start("C", "withdraw", "--wait", "0.2", "--token", token).end(82, "RUNNING", "held")
    assert box.sent() == [], "`withdraw` never stops a run"
    box.recheck(88, "CANCELLED", "free", "stop=graceful stop-reply=accepted command-exit=143", client="D", wait="20")
    box.stops = [["TERM", cid]]
    box.calls("B", old.look(cid))
    box.calls("C", old.look(cid))
    box.calls("D", stop("TERM", cid), old.finish(cid))
    next_run(box)
    return box


@case
def unbound_start_is_never_stopped():
    box = Box("unbound")
    box.hold()
    box.plan(start={"reply": "gate"})
    client = box.start("A", "run")
    until("the start", lambda: box.data()["started"])
    client.kill()  # after the start took effect, before its answer
    box.open("start")
    cid, = box.own()
    assert box.slot()["phase"] == "starting" and box.run_data()["start"] is None
    box.at(FAR)
    seen = box.recheck(82, "RUNNING", "held", "never bound to the contract", wait="0.6")
    assert seen.text.count("WARNING") == 1, seen.text
    box.works(cid)
    assert box.run_data()["start"] is None, "a later client does not adopt the start"
    box.finish(cid)
    box.recheck(0, "FINISHED", "free", "command-exit=0", client="S")
    box.calls("R", old.look(cid))
    box.calls("S", old.finish(cid))
    next_run(box)
    return box


@case
def stale_start_is_never_stopped():
    box = Box("stale")
    token, cid = left(box)
    box.at(500)
    write(box.file("boot"), "boot-2\n")
    box.recheck(82, "RUNNING", "held", "from another boot")
    write(box.file("boot"), "boot-1\n")
    write(box.file("run-id"), "run-2\n")
    box.recheck(82, "RUNNING", "held", "from another boot, another run of this Box")
    write(box.file("run-id"), "run-1\n")
    box.at(0, -1)
    box.recheck(82, "RUNNING", "held", "or the future")
    box.works(cid)
    box.calls("R", old.look(cid))
    box.at(500)  # only that was in the way
    box.recheck(88, "CANCELLED", "free", client="S", wait="20")
    box.stops = [["TERM", cid]]
    return box


@case
def plain_run_of_08_is_never_stopped():
    box = Box("plain")
    client, _, cid = bound(box, "first")
    box.finish(cid)
    client.end(0, "FINISHED", "free")
    box.start("A", "run", "--follow", "0.2", plain=True).end(82, "RUNNING", "held")
    cid = box.slot()["id"]
    box.at(FAR)
    seen = box.recheck(82, "RUNNING", "held")
    assert "contract" not in seen.text and "deadline" not in seen.text, seen.text
    box.works(cid)
    box.start("S", "status").end(75, "BUSY", "held", "the run that holds the slot has none")
    box.finish(cid)
    box.recheck(0, "FINISHED", "free")
    box.calls("R", old.look(cid), old.finish(cid))
    return box


@case
def the_contract_has_no_defaults():
    box = Box("usage")
    for name in ("--max-runtime", "--grace", "--after-grace"):
        cut = CONTRACT.index(name)
        box.start("A", "run", contract=CONTRACT[:cut] + CONTRACT[cut + 2 :]).end(2, "USAGE", "unchanged", name)
    for name, value in (("--max-runtime", "0"), ("--grace", "0.5"), ("--after-grace", "stop")):
        box.start("A", "run", name, value).end(2, "USAGE", "unchanged", name)
    box.calls("A")
    assert not os.path.exists(box.slot_path)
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
    box.start("B", "run").end(83, "NOT-STARTED", "free", "no verified target", "Cannot connect")
    box.plan(create={"reply": "gate"})
    client = box.start("C", "run")
    cid = until("the container", lambda: next(iter(box.own()), None))
    with box.engine.state() as data:
        data["containers"][cid]["startedAt"] = "2026-12-28T09:00:00Z"
    box.open("create")
    client.end(83, "NOT-STARTED", "free", "no verified target", "started at 2026-12-28T09:00:00Z")
    assert box.data()["started"] == [] and box.run_data()["outcome"] == {"word": "NOT-STARTED", "exitCode": None}
    box.checked += ["B", "C"]
    next_run(box)
    return box


# --------------------------------------------------------------------- identity


@case
def changed_target_gets_nothing():
    box = Box("target")
    token, cid = left(box)
    box.at(FAR)
    box.state(cid, "paused")
    box.recheck(82, "RUNNING", "held", "is paused, nothing is sent")
    box.state(cid, "running")
    box.label(cid, "token", "0" * 32)
    box.recheck(80, "UNCERTAIN", "held", "not the recorded target")
    box.label(cid, "token", token)
    box.change(id="engine-2")
    box.recheck(80, "UNCERTAIN", "held", "engine is 'engine-2'")
    box.change(id="engine-1")
    box.calls("R", old.look(cid))
    created = box.data()["containers"][cid]["created"]
    with box.engine.state() as data:
        data["containers"][cid]["created"] = "2026-12-28T11:00:00Z"
    box.recheck(80, "UNCERTAIN", "held", "created at 2026-12-28T11:00:00Z", client="S")
    box.calls("S", old.look(cid), facts(cid))
    other = "ab" * 32  # another container under the same name
    with box.engine.state() as data:
        data["containers"][cid]["created"] = created
        data["containers"][other] = data["containers"].pop(cid)
    box.neighbours = [other]
    box.recheck(0, "FINISHED", "free", "is gone", "command-exit=unknown", client="T")
    box.calls("T", old.look(cid))
    box.works(other)
    return box


@case
def second_start_of_the_same_container_is_another_run():
    box = Box("restarted")
    token, cid = left(box)
    box.restart(cid)
    box.at(FAR)
    seen = box.recheck(82, "RUNNING", "held", "That is another run", wait="0.6")
    assert seen.text.count("WARNING") == 1, seen.text
    box.calls("R", old.look(cid), facts(cid))
    box.works(cid)
    box.finish(cid)
    box.recheck(0, "FINISHED", "free", client="S")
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
    box.stops = [["TERM", cid]]
    box.calls("R", stop("TERM", cid), old.finish(cid))
    box.checked.append("A")
    return box


@case
def two_controllers_send_each_stage_once():
    box = Box("two")
    launcher, token, cid = bound(box)
    box.ignore(cid)
    clients = {"A": launcher, "B": box.start("B", "recheck", "--wait", "60")}
    box.passes("B")
    for stage, name, seconds in (("graceful", "TERM", 100), ("forced", "KILL", 110)):
        box.shut("inspect", "kill")
        box.plan(inspect={"reply": "gate"}, kill={"effect": "pending", "reply": "gate"})
        before = {who: box.count(who, facts(cid)[0]) for who in clients}
        box.at(seconds)
        until("both verify", lambda: all(box.count(who, facts(cid)[0]) > before[who] for who in clients))
        box.open("inspect")
        box.stops.append([name, cid])
        until("one request", lambda: box.sent() == box.stops)
        loser = "A" if box.sent("B")[-1:] == [[name, cid]] and [name, cid] not in box.sent("A") else "B"
        box.passes(loser)
        assert box.sent() == box.stops and box.run_data()[stage]["reply"] is None
        box.open("kill")
        until("the reply", lambda: box.run_data()[stage]["reply"] == "accepted")
        assert box.engine.land("kill") is None
    ends = {client.wait(): client for client in clients.values()}
    assert 88 in ends and set(ends) <= {80, 88}, [client.text for client in clients.values()]
    assert any("outcome=CANCELLED slot=free" in client.last for client in clients.values())
    box.checked += ["A", "B"]
    next_run(box)
    return box


# ----------------------------------------------------------------------- stages


@case
def ignored_term_is_left_to_a_person():
    box = Box("leave")
    client, token, cid = bound(box, args=LEAVE)
    box.ignore(cid)
    box.at(100)
    until("the reply", lambda: (box.run_data()["graceful"] or {}).get("reply") == "accepted")
    box.at(110, -1)
    box.passes("A")
    assert client.process.poll() is None
    box.at(110)
    client.end(82, "RUNNING", "held", "stop=graceful stop-reply=accepted", "ignored the graceful stop", "a person decides")
    box.stops = [["TERM", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.look(cid), facts(cid))
    box.at(FAR)
    box.recheck(82, "RUNNING", "held", "a person decides", wait="300", client="B")
    box.calls("B", old.look(cid), facts(cid))
    box.works(cid)
    box.finish(cid)
    box.recheck(88, "CANCELLED", "free", "command-exit=0", "cannot be told from here", client="C")
    box.calls("C", old.finish(cid))
    next_run(box)
    return box


@case
def ignored_term_is_escalated_once_after_the_grace():
    box = Box("escalate")
    client, token, cid = bound(box)
    box.ignore(cid)
    box.at(100)
    until("the reply", lambda: (box.run_data()["graceful"] or {}).get("reply") == "accepted")
    box.at(110, -1)
    box.passes("A")
    assert box.sent() == [["TERM", cid]] and box.run_data()["forced"] is None
    box.works(cid)
    box.at(110)
    client.end(88, "CANCELLED", "free", "stop=forced stop-reply=accepted command-exit=137")
    box.stops = [["TERM", cid], ["KILL", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), stop("KILL", cid), old.finish(cid))
    assert box.run_data()["forced"]["sinceGraceMark"] == 10 * SEC
    next_run(box)
    return box


@case
def start_that_changes_before_the_kill():
    box = Box("late-change")
    client, token, cid = bound(box)
    box.ignore(cid)
    box.at(100)
    until("the reply", lambda: (box.run_data()["graceful"] or {}).get("reply") == "accepted")
    box.plan(**{"A:info": {"reply": "gate"}})
    calls = [0, 0.0]

    def blocked():
        if len(box.log("A")) != calls[0]:
            calls[:] = [len(box.log("A")), time.monotonic()]
        return box.log("A")[-1] == INFO and time.monotonic() - calls[1] > 0.4

    until("the last look before the forced stop is on its way", blocked)
    box.at(110)
    with box.engine.state() as data:  # after the listing, before the verification of the start
        data["containers"][cid]["startedAt"] = "2026-12-28T12:00:00Z"
    box.open("info")
    client.says("started again at 2026-12-28T12:00:00Z")
    box.passes("A")
    box.stops = [["TERM", cid]]
    assert box.sent() == box.stops and box.run_data()["forced"] is None
    box.works(cid)
    box.finish(cid)
    client.end(88, "CANCELLED", "free", "stop=graceful")
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.look(cid), facts(cid), old.finish(cid))
    return box


@case
def old_look_at_a_run_that_moved_to_the_last_decision():
    box = Box("moved")
    launcher, token, cid = bound(box)
    box.plan(**{"W:info": {"reply": "gate"}})
    watcher = box.start("W", "recheck", "--wait", "60", timeout=30)
    until("the listing is done and its look is held", lambda: box.log("W") == old.look(cid))
    box.works(cid)  # so the listing said `running`
    box.at(100)
    launcher.end(88, "CANCELLED", "free", "stop=graceful stop-reply=accepted command-exit=143")
    box.stops = [["TERM", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.finish(cid))
    newer = box.start("B", "run")
    run = until("the start of the newer run is bound", lambda: box.run_data()["token"] != token and box.run_data()["start"]
                and box.run_data())  # fmt: skip
    data = box.file_data()
    assert data["lastDecision"]["token"] == token and "start" not in data["lastDecision"], data
    assert box.slot()["token"] == run["token"] and watcher.process.poll() is None and box.log("W") == old.look(cid)
    box.open("info")
    watcher.end(80, "UNCERTAIN", "unknown", f"token={token} stop=graceful stop-reply=accepted",
                "the record no longer carries this run")  # fmt: skip
    assert "Traceback" not in watcher.text, watcher.text
    assert box.sent("W") == [] and box.sent() == [["TERM", cid]]
    box.calls("W", old.look(cid))
    box.passes("B")
    box.works(run["id"])
    assert box.file_data() == data, "the watcher changed nothing on file"
    box.finish(run["id"])
    newer.end(0, "FINISHED", "free", "work output", "command-exit=0")
    box.calls("B", to_work(box, run["token"], run["id"]), old.finish(run["id"]))
    return box


def lost_term(name, step, late):
    """The answer to TERM is lost although the contract allows the KILL."""
    box = Box(name)
    token, cid = left(box)
    box.stops = [["TERM", cid]]
    box.at(100)
    box.plan(kill=step)
    box.recheck(80, "UNCERTAIN", "held", "stop=graceful stop-reply=unanswered", "control is lost",
                "enrolled.py recheck --wait", client="B", wait="0", timeout=1.5)  # fmt: skip
    box.calls("B", stop("TERM", cid))
    box.works(cid)
    if not late:  # nothing of the engine answers for a while
        box.plan(ls={"reply": "down"})
        box.recheck(80, "UNCERTAIN", "held", "Cannot connect", "stop-reply=unanswered", client="E")
    box.plan()
    box.at(FAR)
    box.recheck(80, "UNCERTAIN", "held", "Nothing is sent again", client="C")
    box.calls("C", old.look(cid))
    if late:
        assert box.engine.land("kill") is None
        box.ended(cid)
    else:
        box.finish(cid)
    code = 143 if late else 0
    box.recheck(88, "CANCELLED", "free", f"stop-reply=unanswered command-exit={code}", client="D")
    box.calls("D", old.finish(cid))
    box.checked.append("E")
    next_run(box)
    return box


@case
def lost_term_reply_without_an_answer():
    return lost_term("term-silent", {"effect": "pending", "reply": "silent"}, True)


@case
def lost_term_reply_with_a_cut_connection():
    return lost_term("term-eof", {"effect": "pending", "reply": "eof"}, True)


@case
def lost_term_reply_with_the_engine_down():
    return lost_term("term-down", {"reply": "down"}, False)


@case
def lost_kill_reply_is_never_repeated():
    box = Box("kill-lost")
    token, cid = left(box)
    box.ignore(cid)
    box.at(100)
    box.recheck(82, "RUNNING", "held", "stop=graceful stop-reply=accepted", client="B", wait="0")
    box.at(200)
    box.plan(kill={"effect": "pending", "reply": "eof"})
    box.recheck(80, "UNCERTAIN", "held", "stop=forced stop-reply=unanswered", client="C", wait="0")
    box.stops = [["TERM", cid], ["KILL", cid]]
    box.plan()
    box.at(FAR)
    box.recheck(80, "UNCERTAIN", "held", "Nothing is sent again", client="D")
    box.calls("B", stop("TERM", cid))
    box.calls("C", stop("KILL", cid))
    box.calls("D", old.look(cid))
    box.works(cid)
    assert box.engine.land("kill") is None
    box.ended(cid)
    box.recheck(88, "CANCELLED", "free", "stop=forced stop-reply=unanswered command-exit=137", client="E")
    box.calls("E", old.finish(cid))
    next_run(box)
    return box


@case
def refused_term_is_not_asked_again():
    box = Box("refused")
    client, token, cid = bound(box)
    box.plan(kill={"reply": "refuse", "text": "the runtime says \"no\" \u00e9 " + "x" * 500})
    box.at(100)
    client.end(82, "RUNNING", "held", "stop=graceful stop-reply=refused", "It is not asked again", "a person decides")
    box.stops = [["TERM", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.look(cid))
    error = box.run_data()["graceful"]["error"]
    assert len(error) == 200 and error.startswith("Error response from daemon: the runtime says ?no? ?"), error
    box.plan()
    box.at(FAR)
    box.recheck(82, "RUNNING", "held", "a person decides", wait="300", client="B")
    box.calls("B", old.look(cid))
    box.works(cid)
    box.finish(cid)
    box.recheck(0, "FINISHED", "free", "So it did not end the run", client="C")
    box.calls("C", old.finish(cid))
    assert box.run_data()["outcome"] == {"word": "FINISHED", "exitCode": 0}
    return box


@case
def launcher_killed_between_the_record_and_the_request():
    box = Box("intent")
    client, token, cid = bound(box)
    box.plan(kill={"hold": True})
    box.at(100)
    until("the intent is on file and the request is not sent", lambda: os.path.exists(box.engine.path("held")))
    client.kill()
    os.kill(int(read(box.engine.path("held"))), signal.SIGKILL)  # the fake client itself, before it called the engine
    box.plan()
    assert box.run_data()["graceful"]["reply"] is None and box.sent() == []
    box.at(FAR)
    box.recheck(80, "UNCERTAIN", "held", "stop-reply=unanswered", client="B")
    box.calls("B", old.look(cid))
    box.works(cid)
    box.finish(cid)
    box.recheck(88, "CANCELLED", "free", "command-exit=0", "cannot be told", client="C")
    box.calls("C", old.finish(cid))
    box.checked.append("A")
    next_run(box)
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
    box.calls("A", to_work(box, token, cid), old.finish(cid))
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
    box.calls("A", to_work(box, token, cid), old.finish(cid))
    return box


@case
def interrupted_clients_stop_nothing():
    box = Box("interrupt")
    launcher, token, cid = bound(box)
    clients = {name: box.start(name, "recheck", "--wait", "60") for name in ("INT", "HUP", "group")}
    clients["TERM"] = launcher
    for name in clients:
        until(f"{name} looks", lambda name=name: box.count("A" if name == "TERM" else name, INFO) >= 2)
    os.killpg(clients["group"].process.pid, signal.SIGTERM)  # as T3 does with a tool call
    for name in ("INT", "TERM", "HUP"):
        clients[name].process.send_signal(getattr(signal, f"SIG{name}"))
    for name, code in (("INT", 130), ("TERM", 143), ("HUP", 129), ("group", 143)):
        clients[name].end(code, "INTERRUPTED", "held", token)
    box.works(cid)
    assert box.slot()["phase"] == "running" and box.run_data()["graceful"] is None
    box.recheck(82, "RUNNING", "held", "It has run 0.0 s")
    for name in ("INT", "HUP", "group", "R"):
        assert box.sent(name) == []
        box.checked.append(name)
    box.checked.append("A")
    box.finish(cid)
    box.recheck(0, "FINISHED", "free", client="Z")
    box.calls("Z", old.finish(cid))
    return box


@case
def silent_engine_stops_nothing():
    box = Box("engine")
    token, cid = left(box)
    box.plan(ls={"reply": "down"})
    box.recheck(80, "UNCERTAIN", "held", "Cannot connect")
    box.at(FAR)
    box.recheck(80, "UNCERTAIN", "held", "Cannot connect")
    box.calls("R", old.look(cid)[:1])
    box.plan(inspect={"reply": "down"})
    box.recheck(80, "UNCERTAIN", "held", "could not be verified, so no stop was sent", client="S")
    box.calls("S", old.look(cid), facts(cid))
    box.plan()
    box.works(cid)
    assert box.run_data()["graceful"] is None
    box.recheck(88, "CANCELLED", "free", client="T", wait="20")  # nothing was sent before, so this is the first
    box.stops = [["TERM", cid]]
    box.calls("T", stop("TERM", cid), old.finish(cid))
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
        neighbour, other_token, other_id = bound(other, "B")
        client, token, cid = bound(box)
        box.neighbours = [shared]
        before = box.data()["containers"]
        box.memory("cgroup", 10 * G, 10 * G, 0)
        client.says("WARNING the reserve of this Project is in use")
        box.passes("A")
        assert box.sent() == [], "the reserve is no trigger"
        box.at(100)
        client.end(88, "CANCELLED", "free")
        box.stops = other.stops = [["TERM", cid]]
        after = box.data()["containers"]
        assert {key: after[key] for key in (shared, SERVICE, other_id)} == {
            key: before[key] for key in (shared, SERVICE, other_id)}  # fmt: skip
        other.works(other_id)
        assert eater.poll() is None and job.poll() is None
        assert other.slot()["phase"] == "running" and other.run_data()["graceful"] is None
        other.finish(other_id)
        neighbour.end(0, "FINISHED", "free")
        box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.finish(cid))
        box.calls("B", to_work(other, other_token, other_id), old.finish(other_id))
    finally:
        for process in (eater, job):
            process.kill()
            process.wait()
    other.close()
    return box


# ------------------------------------------------------------------- diagnostic


@case
def the_file_is_closed_bounded_and_without_content():
    box = Box("diagnostic")
    os.mkdir(box.file("MARK-bind"))
    box.change(output="MARK-output\n", errors="MARK-errors\n")
    secret = {"MARK_NAME": "MARK-value"}
    client, token, cid = bound(box, args=("--image", "mark-image:1", "--bind", f"{box.file('MARK-bind')}:/MARK-target",
                                          "--workdir", "/MARK-workdir"), command=("MARK-command", "MARK-argument"), env=secret)  # fmt: skip
    box.ignore(cid)
    box.at(100)
    until("the reply", lambda: (box.run_data()["graceful"] or {}).get("reply") == "accepted")
    box.at(110)
    client.end(88, "CANCELLED", "free", "MARK-output", "MARK-errors")
    box.stops = [["TERM", cid], ["KILL", cid]]
    text = read(box.contract_path)
    assert "mark-" not in text.lower() and "mark_" not in text.lower() and box.base not in text, text
    assert os.stat(box.contract_path).st_mode & 0o777 == 0o600
    data = json.loads(text)
    stops = {"reason", "at", "clock", "boot", "runtime", "reply", "error"}
    assert set(data) == {"version", "run", "lastDecision"} and data["lastDecision"] is None
    assert set(data["run"]) == {"token", "project", "generation", "engine", "id", "created", "contract", "start",
                                "graceful", "forced", "outcome"}  # fmt: skip
    assert set(data["run"]["graceful"]) == stops | {"graceMark"} and set(data["run"]["forced"]) == stops | {"sinceGraceMark"}
    box.checked.append("A")
    box.start("S", "status").end(0, "FREE", "free", "an earlier run", "at most 100 s, then TERM", "One forced stop",
                                 "Outcome: CANCELLED, exit code 137")  # fmt: skip
    box.change(output="work output\n", errors="")
    for name in ("next-1", "next-2"):  # only the last decision survives, however many runs follow
        next_run(box, name)
        data = box.file_data()
        assert data["lastDecision"]["token"] == token and data["run"]["graceful"] is None
        assert set(data["lastDecision"]) == {"token", "contract", "graceful", "forced", "outcome"}
        assert len(read(box.contract_path)) < 4096
    seen = box.start("S", "status").end(0, "FREE", "free", "LAST-DECISION run " + token)
    box.calls("S")
    assert "STOP" not in seen.text.replace("STATUS", ""), seen.text
    return box


@case
def shapes_of_the_contract_file():
    top, boot = (1 << 63) - 1, "b" * 64
    stamp = "2026-12-28T10:00:00.123456789+01:00"
    contract = {"maxRuntime": 604800, "grace": 604800, "afterGrace": "kill"}
    start = top - 2 * 604800 * SEC
    mark = start + 604800 * SEC
    stage = {"reason": "deadline", "at": 1 << 40, "clock": mark, "boot": boot, "runtime": mark - start, "reply": "accepted",
             "error": None}  # fmt: skip
    graceful = {**stage, "graceMark": mark}
    forced = {**stage, "clock": top, "runtime": top - start, "sinceGraceMark": top - mark, "reply": "refused", "error": "x" * 200}
    outcome = {"word": "RESULT-UNKNOWN", "exitCode": 255}
    last = {"token": "a" * 32, "contract": contract, "graceful": graceful, "forced": forced, "outcome": outcome}
    run = {**last, "project": boot, "generation": boot, "engine": boot, "id": "c" * 64, "created": stamp,
           "start": {"startedAt": stamp, "mark": start, "boot": boot}}  # fmt: skip
    largest = {"version": 1, "run": run, "lastDecision": last}
    assert enrolled.check(copy.deepcopy(largest)) == largest
    assert len(json.dumps(largest, indent=1)) < enrolled.FILE_LIMIT == 4096, len(json.dumps(largest, indent=1))
    bare = {**run, "engine": None, "id": None, "created": None, "start": None, "graceful": None, "forced": None, "outcome": None}
    small = {"version": 1, "run": bare, "lastDecision": None}
    assert enrolled.check(small) == small

    def with_run(**fields):
        return {**largest, "run": {**run, **fields}}

    leave = {**contract, "afterGrace": "leave"}
    bad = [None, [], "x", {}, {**largest, "version": True}, {**largest, "more": 1}, {**largest, "run": []}]
    bad += [{**largest, "run": {key: value for key, value in run.items() if key != name}} for name in run]
    bad += [with_run(**fields) for fields in (
        {"command": "make"}, {"token": "A" * 32}, {"id": "c" * 12}, {"id": None}, {"engine": None}, {"created": enrolled.NEVER},
        {"start": None}, {"start": {**run["start"], "mark": -1}}, {"start": {**run["start"], "mark": 1.5}},
        {"start": {**run["start"], "mark": start - 1}}, {"start": {**run["start"], "boot": "other"}},
        {"start": {**run["start"], "startedAt": enrolled.NEVER}}, {"contract": leave}, {"contract": {**contract, "grace": 0}},
        {"contract": {**contract, "maxRuntime": True}}, {"graceful": None}, {"graceful": {**graceful, "reason": "pressure"}},
        {"graceful": {**graceful, "graceMark": None}}, {"graceful": {**graceful, "reply": None}},
        {"graceful": {**graceful, "reply": "refused", "graceMark": None, "error": "no"}},
        {"graceful": {**graceful, "error": "x"}}, {"graceful": {**graceful, "runtime": mark - start - 1}},
        {"forced": {**forced, "error": None}}, {"forced": {**forced, "error": "x" * 201}},
        {"forced": {**forced, "error": "say \"x\""}}, {"forced": {**forced, "sinceGraceMark": 1}},
        {"forced": {**forced, "reply": "maybe"}}, {"outcome": {"word": "STOPPED", "exitCode": 1}},
        {"outcome": {"word": "FINISHED", "exitCode": 256}}, {"outcome": {"word": "FINISHED"}})]  # fmt: skip
    for data in bad:
        try:
            enrolled.check(data)
        except ValueError:
            continue
        raise AssertionError(f"accepted {data}")
    for text in ("a" * 199 + " b", " x\n\ty ", "\u00e9\\\"\x1b[0m", ""):
        assert enrolled.plain(enrolled.plain(text)) == enrolled.plain(text) and len(enrolled.plain(text)) <= 200


@case
def intent_that_cannot_be_written_sends_nothing():
    box = Box("no-intent")
    client, token, cid = bound(box)
    folder = os.path.dirname(box.contract_path)
    with box.locked():
        box.at(100)
        client.says("in use by another client")
        os.chmod(folder, 0o500)
    client.says("cannot write")
    box.passes("A")
    assert box.sent() == [] and box.run_data()["graceful"] is None
    box.works(cid)
    box.recheck(82, "RUNNING", "held", "NOT-SENT", "is due but was not sent")
    box.calls("R", old.look(cid), facts(cid))
    os.chmod(folder, 0o700)
    client.end(88, "CANCELLED", "free")
    box.stops = [["TERM", cid]]
    box.calls("A", to_work(box, token, cid), stop("TERM", cid), old.finish(cid))
    return box


@case
def answer_that_cannot_be_written_is_still_told():
    box = Box("no-answer")
    token, cid = left(box)
    box.ignore(cid)
    box.at(100)
    box.plan(kill={"reply": "gate"})
    client = box.start("B", "recheck", "--wait", "0")
    until("the request", box.sent)
    os.chmod(os.path.dirname(box.contract_path), 0o500)
    box.open("kill")
    client.end(82, "RUNNING", "held", "NOT-RECORDED", "stop=graceful stop-reply=accepted",
               "the contract file lacks the answer to the graceful stop, it was: accepted")  # fmt: skip
    box.stops = [["TERM", cid]]
    box.calls("B", stop("TERM", cid))
    os.chmod(os.path.dirname(box.contract_path), 0o700)
    assert box.run_data()["graceful"]["reply"] is None
    box.at(FAR)
    box.recheck(80, "UNCERTAIN", "held", "stop-reply=unanswered")  # for everybody else, so no KILL either
    box.calls("R", old.look(cid))
    box.works(cid)
    return box


@case
def answer_that_cannot_be_written_while_the_work_ends():
    box = Box("no-end")
    token, cid = left(box)
    box.at(100)
    box.plan(kill={"reply": "gate"})
    client = box.start("B", "recheck", "--wait", "20")
    until("the request", box.sent)
    box.ended(cid)
    os.chmod(os.path.dirname(box.contract_path), 0o500)
    box.open("kill")
    client.end(84, "STATE", "unknown", token, "one graceful stop (TERM)", "NOT-RECORDED", "is accepted", "cannot write")
    box.stops = [["TERM", cid]]
    box.calls("B", stop("TERM", cid), old.collect(cid)[:-2])
    os.chmod(os.path.dirname(box.contract_path), 0o700)
    assert box.slot()["phase"] == "running" and box.run_data()["graceful"]["reply"] is None
    box.recheck(88, "CANCELLED", "free", "stop=graceful stop-reply=unanswered command-exit=143")
    box.calls("R", old.finish(cid))
    next_run(box)
    return box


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
    box.at(FAR)
    run = data["run"]
    for text in ("{", "[]", json.dumps({**data, "run": {**run, "more": 1}}), json.dumps({**data, "run": {**run, "id": None}}),
                 json.dumps({**data, "run": {**run, "start": {**run["start"], "mark": "0"}}})):  # fmt: skip
        write(box.contract_path, text)
        box.recheck(84, "STATE", "held", "is not usable", "nothing is sent")
    for verb, args in (("status", ()), ("withdraw", ("--token", token)), ("run", ())):
        box.start("R", verb, *args).end(84, "STATE", "held")
    # A file that fits its shape but not the slot record.
    write(box.contract_path, json.dumps({**data, "run": {**run, "engine": "engine-9"}}))
    box.recheck(84, "STATE", "held", "differ in engine", client="S")
    box.calls("R")
    box.calls("S", old.look(cid), facts(cid))
    assert box.slot()["phase"] == "running"
    box.works(cid)
    write(box.contract_path, good)
    box.recheck(88, "CANCELLED", "free", client="T", wait="20")
    box.stops = [["TERM", cid]]
    write(box.contract_path, "{")
    box.start("U", "run").end(84, "STATE", "unchanged")
    box.calls("U")
    assert box.slot()["phase"] == "free" and read(box.contract_path) == "{"
    box.checked.append("W")
    return box


if __name__ == "__main__":
    sys.exit(old.main())
