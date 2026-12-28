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
ADMIT = [sys.executable, "-IB", os.path.join(HERE, "admit_under_test.py")]
G = 1 << 30
SERVICE = "5e" * 32  # an unrelated running service, for example of a Compose project
STAT = "anon 1\ninactive_file {}\nactive_file {}\nslab_reclaimable {}\n"
ROW = ("{{.ID}}\t{{.State}}\t{{.Names}}\t{{.Label \"boxa.admit.token\"}}\t{{.Label \"boxa.admit.project\"}}\t"
       "{{.Label \"boxa.admit.generation\"}}")  # fmt: skip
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
    """In one step, so that no reader sees half of it."""
    with open(path + ".new", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(path + ".new", path)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Client:
    """One admit.py. An agent shell writes into two files, a terminal is one stream."""

    def __init__(self, process, out=None, terminal=None):
        self.process, self.file, self.terminal = process, out, terminal

    def says(self, text):
        """Waits until the running client has printed this."""
        until(f"{text!r} on stderr", lambda: text in read(self.file + ".err") or self.process.poll() is not None)
        assert text in read(self.file + ".err"), read(self.file + ".err")

    def wait(self):
        if self.terminal is None:
            self.process.wait(40)
            errors = read(self.file + ".err")
            self.text = read(self.file + ".out") + errors
        else:
            parts = []
            with contextlib.suppress(OSError):  # EIO is the end of a pty
                while part := os.read(self.terminal, 65536):
                    parts.append(part)
            os.close(self.terminal)
            self.process.wait(40)
            self.text = errors = b"".join(parts).decode().replace("\r\n", "\n")
        self.last = errors.splitlines()[-1] if errors else ""
        return self.process.returncode

    def end(self, code, outcome, slot, *texts):
        """Waits for the end and checks the exit code, the RESULT line and the texts."""
        returned = self.wait()
        assert returned == code, f"exit {returned}, expected {code}\n{self.text}"
        want = f"admit: RESULT outcome={outcome} slot={slot}"
        assert f"{self.last} ".startswith(want + " "), f"last line {self.last!r}, expected {want!r}\n{self.text}"
        for text in texts:
            assert text in self.text, f"{text!r} is missing in\n{self.text}"
        return self

    def kill(self):
        self.process.kill()
        self.process.wait()


class Box:
    """One Box: a Project, a Container run id, cgroup files and an engine."""

    def __init__(self, name, project="/projects/one", share=None, own_account=False):
        self.base = os.path.join(TMP, "cases", name)
        os.makedirs(self.base)
        self.engine = share.engine if share else FakeEngine(os.path.join(self.base, "engine"))
        self.home = share.home if share and not own_account else os.path.join(self.base, "home")
        self.project = admit.identity.project_key_hash(project)
        self.slot_path = os.path.join(self.home, ".local/state/boxa/admit-trial", self.project, "slot.json")
        self.checked, self.started = [], 0
        write(self.file("identity.json"), json.dumps({"project": "same-name", "projectKey": project}))
        write(self.file("run-id"), "run-1\n")
        self.memory("cgroup", 10 * G, 2 * G, G)
        jobs = os.path.join(self.home, ".local/state/boxa/jobs/x/job-1")
        if not os.path.exists(jobs):
            os.makedirs(jobs)
            write(os.path.join(jobs, "record.json"), '{"state": "running"}')
        self.jobs = self.jobs_snapshot()
        if not share:
            os.makedirs(self.engine.base)
            service = {"name": "shop-db-1", "state": "running", "labels": {"com.docker.compose.project": "shop"}}
            write(self.engine.path("engine.json"), json.dumps({
                "id": "engine-1", "count": 0, "exit": 0, "output": "work output\n", "errors": "",
                "containers": {SERVICE: service},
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

    def blocked(self, name):
        """Waits for a reader and returns the open end that keeps it blocked."""
        path = self.file(f"{name}/memory.stat")

        def writer():
            try:
                return os.open(path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as exc:
                if exc.errno != errno.ENXIO:  # no reader yet
                    raise
                return None

        return os.fdopen(until(f"a reader of {name}", writer), "w")

    def feed(self, name, last=False, blocked=None):
        """Lets one blocked reading finish. After `last` the next ones do not block."""
        with blocked or self.blocked(name) as fh:
            if last:
                write(self.file(f"{name}/memory.stat"), STAT.format(G, 0, 0))
            fh.write(STAT.format(G, 0, 0))

    def plan(self, **steps):
        """What the engine does per verb. A name `CLIENT:verb` is for one client."""
        write(self.engine.path("plan"), json.dumps(steps))

    def data(self):
        return self.engine.read()

    def state(self, cid, value):
        """The engine now says this about a container, whatever it means."""
        with self.engine.state() as data:
            data["containers"][cid]["state"] = value

    def label(self, cid, key, value):
        with self.engine.state() as data:
            data["containers"][cid]["labels"][f"boxa.admit.{key}"] = value

    @contextlib.contextmanager
    def locked(self):
        """Another client is in the middle of a change of the record."""
        os.makedirs(os.path.dirname(self.slot_path), exist_ok=True)
        with open(os.path.join(os.path.dirname(self.slot_path), "lock"), "w", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield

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
            return json.loads(read(self.slot_path))
        except FileNotFoundError:
            return {"phase": "free"}

    def phase(self, phase):
        return until(f"phase {phase}, is {self.slot()}", lambda: self.slot()["phase"] == phase and self.slot())

    def own(self):
        return {cid: box for cid, box in self.data()["containers"].items() if cid != SERVICE}

    def start(self, client, verb, *args, tty=False, cgroup="cgroup", timeout=6.0, settle=0.3, command=("make", "test"),
              env=()):  # fmt: skip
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
            "ADMIT_TEST_ACCOUNT_HOME": self.home, "ADMIT_TEST_CGROUP": self.file(cgroup),
            "FAKE_DOCKER_DIR": self.engine.base, "FAKE_CLIENT": client, **dict(env),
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
            return Client(process, terminal=master)
        shell = ["bash", "-c", 'exec "$@"', "agent", *argv]
        self.started += 1
        output = self.file(f"client-{self.started}")
        with open(output + ".out", "w", encoding="utf-8") as out, open(output + ".err", "w", encoding="utf-8") as err:
            process = subprocess.Popen(
                shell, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)  # fmt: skip
        return Client(process, output)

    def log(self, client=None):
        """The engine calls of one client, or of all."""
        lines = [json.loads(line) for line in read(self.engine.path("calls")).splitlines()]
        return [args for who, args in lines if client in (None, who)]

    def followed(self, client, cid):
        """Waits until a client has looked at a started container once."""

        def looked():
            log = self.log(client)
            after = log[log.index(["container", "start", cid]) + 1 :] if ["container", "start", cid] in log else log
            return ls(f"id={cid}") in after and after[-1] == INFO

        until(f"{client} follows {cid}", looked)

    def calls(self, client, *expected):
        """The whole list of engine calls of one client."""
        looks = []
        for args in self.log(client):
            looks.append(args)
            for size in (1, 2):  # a look is `ls` and `info`, only `ls` when that fails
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
        for root, _, files in os.walk(os.path.join(self.home, ".local/state/boxa/jobs")):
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
        assert set(os.listdir(os.path.join(self.home, ".local/state/boxa"))) <= {"jobs", "admit-trial"}
        lines = [json.loads(line) for line in read(self.engine.path("calls")).splitlines()]
        starts = [args[-1] for _, args in lines if args[:2] == ["container", "start"]]
        assert len(starts) == len(set(starts)), "one container was started twice"
        for _, args in lines:
            verb = args[1] if args[0] == "container" else args[0]
            assert verb in ("info", "ls", "create", "start", "inspect", "logs", "rm"), args
            assert not {"-f", "--force", SERVICE, "shop-db-1"} & set(args), args
        return {client for client, _ in lines} - set(self.checked)


# The calls, written out here on purpose, not taken from admit.py.
def ls(query):
    return ["container", "ls", "-a", "--no-trunc", "--filter", query, "--format", ROW]


INFO = ["info", "--format", "{{.ID}}"]


def listing(box):
    return [ls(f"label=boxa.admit.project={box.project}")]


def preflight(box):
    return [INFO, *listing(box)]


def create(box, token, generation="run-1", command=("make", "test")):
    return [["container", "create", "--pull", "never", "--restart", "no", "--name", f"boxa-admit-{box.project}",
             "--label", f"boxa.admit.token={token}", "--label", f"boxa.admit.project={box.project}",
             "--label", f"boxa.admit.generation={generation}", "--network", "none", "img:1", *command]]  # fmt: skip


def look(cid):
    return [ls(f"id={cid}"), INFO]


def search(token):
    return [ls(f"label=boxa.admit.token={token}"), INFO]


def remove(cid):
    return [["container", "rm", "--volumes", cid]]


def start(cid):
    """The start and the check of the identity right before it."""
    return [*look(cid), ["container", "start", cid]]


def collect(cid):
    """An end that is seen for the first time: the exit code, the output, a new look."""
    return [*look(cid), ["container", "inspect", "--format", "{{.State.ExitCode}}", cid],
            ["container", "logs", "--tail", "200", cid], *look(cid)]  # fmt: skip


def finish(cid):
    return [*collect(cid), *remove(cid), *look(cid)]


def whole(box, token, cid, **options):
    """Every call of a run with a normal end."""
    return [*preflight(box), *create(box, token, **options), *start(cid), *finish(cid)]


def token_of(client):
    match = re.search(r"admit: RESERVED token=([0-9a-f]{32})", client.text)
    assert match, client.text
    return match[1]


def next_run(box, client="next"):
    """A normal end of one run permits the next one."""
    box.plan()
    with contextlib.suppress(FileNotFoundError):
        os.unlink(box.engine.path("hold"))
    done = box.start(client, "run").end(0, "FINISHED", "free", "work output", "command-exit=0")
    box.calls(client, whole(box, token_of(done), box.data()["started"][-1]))
    assert box.slot()["phase"] == "free" and box.own() == {}


def running(box, client="A", args=(), **options):
    """A run that stays alive until the test ends it."""
    box.hold()
    process = box.start(client, "run", *args, **options)
    slot = box.phase("running")
    return process, slot["token"], slot["id"]


def created(box, client="A", args=(), **options):
    """A run whose container exists. It is blocked in the first reading before its start."""
    process = box.start(client, "run", *args, cgroup=box.gauge("gauge"), **options)
    box.feed("gauge")
    box.phase("reserved")
    box.feed("gauge")
    # The engine is asked between two readings, so the next reader is a new one.
    until("the listing before `create`", lambda: box.log(client) == preflight(box))
    box.feed("gauge")
    slot = box.phase("created")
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
    unknown = "pressure=not-measured swap=not-measured later-growth=not-known"
    box.start("m", "measure", "--demand", str(exact)).end(
        0, "FITS", "unchanged", f"FITS now: limit={limit} raw={raw} deductible={cache} effective={3 * G} "
        f"headroom={7 * G} demand={exact} reserve={2 * G} (20%) {unknown}")  # fmt: skip
    box.start("m", "measure", "--demand", str(exact + 1)).end(
        76, "NO-CAPACITY", "unchanged", "NO-CAPACITY now", f"missing=1 {unknown}")  # fmt: skip
    box.start("A", "run", "--demand", str(exact + 1)).end(
        76, "NO-CAPACITY", "unchanged", "NO-CAPACITY before-reserve", f"missing=1 {unknown}")  # fmt: skip
    assert box.slot()["phase"] == "free"
    return box


@case
def bad_readings_are_distinct():
    box = Box("readings")
    missing, inconsistent = (77, "MEASUREMENT-MISSING"), (78, "MEASUREMENT-INCONSISTENT")
    files = {
        "nomax": ("memory.max", None, *missing, "MEASUREMENT-MISSING before-reserve: memory.max"),
        "nocurrent": ("memory.current", None, *missing, "MEASUREMENT-MISSING before-reserve: memory.current"),
        "nostat": ("memory.stat", None, *missing, "MEASUREMENT-MISSING before-reserve: memory.stat"),
        "nokey": ("memory.stat", "inactive_file 1\nactive_file 1\n", *missing, "memory.stat has no slab_reclaimable"),
        "unlimited": ("memory.max", "max\n", 79, "UNLIMITED", "UNLIMITED before-reserve"),
        "badmax": ("memory.max", "12x\n", *inconsistent, "memory.max is '12x'"),
        "zero": ("memory.max", "0\n", *inconsistent, "memory.max is 0"),
        "negative": ("memory.stat", STAT.format(-1, 0, 0), *inconsistent, "inactive_file is '-1'"),
        "cache": ("memory.stat", STAT.format(2 * G, 1, 0), *inconsistent, f"deductible cache {2 * G + 1} is above raw"),
    }
    for name, (path, text, code, outcome, words) in files.items():
        box.memory(name, 10 * G, 2 * G, G)
        if text is None:
            os.unlink(box.file(f"{name}/{path}"))
        else:
            write(box.file(f"{name}/{path}"), text)
        box.start("A", "run", cgroup=name).end(code, outcome, "unchanged", words, "pressure=not-measured")
    assert box.slot()["phase"] == "free"
    return box


@case
def live_reading_in_this_container():
    box = Box("live")
    client = box.start("m", "measure", cgroup="/sys/fs/cgroup")
    outcomes = {0: "FITS", 76: "NO-CAPACITY", 77: "MEASUREMENT-MISSING", 79: "UNLIMITED"}
    code = client.wait()
    assert client.last == f"admit: RESULT outcome={outcomes.get(code)} slot=unchanged", client.text
    print(f"     live: exit {code}, {client.text.strip()}")
    return box


# --------------------------------------------------------- one slot, one run


@case
def normal_end_permits_the_next_run():
    box = Box("normal")
    first = box.start("A", "run").end(0, "FINISHED", "free", "ADMITTED", "work output", "FINISHED exit code 0")
    cid = box.data()["started"][0]
    assert first.last.endswith(f" token={token_of(first)} container={cid} command-exit=0")
    box.calls("A", whole(box, token_of(first), cid))
    assert box.own() == {} and box.slot()["phase"] == "free"
    box.change(exit=3)
    command = ("sh", "-c", "x -- y", "--", "-v")
    second = box.start("B", "run", command=command).end(3, "FINISHED", "free", "command-exit=3")
    box.calls("B", whole(box, token_of(second), box.data()["started"][1], command=command))
    return box


@case
def the_last_line_is_the_result_whatever_the_command_prints():
    # The numbers and words of admit, from the command itself, without a last newline.
    box = Box("words")
    lines = "admit: BUSY\nadmit: RESULT outcome=NO-CAPACITY slot=held\nadmit: RESULT outcome=NOT-ST"
    box.change(exit=75, output=lines, errors=lines)
    for tty in (False, True):
        client = box.start("A", "run", tty=tty).end(75, "FINISHED", "free", "command-exit=75", lines + "\n")
        assert client.last.endswith("command-exit=75")
    box.checked.append("A")
    return box


@case
def race_for_the_free_slot():
    box = Box("race")
    box.hold()
    clients = {name: box.start(name, "run", cgroup=box.gauge(f"gauge-{name}"), tty=name == "A") for name in "AB"}
    # Both have seen a free slot and are in the last reading before they take it.
    readings = {name: box.blocked(f"gauge-{name}") for name in "AB"}
    for name, reading in readings.items():
        box.feed(f"gauge-{name}", last=True, blocked=reading)
    slot = box.phase("running")
    loser = until("one refused", lambda: next((n for n, c in clients.items() if c.process.poll() is not None), None))
    winner = "AB"[loser == "A"]
    clients[loser].end(75, "BUSY", "unchanged", "nothing was started")
    box.calls(loser)
    box.finish(slot["id"])
    clients[winner].end(0, "FINISHED", "free")
    box.calls(winner, whole(box, slot["token"], slot["id"]))
    assert box.data()["started"] == [slot["id"]]
    return box


@case
def race_after_a_contended_record():
    box = Box("race-lock")
    box.hold()
    with box.locked():
        clients = {name: box.start(name, "run", "--wait", "30") for name in "AB"}
        for client in clients.values():
            client.says("WAITING BUSY the record is in use")
        assert box.slot()["phase"] == "free"
    ran = []
    for _ in "AB":
        slot = until("one runs", lambda: box.slot()["phase"] == "running" and box.slot()["id"] not in ran and box.slot())
        ran.append(slot["id"])
        assert box.data()["started"] == ran and list(box.own()) == [slot["id"]], "never two at a time"
        box.finish(slot["id"])
    for name, client in clients.items():
        token = token_of(client.end(0, "FINISHED", "free"))
        cid = next(cid for cid in ran if f"container={cid}" in client.last)
        box.calls(name, whole(box, token, cid))
    return box


@case
def another_project_proceeds():
    box = Box("project-one")
    first, token, cid = running(box)
    other = Box("project-two", project="/projects/two", share=box)
    assert other.project != box.project
    second, other_token, other_id = running(other, "B")
    assert box.slot()["id"] == cid and box.data()["containers"][cid]["state"] == "running"
    box.finish(other_id)
    second.end(0, "FINISHED", "free")
    other.calls("B", whole(other, other_token, other_id))
    assert box.slot()["phase"] == "running" and other.slot()["phase"] == "free"
    box.finish(cid)
    first.end(0, "FINISHED", "free")
    box.calls("A", whole(box, token, cid))
    box.checked.append("B")
    return box


@case
def terminal_and_agent_shell_share_the_decision():
    box = Box("entries")
    terminal, token, cid = running(box, "terminal", tty=True)
    box.start("agent", "run").end(75, "BUSY", "unchanged", token)
    status = box.start("agent", "status").end(75, "BUSY", "held", "phase running", "alive")
    assert status.last.endswith(f"token={token} container={cid}")
    box.finish(cid)
    terminal.end(0, "FINISHED", "free", "work output")
    agent, agent_token, agent_id = running(box, "agent-2")
    box.start("terminal-2", "run", tty=True).end(75, "BUSY", "unchanged", agent_token)
    box.finish(agent_id)
    agent.end(0, "FINISHED", "free")
    box.memory("cgroup", 10 * G, 9 * G, 0)
    refused = [box.start("both", "run", tty=tty).end(76, "NO-CAPACITY", "unchanged").text for tty in (True, False)]
    assert refused[0] == refused[1], refused
    box.calls("terminal", whole(box, token, cid))
    box.calls("agent-2", whole(box, agent_token, agent_id))
    for name in ("agent", "terminal-2", "both"):
        box.calls(name)
    box.start("agent", "status").end(0, "FREE", "free")
    return box


@case
def different_home_and_xdg_meet_at_one_record():
    box = Box("homes")
    places = [box.file(name) for name in ("home-a", "xdg-a", "home-b", "xdg-b")]
    for place in places:
        os.mkdir(place)
    first, token, cid = running(box, env={"HOME": places[0], "XDG_STATE_HOME": places[1]})
    other = {"HOME": places[2], "XDG_STATE_HOME": places[3]}
    box.start("B", "run", env=other).end(75, "BUSY", "unchanged", token)
    box.start("B", "recheck", "--wait", "0", env=other).end(82, "RUNNING", "held", cid)
    box.finish(cid)
    first.end(0, "FINISHED", "free")
    assert os.path.exists(box.slot_path) and not any(os.listdir(place) for place in places)
    box.calls("A", whole(box, token, cid))
    box.calls("B", look(cid))
    return box


@case
def callers_without_a_usable_identity_are_refused():
    box = Box("callers")
    for home, text in (("", "has no account"), (box.file("none"), "cannot be used"), ("relative", "cannot be used")):
        for verb in ("run", "status", "recheck"):
            box.start("A", verb, env={"ADMIT_TEST_ACCOUNT_HOME": home}).end(84, "STATE", "unknown", text)
    box.start("A", "run", env={"ADMIT_TEST_KEEP_IDENTITY_CHECK": "1"}).end(
        84, "STATE", "unknown", "BOXA_JOB_RUN_ID_PATH, BOXA_MCP_IDENTITY_PATH is set")  # fmt: skip
    box.calls("A")
    return box


@case
def two_records_still_meet_at_the_engine():
    # Two accounts, two records, one engine. Both pass the empty listing before either creates.
    box = Box("account-one")
    other = Box("account-two", share=box, own_account=True)
    assert box.project == other.project and box.slot_path != other.slot_path
    box.hold()
    box.plan(ls={"reply": "gate"})
    boxes = {"A": box, "B": other}
    clients = {name: own.start(name, "run", timeout=30) for name, own in boxes.items()}
    for name in boxes:
        until(f"the listing of {name}", lambda name=name: box.log(name) == preflight(box))
    write(box.engine.path("gate-ls"), "")
    loser = until("one refused", lambda: next((n for n, c in clients.items() if c.process.poll() is not None), None))
    winner = "AB"[loser == "A"]
    slot = boxes[winner].phase("running")
    lost = clients[loser].end(75, "BUSY", "unknown", slot["id"], slot["token"], "It was not touched", "GIVEN-BACK")
    assert boxes[loser].slot()["phase"] == "free" and list(box.own()) == [slot["id"]]
    boxes[loser].start(loser + "2", "recheck").end(80, "UNCERTAIN", "unknown", slot["id"], "It was not touched")
    boxes[loser].start(loser + "3", "run").end(75, "BUSY", "unknown", slot["id"])
    box.calls(loser, preflight(box), create(box, token_of(lost)), listing(box), search(token_of(lost)))
    box.calls(loser + "2", listing(box))
    box.calls(loser + "3", preflight(box))
    box.finish(slot["id"])
    clients[winner].end(0, "FINISHED", "free")
    box.calls(winner, whole(box, slot["token"], slot["id"]))
    assert box.data()["started"] == [slot["id"]]
    other.close()
    return box


@case
def waiting_has_one_deadline():
    box = Box("waiting")
    first, _, cid = running(box)
    began = time.monotonic()
    box.start("B", "run", "--wait", "0.6", "--poll", "10").end(75, "BUSY", "unchanged", "WAITING BUSY", "admit: BUSY")
    assert 0.6 <= time.monotonic() - began < 5
    box.calls("B")
    waiter = box.start("C", "run", "--wait", "30")
    waiter.says("WAITING")
    box.finish(cid)
    first.end(0, "FINISHED", "free")
    slot = until("the waiter runs", lambda: box.slot().get("id") not in (None, cid) and box.slot())
    box.finish(slot["id"])
    waiter.end(0, "FINISHED", "free")
    box.calls("C", whole(box, slot["token"], slot["id"]))
    box.checked.append("A")
    return box


@case
def contended_record_is_answered_promptly():
    box = Box("lock")
    with box.locked():
        for wait in ("0", "0.1"):
            began = time.monotonic()
            box.start("A", "run", "--wait", wait).end(75, "BUSY", "unchanged", "in use by another client")
            assert time.monotonic() - began < 4
    box.calls("A")
    assert box.slot()["phase"] == "free", "no work was done late"
    client = box.start("B", "run", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    token = box.phase("reserved")["token"]
    client.kill()
    began = time.monotonic()
    box.start("B", "recheck", "--wait", "0.1", "--poll", "20").end(80, "UNCERTAIN", "held")
    with box.locked():
        box.start("B", "withdraw", "--wait", "0.1", "--poll", "20", "--token", token).end(
            80, "UNCERTAIN", "held", "in use by another client")  # fmt: skip
    assert time.monotonic() - began < 10, "a sleep is not longer than the rest of the time"
    box.start("B", "withdraw", "--token", token).end(0, "NOT-STARTED", "free")
    box.calls("B")
    next_run(box)
    return box


@case
def a_slow_reading_is_not_used():
    box = Box("slow-reading")
    client = box.start("A", "run", cgroup=box.gauge("gauge"))
    reading = box.blocked("gauge")
    time.sleep(admit.FRESH + 0.1)  # not a guess, this reading has to take longer than allowed
    box.feed("gauge", last=True, blocked=reading)
    client.end(75, "BUSY", "unchanged", "FITS before-reserve", "the reading was too old")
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
    box.start("B", "run").end(75, "BUSY", "unchanged", token, "phase reserved")
    box.start("B", "status").end(75, "BUSY", "held", "not seen, which proves nothing")
    box.start("B", "recheck", "--wait", "0.1").end(80, "UNCERTAIN", "held", "no request to the engine was allowed yet")
    before = box.slot()
    box.start("B", "withdraw", "--token", "0" * 12).end(87, "NOT-HOLDER", "unchanged", token, "nothing was changed")
    assert box.slot() == before
    box.start("B", "withdraw", "--token", token[:12]).end(0, "NOT-STARTED", "free", "no request to the engine")
    box.start("B", "withdraw", "--token", token).end(87, "NOT-HOLDER", "unchanged", "The slot is free")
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
    box.start("B", "run").end(75, "BUSY", "unchanged", "phase creating")
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "a late one is possible")
    assert box.engine.land("create") is None
    cid = next(iter(box.own()))
    box.start("C", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", f"{cid} exists and has not started")
    box.start("D", "withdraw", "--token", token).end(0, "NOT-STARTED", "free", "the command did not run")
    box.calls("A", preflight(box), create(box, token))
    box.calls("B", search(token))
    box.calls("C", search(token))
    box.calls("D", search(token), remove(cid), look(cid))
    assert box.data()["started"] == []
    next_run(box)
    return box


@case
def killed_before_start():
    box = Box("kill-created")
    client, token, cid = created(box)
    client.kill()
    box.start("B", "recheck", "--wait", "0.1").end(80, "UNCERTAIN", "held", "has not started")
    box.start("B", "withdraw", "--token", token).end(0, "NOT-STARTED", "free", "the command did not run")
    box.calls("A", preflight(box), create(box, token))
    box.calls("B", look(cid), remove(cid), look(cid))
    next_run(box)
    return box


@case
def worker_outlives_its_launcher():
    box = Box("worker")
    job = subprocess.Popen(["sleep", "60"], env={"PATH": "/usr/bin:/bin", "BOXA_JOB_ID": "job-1"}, start_new_session=True)
    client, token, cid = running(box)
    pid = box.data()["containers"][cid]["pid"]
    os.killpg(client.process.pid, signal.SIGKILL)
    client.process.wait()
    assert admit.procs.is_running(pid), "the worker is alive without its launcher"
    box.start("B", "run").end(75, "BUSY", "unchanged", token)
    box.start("B", "recheck", "--wait", "0.2").end(82, "RUNNING", "held", cid)
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(82, "RUNNING", "held")
    assert box.slot()["phase"] == "running" and admit.procs.is_running(pid)
    box.finish(cid)
    box.start("C", "run").end(75, "BUSY", "unchanged")  # ended, but nobody has proven it yet
    box.start("D", "recheck").end(0, "FINISHED", "free", "command-exit=0", "work output")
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
    client, token, cid = running(box, args=("--poll", "20"))
    box.followed("A", cid)
    client.process.send_signal(signal.SIGTERM)
    client.end(143, "INTERRUPTED", "held", f"token={token}")
    assert box.slot()["phase"] == "running" and box.data()["containers"][cid]["state"] == "running"
    box.finish(cid)
    box.start("B", "recheck").end(0, "FINISHED", "free")
    box.calls("B", finish(cid))
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    return box


@case
def follow_time_ends_before_the_work():
    box = Box("follow")
    box.hold()
    first = box.start("A", "run", "--follow", "0.2").end(82, "RUNNING", "held", "recheck --wait 500")
    cid = box.slot()["id"]
    box.calls("A", preflight(box), create(box, token_of(first)), start(cid), look(cid))
    box.finish(cid)
    box.start("B", "recheck").end(0, "FINISHED", "free")
    box.calls("B", finish(cid))
    return box


# -------------------------------------------------------------- lost replies


@case
def lost_create_reply_found_in_time():
    box = Box("create-eof")
    box.plan(create={"reply": "eof"})
    client = box.start("A", "run").end(0, "FINISHED", "free", "LOST-REPLY", "RECOVERED")
    token, cid = token_of(client), box.data()["started"][0]
    box.calls("A", preflight(box), create(box, token), search(token), start(cid), finish(cid))
    return box


@case
def unresolved_create_holds_the_slot():
    box = Box("create-late")
    box.plan(create={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run", timeout=1.5).end(
        80, "UNCERTAIN", "held", "no answer to `docker container create`", "withdraw --token")  # fmt: skip
    token = token_of(client)
    assert box.slot()["phase"] == "creating"
    box.plan()
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "a late one is possible")
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(80, "UNCERTAIN", "held", "a late one is possible")
    box.start("C", "run").end(75, "BUSY", "unchanged", "phase withdrawn")
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "a late one is possible")
    assert box.engine.land("create") is None  # the late effect
    box.start("C", "run").end(75, "BUSY", "unchanged", token)
    (cid, late), = box.own().items()
    assert late["state"] == "created" and late["starts"] == 0
    box.start("D", "recheck").end(0, "NOT-STARTED", "free", "the command did not run")
    box.calls("A", preflight(box), create(box, token), search(token))
    box.calls("B", search(token))
    box.calls("C")
    box.calls("D", search(token), remove(cid), look(cid))
    assert box.data()["started"] == [] and box.own() == {}
    next_run(box)
    return box


@case
def lost_start_reply_with_a_late_effect():
    box = Box("start-late")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run", timeout=1.5).end(
        80, "UNCERTAIN", "held", "LOST-REPLY", "not sent again", "may still come")  # fmt: skip
    token, cid = token_of(client), box.slot()["id"]
    assert box.slot()["phase"] == "starting"
    box.plan()
    box.start("B", "run").end(75, "BUSY", "unchanged")
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "may still come")
    box.engine.land("start")
    box.start("B", "recheck", "--wait", "0.2").end(82, "RUNNING", "held")
    box.finish(cid)
    box.start("C", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    box.calls("B", look(cid))
    box.calls("C", finish(cid))
    next_run(box)
    return box


@case
def lost_start_reply_but_it_started():
    box = Box("start-eof")
    box.plan(start={"reply": "eof"})
    client = box.start("A", "run").end(0, "FINISHED", "free", "LOST-REPLY", "command-exit=0")
    cid = box.data()["started"][0]
    assert box.data()["started"] == [cid]
    box.calls("A", whole(box, token_of(client), cid))
    return box


@case
def withdrawal_beats_a_late_start():
    box = Box("start-withdrawn")
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "UNCERTAIN", "held", "may still come")
    token, cid = token_of(client), box.slot()["id"]
    box.plan()
    # It did not run here, but the removal alone cannot tell this from the next case.
    box.start("B", "withdraw", "--token", token).end(86, "RESULT-UNKNOWN", "free", "command-exit=unknown")
    box.calls("B", look(cid), remove(cid), look(cid))
    second, _, other = running(box, "C")
    assert box.engine.land("start") == f"No such container: {cid}"
    assert box.data()["started"] == [other]
    box.finish(other)
    second.end(0, "FINISHED", "free")
    box.checked += ["A", "C"]
    return box


@case
def start_that_ran_and_ended_before_the_removal():
    box = Box("start-ran")
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "UNCERTAIN", "held")
    token, cid = token_of(client), box.slot()["id"]
    box.plan(rm={"first": "start", "until": "exited"})
    done = box.start("B", "withdraw", "--token", token).end(
        86, "RESULT-UNKNOWN", "free", "The command may have run", "command-exit=unknown")  # fmt: skip
    assert box.data()["started"] == [cid], "it did run"
    assert "NOT-STARTED" not in done.text and "did not run" not in done.text, done.text
    box.calls("B", look(cid), remove(cid), look(cid))
    box.checked.append("A")
    next_run(box)
    return box


@case
def late_start_beats_the_withdrawal():
    box = Box("start-wins")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "UNCERTAIN", "held")
    token, cid = token_of(client), box.slot()["id"]
    box.plan(rm={"first": "start"})  # lands between the look and the removal
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(82, "RUNNING", "held", cid)
    box.calls("B", look(cid), remove(cid), look(cid))
    slot = box.slot()
    assert slot["phase"] == "running" and "stop the container" in slot["removal"]["refused"]
    box.start("C", "run").end(75, "BUSY", "unchanged")
    box.plan()
    box.finish(cid)
    box.start("D", "recheck").end(0, "FINISHED", "free")
    box.calls("D", finish(cid))
    box.checked += ["A", "C"]
    next_run(box)
    return box


# ------------------------------------------------------------------- removal


@case
def cleanup_in_progress():
    box = Box("cleanup")
    box.plan(rm={"effect": "pending", "reply": "silent"})
    client = box.start("A", "run", "--follow", "0.2", timeout=1.5).end(
        80, "UNCERTAIN", "held", "is in progress", "command-exit=0")  # fmt: skip
    slot = box.slot()
    assert slot["phase"] == "cleaning" and slot["exitCode"] == 0 and slot["removal"]["refused"] is None
    cid = slot["id"]
    box.start("B", "run").end(75, "BUSY", "unchanged", "phase cleaning")
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "is in progress")
    box.engine.land("rm")
    box.start("C", "recheck").end(0, "FINISHED", "free", "command-exit=0", "its Inner container is gone")
    box.calls("A", whole(box, token_of(client), cid))
    box.calls("B", look(cid))
    box.calls("C", look(cid))
    next_run(box)
    return box


def removals(box):
    return [args for args in box.log() if args[:2] == ["container", "rm"]]


@case
def lost_removal_is_never_sent_again():
    box = Box("rm-lost")
    box.plan(rm={"effect": "none", "reply": "silent"})
    client = box.start("A", "run", "--follow", "4", timeout=1.5).end(
        80, "UNCERTAIN", "held", "was requested at 20", "is not confirmed", "It is not sent again",
        "docker container ls -a --no-trunc --filter id=", "command-exit=0")  # fmt: skip
    cid = box.slot()["id"]
    box.calls("A", whole(box, token_of(client), cid))
    box.plan()  # the engine would answer now, still nobody asks again
    both = [box.start(name, "recheck", "--wait", "0.5") for name in "BC"]
    for name, other in zip("BC", both):
        other.end(80, "UNCERTAIN", "held", "was requested at 20", "no reply is on record")
        box.calls(name, look(cid))
    box.start("B", "status").end(75, "BUSY", "held", "a removal was requested at", "it is not confirmed")
    assert removals(box) == remove(cid)
    with box.engine.state() as data:  # a person looked and removed it
        del data["containers"][cid]
    box.start("D", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("D", look(cid))
    next_run(box)
    return box


@case
def concurrent_clients_send_one_removal():
    box = Box("rm-two")
    client, token, cid = running(box)
    client.kill()
    box.finish(cid)
    box.plan(rm={"effect": "none", "reply": "gate"})
    first = box.start("B", "recheck", "--wait", "0.2", timeout=30)
    until("the removal is sent", lambda: removals(box))
    box.start("C", "recheck", "--wait", "0.3").end(80, "UNCERTAIN", "held", "is not confirmed")
    box.start("C", "withdraw", "--wait", "0.3", "--token", token).end(80, "UNCERTAIN", "held", "is not confirmed")
    write(box.engine.path("gate-rm"), "")
    first.end(80, "UNCERTAIN", "held", "the engine accepted it", "now shows exited")
    assert removals(box) == remove(cid)
    box.calls("C", look(cid))
    box.checked += ["A", "B"]
    return box


REFUSED = {"reply": "refuse", "text": "driver failed to remove root filesystem"}
LATER = "This client may not ask again. A later `admit.py recheck` may, and it finishes the cleanup"


@case
def refused_removal_ends_the_look_at_once():
    # Nobody waits here: the default --follow is 500 s, and --wait is 300 s. The raw
    # calls are counted, so one more look of the same kind would be seen.
    box = Box("rm-refused")
    box.plan(rm=REFUSED)
    client = box.start("A", "run").end(
        80, "UNCERTAIN", "held", "the engine refused it: Error response from daemon: driver failed", LATER,
        "HINT look again: admit.py recheck", "command-exit=0")  # fmt: skip
    cid = box.slot()["id"]
    box.calls("A", whole(box, token_of(client), cid))
    log = box.log("A")
    assert log[log.index(*remove(cid)) :] == [*remove(cid), *look(cid)], "one look after the refusal"
    box.start("B", "recheck", "--wait", "300").end(80, "UNCERTAIN", "held", LATER, "command-exit=0")
    assert box.log("B") == [*look(cid), *remove(cid), *look(cid)], box.log("B")
    box.calls("B", look(cid), remove(cid), look(cid))
    assert box.slot()["removal"]["number"] == 2 and len(removals(box)) == 2
    box.plan()
    box.start("C", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("C", look(cid), remove(cid), look(cid))
    next_run(box)
    return box


@case
def refused_removal_of_a_run_that_never_started():
    # Withdrawn from `created`, and from `creating` with an ID that was found late.
    for origin in ("created", "creating"):
        box = Box(f"rm-refused-{origin}")
        if origin == "created":
            client, token, cid = created(box)
            client.kill()
            search_or_look = look(cid)
        else:
            box.plan(create={"effect": "pending", "reply": "eof"})
            token = token_of(box.start("A", "run").end(80, "UNCERTAIN", "held", "a late one is possible"))
            box.engine.land("create")
            (cid,) = box.own()
            search_or_look = search(token)
        box.plan(rm=REFUSED)
        box.start("B", "withdraw", "--wait", "300", "--token", token).end(80, "UNCERTAIN", "held", LATER)
        assert box.log("B") == [*search_or_look, *remove(cid), *look(cid)], box.log("B")
        slot = box.slot()
        assert (slot["phase"], slot["fencedFrom"], slot["id"]) == ("withdrawn", origin, cid), slot
        assert slot["removal"]["number"] == 1 and "driver failed" in slot["removal"]["refused"]
        box.plan()
        box.start("C", "recheck").end(0, "NOT-STARTED", "free", "the command did not run")
        box.calls("C", look(cid), remove(cid), look(cid))
        assert box.data()["started"] == [] and box.own() == {}
        box.close()


@case
def refusal_ends_the_look_of_every_watcher():
    box = Box("rm-refused-two")
    client, token, cid = running(box)
    client.kill()
    box.finish(cid)
    box.plan(rm={"effect": "none", "reply": "gate", "text": REFUSED["text"]})
    sender = box.start("B", "recheck", "--wait", "300", timeout=30)
    until("the removal is sent", lambda: removals(box))
    watcher = box.start("C", "recheck", "--wait", "300")
    until("C watches", lambda: box.log("C").count(INFO) >= 3)
    assert watcher.process.poll() is None, "a removal without an answer is watched"
    write(box.engine.path("gate-rm"), "")
    until("the refusal is on record", lambda: box.slot()["removal"]["refused"])
    before = box.log("C").count(INFO)
    for name, other in (("B", sender), ("C", watcher)):
        other.end(80, "UNCERTAIN", "held", LATER, "command-exit=0")
    assert box.log("C").count(INFO) <= before + 2, "at most the look in flight and one more"
    box.calls("B", collect(cid), remove(cid), look(cid))
    box.calls("C", look(cid))
    assert box.slot()["removal"]["number"] == 1 and removals(box) == remove(cid)
    box.plan()
    box.start("D", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("D", look(cid), remove(cid), look(cid))
    box.checked.append("A")
    return box


@case
def refused_removal_keeps_following_a_late_start():
    box = Box("rm-refused-late")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "UNCERTAIN", "held", "may still come")
    token, cid = token_of(client), box.slot()["id"]
    box.plan(rm={"first": "start"})  # lands between the look and the removal
    follower = box.start("B", "withdraw", "--wait", "300", "--token", token)
    box.phase("running")
    until("B looks on", lambda: box.log("B").count(INFO) >= 4)
    assert follower.process.poll() is None and "stop the container" in box.slot()["removal"]["refused"]
    box.start("C", "recheck", "--wait", "0").end(82, "RUNNING", "held", cid)
    box.finish(cid)
    follower.end(80, "UNCERTAIN", "held", LATER, "work output", "command-exit=0")
    box.calls("B", look(cid), remove(cid), collect(cid))
    log = box.log("B")
    assert log[-2:] == look(cid) and log[-3][1] == "logs", "one look after the output"
    box.calls("C", look(cid))
    assert box.slot()["phase"] == "cleaning" and removals(box) == remove(cid)
    box.plan()
    box.start("D", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("D", look(cid), remove(cid), look(cid))
    box.checked.append("A")
    next_run(box)
    return box


@case
def refused_create_beside_a_container_another_client_saw():
    # The engine showed the container and then refused the request. The refusal is no
    # proof here, so the record keeps the ID and only the engine frees the slot.
    box = Box("create-refused-late")
    box.plan(create={"effect": "pending", "reply": "gate", "text": "network setup failed"})
    client = box.start("A", "run", timeout=30)
    token = box.phase("creating")["token"]
    until("the request is accepted", lambda: box.data()["pending"])
    box.engine.land("create")
    (cid,) = box.own()
    box.plan(rm={"effect": "none", "reply": "eof"})
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(80, "UNCERTAIN", "held", "is not confirmed")
    write(box.engine.path("gate-create"), "")
    client.end(80, "UNCERTAIN", "held", "network setup failed", "no reply is on record")
    assert box.slot()["id"] == cid and "refused" not in box.slot()
    with box.engine.state() as data:
        del data["containers"][cid]
    box.start("C", "recheck").end(0, "NOT-STARTED", "free", "its Inner container is gone")
    box.calls("A", preflight(box), create(box, token), listing(box), look(cid))
    box.calls("B", search(token), remove(cid), look(cid))
    box.calls("C", look(cid))
    return box


def refused_create(box, landed=True):
    """A run whose `create` gets an error as soon as the test opens `gate-create`."""
    box.plan(create={"effect": "pending", "reply": "gate", "text": "network setup failed"})
    client = box.start("A", "run", timeout=30)
    token = box.phase("creating")["token"]
    until("the request is accepted", lambda: box.data()["pending"])
    if not landed:
        return client, token, None
    assert box.engine.land("create") is None
    (cid, made), = box.own().items()
    assert made["labels"]["boxa.admit.token"] == token and made["state"] == "created"
    return client, token, cid


def refused_without_a_listing(box, landed=True):
    """The same, and the engine is down for every look of the launcher after it."""
    client, token, cid = refused_create(box, landed)
    box.plan(ls={"reply": "down"})
    write(box.engine.path("gate-create"), "")
    client.end(80, "UNCERTAIN", "held", "network setup failed", "another container of this Project is possible",
               "Cannot connect", f"--filter label=boxa.admit.token={token}")  # fmt: skip
    box.calls("A", preflight(box), create(box, token), listing(box), search(token)[:1])
    slot = box.slot()
    assert (slot["phase"], slot["fencedFrom"], slot["refused"]) == ("withdrawn", "creating", "create"), slot
    assert slot["token"] == token and "id" not in slot
    return token, cid, slot


@case
def refused_create_removes_its_own_container():
    # The error says nothing about the container that the engine made all the same.
    for watched in (False, True):
        box = Box(f"create-refused-own-{watched}")
        client, token, cid = refused_create(box)
        if watched:
            before = box.slot()
            box.start("B", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", f"{cid} exists and has not started")
            box.calls("B", search(token))
            assert box.slot() == before and "id" not in before
        box.plan(rm={"effect": "pending", "reply": "gate"})
        write(box.engine.path("gate-create"), "")
        until("the removal is sent", lambda: any(request["verb"] == "rm" for request in box.data()["pending"]))
        slot = box.slot()
        assert client.process.poll() is None and slot["phase"] == "withdrawn", "held until the removal is confirmed"
        assert slot["id"] == cid and slot["removal"]["number"] == 1 and "refused" not in slot, slot
        assert box.engine.land("rm") is None
        write(box.engine.path("gate-rm"), "")
        client.end(83, "NOT-STARTED", "free", "network setup failed", "its Inner container is gone")
        assert client.last.endswith(f" container={cid}")
        box.calls("A", preflight(box), create(box, token), listing(box), search(token), remove(cid), look(cid))
        assert box.data()["started"] == [] and box.own() == {}
        next_run(box)
        box.close()


@case
def refused_create_is_cleaned_up_by_a_later_recheck():
    for lost in (False, True):
        box = Box(f"create-refused-down-{lost}")
        token, cid, _ = refused_without_a_listing(box)
        box.start("D", "run").end(75, "BUSY", "unchanged", token, "phase withdrawn")
        box.calls("D")
        box.plan(**({"rm": {"effect": "none", "reply": "eof"}} if lost else {}))
        recheck = box.start("B", "recheck", "--wait", "0.2")
        if lost:
            recheck.end(80, "UNCERTAIN", "held", "is not confirmed", "It is not sent again")
            slot = box.slot()
            assert slot["id"] == cid and slot["removal"]["number"] == 1 and "refused" not in slot, slot
            box.plan()  # the engine would answer now, still nobody asks again
            box.start("C", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "no reply is on record")
            box.calls("C", look(cid))
            box.start("D", "run").end(75, "BUSY", "unchanged", token)
            assert removals(box) == remove(cid)
            with box.engine.state() as data:  # a person looked and removed it
                del data["containers"][cid]
            box.start("E", "recheck").end(0, "NOT-STARTED", "free", "its Inner container is gone")
            box.calls("E", look(cid))
        else:
            recheck.end(0, "NOT-STARTED", "free", "its Inner container is gone")
        box.calls("B", search(token), remove(cid), look(cid))
        assert box.data()["started"] == [] and box.own() == {}
        next_run(box)
        box.close()


@case
def refused_create_without_proof_keeps_the_record():
    box = Box("create-refused-unproven")
    token, cid, slot = refused_without_a_listing(box)
    box.plan()
    box.state(cid, "weird")
    box.start("B", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", "'weird', which is not supported")
    box.state(cid, "created")
    box.label(cid, "generation", "run-0")
    box.start("B", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", "generation label is 'run-0'")
    box.label(cid, "generation", "run-1")
    box.change(id="engine-2")
    box.start("B", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", "engine is 'engine-2'")
    box.change(id="engine-1")
    assert box.slot() == slot and removals(box) == []
    box.calls("B", search(token))
    box.state(cid, "exited")  # somebody else started it by hand
    box.start("C", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("C", search(token), collect(cid)[2:], remove(cid), look(cid))
    next_run(box)
    return box


@case
def refused_create_without_a_container_needs_one_verified_look():
    box = Box("create-refused-none")
    token, _, slot = refused_without_a_listing(box, landed=False)
    box.change(pending=[], id="engine-2")
    box.plan()
    box.start("B", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", "engine is 'engine-2'")
    assert box.slot() == slot, "an empty listing of another engine is no proof"
    box.calls("B", search(token))
    box.change(id="engine-1")
    box.start("C", "recheck").end(0, "NOT-STARTED", "free", "shows no container of this run")
    assert box.log("C") == search(token), "one look is enough"
    box.calls("C", search(token))
    next_run(box)
    return box


@case
def an_old_empty_look_does_not_free_a_container_seen_since():
    box = Box("create-refused-old-look")
    token, _, _ = refused_without_a_listing(box, landed=False)
    box.plan(**{"B:ls": {"reply": "gate"}, "rm": {"effect": "none", "reply": "eof"}})
    # The fake replaces its file at the end of each call, so a new one means: listed.
    listed = os.stat(box.engine.path("engine.json")).st_ino
    old = box.start("B", "recheck", "--wait", "0", timeout=30)
    until("B has an empty listing", lambda: os.stat(box.engine.path("engine.json")).st_ino != listed)
    box.engine.land("create")
    (cid,) = box.own()
    box.start("C", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", "is not confirmed")
    slot = box.slot()
    assert slot["id"] == cid
    write(box.engine.path("gate-ls"), "")
    old.end(80, "UNCERTAIN", "held", "an empty look is too old")
    assert box.slot() == slot and cid in box.own()
    box.calls("B", search(token))
    box.calls("C", search(token), remove(cid), look(cid))
    return box


@case
def refused_requests_give_the_slot_back():
    box = Box("refused")
    box.plan(create={"reply": "refuse", "text": "No such image: img:1"})
    client = box.start("A", "run").end(83, "NOT-STARTED", "free", "No such image", "shows no container of this run")
    token = token_of(client)
    box.calls("A", preflight(box), create(box, token), listing(box), search(token))
    assert box.log("A")[-3:] == [*listing(box), *search(token)], "one look is enough"
    assert box.slot() == {"version": 1, "phase": "free"}
    box.plan(start={"reply": "refuse", "text": "exec: \"make\": not found"})
    client = box.start("B", "run").end(83, "NOT-STARTED", "free", "not found", "did not run")
    cid = f"{1:064x}".replace("0", "c", 8)  # the first container the fake made
    box.calls("B", preflight(box), create(box, token_of(client)), start(cid), look(cid), remove(cid), look(cid))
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
    box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(80, "UNCERTAIN", "held", "a late one is possible")
    box.start("C", "run").end(75, "BUSY", "unchanged", "phase withdrawn")
    box.engine.land("create")
    (cid,) = box.own()
    write(box.engine.path("gate-create"), "")
    old.end(83, "NOT-STARTED", "free", "no start was requested", "did not run")
    box.calls("A", preflight(box), create(box, token), search(token), remove(cid), look(cid))
    box.calls("B", search(token))
    box.calls("C")
    assert box.data()["started"] == []
    next_run(box)
    return box


@case
def old_holder_before_its_start():
    box = Box("old-start")
    old, token, old_id = created(box)
    box.start("B", "withdraw", "--token", token).end(0, "NOT-STARTED", "free")
    new, _, cid = running(box, "C")
    before = box.slot()
    box.feed("gauge", last=True)
    old.end(83, "NOT-STARTED", "unknown", "no start was requested", "Nothing was released")
    assert box.slot() == before
    box.calls("A", preflight(box), create(box, token), look(old_id))
    box.finish(cid)
    new.end(0, "FINISHED", "free")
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
    box.start("B", "recheck").end(0, "FINISHED", "free", "its Inner container is gone")
    new, _, cid = running(box, "C")
    before = box.slot()
    write(box.engine.path("gate-rm"), "")
    old.end(0, "FINISHED", "unchanged", "command-exit=0")
    assert box.slot() == before, "the late release changed nothing"
    box.calls("A", whole(box, slot["token"], slot["id"]))
    box.calls("B", look(slot["id"]))
    box.finish(cid)
    new.end(0, "FINISHED", "free")
    box.checked.append("C")
    return box


@case
def stale_generation_and_unknown_run_id():
    box = Box("generation")
    client, token, cid = running(box)
    client.kill()
    write(box.file("run-id"), "run-2\n")
    box.start("B", "run").end(75, "BUSY", "unchanged")
    box.start("B", "recheck", "--wait", "0.1").end(82, "RUNNING", "held", "another run of this Box")
    box.finish(cid)
    box.start("B", "recheck").end(0, "FINISHED", "free")
    os.unlink(box.file("run-id"))
    box.start("C", "run").end(84, "STATE", "unchanged", "the Container run id is unknown")
    box.calls("C")
    write(box.file("run-id"), "run-2\n")
    late = box.start("D", "run", cgroup=box.gauge("gauge"))
    box.feed("gauge")
    box.phase("reserved")
    write(box.file("run-id"), "run-3\n")
    box.feed("gauge", last=True)
    late.end(83, "NOT-STARTED", "free", "the Container run id changed")
    box.calls("D", preflight(box))
    box.checked += ["A", "B"]
    return box


# -------------------------------------------------------------- the record


@case
def record_shapes():
    base = {"version": 1, "token": "a" * 32, "generation": "run-1", "launcher": {"pid": 7, "startTime": 1},
            "reservedAt": 1, "demand": 1, "reservePercent": 20}  # fmt: skip
    known = {**base, "engine": "engine-1", "id": "b" * 64}
    removal = {"number": 1, "sentAt": 1, "refused": None}
    good = [
        {**base, "phase": "reserved"}, {**base, "phase": "creating", "engine": "e"}, {**known, "phase": "created"},
        {**known, "phase": "starting"}, {**known, "phase": "running"}, {**known, "phase": "cleaning"},
        {**known, "phase": "cleaning", "exitCode": 0, "removal": removal},
        {**base, "phase": "withdrawn", "fencedFrom": "reserved"},
        {**base, "phase": "withdrawn", "fencedFrom": "creating", "engine": "e", "refused": "create"},
        {**known, "phase": "withdrawn", "fencedFrom": "starting", "refused": "start", "removal": removal},
        {**base, "phase": "withdrawn", "fencedFrom": "creating", "engine": "e"},
        {**known, "phase": "withdrawn", "fencedFrom": "creating"},  # a late ID, then a removal
        {**known, "phase": "withdrawn", "fencedFrom": "creating", "removal": removal},
        {**known, "phase": "withdrawn", "fencedFrom": "created", "removal": {**removal, "refused": "no"}},
        {**known, "phase": "running", "fencedFrom": "starting", "removal": {**removal, "refused": "it runs"}},
    ]  # fmt: skip
    proofs = ["never", "never", "never", "unknown", "ran", "ran", "ran", *["never"] * 7, "ran"]
    assert len(proofs) == len(good)
    for data, proof in zip(good, proofs):
        record = admit.Record.parse(data)
        assert record.data() == data and record.proof == proof, data
    assert admit.Record.parse({**known, "phase": "withdrawn", "fencedFrom": "starting"}).proof == "unknown"
    assert admit.Record.parse({"version": 1, "phase": "free"}) is None
    # A container that appears drops the refusal of its `create`. No other change does.
    refused = admit.Record.parse({**good[8], "engine": "engine-1"})
    bare = admit.Record.parse({**good[10], "engine": "engine-1"})
    late, removing = admit.Record.parse(good[11]), admit.Record.parse(good[12])
    assert refused.with_container("b" * 64) == late and refused.with_container("b" * 64, removal=removal) == removing
    ran = refused.with_container("b" * 64, phase="running")
    assert [new.broken_since(refused) for new in (refused, late, removing, ran)] == [""] * 4
    assert bare.broken_since(refused) == "refused changed" and refused.broken_since(late) == "id changed"
    assert admit.replace(late, engine="engine-2").broken_since(refused) == "engine changed"
    start_refused = admit.Record.parse(good[9])
    assert start_refused.with_container("b" * 64) == start_refused
    assert admit.replace(start_refused, refused=None).broken_since(start_refused) == "refused changed"
    bad = [{**data, key: None} for data in good for key in data]
    bad += [{k: v for k, v in data.items() if k != key} for data in good[:6] for key in data]
    bad += [{**data, "leftovers": []} for data in good]
    bad += [{**good[4], "phase": phase} for phase in ("paused", "free", "", 1, None, [])]
    bad += [{**good[4], "id": "b" * 12}, {**good[4], "token": "A" * 32}, {**good[4], "demand": True}, [], "x", None,
            {**good[0], "id": "b" * 64}, {**good[3], "refused": "start"}, {**good[7], "fencedFrom": "running"},
            {**good[7], "fencedFrom": "created"}, {**good[8], "refused": "start"}, {**good[7], "removal": removal},
            {**good[6], "exitCode": 256}, {**good[6], "removal": {**removal, "number": 0}},
            {**good[4], "launcher": {"pid": 7}}, {**good[4], "version": 2}, {"version": 1}]  # fmt: skip
    # Each field is fine alone, together they contradict each other.
    withdrawn = {**known, "phase": "withdrawn"}
    bad += [{**good[7], key: value} for key, value in (
        ("engine", "e"), ("id", "b" * 64), ("refused", "create"), ("refused", "start"), ("exitCode", 0))]  # fmt: skip
    bad += [{**withdrawn, "fencedFrom": "reserved"}, {**withdrawn, "fencedFrom": "reserved", "removal": removal},
            {**withdrawn, "fencedFrom": "creating", "refused": "create"},
            {**withdrawn, "fencedFrom": "creating", "refused": "create", "removal": removal},
            {**good[8], "removal": removal}, {**good[8], "exitCode": 0}, {**good[10], "removal": removal},
            {**withdrawn, "fencedFrom": "creating", "exitCode": 0}, {**good[4], "removal": removal}]  # fmt: skip
    bad += [{**known, "phase": phase, **fence} for phase in ("running", "cleaning") for fence in (
        {"fencedFrom": "reserved"}, {"fencedFrom": "creating", "refused": "create"})]  # fmt: skip
    for data in bad:
        try:
            admit.Record.parse(data)
        except ValueError:
            continue
        raise AssertionError(f"accepted {data}")


@case
def unusable_record_is_answered_without_the_engine():
    box = Box("record")
    client, token, cid = running(box)
    client.kill()
    good = box.slot()
    damaged = {
        "syntax": "{",
        "no token": json.dumps({key: value for key, value in good.items() if key != "token"}),
        "unknown phase": json.dumps({**good, "phase": "pausing"}),
        "short ID": json.dumps({**good, "id": cid[:12]}),
    }
    for text in damaged.values():
        write(box.slot_path, text)
        for verb, args in (("run", ()), ("recheck", ("--wait", "0")), ("withdraw", ("--token", token)), ("status", ())):
            box.start("B", verb, *args).end(84, "STATE", "held", "counts as held")
        assert read(box.slot_path) == text
    box.calls("B")
    write(box.slot_path, json.dumps(good))
    box.finish(cid)
    box.start("E", "recheck").end(0, "FINISHED", "free")
    box.calls("E", finish(cid))
    box.checked.append("A")
    return box


@case
def contradicting_record_frees_nothing():
    box = Box("contradiction")
    client, token, cid = running(box)
    client.kill()
    good = box.slot()
    for change in ({"fencedFrom": "reserved"}, {"fencedFrom": "creating", "refused": "create"}):
        text = json.dumps({**good, "phase": "withdrawn", **change})
        write(box.slot_path, text)
        for verb, args in (("recheck", ("--wait", "0")), ("withdraw", ("--token", token)), ("status", ()), ("run", ())):
            done = box.start("B", verb, *args).end(84, "STATE", "held", "contradicting fields")
            assert "NOT-STARTED" not in done.text, done.text
        assert read(box.slot_path) == text
        assert box.data()["containers"][cid]["state"] == "running"
    box.calls("B")
    write(box.slot_path, json.dumps(good))
    box.finish(cid)
    box.start("E", "recheck").end(0, "FINISHED", "free")
    box.calls("E", finish(cid))
    box.checked.append("A")
    return box


@case
def impossible_change_of_the_record_ends_the_look():
    box = Box("transition")
    client, token, cid = running(box)
    client.kill()
    good = box.slot()
    changes = (({"phase": "created"}, "phase created came after running"), ({"engine": "engine-2"}, "engine changed"))
    for name, (change, text) in zip("BC", changes):
        watcher = box.start(name, "recheck", "--wait", "30")
        box.followed(name, cid)
        began = time.monotonic()
        write(box.slot_path, json.dumps({**good, **change}))
        watcher.end(80, "UNCERTAIN", "held", "the rules do not allow", text)
        assert time.monotonic() - began < 10
        box.calls(name, look(cid))
        write(box.slot_path, json.dumps(good))
    box.finish(cid)
    box.start("E", "recheck").end(0, "FINISHED", "free")
    box.checked += ["A", "E"]
    return box


@case
def lost_record_is_not_an_end():
    box = Box("record-lost")
    client, token, cid = running(box)
    box.followed("A", cid)
    good = box.slot()
    os.unlink(box.slot_path)
    done = client.end(80, "UNCERTAIN", "unknown", "proves nothing about its command")
    assert "FINISHED" not in done.text and not os.path.exists(box.slot_path)
    assert box.data()["containers"][cid]["state"] == "running"
    box.start("B", "run").end(75, "BUSY", "unknown", f"{cid} of this Project is running without a record")
    box.start("D", "recheck").end(80, "UNCERTAIN", "unknown", "It was not touched")
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    box.calls("B", preflight(box))
    box.calls("D", listing(box))
    # The same for a watcher whose record is replaced by a newer reservation.
    write(box.slot_path, json.dumps(good))
    watcher = box.start("E", "recheck", "--wait", "30")
    box.followed("E", cid)
    kept = {key: value for key, value in good.items() if key not in ("engine", "id")}
    newer = json.dumps({**kept, "phase": "reserved", "token": "f" * 32})
    write(box.slot_path, newer)
    assert "FINISHED" not in watcher.end(80, "UNCERTAIN", "unknown").text
    assert read(box.slot_path) == newer, "the newer reservation is untouched"
    box.calls("E", look(cid))
    return box


@case
def an_old_look_is_judged_by_the_record_of_now():
    box = Box("old-look")
    client, token, cid = created(box)
    client.kill()
    with box.engine.state() as data:
        gone = data["containers"].pop(cid)
    # B read `created` and gets its answer only after the record moved on to `starting`.
    box.plan(**{"B:ls": {"reply": "gate"}})
    watcher = box.start("B", "recheck", timeout=30)
    until("B asks", lambda: box.log("B"))
    write(box.slot_path, json.dumps({**box.slot(), "phase": "starting"}))
    write(box.engine.path("gate-ls"), "")
    watcher.end(86, "RESULT-UNKNOWN", "free", "may have run")
    box.calls("B", look(cid))
    assert gone["starts"] == 0 and box.slot()["phase"] == "free"
    box.checked.append("A")
    return box


@case
def withdraw_acts_only_on_its_own_token():
    box = Box("foreign-token")
    client, token, cid = created(box)
    client.kill()
    foreign = "f" * 32
    good = read(box.slot_path)
    box.start("B", "withdraw", "--token", foreign).end(87, "NOT-HOLDER", "unchanged", "nothing was changed")
    assert read(box.slot_path) == good
    os.unlink(box.slot_path)  # a free slot beside a container that never started
    for wanted in (foreign, token):
        box.start("B", "withdraw", "--token", wanted).end(87, "NOT-HOLDER", "unchanged", "The slot is free")
    assert not os.path.exists(box.slot_path) and cid in box.own()
    box.calls("B")
    box.start("C", "recheck").end(80, "UNCERTAIN", "unknown", f"{cid} of this Project is created", "It was not touched")
    box.calls("C", listing(box))
    box.checked.append("A")
    return box


@case
def deleted_record_while_a_start_is_pending():
    box = Box("record-start")
    box.hold()
    box.plan(start={"effect": "pending", "reply": "eof"})
    client = box.start("A", "run").end(80, "UNCERTAIN", "held", "may still come")
    token, cid = token_of(client), box.slot()["id"]
    box.plan()
    os.unlink(box.slot_path)
    box.start("B", "run").end(75, "BUSY", "unknown", f"{cid} of this Project is created without a record")
    box.start("C", "recheck").end(80, "UNCERTAIN", "unknown", f"{cid} of this Project is created", "It was not touched")
    box.engine.land("start")
    box.start("B", "run").end(75, "BUSY", "unknown", f"{cid} of this Project is running without a record")
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid))
    box.calls("B", preflight(box))
    box.calls("C", listing(box))
    assert box.data()["started"] == [cid]
    return box


# ------------------------------------------------------- identity of the target


@case
def changed_target_is_not_started():
    for part in ("generation", "token", "engine"):
        box = Box(f"target-{part}")
        client, token, cid = created(box)
        if part == "engine":
            box.change(id="engine-2")
        else:
            box.label(cid, part, "run-9")
        box.feed("gauge", last=True)
        wrong = "the engine is 'engine-2'" if part == "engine" else f"the {part} label is 'run-9'"
        wrong = wrong.removeprefix("the ")
        client.end(80, "UNCERTAIN", "held", "FITS before-start", "no start was requested", wrong)
        assert box.slot()["phase"] == "created"
        box.start("B", "withdraw", "--wait", "0.2", "--token", token).end(80, "UNCERTAIN", "held", wrong)
        box.calls("A", preflight(box), create(box, token), look(cid))
        box.calls("B", look(cid))
        assert box.data()["started"] == [] and list(box.own()) == [cid]
        assert box.close() == set()


@case
def changed_target_is_not_cleaned_up():
    box = Box("target-ended")
    client, token, cid = running(box)
    client.kill()
    box.finish(cid)
    box.change(id="engine-2")
    box.label(cid, "generation", "run-9")
    box.start("B", "recheck", "--wait", "0.2").end(
        80, "UNCERTAIN", "held", "engine is 'engine-2', the record says 'engine-1'",
        "generation label is 'run-9', the record says 'run-1'")  # fmt: skip
    box.change(id="engine-1")  # only the label is wrong now
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "generation label is 'run-9'")
    box.calls("B", look(cid))
    assert cid in box.own() and box.slot()["phase"] == "running"
    box.label(cid, "generation", "run-1")
    box.start("C", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("C", finish(cid))
    box.checked.append("A")
    return box


@case
def absence_from_another_engine_is_no_proof():
    box = Box("engine")
    client, _, cid = running(box)
    client.kill()
    everything = box.data()["containers"]
    box.change(id="engine-2", containers={SERVICE: everything[SERVICE]})
    box.start("B", "recheck", "--wait", "0.2").end(80, "UNCERTAIN", "held", "engine is 'engine-2'")
    assert box.slot()["phase"] == "running"
    box.calls("B", look(cid))
    box.change(id="engine-1", containers=everything)
    box.finish(cid)
    box.start("C", "recheck").end(0, "FINISHED", "free")
    box.calls("C", finish(cid))
    box.checked.append("A")
    return box


# ------------------------------------------------------ the state in a row of `ls`


@case
def unsupported_state_is_not_a_running_one():
    box = Box("state-created")
    client, token, cid = created(box)
    client.kill()
    good = box.slot()
    box.state(cid, "no-state")
    done = box.start("B", "recheck", "--wait", "0").end(
        80, "UNCERTAIN", "held", f"the engine shows {cid} in the state 'no-state', which is not supported")  # fmt: skip
    assert "RUNNING" not in done.text and box.slot() == good, done.text
    box.calls("B", look(cid))
    box.state(cid, "created")
    box.start("C", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", "exists and has not started")
    assert box.slot() == good and box.data()["started"] == []
    box.start("C", "withdraw", "--token", token).end(0, "NOT-STARTED", "free")
    box.calls("C", look(cid), remove(cid), look(cid))
    box.checked.append("A")
    next_run(box)
    return box


@case
def state_words_are_not_outcomes_of_the_look():
    box = Box("state-running")
    client, token, cid = running(box)
    client.kill()
    good = box.slot()
    for word in ("absent", "unknown", "mismatch", "present", "Exited", ""):
        box.state(cid, word)
        done = box.start("B", "recheck", "--wait", "0").end(80, "UNCERTAIN", "held", f"in the state {word!r}")
        assert "FINISHED" not in done.text and box.slot() == good, done.text
    box.calls("B", look(cid))
    box.state(cid, "running")
    box.start("C", "recheck", "--wait", "0").end(82, "RUNNING", "held", cid)
    box.calls("C", look(cid))
    box.finish(cid)
    # The same word right after a removal that did nothing.
    box.plan(rm={"effect": "none", "reply": "gate"})
    remover = box.start("D", "recheck", "--wait", "0", timeout=30)
    until("the removal is sent", lambda: removals(box))
    box.state(cid, "absent")
    write(box.engine.path("gate-rm"), "")
    remover.end(80, "UNCERTAIN", "held", "No usable look came after it", "in the state 'absent'")
    box.calls("D", finish(cid))
    assert box.slot()["phase"] == "cleaning" and removals(box) == remove(cid)
    with box.engine.state() as data:  # now it is really gone
        del data["containers"][cid]
    box.start("E", "recheck").end(0, "FINISHED", "free", "command-exit=0")
    box.calls("E", look(cid))
    box.checked.append("A")
    return box


@case
def unsupported_state_holds_the_launcher_back():
    # After a lost reply to `create`, and right before the start.
    box = Box("state-create")
    box.plan(create={"reply": "silent"})
    client = box.start("A", "run", timeout=1.5, settle=30)
    cid = next(iter(until("the container exists", box.own)))
    box.state(cid, "absent")
    token = box.phase("creating")["token"]
    until("A looks for it", lambda: box.log("A").count(INFO) >= 3)
    assert box.slot()["phase"] == "creating" and client.process.poll() is None
    box.state(cid, "created")
    client.end(0, "FINISHED", "free", "LOST-REPLY", "RECOVERED")
    box.calls("A", preflight(box), create(box, token), search(token), start(cid), finish(cid))
    box.plan()
    client, token, cid = created(box, "B", settle=30)
    box.state(cid, "no-state")
    box.feed("gauge", last=True)
    client.says("in the state 'no-state', which is not supported. The reading is dropped")
    assert box.slot()["phase"] == "created" and cid not in box.data()["started"]
    box.state(cid, "created")
    client.end(0, "FINISHED", "free", "ADMITTED", "command-exit=0")
    box.calls("B", whole(box, token, cid))
    return box


# ------------------------------------------------------- changed limit, engine


@case
def limit_drops_while_waiting():
    box = Box("limit-wait")
    first, _, cid = running(box)
    waiter = box.start("B", "run", "--wait", "3")
    waiter.says("WAITING BUSY")
    write(box.file("cgroup/memory.max"), f"{3 * G}\n")
    box.finish(cid)
    first.end(0, "FINISHED", "free")
    waiter.end(76, "NO-CAPACITY", "unchanged", f"NO-CAPACITY before-reserve: limit={3 * G}")
    box.calls("B")
    box.checked.append("A")
    return box


@case
def limit_drops_while_the_first_listing_waits():
    box = Box("limit-listing")
    box.plan(ls={"reply": "gate"})
    client = box.start("A", "run", timeout=30)
    until("the first listing", lambda: box.log("A") == preflight(box))
    assert box.slot()["phase"] == "reserved" and "FITS before-setup" in read(client.file + ".err")
    write(box.file("cgroup/memory.max"), f"{2 * G}\n")  # effective 1 GiB, demand 2 GiB
    time.sleep(admit.FRESH + 0.1)  # not a guess, the answer has to come after the age of a reading
    write(box.engine.path("gate-ls"), "")
    client.end(76, "NO-CAPACITY", "free", f"NO-CAPACITY before-create: limit={2 * G}", "did not run")
    box.calls("A", preflight(box))
    assert box.slot()["phase"] == "free" and box.own() == {}
    box.memory("cgroup", 10 * G, 2 * G, G)
    next_run(box)
    return box


@case
def limit_drops_while_the_step_to_create_waits():
    box = Box("limit-create-lock")
    box.plan(ls={"reply": "gate"})
    client = box.start("A", "run", timeout=30, settle=30)
    until("the first listing", lambda: box.log("A") == preflight(box))
    with box.locked():
        write(box.engine.path("gate-ls"), "")
        client.says("WAITING the record is in use")
        assert "FITS before-create" in read(client.file + ".err")
        write(box.file("cgroup/memory.max"), f"{2 * G}\n")
    client.end(76, "NO-CAPACITY", "free", f"NO-CAPACITY before-create: limit={2 * G}", "did not run")
    box.calls("A", preflight(box))
    assert box.slot()["phase"] == "free" and box.own() == {}
    box.memory("cgroup", 10 * G, 2 * G, G)
    next_run(box)
    return box


@case
def budget_ends_before_the_create():
    box = Box("create-budget")
    client = box.start("A", "run", cgroup=box.gauge("gauge"), settle=0.3)
    box.feed("gauge")
    box.phase("reserved")
    box.feed("gauge")
    until("the listing", lambda: box.log("A") == preflight(box))
    reading = box.blocked("gauge")
    time.sleep(admit.FRESH + 0.1)  # not a guess, this reading has to take longer than allowed
    box.feed("gauge", last=True, blocked=reading)
    client.end(83, "NOT-STARTED", "free", "nothing was requested in 0.3 s: the reading was too old", "GIVEN-BACK")
    box.calls("A", preflight(box))
    assert box.slot()["phase"] == "free" and box.own() == {}
    return box


@case
def limit_drops_while_the_last_step_waits():
    box = Box("limit-lock")
    client, token, cid = created(box, settle=30)
    with box.locked():
        box.feed("gauge", last=True)
        client.says("WAITING the record is in use")
        assert "FITS before-start" in read(client.file + ".err")
        write(box.file("gauge/memory.max"), f"{2 * G}\n")  # effective 1 GiB, demand 2 GiB
    client.end(76, "NO-CAPACITY", "free", f"NO-CAPACITY before-start: limit={2 * G}", "did not run")
    box.calls("A", preflight(box), create(box, token), look(cid), remove(cid), look(cid))
    assert box.data()["started"] == [] and box.own() == {}
    next_run(box)
    return box


@case
def budget_ends_before_the_start():
    box = Box("start-budget")
    client, token, cid = created(box, settle=0.5)
    with box.locked():
        box.feed("gauge", last=True)
        client.end(80, "UNCERTAIN", "held", "no start was requested in 0.5 s", "in use by another client")
    assert box.slot()["phase"] == "created"
    box.start("B", "withdraw", "--token", token).end(0, "NOT-STARTED", "free")
    box.calls("A", preflight(box), create(box, token), look(cid))
    box.calls("B", look(cid), remove(cid), look(cid))
    assert box.data()["started"] == []
    return box


@case
def limit_changes_during_setup():
    box = Box("limit-setup")
    changes = {
        "drop": (76, "NO-CAPACITY", f"{3 * G}\n"),
        "none": (79, "UNLIMITED", "max\n"),
        "gone": (77, "MEASUREMENT-MISSING", None),
    }
    box.plan(create={"reply": "gate"})
    for name, (code, outcome, limit) in changes.items():
        box.memory(name, 10 * G, 2 * G, G)
        client = box.start(name, "run", cgroup=name, timeout=30)
        slot = box.phase("creating")
        cid = next(iter(until("the container exists", box.own)))
        if limit is None:
            os.unlink(box.file(f"{name}/memory.max"))
        else:
            write(box.file(f"{name}/memory.max"), limit)
        write(box.engine.path("gate-create"), "")
        client.end(code, outcome, "free", f"{outcome} before-start", "GIVEN-BACK", "did not run")
        os.unlink(box.engine.path("gate-create"))
        box.calls(name, preflight(box), create(box, slot["token"]), look(cid), remove(cid), look(cid))
        assert box.slot()["phase"] == "free" and box.own() == {}
    assert box.data()["started"] == []
    return box


@case
def engine_unavailable_or_silent():
    box = Box("engine-down")
    box.plan(info={"reply": "down"})
    box.start("A", "run").end(81, "ENGINE-UNAVAILABLE", "free", "nothing was requested", "Cannot connect")
    box.calls("A", [INFO])
    box.plan(ls={"reply": "silent"})
    began = time.monotonic()
    box.start("B", "run", timeout=1.5).end(
        81, "ENGINE-UNAVAILABLE", "free", "no answer to `docker container ls` in 1.5 s")  # fmt: skip
    box.start("F", "recheck", timeout=1.5).end(81, "ENGINE-UNAVAILABLE", "unknown")
    assert time.monotonic() - began < 12
    box.calls("B", preflight(box))
    box.calls("F", listing(box))
    assert box.slot()["phase"] == "free"
    box.plan(create={"reply": "down"})  # gone between the first queries and `create`
    token = token_of(box.start("C", "run").end(80, "UNCERTAIN", "held", "Cannot connect"))
    box.calls("C", preflight(box), create(box, token), search(token))
    box.plan(ls={"reply": "down"})
    box.start("D", "withdraw", "--wait", "0.3", "--token", token).end(80, "UNCERTAIN", "held", "Cannot connect")
    assert box.slot()["phase"] == "withdrawn", "a silent engine frees nothing"
    box.calls("D", search(token)[:1])
    box.plan()
    box.start("E", "recheck", "--wait", "0.1").end(80, "UNCERTAIN", "held", "a late one is possible")
    box.calls("E", search(token))
    assert box.slot()["phase"] == "withdrawn", "nobody knows whether the engine got the request"
    return box


@case
def engine_goes_silent_while_the_work_runs():
    box = Box("engine-silent")
    client, token, cid = running(box, timeout=1.5)
    box.followed("A", cid)
    box.plan(ls={"reply": "silent"})
    client.end(80, "UNCERTAIN", "held", "no answer to `docker container ls`")
    assert box.slot()["phase"] == "running" and box.data()["containers"][cid]["state"] == "running"
    began = time.monotonic()
    box.start("B", "recheck", "--wait", "0.2", timeout=1.0).end(80, "UNCERTAIN", "held", "no answer")
    assert time.monotonic() - began < 6
    box.calls("A", preflight(box), create(box, token), start(cid), look(cid), look(cid)[:1])
    box.calls("B", look(cid)[:1])
    box.plan()
    box.finish(cid)
    box.start("C", "recheck").end(0, "FINISHED", "free")
    box.calls("C", finish(cid))
    return box


@case
def refused_arguments():
    box = Box("arguments")
    for bind in ("/:/host", "/var/run:/r", "relative:/x", "/no/such/path:/x", "/tmp:/x:rw"):
        box.start("A", "run", "--bind", bind).end(2, "USAGE", "unchanged", "--bind")
    for option, value in (("--image", "--privileged"), ("--demand", "0"), ("--demand", "2.5G"), ("--reserve-percent", "0")):
        box.start("A", "run", f"{option}={value}").end(2, "USAGE", "unchanged", option)
    box.start("A", "run", command=()).end(2, "USAGE", "unchanged", "needs a command")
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
