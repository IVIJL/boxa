#!/usr/bin/env -S python3 -IB
"""Trial of an opt-in admission for one heavy run per Project (issue 08).

    admit.py run --demand 3G --image IMAGE [options] -- COMMAND...
    admit.py status | recheck | withdraw --token TOKEN | measure --demand 3G

The slot of a Project is a small record on disk. It is held by one run, which is
one dedicated disposable Inner container with a random run token. The record
survives the launcher. Only an answer of the engine about that container, or a
record that proves no start was ever allowed, frees the slot. See RESULTS.md.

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
from dataclasses import dataclass
from typing import Any, Iterator, Optional

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "scripts"))
from jobs import identity, procs  # noqa: E402

# Exit codes of an admission outcome. A finished run returns the exit code of its
# command, so the word on stderr is what decides, not the number alone.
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
EXIT_RESULT_UNKNOWN = 85

STATE_DIR_ENV = "BOXA_ADMIT_STATE_DIR"  # tests only
CGROUP_DIR_ENV = "BOXA_ADMIT_CGROUP_DIR"  # tests only
LABEL = "boxa.admit"
LOCK_WAIT = 5.0
FULL_ID = re.compile(r"[0-9a-f]{64}")
ROW = "\t".join(
    ["{{.ID}}", "{{.State}}", f'{{{{.Label "{LABEL}.token"}}}}', f'{{{{.Label "{LABEL}.project"}}}}', "{{.Names}}"]
)

# A run passes these phases in this order. `withdrawn` is the fence: no launcher
# can move a withdrawn run on, so it can never be started.
BEFORE_START = ("reserved", "creating", "created")
FENCEABLE = (*BEFORE_START, "starting")
ENDED = ("exited", "dead")


def say(word: str, text: str = "") -> None:
    print(f"admit: {word}{' ' + text if text else ''}", file=sys.stderr, flush=True)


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


# ---------------------------------------------------------------------- slot


class StateError(Exception):
    """The slot cannot be read or changed now. It is never read as free."""


class Lost(Exception):
    """The slot no longer belongs to this run in the expected phase."""


class Slot:
    """The record of one Project. The lock protects one state change only."""

    def __init__(self, project_key: str) -> None:
        # The home of the user, not $HOME or $XDG_STATE_HOME: a terminal and an
        # agent shell may differ in those and must still meet at one record.
        root = os.environ.get(STATE_DIR_ENV) or os.path.join(
            pwd.getpwuid(os.getuid()).pw_dir, ".local", "state", "boxa", "admit-trial"
        )
        self.project = identity.project_key_hash(project_key)
        self.dir = os.path.join(root, self.project)
        self.path = os.path.join(self.dir, "slot.json")

    def load(self) -> dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                slot = json.load(fh)
        except FileNotFoundError:
            return {"phase": "free", "leftovers": []}
        except (OSError, ValueError) as exc:
            raise StateError(f"the record {self.path} is not readable ({exc}), so the slot counts as held") from exc
        if not isinstance(slot, dict) or slot.get("version") != 1 or not isinstance(slot.get("phase"), str):
            raise StateError(f"the record {self.path} has an unknown shape, so the slot counts as held")
        return slot

    @contextmanager
    def lock(self) -> Iterator[None]:
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(self.dir, "lock"), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as exc:
            raise StateError(f"cannot use {self.dir}: {exc.strerror}") from exc
        try:
            deadline = time.monotonic() + LOCK_WAIT
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise StateError(f"the lock in {self.dir} was not free in {LOCK_WAIT:.0f} s") from None
                    time.sleep(0.02)
            yield
        finally:
            os.close(fd)

    def _store(self, slot: dict[str, Any]) -> None:
        temporary = None
        try:
            fd, temporary = tempfile.mkstemp(prefix="slot.", dir=self.dir)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, **slot}, fh, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temporary, self.path)
        except OSError as exc:
            if temporary:
                os.unlink(temporary)
            raise StateError(f"cannot write {self.path}: {exc.strerror}, it still says what it said before") from exc

    def reserve(self, record: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Takes the free slot. Returns the holder when it is not free."""
        with self.lock():
            slot = self.load()
            if slot["phase"] != "free":
                return slot
            self._store({**record, "phase": "reserved", "leftovers": slot.get("leftovers", [])})
            return None

    def advance(self, token: str, phases: tuple[str, ...], phase: str, launcher: bool = False, **fields: Any) -> None:
        """Moves this run on, only when the slot is still its own.

        `launcher` marks a step towards the start: it also needs the same known
        Container run id as the reservation.
        """
        with self.lock():
            slot = self.load()
            if slot.get("token") != token or slot["phase"] not in phases:
                raise Lost(f"the slot is now {describe(slot)}")
            if launcher and slot["generation"] != identity.container_run_id():
                raise Lost("the Container run id changed since the reservation")
            self._store({**slot, **fields, "phase": phase})

    def release(self, token: str, leftover: bool = False) -> None:
        with self.lock():
            slot = self.load()
            if slot.get("token") != token:
                raise Lost(f"the slot is now {describe(slot)}")
            leftovers = [*slot.get("leftovers", []), *([token] if leftover else [])]
            self._store({"phase": "free", "leftovers": leftovers})

    def forget_leftover(self, token: str) -> None:
        with self.lock():
            slot = self.load()
            self._store({**slot, "leftovers": [t for t in slot.get("leftovers", []) if t != token]})


def describe(slot: dict[str, Any]) -> str:
    if slot["phase"] == "free":
        return "free"
    text = f"held by run {slot['token']} in phase {slot['phase']}"
    if slot.get("id"):
        text += f", Inner container {slot['id']}"
    return text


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
    token: str
    project: str
    name: str


@dataclass(frozen=True)
class Seen:
    """What the engine says about one run: unknown, foreign, absent or a state."""

    state: str
    reason: str = ""
    id: str = ""


class Engine:
    """Every call has a time limit. A call without an answer is an unknown result."""

    def __init__(self, limit: float, project: str) -> None:
        self.limit, self.project = limit, project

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
        if any(len(row) != 5 or not FULL_ID.fullmatch(row[0]) for row in rows):
            return None, f"unexpected answer {answer.out[:200]!r}"
        return [Row(*row) for row in rows], ""

    def project_rows(self) -> tuple[Optional[list[Row]], str]:
        return self.rows(f"label={LABEL}.project={self.project}")

    def owns(self, row: Row, token: str) -> bool:
        return row.token == token and row.project == self.project and row.name == container_name(token)

    def look(self, token: str, cid: Optional[str], engine_id: str) -> Seen:
        """The state of the container of this run, by full ID once it is known."""
        rows, reason = self.rows(f"id={cid}" if cid else f"label={LABEL}.token={token}")
        if rows is None:
            return Seen("unknown", reason)
        if not rows:
            # Absence counts only when the engine of this run says it.
            answer = self.identity()
            if not answer.ok:
                return Seen("unknown", answer.reason)
            if answer.out.strip() != engine_id:
                return Seen("foreign", "another engine answered, not the one this run was sent to")
            return Seen("absent")
        if len(rows) != 1 or not self.owns(rows[0], token) or (cid and rows[0].id != cid):
            return Seen("foreign", "the container found does not carry the ID, name and labels of this run")
        return Seen(rows[0].state, id=rows[0].id)

    def harmless(self, row: Row, leftovers: list[str]) -> bool:
        """Not in use and with no start under way: ended, or left by a withdrawal."""
        return row.state in ENDED or (row.state == "created" and any(self.owns(row, token) for token in leftovers))

    def remove(self, cid: str) -> Answer:
        """Never forced, so the engine itself refuses a container that runs."""
        return self.call("container", "rm", "--volumes", cid)


def container_name(token: str) -> str:
    return f"boxa-admit-{token[:12]}"


# ------------------------------------------------------------------ recovery


@dataclass(frozen=True)
class Verdict:
    kind: str  # free, running, held
    text: str
    ran: bool = False
    exit_code: Optional[int] = None
    stuck: bool = False  # the engine did not help, three in a row end the look


class Admission:
    def __init__(self, options: argparse.Namespace) -> None:
        self.options = options
        self.slot = Slot(identity.project_key())
        self.engine = Engine(options.engine_timeout, self.slot.project)

    # `settle` watches one run until its fate is proven or the time is up. The
    # launcher, `recheck` and `withdraw` all use it, so there is one set of rules.
    def settle(self, token: str, wait: float, withdraw: bool = False, refused: bool = False) -> Verdict:
        deadline = time.monotonic() + wait
        if withdraw:
            self._fence(token)
        stuck = 0
        while True:
            slot = self.slot.load()
            if slot.get("token") != token:
                return Verdict("free", "another client recorded its end", True)
            if slot["phase"] == "withdrawn" and slot["fencedFrom"] == "reserved":
                return self._free(token, "never started, no request to the engine was allowed before the withdrawal")
            if slot["phase"] == "reserved":
                verdict = Verdict("held", "no request to the engine was allowed yet, its launcher may still be preparing")
            else:
                seen = self.engine.look(token, slot.get("id"), slot["engine"])
                verdict = self._judge(slot, seen, refused or time.monotonic() >= deadline, refused)
                if verdict is None:
                    continue
            stuck = stuck + 1 if verdict.stuck else 0
            if verdict.kind == "free" or stuck >= 3 or time.monotonic() >= deadline:
                return verdict
            time.sleep(self.options.poll)

    def _fence(self, token: str) -> None:
        for phase in FENCEABLE:
            try:
                self.slot.advance(token, (phase,), "withdrawn", fencedFrom=phase)
                return
            except Lost:
                continue

    def _free(self, token: str, text: str, ran: bool = False, code: Optional[int] = None, leftover: bool = False) -> Verdict:
        try:
            self.slot.release(token, leftover)
        except Lost:
            pass  # another client proved the same end first
        return Verdict("free", text, ran, code)

    def _judge(self, slot: dict[str, Any], seen: Seen, last: bool, refused: bool) -> Optional[Verdict]:
        """One observation against the record. None asks for another look at once."""
        token, phase = slot["token"], slot["phase"]
        asked = "starting" in (phase, slot.get("fencedFrom"))
        never = "no start was seen and none can follow" if asked else "never started"
        if seen.state in ("unknown", "foreign"):
            return Verdict("held", seen.reason, stuck=True)
        if seen.state in ENDED:
            return self._finish(slot, seen)
        if seen.state == "absent":
            if slot.get("id"):
                if phase in ("running", "cleaning"):
                    return self._free(token, "the Inner container is gone", True, slot.get("exitCode"))
                return self._free(token, f"{never}, the Inner container is gone")
            if phase == "withdrawn" and last:
                # The fence is the proof here, not the time that passed.
                return self._free(
                    token,
                    "never started and cannot start any more"
                    + ("" if refused else ". A container of this run may still appear, `recheck` removes it"),
                    leftover=not refused,
                )
            return Verdict("held", "the engine does not know a container of this run yet, a late one is possible")
        if seen.state == "created":
            if phase == "withdrawn":
                removed = self.engine.remove(seen.id)
                after = self.engine.look(token, seen.id, slot["engine"])
                if after.state == "absent":
                    return self._free(token, f"{never}, its Inner container was removed")
                if after.state not in ("unknown", "foreign", "created", "removing"):
                    return None  # a late start came first
                reason = after.reason or removed.reason
                return Verdict("held", f"the removal of {seen.id} is not confirmed: {reason}", stuck=True)
            if phase == "starting":
                return Verdict("held", "a start was requested, the container has not started yet and still may")
            return Verdict("held", f"the Inner container {seen.id} exists and has not started")
        if seen.state == "removing":
            return Verdict("held", f"the removal of {seen.id} is in progress")
        # running, paused, restarting: the work is there, whatever the record says.
        if phase != "running":
            try:
                self.slot.advance(token, (*FENCEABLE, "withdrawn", "cleaning"), "running", id=seen.id)
            except Lost:
                return None
        return Verdict("running", f"the Inner container {seen.id} is {seen.state}", True)

    def _finish(self, slot: dict[str, Any], seen: Seen) -> Optional[Verdict]:
        """The work has ended. The slot stays held until the removal is confirmed."""
        token, code = slot["token"], slot.get("exitCode")
        if slot["phase"] != "cleaning":
            answer = self.engine.call("container", "inspect", "--format", "{{.State.ExitCode}}", seen.id)
            code = int(answer.out) if answer.ok and answer.out.strip().isdigit() else None
            logs = self.engine.call("container", "logs", "--tail", str(self.options.tail), seen.id)
            sys.stdout.write(logs.out)
            sys.stdout.flush()
            sys.stderr.write(logs.err)
            try:
                self.slot.advance(token, (*FENCEABLE, "withdrawn", "running"), "cleaning", id=seen.id, exitCode=code)
            except Lost:
                return None
        removed = self.engine.remove(seen.id)
        after = self.engine.look(token, seen.id, slot["engine"])
        if after.state == "absent":
            return self._free(token, "the Inner container ended and was removed", True, code)
        if after.state not in ("unknown", "foreign", "removing", *ENDED):
            return None
        reason = after.reason or removed.reason
        return Verdict("held", f"the work ended, the removal of {seen.id} is not confirmed: {reason}", True, code, True)

    # ------------------------------------------------------------------- run

    def measure(self, point: str) -> tuple[int, str]:
        """(0, "") when the demand fits now, else an exit code and a report line."""
        options = self.options
        try:
            memory = read_memory(os.environ.get(CGROUP_DIR_ENV) or "/sys/fs/cgroup")
        except BadReading as exc:
            return exc.code, f"{exc.word} {point}: {exc}"
        missing = shortfall(memory, options.demand, options.reserve_percent)
        numbers = (
            f"{point}: limit={memory.limit} raw={memory.raw} deductible={memory.deductible} "
            f"effective={memory.effective} headroom={memory.headroom} demand={options.demand} "
            f"reserve={reserve_bytes(memory.limit, options.reserve_percent)} ({options.reserve_percent}%)"
        )
        if missing > 0:
            return EXIT_NO_CAPACITY, f"NO-CAPACITY {numbers} missing={missing}"
        say("FITS", numbers)
        return 0, ""

    def reserve(self, record: dict[str, Any]) -> tuple[int, str]:
        """Measure and take the slot, again and again until the one deadline."""
        deadline = time.monotonic() + self.options.wait
        told = False
        while True:
            holder: Optional[dict[str, Any]] = self.slot.load()
            code, text = 0, ""
            if holder and holder["phase"] == "free":
                code, text = self.measure("before-reserve")
                if code == 0:
                    holder = self.slot.reserve(record)
                    if holder is None:
                        return 0, ""
            if code not in (0, EXIT_NO_CAPACITY):
                return code, text
            if code == 0:
                code, text = EXIT_BUSY, f"BUSY the slot of this Project is {describe(holder or {})}"
            left = deadline - time.monotonic()
            if left <= 0:
                return code, text
            if not told:
                say("WAITING", text)
                told = True
            time.sleep(min(self.options.poll, left))

    def run(self) -> int:
        options = self.options
        generation = identity.container_run_id()
        if generation == identity.UNKNOWN_RUN_ID:
            raise StateError("the Container run id is unknown, a run could not be bound to this Box")
        token = secrets.token_hex(16)
        launcher = {"pid": os.getpid(), "startTime": procs.process_start_time(os.getpid())}
        record = {
            "token": token, "generation": generation, "launcher": launcher, "reservedAt": int(time.time()),
            "demand": options.demand, "reservePercent": options.reserve_percent,
        }  # fmt: skip
        code, text = self.reserve(record)
        if code:
            say(text)
            if code == EXIT_BUSY:
                say("HINT", "nothing was started. `admit.py recheck` asks the engine about the run that holds the slot")
            return code
        say("RESERVED", f"token={token}")

        code, text = self.measure("before-setup")
        if code:
            return self.back_out(token, code, text)
        engine_id = self.engine.identity()
        rows, reason = self.engine.project_rows() if engine_id.ok else (None, engine_id.reason)
        if rows is None:
            return self.back_out(token, EXIT_ENGINE, f"ENGINE-UNAVAILABLE nothing was requested: {reason}")
        leftovers = self.slot.load().get("leftovers", [])
        for row in rows:
            if not self.engine.harmless(row, leftovers):
                return self.back_out(
                    token, EXIT_BUSY, f"BUSY the Inner container {row.id} of this Project is {row.state} without a record"
                )
            say("LEFTOVER", f"{row.id} is {row.state} and does not run, see `admit.py recheck`")

        # Every request is recorded before it is sent. A withdrawn or replaced
        # run fails here and sends nothing.
        try:
            self.slot.advance(token, ("reserved",), "creating", launcher=True, engine=engine_id.out.strip())
        except Lost as exc:
            say("NOT-STARTED", f"nothing was requested: {exc}")
            return EXIT_NOT_STARTED
        answer = self.engine.call(*self.create_arguments(token, generation))
        cid = answer.out.strip()
        if not answer.ok or not FULL_ID.fullmatch(cid):
            found = self.await_container(token, engine_id.out.strip(), answer.refused)
            if found.state == "absent" and answer.refused:
                return self.back_out(token, EXIT_NOT_STARTED, f"NOT-STARTED {answer.reason}", refused=True)
            if found.state != "created":
                return self.uncertain(token, f"the reply to `create` was lost: {answer.reason}")
            cid = found.id
            say("RECOVERED", f"the reply to `create` was lost, the engine shows {cid} with the token of this run")
        try:
            self.slot.advance(token, ("creating",), "created", launcher=True, id=cid)
            code, text = self.measure("before-start")
            if code:
                return self.back_out(token, code, text)
            self.slot.advance(token, ("created",), "starting", launcher=True)
        except Lost as exc:
            return self.discard(token, cid, engine_id.out.strip(), str(exc))
        answer = self.engine.call("container", "start", cid)
        if answer.ok:
            say("ADMITTED", f"token={token} container={cid}")
            try:
                self.slot.advance(token, ("starting",), "running")
            except Lost:
                pass  # another client already saw it run or end
        elif answer.refused:
            # Its removal without force is refused if the container runs after all.
            verdict = self.settle(token, options.settle, withdraw=True)
            if verdict.kind == "free" and not verdict.ran:
                say("NOT-STARTED", f"{answer.reason} ({verdict.text})")
                return EXIT_NOT_STARTED
            if verdict.kind != "running":
                return self.report(token, verdict)
        else:
            say("LOST-REPLY", f"`start` {cid}: {answer.reason}. It is not sent again")
            verdict = self.settle(token, options.settle)
            if verdict.kind != "running":
                return self.report(token, verdict)
        return self.report(token, self.settle(token, options.follow))

    def create_arguments(self, token: str, generation: str) -> list[str]:
        options = self.options
        arguments = [
            "container", "create", "--pull", "never", "--restart", "no", "--name", container_name(token),
            "--label", f"{LABEL}.token={token}", "--label", f"{LABEL}.project={self.slot.project}",
            "--label", f"{LABEL}.generation={generation}", "--network", options.network,
        ]  # fmt: skip
        for bind in options.bind:
            arguments += ["--volume", bind]
        if options.workdir:
            arguments += ["--workdir", options.workdir]
        return [*arguments, options.image, *options.command]

    def await_container(self, token: str, engine_id: str, once: bool) -> Seen:
        deadline = time.monotonic() + self.options.settle
        while True:
            seen = self.engine.look(token, None, engine_id)
            if once or seen.state not in ("absent", "unknown") or time.monotonic() >= deadline:
                return seen
            time.sleep(self.options.poll)

    def back_out(self, token: str, code: int, text: str, refused: bool = False) -> int:
        """Gives the slot back for a run that was never started."""
        say(text)
        verdict = self.settle(token, self.options.settle, withdraw=True, refused=refused)
        if verdict.kind != "free":
            return self.report(token, verdict)
        say("FREE", verdict.text)
        return code

    def discard(self, token: str, cid: str, engine_id: str, reason: str) -> int:
        """The slot went away before the start. Only the own container is touched."""
        text = f"{reason}. No start was requested."
        seen = self.engine.look(token, cid, engine_id)
        if seen.state == "created":
            self.engine.remove(cid)
            seen = self.engine.look(token, cid, engine_id)
        gone = seen.state == "absent"
        if gone:
            self.slot.forget_leftover(token)
        say("NOT-STARTED", f"{text} {'Its container is gone' if gone else f'Its container {cid} may still exist'}")
        return EXIT_NOT_STARTED

    def uncertain(self, token: str, text: str) -> int:
        say("UNCERTAIN", f"{text}. The slot stays held by {token}")
        say("HINT", f"look again: admit.py recheck --wait 30. Give up a run that has not started: "
            f"admit.py withdraw --token {token}")  # fmt: skip
        return EXIT_UNCERTAIN

    def report(self, token: str, verdict: Verdict) -> int:
        if verdict.kind == "running":
            say("RUNNING", f"{verdict.text}. The slot stays held by {token}, wait with: admit.py recheck --wait 500")
            return EXIT_RUNNING
        if verdict.kind == "held":
            return self.uncertain(token, verdict.text)
        if not verdict.ran:
            say("NOT-STARTED", verdict.text)
            return EXIT_NOT_STARTED
        code = verdict.exit_code
        known = "unknown" if code is None else code
        say("FINISHED", f"exit code {known}, {verdict.text}. This run no longer holds the slot")
        return EXIT_RESULT_UNKNOWN if code is None else code

    # -------------------------------------------------------------- recovery

    def recheck(self, withdraw: bool = False) -> int:
        slot = self.slot.load()
        if slot["phase"] == "free":
            return self.recheck_free(slot)
        token = slot["token"]
        if withdraw and not token.startswith(self.options.token):
            raise StateError(f"the slot is {describe(slot)}, not by {self.options.token}")
        if slot["generation"] != identity.container_run_id():
            say("NOTE", "the record comes from another run of this Box or the run id is unknown, the engine decides")
        code = self.report(token, self.settle(token, self.options.wait, withdraw))
        return code if code in (EXIT_RUNNING, EXIT_UNCERTAIN) and self.slot.load().get("token") == token else 0

    def recheck_free(self, slot: dict[str, Any]) -> int:
        """Removes late containers of withdrawn runs, reports every other one."""
        rows, reason = self.engine.project_rows()
        if rows is None:
            say("FREE", f"by the record. The engine did not answer: {reason}")
            return EXIT_ENGINE
        code = 0
        for row in rows:
            harmless = self.engine.harmless(row, slot.get("leftovers", []))
            if harmless and row.state == "created":
                self.engine.remove(row.id)
                left, _ = self.engine.rows(f"id={row.id}")
                if left == []:
                    self.slot.forget_leftover(row.token)
                    say("REMOVED", f"the never started container {row.id} of the withdrawn run {row.token}")
                    continue
            say("LEFTOVER", f"{row.id} is {row.state}, it was not touched")
            if not harmless:
                code = EXIT_UNCERTAIN
        say("FREE" if code == 0 else "UNCERTAIN", "the record holds no run")
        return code

    def status(self) -> int:
        slot = self.slot.load()
        say("STATUS", f"the slot of this Project is {describe(slot)}")
        if slot["phase"] == "free":
            return 0
        launcher = slot["launcher"]
        alive = slot["generation"] == identity.container_run_id() and procs.is_alive(launcher["pid"], launcher["startTime"])
        say("STATUS", f"reserved at {slot['reservedAt']}, demand {slot['demand']}. Its launcher is "
            f"{'alive' if alive else 'not seen'}, which proves nothing about the run")  # fmt: skip
        return EXIT_BUSY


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
    raise Interrupted(number)


def main() -> int:
    arguments, command = sys.argv[1:], []
    if "--" in arguments:
        cut = arguments.index("--")
        arguments, command = arguments[:cut], arguments[cut + 1 :]
    top = parser()
    options = top.parse_args(arguments)
    if (options.verb == "run") != bool(command):
        top.error("`run` needs a command after `--`, the other verbs take none")
    options.command = command
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, interrupt)
    try:
        admission = Admission(options)
        if options.verb == "run":
            return admission.run()
        if options.verb == "measure":
            code, text = admission.measure("now")
            if code:
                say(text)
            return code
        if options.verb == "status":
            return admission.status()
        return admission.recheck(withdraw=options.verb == "withdraw")
    except (StateError, identity.IdentityError) as exc:
        say("STATE", f"{exc}. Look with: admit.py status")
        return EXIT_STATE
    except Interrupted as exc:
        say("INTERRUPTED", "only this client ended. If the slot is held, it stays held, look with: admit.py status")
        return 128 + int(exc.args[0])


if __name__ == "__main__":
    sys.exit(main())
