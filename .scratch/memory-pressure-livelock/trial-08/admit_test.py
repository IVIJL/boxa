"""Tests of admit.py against the fake engine (issue 08). Start them with run.sh.

usage: admit_test.py [CASE...]

Every case owns a directory with its own fake engine, state, cgroup files and home.
The clients are real processes. Points in time come from FIFOs, gates and effects
that the test lands itself. After each case the full list of engine calls per
client is compared. Repeated identical looks of one polling loop count once.
"""

import contextlib
import errno
import fcntl
import json
import os
import pty
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import admit  # noqa: E402
from fake_docker import FakeEngine  # noqa: E402

TMP = os.environ.get("TMPDIR", "/tmp")
ADMIT = [sys.executable, "-IB", os.path.join(HERE, "admit.py")]
G = 1 << 30
SERVICE = "5e" * 32  # an unrelated running service, for example of a Compose project
STAT = "anon 1\ninactive_file {}\nactive_file {}\nslab_reclaimable {}\n"
ROW = "{{.ID}}\t{{.State}}\t{{.Label \"boxa.admit.token\"}}\t{{.Label \"boxa.admit.project\"}}\t{{.Names}}"
CASES = []


def case(function):
    CASES.append(function)
    return function


def until(what, condition, limit=20.0):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError(f"not in time: {what}")


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class Client:
    def __init__(self, process, terminal=None):
        self.process, self.terminal = process, terminal

    def end(self, code, *texts):
        """Waits for the end, checks the exit code and the texts it printed."""
        if self.terminal is None:
            out, err = self.process.communicate(timeout=40)
            self.out, self.text = out, out + err
        else:
            parts = []
            with contextlib.suppress(OSError):  # EIO is the end of a pty
                while part := os.read(self.terminal, 65536):
                    parts.append(part)
            os.close(self.terminal)
            self.process.wait(40)
            self.text = b"".join(parts).decode().replace("\r\n", "\n")
        assert self.process.returncode == code, f"exit {self.process.returncode}, expected {code}\n{self.text}"
        for text in texts:
            assert text in self.text, f"{text!r} is missing in\n{self.text}"
        return self

    def kill(self):
        self.process.kill()
        self.process.communicate()


class Box:
    """One Box: a Project, a Container run id, cgroup files and an engine."""

    def __init__(self, name, project="/projects/one", share=None):
        self.base = os.path.join(TMP, "cases", name)
        os.makedirs(self.base)
        self.engine = share.engine if share else FakeEngine(os.path.join(self.base, "engine"))
        self.state = share.state if share else os.path.join(self.base, "state")
        self.home = os.path.join(self.base, "home")
        self.project = admit.identity.project_key_hash(project)
        self.slot_path = os.path.join(self.state, self.project, "slot.json")
        self.checked = []
        write(self.file("identity.json"), json.dumps({"project": "same-name", "projectKey": project}))
        write(self.file("run-id"), "run-1\n")
        self.memory("cgroup", 10 * G, 2 * G, G)
        jobs = os.path.join(self.home, ".local/state/boxa/jobs/x/job-1")
        os.makedirs(jobs)
        write(os.path.join(jobs, "record.json"), '{"state": "running"}')
        self.jobs = self.jobs_snapshot()
        if not share:
            os.makedirs(self.engine.base)
            service = {"name": "shop-db-1", "state": "running", "labels": {"com.docker.compose.project": "shop"}}
            write(self.engine.path("engine.json"), json.dumps({
                "id": "engine-1", "count": 0, "exit": 0, "output": "work output\n", "containers": {SERVICE: service},
                "pending": [], "landed": [], "started": []}))
            self.plan()
            write(self.engine.path("calls"), "")

    def file(self, name):
        return os.path.join(self.base, name)

    def memory(self, directory, limit, raw, cache):
        os.makedirs(self.file(directory), exist_ok=True)
        write(self.file(f"{directory}/memory.max"), f"{limit}\n")
        write(self.file(f"{directory}/memory.current"), f"{raw}\n")
        write(self.file(f"{directory}/memory.stat"), STAT.format(cache, 0, 0))

    def gauge(self, name):
        """A cgroup directory whose reader blocks until the test feeds it."""
        self.memory(name, 10 * G, 2 * G, G)
        os.unlink(self.file(f"{name}/memory.stat"))
        os.mkfifo(self.file(f"{name}/memory.stat"))
        return name

    def feed(self, name, last=False):
        """Lets one blocked reading finish. After `last` the next ones do not block."""
        path = self.file(f"{name}/memory.stat")

        def writer():
            try:
                return os.open(path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as exc:
                if exc.errno != errno.ENXIO:  # no reader yet
                    raise
                return None

        with os.fdopen(until(f"a reader of {name}", writer), "w") as fh:
            if last:
                write(path + ".new", STAT.format(G, 0, 0))
                os.replace(path + ".new", path)
            fh.write(STAT.format(G, 0, 0))

    def plan(self, **steps):
        write(self.engine.path("plan.new"), json.dumps(steps))
        os.replace(self.engine.path("plan.new"), self.engine.path("plan"))

    def data(self):
        with open(self.engine.path("engine.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def change(self, **fields):
        with self.engine.state() as data:
            data.update(fields)

    def hold(self):
        write(self.engine.path("hold"), "")

    def finish(self, cid):
        write(self.engine.path(f"finish-{cid}"), "")
        until("the worker ends", lambda: self.data()["containers"][cid]["state"] == "exited")

    def slot(self):
        try:
            with open(self.slot_path, encoding="utf-8") as fh:
                return json.load(fh)
        except FileNotFoundError:
            return {"phase": "free"}

    def phase(self, phase):
        return until(f"phase {phase}, is {self.slot()}", lambda: self.slot()["phase"] == phase and self.slot())

    def own(self):
        return {cid: box for cid, box in self.data()["containers"].items() if cid != SERVICE}

    def start(self, client, verb, *args, tty=False, cgroup="cgroup", timeout=6.0, settle=0.3, command=("make", "test")):
        """One client process. `tty` is a terminal, else a shell of an agent."""
        argv = [*ADMIT, verb, "--engine-timeout", str(timeout), "--poll", "0.05"]
        if verb == "run":
            argv += ["--settle", str(settle), "--image", "img:1", "--demand", "2G", *args, "--", *command]
        elif verb == "measure":
            argv += ["--demand", "2G", *args]
        else:
            argv += args
        env = {
            "PATH": f"{self.file('bin')}:/usr/bin:/bin", "HOME": self.home, "TMPDIR": TMP,
            "BOXA_MCP_IDENTITY_PATH": self.file("identity.json"), "BOXA_JOB_RUN_ID_PATH": self.file("run-id"),
            "BOXA_ADMIT_STATE_DIR": self.state, "BOXA_ADMIT_CGROUP_DIR": self.file(cgroup),
            "FAKE_DOCKER_DIR": self.engine.base, "FAKE_CLIENT": client,
        }  # fmt: skip
        if not os.path.exists(self.file("bin")):
            os.mkdir(self.file("bin"))
            script = f"#!/bin/sh\nexec {sys.executable} -ISB {HERE}/fake_docker.py \"$@\"\n"
            write(self.file("bin/docker"), script)
            os.chmod(self.file("bin/docker"), 0o755)
        if tty:
            master, slave = pty.openpty()
            process = subprocess.Popen(argv, env=env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            os.close(slave)
            return Client(process, master)
        shell = ["bash", "-c", 'exec "$@"', "agent", *argv]
        return Client(subprocess.Popen(shell, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, start_new_session=True))  # fmt: skip

    def calls(self, client, *expected):
        """The whole list of engine calls of one client."""
        with open(self.engine.path("calls"), encoding="utf-8") as fh:
            seen = [args for who, args in map(json.loads, fh) if who == client]
        looks = []
        for args in seen:
            looks.append(args)
            for size in (1, 2):  # a poll is `ls`, or `ls` and `info` when nothing was found
                tail = looks[-size:]
                if len(looks) >= 2 * size and looks[-2 * size : -size] == tail and all(
                        args[0] == "info" or args[1] == "ls" for args in tail):  # fmt: skip
                    del looks[-size:]
                    break
        want = [args for group in expected for args in group]
        assert looks == want, f"calls of {client}\n seen {json.dumps(looks)}\n want {json.dumps(want)}"
        self.checked.append(client)

    def jobs_snapshot(self):
        found = []
        for root, _, files in os.walk(os.path.join(self.home, ".local")):
            for path in [root, *(os.path.join(root, f) for f in files)]:
                stat = os.stat(path)
                found.append((path, stat.st_mtime_ns, stat.st_size))
        return sorted(found)

    def close(self):
        """What holds in every case: bystanders, the Jobs store, no unchecked call."""
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.engine.path("hold"))
        assert self.data()["containers"][SERVICE] == {
            "name": "shop-db-1", "state": "running", "labels": {"com.docker.compose.project": "shop"}}  # fmt: skip
        assert self.jobs_snapshot() == self.jobs, "the Jobs store changed"
        with open(self.engine.path("calls"), encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh]
        for _, args in lines:
            verb = args[1] if args[0] == "container" else args[0]
            assert verb in ("info", "ls", "create", "start", "inspect", "logs", "rm"), args
            assert not {"-f", "--force", SERVICE, "shop-db-1"} & set(args), args
        return {client for client, _ in lines} - set(self.checked)


# The calls, written out here on purpose, not taken from admit.py.
def ls(query):
    return ["container", "ls", "-a", "--no-trunc", "--filter", query, "--format", ROW]


INFO = ["info", "--format", "{{.ID}}"]


def preflight(box):
    return [INFO, ls(f"label=boxa.admit.project={box.project}")]


def create(box, token, generation="run-1", command=("make", "test")):
    return [["container", "create", "--pull", "never", "--restart", "no", "--name", f"boxa-admit-{token[:12]}",
             "--label", f"boxa.admit.token={token}", "--label", f"boxa.admit.project={box.project}",
             "--label", f"boxa.admit.generation={generation}", "--network", "none", "img:1", *command]]  # fmt: skip


def start(cid):
    return [["container", "start", cid]]


def look(cid):
    return [ls(f"id={cid}")]


def search(token):
    return [ls(f"label=boxa.admit.token={token}")]


def gone(cid):
    return [*look(cid), INFO]


def remove(cid):
    return [["container", "rm", "--volumes", cid]]


def finish(cid):
    return [*look(cid), ["container", "inspect", "--format", "{{.State.ExitCode}}", cid],
            ["container", "logs", "--tail", "200", cid], *remove(cid), *gone(cid)]  # fmt: skip


def token_of(client):
    match = re.search(r"admit: RESERVED token=([0-9a-f]{32})", client.text)
    assert match, client.text
    return match[1]


def next_run(box, client="next", leftover=False):
    """A normal end of one run permits the next one."""
    box.plan()
    with contextlib.suppress(FileNotFoundError):
        os.unlink(box.engine.path("hold"))
    done = box.start(client, "run").end(0, "FINISHED exit code 0", "work output", *(["LEFTOVER"] if leftover else []))
    cid = box.data()["started"][-1]
    box.calls(client, preflight(box), create(box, token_of(done)), start(cid), finish(cid))
    assert box.slot()["phase"] == "free"


def running(box, client="A", **options):
    """A run that stays alive until the test ends it."""
    box.hold()
    process = box.start(client, "run", **options)
    slot = box.phase("running")
    return process, slot["token"], slot["id"]


# ------------------------------------------------------------------ capacity


@case
def capacity_boundary_10_20_30_percent():
    # limit, percent, reserve. Usage: 99 % raw, half of the limit is warm cache.
    table = [(2 * G, 10, 214748365), (2 * G, 20, 429496730), (2 * G, 30, 644245095),
             (64 * G, 10, 6871947674), (64 * G, 20, 13743895348), (64 * G, 30, 20615843021)]  # fmt: skip
    for limit, percent, reserve in table:
        memory = admit.Memory(limit, limit * 99 // 100, limit // 2)
        assert admit.reserve_bytes(limit, percent) == reserve
        free = limit - (limit * 99 // 100 - limit // 2)
        assert memory.headroom == free
        exact = free - reserve
        assert exact > 0 and admit.shortfall(memory, exact, percent) == 0, "an exact fit admits"
        assert admit.shortfall(memory, exact + 1, percent) == 1, "one byte more refuses"
        assert admit.shortfall(memory, exact - 1, percent) == -1
    same = 512 << 20  # one demand, small and large limit, 60 % effective usage
    verdicts = [admit.shortfall(admit.Memory(n * G, n * G * 6 // 10, 0), same, p) <= 0
                for n in (2, 64) for p in (10, 20, 30)]  # fmt: skip
    assert verdicts == [True, False, False, True, True, True], verdicts
    assert admit.shortfall(admit.Memory(G, 3 * G, G), 1, 10) > 0, "usage above a lowered limit refuses"


@case
def capacity_at_the_command_line():
    box = Box("capacity")
    limit, raw, cache = 10 * G, 9 * G, 6 * G
    box.memory("cgroup", limit, raw, cache)
    exact = 7 * G - 2 * G
    box.start("m", "measure", "--demand", str(exact)).end(
        0, f"FITS now: limit={limit} raw={raw} deductible={cache} effective={3 * G} headroom={7 * G} "
           f"demand={exact} reserve={2 * G} (20%)")  # fmt: skip
    box.start("m", "measure", "--demand", str(exact + 1)).end(76, "NO-CAPACITY now", "missing=1")
    box.start("A", "run", "--demand", str(exact + 1)).end(76, "NO-CAPACITY before-reserve", "missing=1")
    assert box.slot()["phase"] == "free"
    return box


@case
def bad_readings_are_distinct():
    box = Box("readings")
    files = {
        "nomax": ("memory.max", None, 77, "MEASUREMENT-MISSING before-reserve: memory.max"),
        "nocurrent": ("memory.current", None, 77, "MEASUREMENT-MISSING before-reserve: memory.current"),
        "nostat": ("memory.stat", None, 77, "MEASUREMENT-MISSING before-reserve: memory.stat"),
        "nokey": ("memory.stat", "inactive_file 1\nactive_file 1\n", 77, "memory.stat has no slab_reclaimable"),
        "unlimited": ("memory.max", "max\n", 79, "UNLIMITED before-reserve"),
        "badmax": ("memory.max", "12x\n", 78, "MEASUREMENT-INCONSISTENT"),
        "zero": ("memory.max", "0\n", 78, "memory.max is 0"),
        "negative": ("memory.stat", STAT.format(-1, 0, 0), 78, "MEASUREMENT-INCONSISTENT"),
        "cache": ("memory.stat", STAT.format(2 * G, 1, 0), 78, f"deductible cache {2 * G + 1} is above raw usage {2 * G}"),
    }
    for name, (path, text, _, _) in files.items():
        box.memory(name, 10 * G, 2 * G, G)
        if text is None:
            os.unlink(box.file(f"{name}/{path}"))
        else:
            write(box.file(f"{name}/{path}"), text)
    for name, (_, _, code, text) in files.items():
        box.start("A", "run", cgroup=name).end(code, text)
    assert box.slot()["phase"] == "free"
    return box


@case
def live_reading_in_this_container():
    box = Box("live")
    client = box.start("m", "measure", cgroup="/sys/fs/cgroup")
    client.process.wait(20)
    client.end(client.process.returncode)
    code = client.process.returncode
    assert code in (0, 76, 77, 79), client.text
    print(f"     live: exit {code}, {client.text.strip()}")
    return box


# --------------------------------------------------------- one slot, one run


@case
def normal_end_permits_the_next_run():
    box = Box("normal")
    first = box.start("A", "run").end(0, "ADMITTED", "work output", "FINISHED exit code 0")
    cid = box.data()["started"][0]
    box.calls("A", preflight(box), create(box, token_of(first)), start(cid), finish(cid))
    assert box.own() == {} and box.slot()["phase"] == "free"
    box.change(exit=3)
    second = box.start("B", "run", command=("sh", "-c", "x -- y", "--", "-v")).end(3, "FINISHED exit code 3")
    cid = box.data()["started"][1]
    box.calls("B", preflight(box), create(box, token_of(second), command=("sh", "-c", "x -- y", "--", "-v")),
              start(cid), finish(cid))  # fmt: skip
    return box


def race(number):
    box = Box(f"race-{number}")
    box.hold()
    clients = {name: box.start(name, "run", cgroup=box.gauge(f"gauge-{name}"), tty=name == "A") for name in "AB"}
    os.makedirs(os.path.dirname(box.slot_path), exist_ok=True)
    lock = os.path.join(os.path.dirname(box.slot_path), "lock")
    with open(lock, "w", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        # Both have seen a free slot and measured. Now both want the lock.
        for name in "AB":
            box.feed(f"gauge-{name}", last=True)
        for client in clients.values():
            fds = f"/proc/{client.process.pid}/fd"
            until("both at the lock", lambda fds=fds: any(
                os.path.realpath(f"{fds}/{fd}") == lock for fd in os.listdir(fds)))  # fmt: skip
        assert box.slot()["phase"] == "free"
    slot = box.phase("running")
    loser = until("one refused", lambda: next((n for n, c in clients.items() if c.process.poll() is not None), None))
    winner = "AB"[loser == "A"]
    clients[loser].end(75, "BUSY", slot["token"])
    box.calls(loser)
    box.finish(slot["id"])
    clients[winner].end(0, "FINISHED exit code 0")
    box.calls(winner, preflight(box), create(box, slot["token"]), start(slot["id"]), finish(slot["id"]))
    assert box.data()["started"] == [slot["id"]]
    return box


@case
def race_of_two_clients_1():
    return race(1)


@case
def race_of_two_clients_2():
    return race(2)


@case
def another_project_proceeds():
    box = Box("project-one")
    first, _, cid = running(box)
    other = Box("project-two", project="/projects/two", share=box)
    assert other.project != box.project
    second, token, other_id = running(other, "B")
    assert box.slot()["id"] == cid and box.data()["containers"][cid]["state"] == "running"
    box.finish(other_id)
    second.end(0, "FINISHED")
    other.calls("B", preflight(other), create(other, token), start(other_id), finish(other_id))
    assert box.slot()["phase"] == "running" and other.slot()["phase"] == "free"
    box.finish(cid)
    first.end(0, "FINISHED")
    box.calls("A", preflight(box), create(box, token_of(first)), start(cid), finish(cid))
    box.checked.append("B")
    return box


@case
def terminal_and_agent_shell_share_the_decision():
    box = Box("entries")
    terminal, token, cid = running(box, "terminal", tty=True)
    box.start("agent", "run").end(75, "BUSY", token)
    box.start("agent", "status").end(75, token, "phase running")
    box.finish(cid)
    terminal.end(0, "FINISHED exit code 0", "work output")
    agent, token, cid = running(box, "agent-2")
    box.start("terminal-2", "run", tty=True).end(75, "BUSY", token)
    box.finish(cid)
    agent.end(0, "FINISHED exit code 0")
    box.memory("cgroup", 10 * G, 9 * G, 0)
    refused = [box.start("both", "run", tty=tty).end(76, "NO-CAPACITY").text for tty in (True, False)]
    assert refused[0] == refused[1], refused
    for name, run in (("terminal", terminal), ("agent-2", agent)):
        cid = box.data()["started"][name == "agent-2"]
        box.calls(name, preflight(box), create(box, token_of(run)), start(cid), finish(cid))
    for name in ("agent", "terminal-2", "both"):
        box.calls(name)
    return box


@case
def waiting_has_one_deadline():
    box = Box("waiting")
    first, _, cid = running(box)
    began = time.monotonic()
    box.start("B", "run", "--wait", "0.6").end(75, "WAITING BUSY", "admit: BUSY")
    assert 0.6 <= time.monotonic() - began < 5
    box.calls("B")
    waiter = box.start("C", "run", "--wait", "30")
    box.finish(cid)
    first.end(0)
    slot = until("the waiter runs", lambda: box.slot().get("id") not in (None, cid) and box.slot())
    box.finish(slot["id"])
    waiter.end(0, "FINISHED")
    box.calls("C", preflight(box), create(box, slot["token"]), start(slot["id"]), finish(slot["id"]))
    box.checked.append("A")
    return box


@case
def lock_is_bounded_and_proves_nothing():
    box = Box("lock")
    os.makedirs(os.path.dirname(box.slot_path))
    with open(os.path.join(os.path.dirname(box.slot_path), "lock"), "w", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        began = time.monotonic()
        box.start("A", "run").end(84, "was not free in 5 s")
        assert time.monotonic() - began < 10
    box.calls("A")
    next_run(box)
    return box


# ---------------------------------------------------- lost launcher and worker


@case
def killed_before_any_request():
    box = Box("kill-reserved")
    client = box.start("A", "run", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    token = box.phase("reserved")["token"]
    client.kill()
    box.start("B", "run").end(75, "BUSY", token, "phase reserved")
    box.start("B", "status").end(75, "not seen, which proves nothing")
    box.start("B", "recheck", "--wait", "0.1").end(80, "UNCERTAIN", "no request to the engine was allowed yet")
    box.start("B", "withdraw", "--token", "0" * 12).end(84, token)
    assert box.slot()["phase"] == "reserved"
    box.start("B", "withdraw", "--token", token[:12]).end(0, "never started, no request")
    box.calls("A")
    box.calls("B")
    next_run(box)
    return box


@case
def killed_during_create():
    box = Box("kill-creating")
    box.plan(create={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run")
    token = box.phase("creating")["token"]
    until("the request is accepted", lambda: box.data()["pending"])
    client.kill()
    box.plan()
    box.start("B", "run").end(75, "BUSY", "phase creating")
    box.start("B", "recheck", "--wait", "0.2").end(80, "a late one is possible")
    assert box.engine.land("create") is None
    cid = next(iter(box.own()))
    box.start("C", "recheck", "--wait", "0.2").end(80, f"{cid} exists and has not started")
    box.start("D", "withdraw", "--token", token).end(0, "never started, its Inner container was removed")
    box.calls("A", preflight(box), create(box, token))
    box.calls("B", search(token), [INFO])
    box.calls("C", search(token))
    box.calls("D", search(token), remove(cid), gone(cid))
    assert box.data()["started"] == []
    next_run(box)
    return box


@case
def killed_before_start():
    box = Box("kill-created")
    client = box.start("A", "run", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    box.phase("reserved")
    box.feed("gauge")
    slot = box.phase("created")
    client.kill()
    box.start("B", "recheck", "--wait", "0.1").end(80, "has not started")
    box.start("B", "withdraw", "--token", slot["token"]).end(0, "never started")
    box.calls("A", preflight(box), create(box, slot["token"]))
    box.calls("B", look(slot["id"]), remove(slot["id"]), gone(slot["id"]))
    next_run(box)
    return box


@case
def worker_outlives_its_launcher():
    box = Box("worker")
    job = subprocess.Popen(["sleep", "60"], env={"PATH": "/usr/bin:/bin", "BOXA_JOB_ID": "job-1"}, start_new_session=True)
    client, token, cid = running(box)
    pid = box.data()["containers"][cid]["pid"]
    os.killpg(client.process.pid, signal.SIGKILL)
    client.process.communicate()
    assert admit.procs.is_running(pid), "the worker is alive without its launcher"
    box.start("B", "run").end(75, "BUSY", token)
    box.start("B", "recheck", "--wait", "0.2").end(82, "RUNNING", cid)
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(82, "RUNNING")
    assert box.slot()["phase"] == "running" and admit.procs.is_running(pid)
    box.finish(cid)
    box.start("C", "run").end(75, "BUSY")  # ended, but nobody has proven it yet
    box.start("D", "recheck").end(0, "FINISHED exit code 0", "work output")
    box.calls("B", look(cid))
    box.calls("C")
    box.calls("D", finish(cid))
    assert job.poll() is None, "the unrelated Job still runs"
    job.kill()
    job.wait()
    box.checked.append("A")
    next_run(box)
    return box


@case
def interrupted_client_keeps_the_slot():
    box = Box("interrupt")
    client, token, cid = running(box)

    def looked():
        with open(box.engine.path("calls"), encoding="utf-8") as fh:
            return f"id={cid}" in fh.read()

    until("the client follows the run", looked)
    client.process.send_signal(signal.SIGTERM)
    client.end(143, "INTERRUPTED")
    assert box.slot()["phase"] == "running" and box.data()["containers"][cid]["state"] == "running"
    box.finish(cid)
    box.start("B", "recheck").end(0, "FINISHED")
    box.calls("B", finish(cid))
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    return box


@case
def follow_time_ends_before_the_work():
    box = Box("follow")
    box.hold()
    first = box.start("A", "run", "--follow", "0.2").end(82, "RUNNING", "recheck --wait 500")
    cid = box.slot()["id"]
    box.calls("A", preflight(box), create(box, token_of(first)), start(cid), look(cid))
    box.finish(cid)
    box.start("B", "recheck").end(0, "FINISHED")
    box.calls("B", finish(cid))
    return box


# -------------------------------------------------------------- lost replies


@case
def lost_create_reply_found_in_time():
    box = Box("create-eof")
    box.plan(create={"reply": "eof"})
    client = box.start("A", "run").end(0, "RECOVERED", "FINISHED")
    token, cid = token_of(client), box.data()["started"][0]
    box.calls("A", preflight(box), create(box, token), search(token), start(cid), finish(cid))
    return box


@case
def lost_create_reply_with_a_late_effect():
    box = Box("create-late")
    box.plan(create={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run", timeout=1.5).end(
        80, "UNCERTAIN", "no answer to `docker container create`", "withdraw --token")  # fmt: skip
    token = token_of(client)
    assert box.slot()["phase"] == "creating"
    box.start("B", "run").end(75, "BUSY")
    box.plan()
    box.start("B", "recheck", "--wait", "0.2").end(80, "a late one is possible")
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(0, "cannot start any more", "may still appear")
    box.calls("A", preflight(box), create(box, token), search(token), [INFO])
    box.calls("B", search(token), [INFO])
    second, _, running_id = running(box, "C")
    box.engine.land("create")  # the late effect, while the next run works
    box.start("E", "run").end(75, "BUSY")
    late = next(cid for cid in box.own() if cid != running_id)
    assert box.own()[late]["state"] == "created" and box.own()[late]["starts"] == 0
    box.finish(running_id)
    second.end(0, "FINISHED")
    box.hold()
    third = box.start("F", "run", "--follow", "0").end(82, f"LEFTOVER {late} is created")
    box.finish(box.slot()["id"])
    box.start("F", "recheck").end(0, "FINISHED")
    assert token_of(third) != token
    box.start("D", "recheck").end(0, f"REMOVED the never started container {late}")
    box.calls("D", [preflight(box)[1]], remove(late), look(late))
    assert late not in box.data()["started"] and box.own() == {} and box.slot()["leftovers"] == []
    box.checked += ["C", "F"]
    next_run(box)
    return box


@case
def lost_start_reply_with_a_late_effect():
    box = Box("start-late")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run", timeout=1.5).end(80, "LOST-REPLY", "not sent again", "still may")
    token, cid = token_of(client), box.slot()["id"]
    assert box.slot()["phase"] == "starting"
    box.plan()
    box.start("B", "run").end(75, "BUSY")
    box.start("B", "recheck", "--wait", "0.2").end(80, "still may")
    box.engine.land("start")
    box.start("B", "recheck", "--wait", "0.2").end(82, "RUNNING")
    box.finish(cid)
    box.start("C", "recheck").end(0, "FINISHED exit code 0")
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    box.calls("B", look(cid))
    box.calls("C", finish(cid))
    next_run(box)
    return box


@case
def lost_start_reply_but_it_started():
    box = Box("start-eof")
    box.plan(start={"reply": "eof"})
    client = box.start("A", "run").end(0, "LOST-REPLY", "FINISHED exit code 0")
    cid = box.data()["started"][0]
    assert box.data()["started"] == [cid]
    box.calls("A", preflight(box), create(box, token_of(client)), start(cid), finish(cid))
    return box


@case
def withdrawal_beats_a_late_start():
    box = Box("start-withdrawn")
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "still may")
    token, cid = token_of(client), box.slot()["id"]
    box.plan()
    box.start("B", "withdraw", "--token", token).end(0, "no start was seen and none can follow")
    box.calls("B", look(cid), remove(cid), gone(cid))
    second, _, other = running(box, "C")
    assert box.engine.land("start") == f"No such container: {cid}"
    assert box.data()["started"] == [other]
    box.finish(other)
    second.end(0)
    box.checked += ["A", "C"]
    return box


@case
def late_start_beats_the_withdrawal():
    box = Box("start-wins")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80)
    token, cid = token_of(client), box.slot()["id"]
    box.plan(rm={"first": "start"})  # lands between the look and the removal
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(82, "RUNNING", cid)
    box.calls("B", look(cid), remove(cid), look(cid))
    assert box.slot()["phase"] == "running"
    box.start("C", "run").end(75, "BUSY")
    box.plan()
    box.finish(cid)
    box.start("D", "recheck").end(0, "FINISHED")
    box.calls("D", finish(cid))
    box.checked += ["A", "C"]
    next_run(box)
    return box


@case
def cleanup_in_progress():
    box = Box("cleanup")
    box.plan(rm={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run", "--follow", "0.2", timeout=1.5).end(80, "the work ended, the removal of")
    slot = box.slot()
    assert slot["phase"] == "cleaning" and slot["exitCode"] == 0
    cid = slot["id"]
    box.start("B", "run").end(75, "BUSY", "phase cleaning")
    box.start("B", "recheck", "--wait", "0.2").end(80, "is in progress")
    box.engine.land("rm")
    box.start("C", "recheck").end(0, "FINISHED exit code 0, the Inner container is gone")
    box.calls("A", preflight(box), create(box, token_of(client)), start(cid), finish(cid)[:-1])
    box.calls("B", look(cid))
    box.calls("C", gone(cid))
    next_run(box)
    return box


@case
def refused_requests_give_the_slot_back():
    box = Box("refused")
    box.plan(create={"reply": "refuse", "text": "No such image: img:1"})
    client = box.start("A", "run").end(83, "NOT-STARTED", "No such image")
    box.calls("A", preflight(box), create(box, token_of(client)), search(token_of(client)), [INFO])
    assert box.slot() == {"version": 1, "phase": "free", "leftovers": []}
    box.plan(start={"reply": "refuse", "text": "exec: \"make\": not found"})
    client = box.start("B", "run").end(83, "NOT-STARTED", "not found")
    cid = f"{1:064x}".replace("0", "c", 8)  # the first container the fake made
    box.calls("B", preflight(box), create(box, token_of(client)), start(cid), look(cid), remove(cid), gone(cid))
    next_run(box)
    return box


# ------------------------------------------------------------ old holders


@case
def old_holder_with_a_late_create():
    box = Box("old-create")
    box.plan(create={"effect": "pending", "reply": "gate"})
    old = box.start("A", "run", timeout=30)
    token = box.phase("creating")["token"]
    until("accepted", lambda: box.data()["pending"])
    box.plan()
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(0, "may still appear")
    new, _, cid = running(box, "C")
    before = {k: v for k, v in box.slot().items() if k != "leftovers"}
    box.engine.land("create")
    late = next(i for i in box.own() if i != cid)
    write(box.engine.path("gate-create"), "")
    old.end(83, "NOT-STARTED", "the slot is now held by run", "Its container is gone")
    assert {k: v for k, v in box.slot().items() if k != "leftovers"} == before, "the new record is untouched"
    box.calls("A", preflight(box), create(box, token), look(late), remove(late), gone(late))
    box.finish(cid)
    new.end(0, "FINISHED")
    assert box.data()["started"] == [cid]
    box.checked += ["B", "C"]
    return box


@case
def old_holder_before_its_start():
    box = Box("old-start")
    old = box.start("A", "run", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    box.phase("reserved")
    box.feed("gauge")
    slot = box.phase("created")
    box.start("B", "withdraw", "--token", slot["token"]).end(0)
    new, _, cid = running(box, "C")
    before = box.slot()
    box.feed("gauge", last=True)
    old.end(83, "NOT-STARTED", "No start was requested")
    assert box.slot() == before
    box.calls("A", preflight(box), create(box, slot["token"]), gone(slot["id"]))
    box.finish(cid)
    new.end(0)
    assert box.data()["started"] == [cid]
    box.checked += ["B", "C"]
    return box


@case
def old_holder_with_a_late_release():
    box = Box("old-release")
    box.plan(rm={"reply": "gate"})
    old = box.start("A", "run", timeout=30)
    slot = box.phase("cleaning")
    until("removed", lambda: slot["id"] not in box.own())
    box.plan()
    box.start("B", "recheck").end(0, "the Inner container is gone")
    new, _, cid = running(box, "C")
    before = box.slot()
    write(box.engine.path("gate-rm"), "")
    old.end(0, "FINISHED exit code 0")
    assert box.slot() == before, "the late release changed nothing"
    box.calls("A", preflight(box), create(box, slot["token"]), start(slot["id"]), finish(slot["id"]))
    box.calls("B", gone(slot["id"]))
    box.finish(cid)
    new.end(0)
    box.checked.append("C")
    return box


@case
def stale_generation_and_unknown_run_id():
    box = Box("generation")
    client, token, cid = running(box)
    client.kill()
    write(box.file("run-id"), "run-2\n")
    box.start("B", "run").end(75, "BUSY")
    box.start("B", "recheck", "--wait", "0.1").end(82, "another run of this Box", "RUNNING")
    box.finish(cid)
    box.start("B", "recheck").end(0, "FINISHED")
    os.unlink(box.file("run-id"))
    box.start("C", "run").end(84, "the Container run id is unknown")
    box.calls("C")
    write(box.file("run-id"), "run-2\n")
    late = box.start("D", "run", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    slot = box.phase("reserved")
    write(box.file("run-id"), "run-3\n")
    box.feed("gauge")
    late.end(83, "the Container run id changed")
    box.calls("D", preflight(box))
    box.start("E", "withdraw", "--token", slot["token"]).end(0, "never started")
    box.calls("E")
    box.checked += ["A", "B"]
    return box


@case
def damaged_or_deleted_record():
    box = Box("record")
    client, token, cid = running(box)
    client.kill()
    with open(box.slot_path, encoding="utf-8") as fh:
        good = fh.read()
    write(box.slot_path, "{")
    for verb, args in (("run", ()), ("recheck", ()), ("withdraw", ("--token", token)), ("status", ())):
        box.start("B", verb, *args).end(84, "counts as held")
    box.calls("B")
    os.unlink(box.slot_path)
    box.start("C", "run").end(75, f"the Inner container {cid} of this Project is running without a record")
    box.start("D", "recheck").end(80, "it was not touched")
    box.calls("C", preflight(box))
    box.calls("D", [preflight(box)[1]])
    write(box.slot_path, good)
    box.finish(cid)
    box.start("E", "recheck").end(0, "FINISHED")
    box.calls("E", finish(cid))
    box.checked.append("A")
    return box


@case
def deleted_record_while_a_start_is_pending():
    box = Box("record-start")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "still may")
    token, cid = token_of(client), box.slot()["id"]
    box.plan()
    os.unlink(box.slot_path)
    box.start("B", "run").end(75, f"{cid} of this Project is created without a record")
    box.start("C", "recheck").end(80, f"{cid} is created, it was not touched")
    box.engine.land("start")
    box.start("B", "run").end(75, f"{cid} of this Project is running without a record")
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    box.calls("B", preflight(box))
    box.calls("C", [preflight(box)[1]])
    assert box.data()["started"] == [cid]
    return box


@case
def absence_from_another_engine_is_no_proof():
    box = Box("engine")
    client, _, cid = running(box)
    client.kill()
    everything = box.data()["containers"]
    box.change(id="engine-2", containers={SERVICE: everything[SERVICE]})
    box.start("B", "recheck", "--wait", "0.2").end(80, "another engine answered")
    assert box.slot()["phase"] == "running"
    box.calls("B", gone(cid))
    box.change(id="engine-1", containers=everything)
    box.finish(cid)
    box.start("C", "recheck").end(0, "FINISHED")
    box.calls("C", finish(cid))
    box.checked.append("A")
    return box


# ------------------------------------------------------- changed limit, engine


@case
def limit_drops_while_waiting():
    box = Box("limit-wait")
    first, _, cid = running(box)
    waiter = box.start("B", "run", "--wait", "4")
    time.sleep(1)
    box.memory("cgroup", 3 * G, 2 * G, G)
    box.finish(cid)
    first.end(0)
    waiter.end(76, "WAITING BUSY", f"NO-CAPACITY before-reserve: limit={3 * G}")
    box.calls("B")
    box.checked.append("A")
    return box


@case
def limit_changes_during_setup():
    box = Box("limit-setup")
    changes = {
        "drop": (76, "NO-CAPACITY before-start", f"{3 * G}\n"),
        "none": (79, "UNLIMITED before-start", "max\n"),
        "gone": (77, "MEASUREMENT-MISSING before-start", None),
    }
    box.plan(create={"reply": "gate"})
    for name, (code, text, limit) in changes.items():
        box.memory(name, 10 * G, 2 * G, G)
        client = box.start(name, "run", cgroup=name, timeout=30)
        slot = box.phase("creating")
        cid = next(iter(until("the container exists", box.own)))
        if limit is None:
            os.unlink(box.file(f"{name}/memory.max"))
        else:
            write(box.file(f"{name}/memory.max"), limit)
        write(box.engine.path("gate-create"), "")
        client.end(code, text, "FREE never started")
        os.unlink(box.engine.path("gate-create"))
        box.calls(name, preflight(box), create(box, slot["token"]), look(cid), remove(cid), gone(cid))
        assert box.slot()["phase"] == "free" and box.own() == {}
    assert box.data()["started"] == []
    return box


@case
def engine_unavailable_or_silent():
    box = Box("engine-down")
    box.plan(info={"reply": "down"})
    box.start("A", "run").end(81, "ENGINE-UNAVAILABLE nothing was requested", "Cannot connect", "FREE never started")
    box.calls("A", [INFO])
    box.plan(ls={"reply": "silent"})
    began = time.monotonic()
    box.start("B", "run", timeout=1.5).end(81, "ENGINE-UNAVAILABLE", "no answer to `docker container ls` in 1.5 s", "FREE")
    assert time.monotonic() - began < 8
    box.calls("B", preflight(box))
    assert box.slot()["phase"] == "free"
    box.plan(create={"reply": "down"})  # gone between the first queries and `create`
    token = token_of(box.start("C", "run").end(80, "UNCERTAIN", "Cannot connect"))
    box.calls("C", preflight(box), create(box, token), search(token), [INFO])
    box.plan(ls={"reply": "down"})
    box.start("D", "withdraw", "--wait", "0.3", "--token", token).end(80, "UNCERTAIN", "Cannot connect")
    assert box.slot()["phase"] == "withdrawn", "a silent engine frees nothing"
    box.calls("D", search(token))
    box.plan()
    box.start("E", "recheck", "--wait", "0.1").end(0, "cannot start any more")
    box.calls("E", search(token), [INFO])
    next_run(box)
    return box


@case
def engine_goes_silent_while_the_work_runs():
    box = Box("engine-silent")
    client, token, cid = running(box, timeout=1.5)
    box.plan(ls={"reply": "silent"})
    client.end(80, "UNCERTAIN", "no answer to `docker container ls`")
    assert box.slot()["phase"] == "running" and box.data()["containers"][cid]["state"] == "running"
    began = time.monotonic()
    box.start("B", "recheck", "--wait", "0.2", timeout=1.0).end(80, "no answer")
    assert time.monotonic() - began < 6
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    box.calls("B", look(cid))
    box.plan()
    box.finish(cid)
    box.start("C", "recheck").end(0, "FINISHED")
    box.calls("C", finish(cid))
    return box


@case
def refused_arguments():
    box = Box("arguments")
    for bind in ("/:/host", "/var/run:/r", "relative:/x", "/no/such/path:/x", "/tmp:/x:rw"):
        box.start("A", "run", "--bind", bind).end(2, "--bind")
    for option, value in (("--image", "--privileged"), ("--demand", "0"), ("--demand", "2.5G"), ("--reserve-percent", "0")):
        box.start("A", "run", f"{option}={value}").end(2, option)
    box.start("A", "run", command=()).end(2, "needs a command")
    box.calls("A")
    assert not os.path.exists(box.slot_path)
    return box


# ----------------------------------------------------------------------- main


def execute(function):
    began, error, unchecked = time.monotonic(), "", set()
    try:
        box = function()
        if box:
            unchecked = box.close()
    except BaseException:  # noqa: BLE001, a failed case must not hide the others
        error = traceback.format_exc()
    return function.__name__, error, unchecked, time.monotonic() - began


def main():
    if shutil.which("docker") or os.path.exists("/var/run/docker.sock"):
        print("ABORT: Docker is reachable here", file=sys.stderr)
        return 9
    wanted = sys.argv[1:]
    unknown = set(wanted) - {function.__name__ for function in CASES}
    if unknown:
        print(f"unknown cases: {unknown}", file=sys.stderr)
        return 2
    chosen = [function for function in CASES if not wanted or function.__name__ in wanted]
    failed = 0
    with ThreadPoolExecutor(4) as pool:
        for name, error, unchecked, seconds in pool.map(execute, chosen):
            failed += bool(error)
            note = f", calls not compared for: {', '.join(sorted(unchecked))}" if unchecked else ""
            print(f"{'FAIL' if error else 'ok  '} {name} {seconds:.1f} s{note}", flush=True)
            if error:
                print(error, flush=True)
    print(f"ADMIT pass={len(chosen) - failed} fail={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
