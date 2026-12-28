#!/usr/bin/env -S python3 -IB
"""Trial of an opt-in admission for one heavy run per Project (issue 08).

    admit.py run --demand 3G --image IMAGE [options] -- COMMAND...
    admit.py status | recheck | withdraw --token TOKEN | measure --demand 3G

The slot of a Project is a small record on disk. It is held by one run, which is
one dedicated disposable Inner container with a random run token. Its name is the
same for every run of the Project, so the engine itself refuses a second one. The
record survives the launcher. Only an answer of the engine about that container, or
a record that proves no container can follow, frees the slot. See RESULTS.md.

The last line on stderr is `admit: RESULT outcome=... slot=...`. Only that line is
the result, every earlier word is progress.

Nothing here stops, kills or force-removes anything. It is a trial: not installed,
no existing command, Job or service uses it.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import pwd
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from typing import Any, Iterator, Optional

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "scripts"))
from jobs import identity, procs  # noqa: E402

# Exit codes of an outcome. A finished run returns the exit code of its command,
# which can be the same number, so the RESULT line decides, not the number.
EXIT_USAGE = 2
EXIT_BUSY = 75
EXIT_NO_CAPACITY = 76
EXIT_MISSING = 77
EXIT_INCONSISTENT = 78
EXIT_UNLIMITED = 79
EXIT_UNCERTAIN = 80
EXIT_ENGINE = 81
EXIT_RUNNING = 82
EXIT_NOT_STARTED = 83
EXIT_STATE = 84
EXIT_CODE_UNKNOWN = 85
EXIT_RESULT_UNKNOWN = 86
EXIT_NOT_HOLDER = 87

CGROUP = "/sys/fs/cgroup"
# Test overrides of the Jobs library. They would lead two callers to two records.
FOREIGN_IDENTITY = (identity.PROJECT_KEY_ENV, identity.RUN_ID_PATH_ENV, "BOXA_MCP_IDENTITY_PATH")
LABEL = "boxa.admit"
QUICK = 0.5  # seconds one state change may retry a contended lock
FRESH = 1.0  # seconds from the start of a reading to the step that relies on it
UNMEASURED = "pressure=not-measured swap=not-measured later-growth=not-known"
FULL_ID = re.compile(r"[0-9a-f]{64}")
TOKEN = re.compile(r"[0-9a-f]{32}")
ROW = "\t".join(
    ["{{.ID}}", "{{.State}}", "{{.Names}}"]
    + [f'{{{{.Label "{LABEL}.{key}"}}}}' for key in ("token", "project", "generation")]
)

# A run only moves forward in this list. `withdrawn` is the fence: no launcher can
# move a withdrawn run on. Later phases say what the engine showed.
BEFORE_START = ("reserved", "creating", "created")
FENCEABLE = (*BEFORE_START, "starting")
PHASES = (*FENCEABLE, "withdrawn", "running", "cleaning")
# The states of a container that this client knows. Any other word proves nothing.
WORKING = ("running", "paused", "restarting")
ENDED = ("exited", "dead")
STATES = ("created", "removing", *WORKING, *ENDED)


def say(word: str, text: str = "") -> None:
    print(f"admit: {word}{' ' + text if text else ''}", file=sys.stderr, flush=True)


def ignore_signals() -> None:
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)


def result(outcome: str, slot: str, code: int, **details: Any) -> int:
    """The one last line of every verb. Nothing may follow it."""
    ignore_signals()
    sys.stdout.flush()
    fields = [f"{key.replace('_', '-')}={value}" for key, value in details.items() if value is not None]
    say("RESULT", " ".join([f"outcome={outcome}", f"slot={slot}", *fields]))
    return code


def replay(stream: Any, text: str) -> None:
    """Output of the command. It always ends its line, so no word of admit joins it."""
    if text:
        stream.write(text if text.endswith("\n") else text + "\n")
        stream.flush()


def clock(seconds: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


# ------------------------------------------------------------------ capacity


@dataclass(frozen=True)
class Memory:
    limit: int
    raw: int
    deductible: int

    @property
    def effective(self) -> int:
        return self.raw - self.deductible

    @property
    def headroom(self) -> int:
        return self.limit - self.effective


class BadReading(Exception):
    def __init__(self, word: str, code: int, text: str) -> None:
        super().__init__(text)
        self.word, self.code = word, code


def read_memory(directory: str) -> Memory:
    """The live Memory limit and usage of the Box. Never a substitute value."""

    def text(name: str) -> str:
        try:
            with open(os.path.join(directory, name), encoding="ascii", errors="replace") as fh:
                return fh.read()
        except OSError as exc:
            raise BadReading("MEASUREMENT-MISSING", EXIT_MISSING, f"{name}: {exc.strerror}") from exc

    def number(name: str, value: str) -> int:
        if not re.fullmatch(r"[0-9]+", value):
            raise BadReading("MEASUREMENT-INCONSISTENT", EXIT_INCONSISTENT, f"{name} is {value[:40]!r}")
        return int(value)

    limit_text = text("memory.max").strip()
    if limit_text == "max":
        raise BadReading("UNLIMITED", EXIT_UNLIMITED, "this Box has no Memory limit, there is nothing to compare with")
    limit = number("memory.max", limit_text)
    raw = number("memory.current", text("memory.current").strip())
    stat = dict(line.split(" ", 1) for line in text("memory.stat").splitlines() if " " in line)
    deductible = 0
    for key in ("inactive_file", "active_file", "slab_reclaimable"):
        if key not in stat:
            raise BadReading("MEASUREMENT-MISSING", EXIT_MISSING, f"memory.stat has no {key}")
        deductible += number(key, stat[key].strip())
    if limit == 0:
        raise BadReading("MEASUREMENT-INCONSISTENT", EXIT_INCONSISTENT, "memory.max is 0")
    if deductible > raw:
        raise BadReading(
            "MEASUREMENT-INCONSISTENT", EXIT_INCONSISTENT, f"deductible cache {deductible} is above raw usage {raw}"
        )
    return Memory(limit, raw, deductible)


def reserve_bytes(limit: int, percent: int) -> int:
    """The share of the limit that stays free, rounded up to a whole byte."""
    return -(-limit * percent // 100)


def shortfall(memory: Memory, demand: int, percent: int) -> int:
    """Bytes missing for this demand. Zero or less admits, an exact fit admits."""
    return demand + reserve_bytes(memory.limit, percent) - memory.headroom


def parse_size(text: str) -> int:
    match = re.fullmatch(r"([0-9]+)([KMG]?)(?:i?B)?", text)
    size = int(match[1]) << {"": 0, "K": 10, "M": 20, "G": 30}[match[2]] if match else 0
    if size < 1:
        raise argparse.ArgumentTypeError(f"not a size of at least one byte: {text!r}, use 512M or 3G")
    return size


# -------------------------------------------------------------------- record


class StateError(Exception):
    """The slot cannot be read or changed. It is never read as free."""

    def __init__(self, text: str, slot: str = "unknown") -> None:
        super().__init__(text)
        self.slot = slot


class Lost(Exception):
    """The record no longer carries this run in the expected phase."""


class Contended(Exception):
    """The step was not made now. Nothing was written."""


def _count(low: int, high: int = 1 << 63) -> Any:
    return lambda value: type(value) is int and low <= value <= high


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _launcher(value: Any) -> bool:
    start = value.get("startTime") if isinstance(value, dict) else None
    return isinstance(value, dict) and set(value) == {"pid", "startTime"} and _count(1)(value["pid"]) and (
        start is None or _count(0)(start))  # fmt: skip


def _removal(value: Any) -> bool:
    return isinstance(value, dict) and set(value) == {"number", "sentAt", "refused"} and _count(1)(value["number"]) and (
        _count(0, 1 << 40)(value["sentAt"]) and (value["refused"] is None or _text(value["refused"])))  # fmt: skip


CHECKS = {
    "token": lambda value: isinstance(value, str) and bool(TOKEN.fullmatch(value)),
    "generation": _text, "launcher": _launcher, "reservedAt": _count(0, 1 << 40), "demand": _count(1),
    "reservePercent": _count(1, 99), "engine": _text,
    "id": lambda value: isinstance(value, str) and bool(FULL_ID.fullmatch(value)),
    "fencedFrom": lambda value: value in FENCEABLE, "refused": lambda value: value in ("create", "start"),
    "exitCode": _count(0, 255), "removal": _removal,
}  # fmt: skip
ALWAYS = {"token", "generation", "launcher", "reservedAt", "demand", "reservePercent"}
# phase: the fields it must have, the fields it may have. Nothing else is accepted.
SHAPE = {
    "reserved": (ALWAYS, set()),
    "creating": (ALWAYS | {"engine"}, set()),
    "created": (ALWAYS | {"engine", "id"}, set()),
    "starting": (ALWAYS | {"engine", "id"}, set()),
    "withdrawn": (ALWAYS | {"fencedFrom"}, {"engine", "id", "refused", "removal"}),
    "running": (ALWAYS | {"engine", "id"}, {"fencedFrom", "refused", "removal"}),
    "cleaning": (ALWAYS | {"engine", "id"}, {"fencedFrom", "refused", "removal", "exitCode"}),
}


@dataclass(frozen=True)
class Record:
    """One run that holds the slot. The names are those of the file."""

    phase: str
    token: str
    generation: str
    launcher: dict[str, Any]
    reservedAt: int
    demand: int
    reservePercent: int
    engine: Optional[str] = None
    id: Optional[str] = None
    fencedFrom: Optional[str] = None
    refused: Optional[str] = None  # the request that the engine itself refused
    exitCode: Optional[int] = None
    removal: Optional[dict[str, Any]] = None  # the last removal that was requested

    @staticmethod
    def parse(data: Any) -> Optional["Record"]:
        """The record, or None for a free slot. ValueError for anything else."""
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError("it is not a record of version 1")
        fields = {key: value for key, value in data.items() if key != "version"}
        phase = fields.pop("phase", None)
        if phase == "free" and not fields:
            return None
        if not isinstance(phase, str) or phase not in SHAPE:
            raise ValueError(f"unknown phase {str(phase)[:40]!r}")
        required, optional = SHAPE[phase]
        fenced = fields.get("fencedFrom")
        if phase == "withdrawn" and fenced != "reserved":
            required = required | {"engine"} | ({"id"} if fenced in ("created", "starting") else set())
        # The fields must agree with each other too. A record that contradicts itself
        # must not free the slot on the word of one of its fields.
        denied: set[str] = set()
        if fenced == "reserved":  # no request was ever allowed
            denied = {"engine", "id", "refused", "removal", "exitCode"}
        elif fields.get("refused") == "create":  # it counts only while no container is known
            denied = {"id", "removal", "exitCode"}
        elif phase == "running" and fenced is None:  # only a withdrawal removes before the end
            denied = {"removal"}
        wrong = sorted(required - set(fields)) + sorted(set(fields) - required - optional)
        wrong += sorted(denied & set(fields))
        wrong += sorted(key for key in set(fields) & set(CHECKS) if not CHECKS[key](fields[key]))
        if fields.get("refused") and fenced != {"create": "creating", "start": "starting"}.get(
                str(fields["refused"])):  # fmt: skip
            wrong.append("refused")
        if "removal" in fields and "id" not in fields:
            wrong.append("removal")
        if wrong:
            names = ", ".join(map(str, wrong))[:200]
            raise ValueError(f"phase {phase} with missing, wrong or contradicting fields: {names}")
        return Record(phase=phase, **fields)

    def data(self) -> dict[str, Any]:
        return {"version": 1, **{key: value for key, value in asdict(self).items() if value is not None}}

    @property
    def proof(self) -> str:
        """What the record proves about the command: never, ran or unknown.

        Once the record allowed the start, only a refusal by the engine proves that
        the command did not run. The removal of its container does not.
        """
        if self.phase in ("running", "cleaning"):
            return "ran"
        return "never" if self.refused or (self.fencedFrom or self.phase) in BEFORE_START else "unknown"

    def with_container(self, cid: str, **fields: Any) -> "Record":
        """The engine showed the container. A refusal of its `create` proved nothing then."""
        return replace(self, id=cid, refused=None if self.refused == "create" else self.refused, **fields)

    def broken_since(self, old: "Record") -> str:
        """How this record of the same run breaks the rules, seen after `old`."""
        if PHASES.index(self.phase) < PHASES.index(old.phase):
            return f"phase {self.phase} came after {old.phase}"
        for name in ("generation", "launcher", "engine", "id", "fencedFrom", "refused", "exitCode"):
            if name == "refused" and old.refused == "create" and not self.refused and self.id and not old.id:
                continue  # see `with_container`
            if getattr(old, name) not in (None, getattr(self, name)):
                return f"{name} changed"
        if old.removal and (not self.removal or self.removal["number"] < old.removal["number"]):
            return "a requested removal disappeared"
        return ""

    def __str__(self) -> str:
        return f"held by run {self.token} in phase {self.phase}" + (f", Inner container {self.id}" if self.id else "")


class Slot:
    """The record of one Project. The lock covers one short state change only."""

    def __init__(self, project_key: str) -> None:
        # The home of the account, not $HOME or $XDG_STATE_HOME: a terminal and an
        # agent shell may differ in those and must still meet at one record.
        try:
            home = pwd.getpwuid(os.getuid()).pw_dir
        except KeyError:
            raise StateError(f"the user ID {os.getuid()} has no account, so there is no place for the record") from None
        if not os.path.isabs(home) or not os.path.isdir(home) or not os.access(home, os.W_OK | os.X_OK):
            raise StateError(f"the home {home!r} of this account cannot be used, so there is no place for the record")
        self.project = identity.project_key_hash(project_key)
        self.dir = os.path.join(home, ".local", "state", "boxa", "admit-trial", self.project)
        self.path = os.path.join(self.dir, "slot.json")

    def load(self) -> Optional[Record]:
        """The run that holds the slot, None when it is free."""
        try:
            with open(self.path, encoding="utf-8") as fh:
                return Record.parse(json.load(fh))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError) as exc:
            raise StateError(f"the record {self.path} is not usable ({exc}), so the slot counts as held", "held") from exc

    @contextmanager
    def lock(self, deadline: float) -> Iterator[None]:
        """One immediate attempt, then short retries up to QUICK or the deadline."""
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(self.dir, "lock"), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as exc:
            raise StateError(f"cannot use {self.dir}: {exc.strerror}") from exc
        try:
            deadline = min(deadline, time.monotonic() + QUICK)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise Contended("the record is in use by another client right now") from None
                    time.sleep(min(0.02, left))
            yield
        finally:
            os.close(fd)

    def _store(self, record: Optional[Record]) -> Optional[Record]:
        data = record.data() if record else {"version": 1, "phase": "free"}
        temporary = None
        try:
            Record.parse(data)
            fd, temporary = tempfile.mkstemp(prefix="slot.", dir=self.dir)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temporary, self.path)
            temporary = None
        except (OSError, ValueError) as exc:
            raise StateError(f"cannot write {self.path}: {exc}, it still says what it said before") from exc
        finally:
            if temporary:
                os.unlink(temporary)
        return record

    def _own(self, token: str) -> Record:
        record = self.load()
        if record is None or record.token != token:
            raise Lost("the record no longer carries this run")
        return record

    def reserve(self, record: Record, fresh_until: float) -> Optional[Record]:
        """Takes the free slot in one attempt. Returns the holder when it is not free."""
        with self.lock(0):
            holder = self.load()
            if holder is None:
                self._check_age(fresh_until)
                self._store(record)
            return holder

    @staticmethod
    def _check_age(fresh_until: float) -> None:
        if time.monotonic() > fresh_until:
            raise Contended(f"the reading was too old to rely on, it may be {FRESH:g} s old at most")

    def launch(self, token: str, phase: str, target: str, deadline: float, fresh_until: float = 0, **fields: Any) -> Record:
        """One step of the launcher towards the start.

        It needs the expected phase and the Container run id of the reservation. A
        step that relies on a reading gives `fresh_until`, and never waits.
        """
        with self.lock(0 if fresh_until else deadline):
            record = self._own(token)
            if record.phase != phase:
                raise Lost(f"the slot is now {record}")
            if record.generation != identity.container_run_id():
                raise Lost("the Container run id changed since the reservation")
            if fresh_until:
                self._check_age(fresh_until)
            record = replace(record, phase=target, **fields)
            self._store(record)
            return record

    def fence(self, token: str, refused: Optional[str], deadline: float) -> Record:
        """No launcher can move the run on after this."""
        with self.lock(deadline):
            record = self._own(token)
            if record.phase not in (*FENCEABLE, "withdrawn"):
                return record  # the engine has already shown that it runs
            if refused == "create" and record.id:
                refused = None  # another client saw a container of this run, so look at that
            fenced = replace(record, phase="withdrawn", fencedFrom=record.fencedFrom or record.phase,
                             refused=record.refused or refused)  # fmt: skip
            if fenced != record:
                self._store(fenced)
            return fenced

    def observe(self, token: str, phase: str, cid: str, deadline: float, **fields: Any) -> Record:
        """Records what the engine showed, `running` or `cleaning`. Never a step back."""
        with self.lock(deadline):
            record = self._own(token)
            if PHASES.index(record.phase) < PHASES.index(phase):
                record = record.with_container(cid, phase=phase, **fields)
                self._store(record)
            return record

    def claim_removal(self, token: str, cid: str, refusal: int, deadline: float) -> tuple[bool, Record]:
        """Records the intent to remove. Only the client that gets True may send it.

        `refusal` is the number of a removal the engine had refused before this
        client was started. Only that one may be followed by a new request.
        """
        with self.lock(deadline):
            record = self._own(token)
            last = record.removal
            if record.phase not in ("withdrawn", "cleaning") or (
                    last and (last["refused"] is None or last["number"] != refusal)):  # fmt: skip
                return False, record
            removal = {"number": last["number"] + 1 if last else 1, "sentAt": int(time.time()), "refused": None}
            record = record.with_container(cid, removal=removal)
            self._store(record)
            return True, record

    def note_refusal(self, token: str, number: int, reason: str, deadline: float) -> None:
        with self.lock(deadline):
            record = self._own(token)
            if record.removal and record.removal["number"] == number:
                self._store(replace(record, removal={**record.removal, "refused": reason}))

    def release(self, token: str, cid: Optional[str], deadline: float) -> Record:
        """Gives the slot back and returns what the record said at that moment.

        `cid` is the container that the proof is about, None when none was known.
        """
        with self.lock(deadline):
            record = self._own(token)
            if record.id and not cid:
                raise Contended("another client saw a container of this run meanwhile, so an empty look is too old")
            self._store(None)
            return record


# -------------------------------------------------------------------- engine


@dataclass(frozen=True)
class Answer:
    ok: bool
    out: str = ""
    err: str = ""
    refused: bool = False  # the daemon itself answered with an error

    @property
    def reason(self) -> str:
        return " ".join(self.err.split())[:300] or "no error text"


@dataclass(frozen=True)
class Row:
    id: str
    state: str
    name: str
    token: str
    project: str
    generation: str

    @property
    def shown(self) -> str:
        return self.state if self.state in STATES else f"in the state {self.state[:40]!r}, which is not supported"


@dataclass(frozen=True)
class Seen:
    """What one look at the engine proves about one run.

    `found` is the outcome of the look itself: unknown, mismatch, absent or present.
    `state` is the word of the engine, one of STATES, and only set when present.
    """

    found: str
    reason: str = ""
    state: str = ""
    id: str = ""


class Engine:
    """Every call has a time limit. A call without an answer is an unknown result."""

    def __init__(self, limit: float, project: str) -> None:
        self.limit, self.project = limit, project
        # One name per Project. The engine accepts it once, whoever asks.
        self.name = f"boxa-admit-{project}"

    def call(self, *args: str) -> Answer:
        # Files, not pipes: a client that cannot be ended must not hold a read.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            try:
                # Its own session, so that Ctrl-C does not cut a request in half.
                client = subprocess.Popen(
                    ["docker", *args], stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True
                )
            except OSError as exc:
                return Answer(False, err=f"docker does not run: {exc.strerror}")
            try:
                code = client.wait(self.limit)
            except subprocess.TimeoutExpired:
                return Answer(False, err=f"no answer to `docker {' '.join(args[:2])}` in {self.limit:g} s")
            finally:
                if client.poll() is None:  # our own client only, the request stays unknown
                    client.kill()
                    try:
                        client.wait(1)
                    except subprocess.TimeoutExpired:
                        pass
            out.seek(0)
            err.seek(0)
            text, error = out.read().decode(errors="replace"), err.read().decode(errors="replace")
        return Answer(code == 0, text, error, code != 0 and "Error response from daemon" in error)

    def identity(self) -> Answer:
        answer = self.call("info", "--format", "{{.ID}}")
        if answer.ok and not answer.out.strip():
            return Answer(False, err="the engine did not say its ID")
        return answer

    def rows(self, query: str) -> tuple[Optional[list[Row]], str]:
        answer = self.call("container", "ls", "-a", "--no-trunc", "--filter", query, "--format", ROW)
        if not answer.ok:
            return None, answer.reason
        rows = [line.split("\t") for line in answer.out.splitlines() if line]
        if any(len(row) != 6 or not FULL_ID.fullmatch(row[0]) for row in rows):
            return None, f"unexpected answer {answer.out[:200]!r}"
        return [Row(*row) for row in rows], ""

    def project_rows(self) -> tuple[Optional[list[Row]], str]:
        return self.rows(f"label={LABEL}.project={self.project}")

    def look(self, record: Record) -> Seen:
        """The container of this run, only with the recorded identity in every part.

        Absence and every state count only when the recorded engine says it. Only an
        empty listing means absence, and only a known word is a state.
        """
        rows, reason = self.rows(f"id={record.id}" if record.id else f"label={LABEL}.token={record.token}")
        if rows is None:
            return Seen("unknown", reason)
        engine = self.identity()
        if not engine.ok:
            return Seen("unknown", engine.reason)
        pairs = [("engine", engine.out.strip(), record.engine)]
        for row in rows:
            pairs += [("ID", row.id, record.id or row.id), ("name", row.name, self.name),
                      ("Project label", row.project, self.project), ("token label", row.token, record.token),
                      ("generation label", row.generation, record.generation)]  # fmt: skip
        differs = [f"{what} is {found[:80]!r}, the record says {want!r}" for what, found, want in pairs if found != want]
        if len(rows) > 1:
            differs.append(f"{len(rows)} containers answer for one run")
        if differs:
            return Seen("mismatch", f"this is not the recorded target: {'; '.join(differs)}")
        if not rows:
            return Seen("absent")
        if rows[0].state not in STATES:
            return Seen("unknown", f"the engine shows {rows[0].id} {rows[0].shown}")
        return Seen("present", state=rows[0].state, id=rows[0].id)

    def remove(self, cid: str) -> Answer:
        """Never forced, so the engine itself refuses a container that runs."""
        return self.call("container", "rm", "--volumes", cid)


# ----------------------------------------------------------------- admission


@dataclass(frozen=True)
class Sample:
    """One reading of the capacity. It counts only until `until`."""

    word: str
    code: int
    text: str
    until: float = 0


@dataclass(frozen=True)
class Verdict:
    kind: str  # ended, running, held, lost
    text: str
    proof: str = "unknown"  # what is known about the command: never, ran, unknown
    slot: str = "held"
    exit_code: Optional[int] = None
    container: Optional[str] = None
    hints: tuple[str, ...] = ()
    stuck: bool = False  # the engine did not help, three in a row end the look
    final: bool = False  # this client may do nothing more, so it does not wait


class Admission:
    def __init__(self, options: argparse.Namespace) -> None:
        foreign = [name for name in FOREIGN_IDENTITY if os.environ.get(name)]
        if foreign:
            raise StateError(f"{', '.join(foreign)} is set, so the Project of this caller cannot be trusted")
        self.options = options
        self.slot = Slot(identity.project_key())
        self.engine = Engine(options.engine_timeout, self.slot.project)
        self.token: Optional[str] = None  # the run this client works on
        self.refused: Optional[str] = None  # the request of this launcher that the engine refused
        self.refusal = 0  # a removal that was refused before this client started
        self.replayed = False

    # `settle` watches one run until its fate is proven or the time is up. The
    # launcher, `recheck` and `withdraw` all use it, so there is one set of rules.
    def settle(self, wait: float, withdraw: bool = False) -> Verdict:
        deadline = time.monotonic() + wait
        seen: Optional[Record] = None
        stuck = 0
        while True:
            record = self.slot.load()
            if record is None or record.token != self.token:
                return self._lost()
            broken = record.broken_since(seen) if seen else ""
            if broken:
                return self._held(record, f"the record changed in a way the rules do not allow: {broken}")
            seen = record
            try:
                verdict = self._step(record, withdraw, deadline)
            except Contended as exc:
                verdict = self._held(record, str(exc))
            except Lost as exc:
                now = self.slot.load()
                if now is None or now.token != self.token:
                    return self._lost()
                verdict = self._held(now, str(exc))
            stuck = stuck + 1 if verdict.stuck else 0
            left = deadline - time.monotonic()
            if verdict.kind == "ended" or verdict.final or stuck >= 3 or left <= 0:
                return verdict
            time.sleep(min(self.options.poll, left))

    @staticmethod
    def _lost() -> Verdict:
        text = "the record no longer carries this run. That proves nothing about its command"
        return Verdict("lost", text, slot="unknown")

    def _held(self, record: Record, text: str, stuck: bool = False, by_hand: bool = False, final: bool = False) -> Verdict:
        hints = ["look again: admit.py recheck --wait 30"]
        if by_hand:
            query = f"id={record.id}" if record.id else f"label={LABEL}.token={record.token}"
            hints.append(f"look yourself, read only: docker container ls -a --no-trunc --filter {query} "
                         f"--format '{{{{.ID}}}} {{{{.State}}}}'")  # fmt: skip
        if record.phase in FENCEABLE:
            hints.append(f"give up a run that has not started: admit.py withdraw --token {record.token}")
        return Verdict("held", text, record.proof, "held", record.exitCode, record.id, tuple(hints), stuck, final)

    def _ended(self, record: Record, text: str, deadline: float) -> Verdict:
        """The end is proven, so the slot is given back. Only by its own token."""
        slot = "free"
        try:
            record = self.slot.release(record.token, record.id, deadline)
        except Lost:
            # Another client gave it back first, a newer run may hold it. What this
            # client read earlier still counts, but not "no start yet" without a fence.
            if record.phase in BEFORE_START:
                return self._lost()
            slot = "unchanged"
        return Verdict("ended", text, record.proof, slot, record.exitCode, record.id)

    def _step(self, record: Record, withdraw: bool, deadline: float) -> Verdict:
        """One look at the engine, judged against the record."""
        if withdraw and (record.phase in FENCEABLE or (self.refused and record.phase == "withdrawn" and not record.refused)):
            record = self.slot.fence(record.token, self.refused, deadline)
        # The only release without a question to the engine. A known container rules
        # it out, whatever else the record says.
        if record.phase == "withdrawn" and record.fencedFrom == "reserved" and not record.id:
            return self._ended(record, "no request to the engine was allowed before the withdrawal", deadline)
        if record.phase == "reserved":
            return self._held(record, "no request to the engine was allowed yet, its launcher may still be preparing")
        return self._judge(record, self.engine.look(record), deadline)

    def _judge(self, record: Record, seen: Seen, deadline: float) -> Verdict:
        if seen.found in ("unknown", "mismatch"):
            return self._held(record, seen.reason, stuck=True, by_hand=True)
        if seen.found == "absent":
            if record.id:  # an ID never comes back
                return self._ended(record, "its Inner container is gone", deadline)
            if record.phase == "withdrawn" and record.refused == "create":  # neither proves it alone
                return self._ended(record, "the engine refused `create` and shows no container of this run", deadline)
            return self._held(record, "no answer to `create` is on record and the engine shows no container of this "
                              "run, a late one is possible", by_hand=True)  # fmt: skip
        if seen.state == "removing":
            when = f", requested at {clock(record.removal['sentAt'])}" if record.removal else ""
            return self._held(record, f"the removal of {seen.id} is in progress{when}", by_hand=True)
        if seen.state == "created":
            if record.phase == "withdrawn":
                return self._remove(record, seen, deadline)
            if record.phase in ("running", "cleaning"):
                return self._held(record, f"the engine says {seen.id} has not started, the record says it has")
            late = ". A start was requested and may still come" if record.phase == "starting" else ""
            return self._held(record, f"the Inner container {seen.id} exists and has not started{late}")
        if seen.state in ENDED:
            if record.phase != "cleaning":
                record = self.slot.observe(record.token, "cleaning", seen.id, deadline, exitCode=self._collect(seen.id))
                seen = self.engine.look(record)  # the output took time, so verify again
                if seen.state not in ENDED:
                    return self._judge(record, seen, deadline)
            return self._remove(record, seen, deadline)
        # One of WORKING: the work is there, whatever the record says.
        if PHASES.index(record.phase) < PHASES.index("running"):
            try:
                self.slot.observe(record.token, "running", seen.id, deadline)
            except Contended:
                pass  # the record still holds the slot, the next look writes it
        return Verdict("running", f"the Inner container {seen.id} is {seen.state}", "ran", container=seen.id)

    def _collect(self, cid: str) -> Optional[int]:
        """Shows the output once and returns the exit code of the command."""
        answer = self.engine.call("container", "inspect", "--format", "{{.State.ExitCode}}", cid)
        if not self.replayed:
            logs = self.engine.call("container", "logs", "--tail", str(self.options.tail), cid)
            replay(sys.stdout, logs.out)
            replay(sys.stderr, logs.err)
            self.replayed = True
        code = answer.out.strip()
        return int(code) if answer.ok and re.fullmatch(r"[0-9]{1,3}", code) and int(code) < 256 else None

    def _remove(self, record: Record, seen: Seen, deadline: float) -> Verdict:
        """The only way a container is removed. The caller has just verified it.

        The intent is written first, one client wins that write and sends one
        request. A lost reply is only watched from then on, by everybody. A refusal
        ends the look, because only a client that starts later may ask again.
        """
        mine, record = self.slot.claim_removal(record.token, seen.id, self.refusal, deadline)
        reply = "no reply is on record"
        if mine:
            answer = self.engine.remove(seen.id)
            if answer.refused:
                try:
                    self.slot.note_refusal(record.token, record.removal["number"], answer.reason, deadline)
                    record = replace(record, removal={**record.removal, "refused": answer.reason})
                except (Contended, Lost):
                    pass  # it then counts as unanswered, which is the safer reading
            reply = "the engine accepted it" if answer.ok else answer.reason
            seen = self.engine.look(record)
            if seen.found == "absent" or seen.state in ("removing", *WORKING):
                return self._judge(record, seen, deadline)  # gone, in progress, or a late start came first
        if not record.removal or record.phase not in ("withdrawn", "cleaning"):
            return self._held(record, "another client moved the run on, nothing was removed by this one")
        state = f"The engine now shows {seen.state}" if seen.state else f"No usable look came after it ({seen.reason})"
        what = f"one removal of {record.id} was requested at {clock(record.removal['sentAt'])}"
        refused = record.removal["refused"]
        if refused:
            text = (f"{what} and the engine refused it: {refused}. {state}. This client may not ask again. "
                    "A later `admit.py recheck` may, and it finishes the cleanup")  # fmt: skip
        else:
            text = f"{what} and is not confirmed ({reply}). {state}. It is not sent again"
        return self._held(record, text, stuck=not seen.state, by_hand=True, final=bool(refused and seen.state))

    # ------------------------------------------------------------------- run

    def measure(self, point: str) -> Sample:
        """Reads the capacity now and says what it does not know."""
        options, until = self.options, time.monotonic() + FRESH
        try:
            memory = read_memory(CGROUP)
        except BadReading as exc:
            return Sample(exc.word, exc.code, f"{point}: {exc}. {UNMEASURED}")
        missing = shortfall(memory, options.demand, options.reserve_percent)
        numbers = (
            f"{point}: limit={memory.limit} raw={memory.raw} deductible={memory.deductible} "
            f"effective={memory.effective} headroom={memory.headroom} demand={options.demand} "
            f"reserve={reserve_bytes(memory.limit, options.reserve_percent)} ({options.reserve_percent}%)"
        )
        if missing > 0:
            return Sample("NO-CAPACITY", EXIT_NO_CAPACITY, f"{numbers} missing={missing} {UNMEASURED}")
        say("FITS", f"{numbers} {UNMEASURED}")
        return Sample("FITS", 0, "", until)

    def reserve(self, record: Record) -> Optional[Sample]:
        """Measure and take the slot, again and again until the one deadline.

        Returns None when the slot is taken, else the reason of the refusal.
        """
        deadline = time.monotonic() + self.options.wait
        refusal: Optional[Sample] = None
        while True:
            holder = self.slot.load()
            if holder is None:
                sample = self.measure("before-reserve")
                if sample.code not in (0, EXIT_NO_CAPACITY):
                    return sample
                if sample.code == 0:
                    try:
                        # The first attempt is always allowed, a later one only in time.
                        holder = self.slot.reserve(record, min(sample.until, deadline) if refusal else sample.until)
                        if holder is None:
                            return None
                    except Contended as exc:
                        sample = Sample("BUSY", EXIT_BUSY, str(exc))
            if holder is not None:
                sample = Sample("BUSY", EXIT_BUSY, f"the slot of this Project is {holder}")
            if refusal is None and self.options.wait:
                say("WAITING", f"{sample.word} {sample.text}")
            refusal = sample
            left = deadline - time.monotonic()
            if left > 0:
                time.sleep(min(self.options.poll, left))
            if time.monotonic() >= deadline:
                return refusal

    def run(self) -> int:
        options = self.options
        generation = identity.container_run_id()
        if generation == identity.UNKNOWN_RUN_ID:
            raise StateError("the Container run id is unknown, a run could not be bound to this Box", "unchanged")
        self.token = token = secrets.token_hex(16)
        launcher = {"pid": os.getpid(), "startTime": procs.process_start_time(os.getpid())}
        refusal = self.reserve(
            Record("reserved", token, generation, launcher, int(time.time()), options.demand, options.reserve_percent)
        )
        if refusal:
            say(refusal.word, refusal.text)
            if refusal.code == EXIT_BUSY:
                say("HINT", "nothing was started. `admit.py recheck` asks the engine about the run that holds the slot")
            return result(refusal.word, "unchanged", refusal.code)
        say("RESERVED", f"token={token}")

        sample = self.measure("before-setup")
        if sample.code:
            return self.back_out(sample)
        engine = self.engine.identity()
        rows, reason = self.engine.project_rows() if engine.ok else (None, engine.reason)
        if rows is None:
            return self.back_out(Sample("ENGINE-UNAVAILABLE", EXIT_ENGINE, f"nothing was requested: {reason}"))
        if rows:
            return self.back_out(self.stranger(rows[0]), orphan=True)

        record = self.clear_to_create(engine.out.strip())
        if isinstance(record, int):
            return record
        answer = self.engine.call(*self.create_arguments(token, generation))
        cid = answer.out.strip()
        if answer.refused:
            self.refused = "create"
            # The engine accepts the name of this Project once. The other container
            # is not touched. Its token shows whose it is, not the error text. A
            # container of this run is found by the look of the withdrawal.
            rows, reason = self.engine.project_rows()
            others = [row for row in rows or [] if row.token != token]
            if others:
                return self.back_out(self.stranger(others[0]), orphan=True)
            text = answer.reason
            if rows is None:
                text += f". The listing after it failed, another container of this Project is possible: {reason}"
            return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, text))
        if not answer.ok or not FULL_ID.fullmatch(cid):
            say("LOST-REPLY", f"`create`: {answer.reason}. It is not sent again")
            found = self.await_container(record)
            if found.state != "created":
                return self.report(self.settle(0))
            cid = found.id
            say("RECOVERED", f"the engine shows {cid} with the token of this run")
        try:
            record = self.slot.launch(token, "creating", "created", time.monotonic() + options.settle, id=cid)
        except (Lost, Contended) as exc:
            return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, f"no start was requested: {exc}"))
        ended = self.clear_to_start(record)
        if ended is not None:
            return ended
        answer = self.engine.call("container", "start", cid)
        if answer.ok:
            say("ADMITTED", f"token={token} container={cid}")
            try:
                self.slot.observe(token, "running", cid, time.monotonic() + QUICK)
            except (Lost, Contended):
                pass  # the next look settles it
        elif answer.refused:
            # Its removal without force is refused if the container runs after all.
            self.refused = "start"
            return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, answer.reason))
        else:
            say("LOST-REPLY", f"`start` {cid}: {answer.reason}. It is not sent again")
            verdict = self.settle(options.settle)
            if verdict.kind != "running":
                return self.report(verdict)
        return self.report(self.settle(options.follow))

    def clear_to_create(self, engine: str) -> Record | int:
        """Moves the run to `creating` and returns its record, or ends it.

        The answers of the engine may have taken long, so an earlier reading does not
        count. A withdrawn or replaced run fails here and sends nothing.
        """
        deadline = time.monotonic() + self.options.settle
        told = False
        while True:
            sample = self.measure("before-create")
            if sample.code:
                return self.back_out(sample)
            try:
                until = min(sample.until, deadline) if told else sample.until
                return self.slot.launch(self.token, "reserved", "creating", 0, until, engine=engine)
            except Lost as exc:
                return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, f"nothing was requested: {exc}"))
            except Contended as exc:
                ended = self.again("nothing", str(exc), told, deadline)
            if ended is not None:
                return ended
            told = True

    def again(self, what: str, reason: str, told: bool, deadline: float) -> Optional[int]:
        """Drops the reading and sleeps before the next one. Ends the run at the deadline."""
        if not told:
            say("WAITING", f"{reason}. The reading is dropped, measuring again")
        left = deadline - time.monotonic()
        if left > 0:
            time.sleep(min(self.options.poll, left))
        if time.monotonic() < deadline:
            return None
        text = f"{what} was requested in {self.options.settle:g} s: {reason}"
        return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, text))

    def clear_to_start(self, record: Record) -> Optional[int]:
        """Moves the run to `starting`, or ends it. None means: send the start now.

        The first reading may take long, so the identity is verified after it. The
        second one is at most FRESH old when the step is made. A step that did not
        succeed at once drops both and begins again, inside one deadline.
        """
        deadline = time.monotonic() + self.options.settle
        told = False
        while True:
            sample = self.measure("before-start")
            if sample.code:
                return self.back_out(sample)
            seen = self.engine.look(record)
            if seen.found == "mismatch":
                return self.report(self._held(record, f"no start was requested. {seen.reason}", by_hand=True))
            reason = seen.reason or f"its Inner container is {seen.state or seen.found}"
            if seen.state == "created":
                sample = self.measure("before-start")
                if sample.code:
                    return self.back_out(sample)
                try:
                    until = min(sample.until, deadline) if told else sample.until
                    self.slot.launch(record.token, "created", "starting", 0, until)
                    return None
                except Contended as exc:
                    reason = str(exc)
                except Lost as exc:
                    return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, f"no start was requested: {exc}"))
            elif seen.found != "unknown":
                return self.back_out(Sample("NOT-STARTED", EXIT_NOT_STARTED, f"no start was requested: {reason}"))
            ended = self.again("no start", reason, told, deadline)
            if ended is not None:
                return ended
            told = True

    def create_arguments(self, token: str, generation: str) -> list[str]:
        options = self.options
        arguments = [
            "container", "create", "--pull", "never", "--restart", "no", "--name", self.engine.name,
            "--label", f"{LABEL}.token={token}", "--label", f"{LABEL}.project={self.slot.project}",
            "--label", f"{LABEL}.generation={generation}", "--network", options.network,
        ]  # fmt: skip
        for bind in options.bind:
            arguments += ["--volume", bind]
        if options.workdir:
            arguments += ["--workdir", options.workdir]
        return [*arguments, options.image, *options.command]

    def await_container(self, record: Record) -> Seen:
        deadline = time.monotonic() + self.options.settle
        while True:
            seen = self.engine.look(record)
            left = deadline - time.monotonic()
            if seen.found not in ("absent", "unknown") or left <= 0:
                return seen
            time.sleep(min(self.options.poll, left))

    def stranger(self, row: Row) -> Sample:
        return Sample("BUSY", EXIT_BUSY, f"the Inner container {row.id} of this Project is {row.shown} without a record "
                      f"here, its run is {row.token or 'unknown'}. It was not touched")  # fmt: skip

    def back_out(self, refusal: Sample, orphan: bool = False) -> int:
        """Gives the slot back. Only for a run whose start was never sent, or refused."""
        say(refusal.word, refusal.text)
        verdict = self.settle(self.options.settle, withdraw=True)
        if verdict.kind == "ended" and verdict.proof == "never":
            say("GIVEN-BACK", f"{verdict.text}. Its command did not run")
            return result(refusal.word, "unknown" if orphan else verdict.slot, refusal.code, token=self.token,
                          container=verdict.container)  # fmt: skip
        if verdict.kind == "lost":
            say("GONE", "the command did not run, but the record no longer carries this run. Nothing was released and "
                "nothing was removed, a container of this run may exist")  # fmt: skip
            return result(refusal.word, "unknown", refusal.code, token=self.token)
        return self.report(verdict)

    def report(self, verdict: Verdict) -> int:
        """The words and the result for one verdict."""
        details = {"token": self.token, "container": verdict.container}
        code = verdict.exit_code
        if verdict.kind == "running":
            say("RUNNING", f"{verdict.text}. The slot stays held, wait with: admit.py recheck --wait 500")
            return result("RUNNING", "held", EXIT_RUNNING, **details)
        if verdict.kind in ("held", "lost"):
            slot = "The slot stays held" if verdict.kind == "held" else "Nothing was released"
            say("UNCERTAIN", f"{verdict.text}. {slot}")
            for hint in verdict.hints:
                say("HINT", hint)
            return result("UNCERTAIN", verdict.slot, EXIT_UNCERTAIN, **details, command_exit=code)
        if verdict.proof == "never":
            say("NOT-STARTED", f"the command did not run, {verdict.text}")
            return result("NOT-STARTED", verdict.slot, EXIT_NOT_STARTED, **details)
        if verdict.proof == "unknown":
            say("RESULT-UNKNOWN", f"a start was requested and {verdict.text}. The command may have run, fully or in part. "
                "Check its effects before anything else")  # fmt: skip
            return result("RESULT-UNKNOWN", verdict.slot, EXIT_RESULT_UNKNOWN, **details, command_exit="unknown")
        known = "unknown" if code is None else code
        say("FINISHED", f"exit code {known}, {verdict.text}")
        return result("FINISHED", verdict.slot, EXIT_CODE_UNKNOWN if code is None else code, **details, command_exit=known)

    # -------------------------------------------------------------- recovery

    def recheck(self, withdraw: bool = False) -> int:
        record = self.slot.load()
        if withdraw and (record is None or not record.token.startswith(self.options.token)):
            say("NOT-HOLDER", f"run {self.options.token} does not hold the slot, nothing was changed. "
                f"The slot is {record or 'free'}")  # fmt: skip
            return result("NOT-HOLDER", "unchanged", EXIT_NOT_HOLDER)
        if record is None:
            return self.recheck_free()
        self.token = record.token
        if record.removal and record.removal["refused"]:
            self.refusal = record.removal["number"]
        if record.generation != identity.container_run_id():
            say("NOTE", "the record comes from another run of this Box or the run id is unknown, the engine decides")
        verdict = self.settle(self.options.wait, withdraw)
        code = self.report(verdict)
        return 0 if verdict.kind == "ended" and verdict.proof != "unknown" else code

    def recheck_free(self) -> int:
        """Reports containers of this Project without a record. Touches none."""
        rows, reason = self.engine.project_rows()
        if rows is None:
            say("ENGINE-UNAVAILABLE", f"the record holds no run, the engine did not answer: {reason}")
            return result("ENGINE-UNAVAILABLE", "unknown", EXIT_ENGINE)
        record = self.slot.load()
        if record:
            say("BUSY", f"a new run came meanwhile, the slot is {record}")
            return result("BUSY", "held", EXIT_BUSY, token=record.token, container=record.id)
        for row in rows:
            say("NO-RECORD", self.stranger(row).text)
        if rows:
            say("UNCERTAIN", "the record holds no run, the engine shows a container of this Project")
            return result("UNCERTAIN", "unknown", EXIT_UNCERTAIN, container=rows[0].id)
        return result("FREE", "free", 0)

    def status(self) -> int:
        record = self.slot.load()
        say("STATUS", f"the slot of this Project is {record or 'free'}")
        if record is None:
            return result("FREE", "free", 0)
        launcher = record.launcher
        alive = record.generation == identity.container_run_id() and procs.is_alive(launcher["pid"], launcher["startTime"])
        say("STATUS", f"reserved at {clock(record.reservedAt)}, demand {record.demand}. Its launcher is "
            f"{'alive' if alive else 'not seen'}, which proves nothing about the run")  # fmt: skip
        if record.removal:
            say("STATUS", f"a removal was requested at {clock(record.removal['sentAt'])}, "
                f"{'the engine refused it' if record.removal['refused'] else 'it is not confirmed'}")  # fmt: skip
        return result("BUSY", "held", EXIT_BUSY, token=record.token, container=record.id, command_exit=record.exitCode)

    def slot_after_interrupt(self) -> str:
        if self.token is None:
            return "unchanged"
        try:
            record = self.slot.load()
        except StateError:
            return "held"
        return "held" if record and record.token == self.token else "unknown"


# ----------------------------------------------------------------------- CLI


def bind_source(text: str) -> str:
    """SOURCE:TARGET[:ro]. A run with the engine socket could outlive itself."""
    parts = text.split(":")
    if len(parts) not in (2, 3) or not all(p.startswith("/") for p in parts[:2]) or parts[2:] not in ([], ["ro"]):
        raise argparse.ArgumentTypeError(f"use /source:/target or /source:/target:ro, not {text!r}")
    source = os.path.realpath(parts[0])
    if not (os.path.isdir(source) or os.path.isfile(source)):
        raise argparse.ArgumentTypeError(f"{parts[0]} is not an existing directory or file")
    sockets = [os.environ.get("DOCKER_HOST", "").removeprefix("unix://"), "/var/run/docker.sock",
               f"/run/user/{os.getuid()}/docker.sock"]  # fmt: skip
    if any(os.path.commonpath([source, os.path.realpath(s)]) == source for s in sockets if s.startswith("/")):
        raise argparse.ArgumentTypeError(f"{parts[0]} contains the engine socket")
    return ":".join([source, *parts[1:]])


def bounded(low: float, high: float, kind: type = float) -> Any:
    def parse(text: str) -> Any:
        value = kind(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"must be between {low:g} and {high:g}")
        return value

    return parse


def image_name(text: str) -> str:
    if not re.match(r"[A-Za-z0-9]", text):
        raise argparse.ArgumentTypeError(f"not an image: {text!r}")
    return text


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--engine-timeout", type=bounded(0.1, 120), default=30, help="seconds for one engine call")
    common.add_argument("--poll", type=bounded(0.01, 60), default=1, help="seconds between two looks")
    common.add_argument("--tail", type=bounded(0, 10000, int), default=200, help="output lines shown at the end")
    size = argparse.ArgumentParser(add_help=False)
    size.add_argument("--demand", type=parse_size, required=True, help="your estimate of the peak, for example 3G")
    size.add_argument("--reserve-percent", type=bounded(1, 99, int), default=20, help="share of the limit kept free")
    top = argparse.ArgumentParser(prog="admit.py", description="Trial: one admitted heavy run per Project.")
    sub = top.add_subparsers(dest="verb", required=True)
    run = sub.add_parser("run", parents=[common, size],
                         usage="admit.py run --demand SIZE --image IMAGE [options] -- COMMAND...",
                         help="reserve the slot and run COMMAND in one Inner container")
    run.add_argument("--image", type=image_name, required=True, help="a local image, nothing is pulled")
    run.add_argument("--bind", type=bind_source, action="append", default=[], metavar="/SOURCE:/TARGET[:ro]")
    run.add_argument("--workdir")
    run.add_argument("--network", default="none")
    run.add_argument("--wait", type=bounded(0, 3600), default=0, help="seconds to wait for the slot and the capacity")
    run.add_argument("--settle", type=bounded(0, 300), default=5, help="seconds to look for the effect of a lost reply")
    run.add_argument("--follow", type=bounded(0, 86400), default=500, help="seconds to follow the run")
    sub.add_parser("measure", parents=[common, size], help="compare the demand with the Box now, reserve nothing")
    sub.add_parser("status", parents=[common], help="show the record, no engine call")
    for name, text in (("recheck", "ask the engine about the run that holds the slot"),
                       ("withdraw", "give up a run that has not started, never stops one that has")):  # fmt: skip
        verb = sub.add_parser(name, parents=[common], help=text)
        verb.add_argument("--wait", type=bounded(0, 3600), default=10, help="seconds to look")
        if name == "withdraw":
            verb.add_argument("--token", type=token_prefix, required=True, help="at least 12 characters of the run token")
    return top


def token_prefix(text: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{12,32}", text):
        raise argparse.ArgumentTypeError("at least 12 characters of the run token")
    return text


class Interrupted(Exception):
    pass


def interrupt(number: int, _frame: Any) -> None:
    ignore_signals()  # one is enough, the RESULT line must still come
    raise Interrupted(number)


def main() -> int:
    arguments, command = sys.argv[1:], []
    if "--" in arguments:
        cut = arguments.index("--")
        arguments, command = arguments[:cut], arguments[cut + 1 :]
    top = parser()
    try:
        options = top.parse_args(arguments)
        if (options.verb == "run") != bool(command):
            top.error("`run` needs a command after `--`, the other verbs take none")
    except SystemExit as exc:
        return result("USAGE", "unchanged", EXIT_USAGE) if exc.code else 0
    options.command = command
    admission: Optional[Admission] = None
    try:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, interrupt)
        admission = Admission(options)
        if options.verb == "run":
            return admission.run()
        if options.verb == "measure":
            sample = admission.measure("now")
            if sample.code:
                say(sample.word, sample.text)
            return result(sample.word, "unchanged", sample.code)
        if options.verb == "status":
            return admission.status()
        return admission.recheck(withdraw=options.verb == "withdraw")
    except (StateError, identity.IdentityError) as exc:
        ignore_signals()
        say("STATE", f"{exc}")
        return result("STATE", getattr(exc, "slot", "unknown"), EXIT_STATE, token=admission and admission.token)
    except Interrupted as exc:
        say("INTERRUPTED", "only this client ended. A held slot stays held, look with: admit.py status")
        slot = admission.slot_after_interrupt() if admission else "unchanged"
        return result("INTERRUPTED", slot, 128 + int(exc.args[0]), token=admission and admission.token)


if __name__ == "__main__":
    sys.exit(main())
