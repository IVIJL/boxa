"""The supervisor of one start of one enrolled run, as a model (issue 09).

    <SUPERVISOR> --max-runtime S --grace S --after-grace kill|leave -- COMMAND...

It would be the first process of the dedicated container and the parent of COMMAND.
THE DECISION HERE IS REAL CODE, THE PROCESS SIDE IS SIMULATED: the clock, the child and
the report are handed in. Nothing in this file starts, signals or waits for a process,
and no image has a program at SUPERVISOR. `fake_docker.py` plays the processes.

What it may do comes from its own arguments and its own clock, in one process. It never
reads a file to decide, so no file can permit a stop. The report is only written.

The bounds of the contract and the shape of the report are defined here once, and the
client `enrolled.py` imports them.
"""

from __future__ import annotations

import json
import os
import re
import stat
from contextlib import suppress
from typing import Any, Callable, Optional

SECOND = 10**9
SUPERVISOR = "/usr/local/libexec/boxa-limit"
TARGET = "/run/boxa-limit"  # where the report directory of the run is bound
RUNTIME, GRACE, AFTER = (1, 604800), (1, 3600), ("kill", "leave")
STAGES = {"graceful": "TERM", "forced": "KILL"}
NOT_RUN = 125  # the supervisor did not run the command
REPORT, DRAFT, AGAIN = "report.json", "report.new", "again"
FILE_LIMIT = 4096


# ------------------------------------------------------------------- arguments


def whole(text: str, bounds: tuple[int, int]) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,9}", text) or not bounds[0] <= int(text) <= bounds[1]:
        raise ValueError(f"not a whole number from {bounds[0]} to {bounds[1]}")
    return int(text)


def runtime(text: str) -> int:
    return whole(text, RUNTIME)


def grace(text: str) -> int:
    return whole(text, GRACE)


def invocation(contract: dict[str, Any]) -> list[str]:
    """What stands before the command of an enrolled run."""
    return [SUPERVISOR, "--max-runtime", str(contract["maxRuntime"]), "--grace", str(contract["grace"]),
            "--after-grace", contract["afterGrace"], "--"]  # fmt: skip


def arguments(words: list[str]) -> tuple[dict[str, Any], list[str]]:
    """The contract and the command. Every other form is a ValueError."""
    if len(words) < 8 or words[0:7:2] != ["--max-runtime", "--grace", "--after-grace", "--"] or words[5] not in AFTER:
        raise ValueError("use --max-runtime S --grace S --after-grace kill|leave -- COMMAND...")
    return {"maxRuntime": runtime(words[1]), "grace": grace(words[3]), "afterGrace": words[5]}, words[7:]


# ---------------------------------------------------------------- closed shapes


def count(low: int, high: int = 1 << 63) -> Callable[[Any], bool]:
    return lambda value: type(value) is int and low <= value <= high


def one_of(*words: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in words


# A tuple means: this or null. Nothing else may be in the file.
WALL = count(0, 1 << 40)
CONTRACT = {"maxRuntime": count(*RUNTIME), "grace": count(*GRACE), "afterGrace": one_of(*AFTER)}
# One stop: when its intent was made, as nanoseconds since the start of the work and as wall time in
# seconds, and `sent`, when the signal call had returned. Without `sent` it is an intent, not a signal.
STOP = {"elapsed": count(0), "at": WALL, "sent": (count(0),)}
SHAPE = {
    "version": count(2, 2), "contract": CONTRACT, "began": WALL, "graceful": (STOP,), "forced": (STOP,),
    "fault": (one_of("clock"),), "end": (count(0, 255),),
}  # fmt: skip


def wrong(value: Any, shape: Any, name: str) -> list[str]:
    """The names of all missing or unusable fields. An unknown name is never repeated."""
    if isinstance(shape, tuple):
        return [] if value is None else wrong(value, shape[0], name)
    if not isinstance(shape, dict):
        return [] if shape(value) else [name]
    if not isinstance(value, dict):
        return [name]
    found = [f"{name}.{key}" for key in shape if key not in value] + [f"{name} has an unknown field"] * bool(set(value) - set(shape))
    return found + [bad for key in shape if key in value for bad in wrong(value[key], shape[key], f"{name}.{key}")]


def contradictions(contract: dict[str, Any], graceful: Any, forced: Any) -> list[str]:
    """Stops that this contract could not have permitted at that time."""
    found = []
    if graceful and graceful["elapsed"] < contract["maxRuntime"] * SECOND:
        found.append("graceful.elapsed")
    if forced and (not graceful or graceful["sent"] is None or contract["afterGrace"] != "kill"
                   or forced["elapsed"] - graceful["sent"] < contract["grace"] * SECOND):  # fmt: skip
        found.append("forced")
    return found + [f"{name}.sent" for name, stop in (("graceful", graceful), ("forced", forced))
                    if stop and stop["sent"] is not None and stop["sent"] < stop["elapsed"]]  # fmt: skip


def check(data: Any, contract: dict[str, Any]) -> dict[str, Any]:
    """The same report, or ValueError. `contract` is the one that was enrolled."""
    found = wrong(data, SHAPE, "report")
    if not found:
        found = contradictions(data["contract"], data["graceful"], data["forced"])
        found += ["contract"] if data["contract"] != contract else []
    if found:
        raise ValueError(f"missing, wrong or contradicting: {', '.join(found)[:200]}")
    return data


# --------------------------------------------------------------- report directory


class ReportFile:
    """The writing side. Its three names are the only ones it uses in the directory."""

    def __init__(self, directory: str) -> None:
        self.report, self.draft, self.marker = (os.path.join(directory, name) for name in (REPORT, DRAFT, AGAIN))

    def _draft(self, data: dict[str, Any]) -> None:
        with open(self.draft, "w", encoding="ascii") as fh:
            json.dump(data, fh)
            fh.flush()
            os.fsync(fh.fileno())

    def create(self, data: dict[str, Any]) -> None:
        """Exclusive, and complete from the first moment a reader can see it."""
        self._draft(data)
        try:
            os.link(self.draft, self.report)
        finally:
            os.unlink(self.draft)

    def write(self, data: dict[str, Any]) -> None:
        self._draft(data)
        os.replace(self.draft, self.report)

    def again(self) -> None:
        with suppress(OSError):
            os.close(os.open(self.marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


def read(directory: str, contract: dict[str, Any]) -> tuple[Optional[dict[str, Any]], bool]:
    """The reading side: the report or None, and whether a second start left its marker.

    The run can write into this directory, so the client follows no link, waits for no
    pipe, reads a bounded part and repeats no content. ValueError when it is not usable.
    """
    try:
        again = True
        try:
            os.lstat(os.path.join(directory, AGAIN))
        except FileNotFoundError:
            again = False
        try:
            fd = os.open(os.path.join(directory, REPORT), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None, again
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("not a regular file")
            text = fh.read(FILE_LIMIT)
    except OSError as exc:
        raise ValueError(f"not readable: {exc.strerror}") from None
    if len(text) >= FILE_LIMIT:
        raise ValueError("too long")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("not JSON") from None
    return check(data, contract), again


def clean(directory: str) -> None:
    """After the end is on file. Anything the run itself left there stays."""
    for name in (REPORT, DRAFT, AGAIN):
        with suppress(OSError):
            os.unlink(os.path.join(directory, name))
    with suppress(OSError):
        os.rmdir(directory)


# --------------------------------------------------------------------- decision


def decide(contract: dict[str, Any], elapsed: int, graceful: Optional[dict[str, Any]],
           forced: Optional[dict[str, Any]]) -> Optional[str]:  # fmt: skip
    """The stage that is due now for a child that still lives. The only source of a stop.

    `elapsed` is nanoseconds since the start of the work. The last two are the stops that
    this supervisor made itself. The grace needs a TERM that is known to be sent.
    """
    if graceful is None:
        return "graceful" if elapsed >= contract["maxRuntime"] * SECOND else None
    if graceful["sent"] is None or forced or contract["afterGrace"] != "kill":
        return None
    return "forced" if elapsed - graceful["sent"] >= contract["grace"] * SECOND else None


class Supervisor:
    """One start. `begin` once, then `step` again and again until it gives an exit code.

    clock   nanoseconds that never go back, wall is for people only
    child   `start()`, `poll()` gives None or the exit code, `signal(name)`. Only its own child
    report  `create(data)`, `write(data)`, `again()`
    """

    def __init__(self, contract: dict[str, Any], clock: Any, wall: Any, child: Any, report: Any) -> None:
        self.contract, self.clock, self.wall, self.child, self.report = contract, clock, wall, child, report
        self.first = self.last = 0
        self.broken = False  # a fault of the clock, it lasts for the rest of this start
        self.behind = False  # the report does not say yet that a signal was sent
        self.data: dict[str, Any] = {}  # what this process did itself, never read back

    def begin(self) -> Optional[int]:
        """Runs the command, or gives NOT_RUN. No start works without a record of it."""
        self.now()  # a clock that is faulty from the first moment is on record too
        self.data = {"version": 2, "contract": self.contract, "began": self.wall(), "graceful": None, "forced": None,
                     "fault": "clock" if self.broken else None, "end": None}  # fmt: skip
        try:
            self.report.create(self.data)
        except FileExistsError:  # an earlier start used this contract
            self.report.again()
            return NOT_RUN
        except OSError:
            return NOT_RUN
        self.child.start()
        self.first = self.now()  # only now, the record may have been slow and is not runtime
        return None

    def step(self) -> Optional[int]:
        code = self.child.poll()
        if code is not None:  # first of all, so an ended child gets nothing
            return self.over(code)
        now = self.now()
        if self.broken:
            if self.data["fault"] is None:
                self.save(fault="clock")
            return None
        if self.behind:
            self.behind = not self.save()
        stage = decide(self.contract, now - self.first, self.data["graceful"], self.data["forced"])
        # The intent is on disk before the signal. Without it nothing is signalled.
        if not stage or not self.save(**{stage: {"elapsed": now - self.first, "at": self.wall(), "sent": None}}):
            return None
        self.now()  # the write may have been slow, so the clock and the child are checked again
        code = self.child.poll()
        if code is not None:
            return self.over(code)
        if self.broken:
            return None
        try:
            self.child.signal(STAGES[stage])
        except OSError:
            return None  # nobody knows whether it arrived, so it is not repeated and nothing harder follows
        # The grace begins here. This process knows it, also when the report cannot say it yet. If the
        # clock fails right now, this is its last good reading and no decision follows any more.
        self.data[stage]["sent"] = self.now() - self.first
        self.behind = not self.save()
        return None

    def over(self, code: int) -> int:
        self.save(end=code)
        return code

    def now(self) -> int:
        try:
            value = self.clock()
        except (OSError, ValueError):
            value = None
        if type(value) is not int or value < self.last:
            self.broken = True
        else:
            self.last = value
        return self.last

    def save(self, **fields: Any) -> bool:
        data = {**self.data, **fields}
        try:
            self.report.write(data)
        except OSError:
            return False
        self.data = data
        return True
