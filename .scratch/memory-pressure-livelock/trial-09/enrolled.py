#!/usr/bin/env -S python3 -IB
"""Trial of one runtime contract for one enrolled disposable run (issue 09).

    enrolled.py run --demand 3G --image IMAGE --max-runtime S --grace S
                    --after-grace kill|leave [options of admit.py] -- COMMAND...
    enrolled.py status | recheck | withdraw --token TOKEN

It is the admission of issue 08 (`admit.py`, imported and not changed) plus a contract
that reaches one start of the container at its creation. The only thing that may end the
work is the supervisor inside that start, see `limit.py`. NO IMAGE HAS THAT SUPERVISOR,
so this program works against the fake engine of the tests only.

THIS CLIENT NEVER SENDS A STOP. A request with a container ID can reach another start of
the container than the one that was verified. So it only observes the run, warns, and
reads the result and cleans up for a start that it can prove. See RESULTS.md. It is a
trial: not installed, no existing command, Job or service uses it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Iterator, NamedTuple, Optional

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trial-08")]
import admit  # noqa: E402
import limit  # noqa: E402
from admit import Contended, Lost, Record, Sample, Seen, StateError, Verdict  # noqa: E402
from limit import SECOND, STAGES, count, one_of  # noqa: E402

EXIT_CANCELLED = 88
FACTS = "{{.Id}}\t{{.Created}}\t{{.State.Status}}\t{{.State.StartedAt}}\t{{.State.ExitCode}}"
CONTRACT_LABEL, REQUIRED = f"{admit.LABEL}.contract", "required"  # on every enrolled container, for its whole life
NEEDS = f'{{{{.Id}}}}\t{{{{index .Config.Labels "{CONTRACT_LABEL}"}}}}'
LATE = 30  # seconds after which a missing act of the supervisor is worth a word
base_say, base_parser = admit.say, admit.parser
current: Optional["Enrolled"] = None  # the one client of this process


def say(word: str, text: str = "") -> None:
    """The words of 08, but a hint must name the program that knows the contract."""
    if word == "INTERRUPTED" and current and current.last:
        text += (". The interruption itself stops nothing. If this run has started, its own supervisor keeps the deadline "
                 "without any client, so the run can still be ended by its contract")  # fmt: skip
    base_say(word, text.replace("admit.py", "enrolled.py"))


def wall() -> int:
    """Seconds, for warnings only."""
    return int(time.time())


def seconds(nanoseconds: int) -> str:
    return f"{nanoseconds / SECOND:.1f} s"


# ------------------------------------------------------------ times of the engine


class Moment(NamedTuple):
    second: int  # since the zero time of the engine
    fraction: str  # nine digits, as the engine gave them


NEVER = Moment(0, "0" * 9)  # the start time of a container that never started
YEAR_1970 = 62135596800


def moment(text: Any) -> Optional[Moment]:
    """A real calendar time from 1970 on, NEVER for the zero time, None for anything else."""
    match = isinstance(text, str) and re.fullmatch(
        r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(?:Z|([+-])(\d\d):(\d\d))", text, re.ASCII)  # fmt: skip
    if not match or int(match[9] or 0) > 23 or int(match[10] or 0) > 59:
        return None
    try:
        local = (datetime(*map(int, match.groups()[:6])) - datetime(1, 1, 1)) // timedelta(seconds=1)
    except ValueError:
        return None
    offset = (int(match[9]) * 3600 + int(match[10]) * 60) * (-1 if match[8] == "-" else 1) if match[8] else 0
    found = Moment(local - offset, (match[7] or "").ljust(9, "0"))
    if found.fraction == NEVER.fraction and 0 in (local, found.second):
        return NEVER
    return found if found.second >= YEAR_1970 else None


# ---------------------------------------------------------------- contract file


def _word(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[!-~]{1,64}", value))


def _stamp(value: Any) -> bool:
    return moment(value) not in (None, NEVER)


OUTCOME = {
    "word": one_of("CANCELLED", "FINISHED", "RESULT-UNKNOWN", "NOT-STARTED"), "exitCode": (count(0, 255),),
}  # fmt: skip
STOPS = {stage: (limit.STOP,) for stage in STAGES}  # copied from the report at the end
LAST = {"token": admit.CHECKS["token"], "contract": limit.CONTRACT, **STOPS, "outcome": (OUTCOME,)}
RUN = {
    **LAST, "project": _word, "generation": _word, "engine": (_word,), "id": (admit.CHECKS["id"],), "created": (_stamp,),
    "startedAt": (_stamp,), "startChanged": lambda value: type(value) is bool,
}  # fmt: skip
FILE = {"version": count(3, 3), "run": (RUN,), "lastStop": (LAST,)}


def sent(entry: dict[str, Any], stage: str) -> bool:
    """A stop that was only intended is no stop."""
    return bool(entry[stage]) and entry[stage]["sent"] is not None


def contradictions(run: dict[str, Any]) -> list[str]:
    """Fields that are fine alone but not together."""
    found = limit.contradictions(run["contract"], run["graceful"], run["forced"])
    outcome = run["outcome"]
    if outcome and (outcome["word"] == "CANCELLED" and not sent(run, "graceful")
                    or (outcome["word"] in ("CANCELLED", "FINISHED")) != (outcome["exitCode"] is not None)):  # fmt: skip
        found.append("outcome")
    return found


def check(data: Any) -> dict[str, Any]:
    """The same data, or ValueError. Used on every read and before every write."""
    found = limit.wrong(data, FILE, "file")
    if not found:
        found = [name for key in ("run", "lastStop") if data[key] for name in contradictions(data[key])]
        run = data["run"]
        if run:
            known = [run[key] is not None for key in ("engine", "id", "created")]
            found += ["id"] if any(known) != all(known) or (run["startedAt"] and not all(known)) else []
            if run["startChanged"] and run["outcome"] and run["outcome"]["word"] != "RESULT-UNKNOWN":
                found.append("outcome")
    if found:
        raise ValueError(f"missing, wrong or contradicting fields: {', '.join(found)[:200]}")
    return data


def active(data: dict[str, Any], token: Optional[str]) -> Optional[dict[str, Any]]:
    """The latest enrolled run, if it is this one."""
    return data["run"] if data["run"] and data["run"]["token"] == token else None


def earlier(data: dict[str, Any], token: Optional[str]) -> Optional[dict[str, Any]]:
    """The history entry, if it is about this run. That run is over."""
    return data["lastStop"] if data["lastStop"] and data["lastStop"]["token"] == token else None


class NotWritten(Contended):
    """The contract file could not be written. It still says what it said before."""


class Contracts:
    """`enrolled.json` beside the slot record. Every write is made under the lock of the slot.

    It keeps the latest enrolled run and, of the runs before it, only the last one that got
    a stop. Nothing in it can permit a stop. The slot record keeps its shape of 08.
    """

    def __init__(self, slot: admit.Slot) -> None:
        self.slot = slot
        self.path = os.path.join(slot.dir, "enrolled.json")

    def load(self) -> dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                return check(json.load(fh))
        except FileNotFoundError:
            return {"version": 3, "run": None, "lastStop": None}
        except (OSError, ValueError, RecursionError) as exc:
            slot = "held" if self.slot.load() else "unchanged"
            raise StateError(f"the contract file {self.path} is not usable ({exc}), so nothing is read, removed or released",
                             slot) from exc  # fmt: skip

    def _store(self, data: dict[str, Any]) -> None:
        temporary = None
        try:
            text = json.dumps(check(data), indent=1)
            if len(text) >= limit.FILE_LIMIT:
                raise ValueError(f"it would have {len(text)} bytes")
            fd, temporary = tempfile.mkstemp(prefix="enrolled.", dir=self.slot.dir)  # mode 0600
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temporary, self.path)
            temporary = None
        except (OSError, ValueError) as exc:
            raise NotWritten(f"cannot write {self.path}: {exc}") from exc
        finally:
            if temporary:
                os.unlink(temporary)

    def _lock(self) -> Any:
        return self.slot.lock(time.monotonic() + admit.QUICK)

    def agree(self, record: Record, run: dict[str, Any]) -> None:
        known = (("project", self.slot.project), ("generation", record.generation), ("engine", record.engine), ("id", record.id))
        differs = [name for name, value in known if None not in (value, run[name]) and value != run[name]]
        if differs:
            raise StateError(f"{self.path} and the slot record differ in {', '.join(differs)}, so nothing is read, removed or "
                             "released", "held")  # fmt: skip

    @contextmanager
    def own(self, token: str) -> Iterator[tuple[Record, dict[str, Any]]]:
        """Under the lock: the slot record and the contract, both of this run. Then the write."""
        with self._lock():
            record, data = self.slot._own(token), self.load()
            run = active(data, token)
            if run is None:
                raise Lost("this run has no contract on file")
            self.agree(record, run)
            yield record, run
            self._store(data)

    def enroll(self, token: str, contract: dict[str, Any]) -> dict[str, Any]:
        with self._lock():
            record, data = self.slot._own(token), self.load()
            if record.phase != "reserved":
                raise Lost(f"the slot is now {record}")
            old = data["run"]
            if old and sent(old, "graceful"):
                data["lastStop"] = {key: old[key] for key in LAST}
            data["run"] = {**dict.fromkeys(RUN), "token": token, "project": self.slot.project, "startChanged": False,
                           "generation": record.generation, "contract": contract}  # fmt: skip
            self._store(data)
            return data["run"]

    def identify(self, token: str, cid: str, created: str) -> None:
        """Binds the contract to one container, before its start is allowed."""
        with self.own(token) as (record, run):
            if record.phase != "created" or record.id != cid or run["id"]:
                raise Lost(f"the slot is now {record}")
            run.update(engine=record.engine, id=record.id, created=created)

    def bind(self, token: str, started: str) -> None:
        with self.own(token) as (_, run):
            run["startedAt"] = run["startedAt"] or started

    def mark_changed(self, token: str) -> None:
        with self.own(token) as (_, run):
            run["startChanged"] = True

    def close(self, token: str, outcome: dict[str, Any], stops: dict[str, Any]) -> None:
        """After the slot was given back. Only the client that did that comes here."""
        with self._lock():
            data = self.load()
            run = active(data, token)
            if run is None or run["outcome"]:
                raise Lost("another run is on file already")
            run.update(stops, outcome=outcome)
            self._store(data)


def proven(record: Record, run: dict[str, Any]) -> bool:
    """The result belongs to the bound start. A removal is requested only after that was verified."""
    return bool(run["startedAt"] and not run["startChanged"] and record.removal)


# ------------------------------------------------------------------- observation


class Facts(NamedTuple):
    id: str
    created: str
    state: str
    started: str
    exit: int


class Enrolled(admit.Admission):
    def __init__(self, options: argparse.Namespace) -> None:
        global current
        super().__init__(options)
        self.contracts = Contracts(self.slot)
        self.last: Optional[dict[str, Any]] = None  # the contract of this run as last seen
        self.sent_start = False  # this client is the launcher and has sent the start
        self.first: Optional[str] = None  # the start that its first verified look showed
        self.shown: Optional[dict[str, Any]] = None  # the report at the last verified look
        self.mine: Optional[dict[str, Any]] = None  # stops and outcome of the run that this client gave back
        self.word: Optional[str] = None  # the final outcome that was told
        self.told: set[str] = set()
        self.pressed, self.blind = False, ""
        self.plain_id = ""  # the container that is known to need no contract
        current = self

    def once(self, key: str, word: str, text: str) -> None:
        if key not in self.told:
            self.told.add(key)
            say(word, text)

    def contract(self) -> Optional[dict[str, Any]]:
        """The contract of the run of this client. None proves nothing, see `plain`."""
        run = active(self.contracts.load(), self.token)
        self.last = run or self.last
        return run

    def folder(self, token: Optional[str] = None) -> str:
        """The report directory of this run."""
        return os.path.join(self.slot.dir, str(token or self.token))

    def plain(self, record: Record, cid: str = "") -> Optional[Verdict]:
        """None when a run without a contract on file is a plain run of 08, so the rules of 08 apply.

        An enrolled run has two signs of its own that need no `enrolled.json`: its report directory,
        from before `create` until its outcome is on file, and a label of its container. One is enough.
        """
        enrolled = self.last is not None or os.path.lexists(self.folder())
        if not enrolled and cid and cid != self.plain_id:
            answer = self.engine.call("container", "inspect", "--format", NEEDS, cid)
            parts = answer.out.rstrip("\n").split("\t")
            if not answer.ok or len(parts) != 2 or parts[0] != cid or parts[1] not in ("", REQUIRED):
                text = ("no contract is on file for this run, and the engine did not say whether it needs one. Nothing was read, "
                        "removed or released")  # fmt: skip
                return replace(self._held(record, text, stuck=True, by_hand=True), exit_code=None)
            enrolled = parts[1] == REQUIRED
            self.plain_id = "" if enrolled else cid
        if not enrolled:
            return None
        now = self.slot.load()
        if now is None or now.token != record.token:
            return self._lost()  # it ended meanwhile, and a newer run took its place in the file
        if active(self.contracts.load(), record.token):
            raise Contended("the contract of this run was stored just now")
        raise StateError(f"the run in the slot was enrolled, but {self.contracts.path} has no contract for it. So its start cannot be "
                         "verified, and nothing is read, taken over, removed or released. A person decides", "held")  # fmt: skip

    def facts(self, cid: str) -> tuple[Optional[Facts], str]:
        """A fresh inspect, or a fixed word why not. The text of the engine goes nowhere."""
        answer = self.engine.call("container", "inspect", "--format", FACTS, cid)
        if not answer.ok:
            return None, "the engine refused `inspect`" if answer.refused else "no answer to `inspect`"
        parts = answer.out.strip().split("\t")
        if (len(parts) != 5 or not admit.FULL_ID.fullmatch(parts[0]) or not _stamp(parts[1]) or parts[2] not in admit.STATES
                or moment(parts[3]) is None or not re.fullmatch(r"[0-9]{1,3}", parts[4])):  # fmt: skip
            return None, "the answer to `inspect` has an unusable time or an unexpected shape"
        return Facts(*parts[:4], int(parts[4])), ""

    # ---------------------------------------------------- steps of the launcher

    def run(self) -> int:
        self.contracts.load()
        return super().run()

    def clear_to_create(self, engine: str) -> Record | int:
        options = self.options
        try:
            self.last = self.contracts.enroll(self.token, {
                "maxRuntime": options.max_runtime, "grace": options.grace, "afterGrace": options.after_grace})  # fmt: skip
            os.mkdir(self.folder(), 0o700)
        except (Contended, Lost, StateError, OSError) as exc:
            return self.not_started(f"nothing was requested, the contract was not stored: {exc}")
        return super().clear_to_create(engine)

    def not_started(self, text: str) -> int:
        return self.back_out(Sample("NOT-STARTED", admit.EXIT_NOT_STARTED, text))

    def create_arguments(self, token: str, generation: str) -> list[str]:
        """As in 08, plus the label, the report directory and the supervisor before the command."""
        arguments, command = super().create_arguments(token, generation), self.options.command
        *options, image = arguments[: len(arguments) - len(command)]
        return [*options, "--label", f"{CONTRACT_LABEL}={REQUIRED}", "--volume", f"{self.folder()}:{limit.TARGET}", image,
                *limit.invocation(self.last["contract"]), *command]  # fmt: skip

    def clear_to_start(self, record: Record) -> Optional[int]:
        facts, reason = self.facts(record.id)
        if facts and (facts.id, facts.state, moment(facts.started)) != (record.id, "created", NEVER):
            reason = "the engine shows another container or one that has been started"
        if not reason:
            try:
                self.contracts.identify(self.token, record.id, facts.created)
            except (Contended, Lost) as exc:
                reason = str(exc)
        if reason:
            return self.not_started(f"no start was requested, the contract has no verified target: {reason}")
        ended = super().clear_to_start(record)
        self.sent_start = ended is None
        return ended

    # ---------------------------------------------------------- one verified look

    def _step(self, record: Record, withdraw: bool, deadline: float) -> Verdict:
        run = self.contract()  # before the look, so that a late answer still finds out whose run it was
        without = self.plain(record) if run is None else None
        return without or super()._step(record, withdraw and not (run and run["startChanged"]), deadline)

    @staticmethod
    def identified(record: Record, seen: Seen) -> Record:
        """After a lost or refused reply to `create` only the look knows the ID, with all labels and the engine verified."""
        return record.with_container(seen.id) if seen.id and not record.id else record

    def _judge(self, record: Record, seen: Seen, deadline: float) -> Verdict:
        record, run = self.identified(record, seen), self.contract()
        if run is None:
            return self.plain(record, seen.id) or super()._judge(record, seen, deadline)
        self.contracts.agree(record, run)
        # `_remove` verifies too, so what goes straight there needs no second question.
        direct = seen.state in ("", "created", "removing") or (seen.state in admit.ENDED and record.phase == "cleaning")
        held = None if direct else self.unproven(record, seen.state, run)
        if held:
            return held
        verdict = super()._judge(record, seen, deadline)
        if verdict.kind == "running" and seen.state in admit.WORKING:
            verdict = self.watch(run, verdict)
            self.look_at_memory(record)  # it decides nothing
        return verdict

    def _remove(self, record: Record, seen: Seen, deadline: float) -> Verdict:
        record, run = self.identified(record, seen), self.contract()
        if run is None:
            return self.plain(record, seen.id) or super()._remove(record, seen, deadline)
        self.contracts.agree(record, run)
        return self.unproven(record, seen.state, run) or super()._remove(record, seen, deadline)

    def unproven(self, record: Record, state: str, run: dict[str, Any]) -> Optional[Verdict]:
        """None when the container still shows the start of this contract, else why nothing follows.

        A container in the state `created` must never have been started instead.
        """
        if run["startChanged"]:
            return self.changed(record, run)
        facts, reason = self.facts(record.id)
        if facts is None:
            return self.unverified(record, reason)
        try:
            self.shown, again = limit.read(self.folder(), run["contract"])
        except ValueError as exc:
            raise StateError(f"the report of the supervisor in {self.folder()} is not usable ({exc}), so nothing is read, removed "
                             "or released", "held") from None  # fmt: skip
        started, end = moment(facts.started), self.shown and self.shown["end"]
        if again or facts.id != record.id or (run["created"] and moment(facts.created) != moment(run["created"])) or (
                facts.state in admit.ENDED and end not in (None, facts.exit)):  # fmt: skip
            return self.changed(record, run)  # the last one: the report is about a start with another end
        if state == "created":
            if facts.state != "created":
                return self._held(record, "it has just changed its state, nothing was removed")
            return self.changed(record, run) if started != NEVER or self.shown else None
        if started == NEVER:
            return self.unverified(record, "the engine shows no start time for a container that was started")
        if run["startedAt"]:
            if started != moment(run["startedAt"]):
                return self.changed(record, run)
        elif self.sent_start and self.refused is None:
            # Only here a start becomes the start of the contract, also one that has ended.
            self.first = self.first or facts.started
            if started != moment(self.first):
                return self.changed(record, run)
            try:
                self.contracts.bind(record.token, self.first)
            except Contended as exc:
                self.once("bind", "NOTE", f"the start is not stored in the contract yet: {exc}")
                return self._held(record, "its start is not stored in the contract yet") if state in admit.ENDED else None
            run["startedAt"] = self.first
        elif state in admit.ENDED:
            return self.by_person(record, "it has ended, but its start was never bound to the contract, so nobody can tell whose "
                                  "result this is", "any start time, because no start was bound")  # fmt: skip
        if state in admit.ENDED and facts.state not in admit.ENDED:
            return self._held(record, "it has just changed its state, nothing was read or removed")
        return None

    def unverified(self, record: Record, reason: str) -> Verdict:
        return self._held(record, f"its start could not be verified: {reason}. Nothing was read, removed or released",
                          stuck=True, by_hand=True)  # fmt: skip

    def changed(self, record: Record, run: dict[str, Any]) -> Verdict:
        """The container no longer shows the start of this contract. That stays so for this token."""
        if not run["startChanged"]:
            run["startChanged"] = True  # `run` is also `self.last`
            try:
                self.contracts.mark_changed(record.token)
            except (Contended, Lost) as exc:
                say("NOTE", f"the contract file does not say yet that the start changed: {exc}")
        text = "the container shows another start or another identity than the contract of this run"
        if self.replayed or record.exitCode is not None:
            text += (". It changed after the result was read, so the output that was shown and the exit code on record cannot be "
                     "trusted")  # fmt: skip
        return self.by_person(record, text, f"StartedAt {run['startedAt'] or 'not bound'}")

    def by_person(self, record: Record, text: str, start: str) -> Verdict:
        """Nothing more is possible from here, now and for later clients."""
        created = self.last["created"] if self.last else None
        shape = "{{.Id}} {{.Created}} {{.State.Status}} {{.State.StartedAt}} {{.State.ExitCode}}"
        hints = (
            f"look yourself, read only: docker container inspect --format '{shape}' {record.id}",
            f"compare it with the contract: Created {created or 'not bound'}, {start}. A file `{limit.AGAIN}` in {self.folder()} "
            "also means a second start",
            "this trial has no built-in way out. A person decides what to keep. Once the container is gone, "
            "`enrolled.py recheck` gives the slot back with an unknown result",
        )
        return Verdict("held", f"{text}. No output is read, no exit code is taken over, nothing is sent, removed or released",
                       record.proof, "held", None, record.id, hints, final=True)  # fmt: skip

    def _held(self, record: Record, *args: Any, **options: Any) -> Verdict:
        """As in 08, but an exit code on record counts only for a proven start."""
        verdict = super()._held(record, *args, **options)
        return replace(verdict, exit_code=None) if self.last and not proven(record, self.last) else verdict

    # ------------------------------------------------------------------ warnings

    @staticmethod
    def agreed(run: dict[str, Any]) -> str:
        contract = run["contract"]
        return (f"The contract: at most {contract['maxRuntime']} s, then TERM, then {contract['grace']} s of grace, then "
                f"{'one KILL' if contract['afterGrace'] == 'kill' else 'nothing harder'}")  # fmt: skip

    @staticmethod
    def requested(entry: dict[str, Any]) -> str:
        """An intent alone is never told as a signal that was sent."""
        return " ".join(
            f"The supervisor of this start sent a {stage} stop ({name}) after {seconds(entry[stage]['sent'])}, its intent was "
            f"recorded at {admit.clock(entry[stage]['at'])}." if sent(entry, stage) else
            f"The supervisor of this start recorded the intent of a {stage} stop ({name}) at {admit.clock(entry[stage]['at'])}, "
            "but not that it was sent." for stage, name in STAGES.items() if entry[stage])  # fmt: skip

    def watch(self, run: dict[str, Any], verdict: Verdict) -> Verdict:
        """The run works. Every line here is only a word, the wall time decides nothing."""

        def more(text: str, final: bool = False) -> Verdict:
            return replace(verdict, text=f"{verdict.text}. {text}", final=final)

        if run["startedAt"] is None:
            if self.first:
                return more("Its start is not stored in the contract yet")
            text = "Its start was never bound to the contract, so its result cannot be told apart from that of a later start"
            self.once("unbound", "WARNING", f"{verdict.container}: {text}")
            return more(text)
        report, contract, at = self.shown, run["contract"], wall()
        graceful, forced = (report[stage] if report else None for stage in STAGES)
        if forced and at >= forced["at"] + LATE:
            return more(f"{self.requested(report)} It still works, a person decides", final=True)
        delay = (graceful["sent"] - graceful["elapsed"]) // SECOND if graceful and sent(report, "graceful") else 0
        waited = bool(graceful) and at >= graceful["at"] + delay + contract["grace"]
        if waited and not sent(report, "graceful"):
            return more(f"{self.requested(report)} It may not act any more, a person decides", final=True)
        if waited and contract["afterGrace"] == "leave":
            return more(f"{self.requested(report)} It ignored that, its grace is over and the contract allows nothing harder, a "
                        "person decides", final=True)  # fmt: skip
        if report and report["fault"]:
            self.once("fault", "WARNING", "the supervisor of this run cannot read its clock, so it does not end the run any more. "
                      "Nothing is sent from here")  # fmt: skip
        elif not forced:
            began = report["began"] if report else moment(run["startedAt"]).second - YEAR_1970
            due = graceful["at"] if graceful else began + contract["maxRuntime"]
            if at >= due + contract["grace"] + LATE:
                self.once("late", "WARNING", "the time of this run is over by the wall clock, but its supervisor has not acted. "
                          "Nothing is sent from here")  # fmt: skip
        if graceful:
            return more(f"{self.requested(report)} Its end is not verified yet")
        return more(f"{self.agreed(run)}. The supervisor inside the run keeps that deadline, no client is needed for it and "
                    "nothing is sent from here")  # fmt: skip

    def look_at_memory(self, record: Record) -> None:
        """Warns about the whole Project. Nothing here can reach a stop."""
        try:
            memory = admit.read_memory(admit.CGROUP)
        except admit.BadReading as exc:
            if self.blind != exc.word:
                say("WARNING", f"the memory of this Project cannot be judged: {exc.word}, {exc}. Nothing is stopped for it")
            self.blind = exc.word
            return
        self.blind = ""
        reserve = admit.reserve_bytes(memory.limit, record.reservePercent)
        pressed = memory.headroom < reserve
        if pressed != self.pressed:
            numbers = f"effective={memory.effective} headroom={memory.headroom} reserve={reserve} limit={memory.limit}"
            if pressed:
                say("WARNING", f"the reserve of this Project is in use: {numbers}. This is the whole Project, it cannot say "
                    "which process. Nothing is stopped for it, new heavy runs are refused meanwhile")  # fmt: skip
            else:
                say("CALM", f"the reserve of this Project is free again: {numbers}")
        self.pressed = pressed

    # --------------------------------------------------------- end and the result

    def _collect(self, cid: str) -> Optional[int]:
        """The exit code that the supervisor recorded for the command. That of the container is only a cross-check.

        The container also ends with 125 when its supervisor did not run the command. What the engine
        says about a failed `logs` is no output of the work.
        """
        if self.last is None:
            return super()._collect(cid)
        answer = self.engine.call("container", "inspect", "--format", "{{.State.ExitCode}}", cid)
        if not self.replayed:
            logs = self.engine.call("container", "logs", "--tail", str(self.options.tail), cid)
            if logs.ok:
                admit.replay(sys.stdout, logs.out)
                admit.replay(sys.stderr, logs.err)
                self.replayed = True
            else:
                reason = "the engine refused `logs`" if logs.refused else "no answer to `logs`"
                self.once("logs", "NOTE", f"{reason}, so the output of the run is not shown")
        end = self.shown["end"] if self.shown else None  # `unproven` read it in this look and compared it already
        if end is None:
            self.once("end", "NOTE", "its supervisor recorded no end of the command, so the exit code of the command is not known. "
                      "That of the container is not taken for it")  # fmt: skip
        return end if not answer.ok or answer.out.strip() == str(end) else None

    def _ended(self, record: Record, text: str, deadline: float) -> Verdict:
        run = self.contract()
        if run is None:
            return self.plain(record) or super()._ended(record, text, deadline)
        now = self.slot.load()  # another client may have requested the removal since the look
        trusted = proven(now if now and now.token == record.token else record, run)
        try:
            report, again = limit.read(self.folder(), run["contract"])
        except ValueError as exc:  # its container is gone, so it cannot hold the slot for ever
            say("NOTE", f"the report of the supervisor is not usable ({exc}), so the result is not known")
            report, again = None, True
        verdict = super()._ended(record, text, deadline)
        if verdict.kind != "ended":
            return verdict
        told = report is not None and report["end"] is not None and report["end"] == verdict.exit_code
        if run["startChanged"] or verdict.proof != "never" and (again or not trusted or not told):
            verdict = replace(verdict, proof="unknown", exit_code=None)
        if verdict.slot != "free":
            return verdict  # the client that gave it back tells the outcome
        stops = {stage: report[stage] if report else None for stage in STAGES}
        word = ("NOT-STARTED" if verdict.proof == "never" else "RESULT-UNKNOWN" if verdict.proof == "unknown"
                else "CANCELLED" if sent(stops, "graceful") else "FINISHED")  # fmt: skip
        self.mine = {**stops, "outcome": {"word": word, "exitCode": verdict.exit_code}}
        try:
            self.contracts.close(record.token, self.mine["outcome"], stops)
        except (Contended, Lost, StateError) as exc:
            say("NOTE", f"the contract file lacks the outcome of this run, the RESULT line has it: {exc}")
        else:
            limit.clean(self.folder())
        return verdict

    def filed(self) -> Optional[dict[str, Any]]:
        """What the file says about this run. Its outcome follows right after the slot was given back."""
        until = time.monotonic() + admit.QUICK
        with suppress(StateError):
            while True:
                data = self.contracts.load()
                entry = active(data, self.token) or earlier(data, self.token)
                if entry is None or entry["outcome"] or time.monotonic() >= until:
                    return entry
                record = self.slot.load()
                if record and record.token == self.token:
                    return entry
                time.sleep(0.02)
        return None

    def report(self, verdict: Verdict) -> int:
        entry = self.mine or self.filed()
        outcome = entry and entry["outcome"]
        if not outcome:
            return super().report(verdict)
        self.word, code = outcome["word"], outcome["exitCode"]
        if not self.mine:  # an old look must not contradict what is on file
            proof = {"NOT-STARTED": "never", "RESULT-UNKNOWN": "unknown"}.get(self.word, "ran")
            verdict = Verdict("ended", "another client finished the cleanup", proof, "unchanged", code,
                              verdict.container or (self.last or {}).get("id"))  # fmt: skip
        if entry["graceful"]:
            verdict = replace(verdict, text=f"{verdict.text}. {self.requested(entry)}")
        if self.word != "CANCELLED":
            return super().report(verdict)
        say("CANCELLED", f"exit code {code}, {verdict.text} It cannot be told whether the command had finished by itself")
        return admit.result("CANCELLED", verdict.slot, EXIT_CANCELLED, token=self.token, container=verdict.container,
                            stop="forced" if sent(entry, "forced") else "graceful", command_exit=code)  # fmt: skip

    # ------------------------------------------------------------------ recovery

    def recheck(self, withdraw: bool = False) -> int:
        self.contracts.load()
        code = super().recheck(withdraw)
        return code if self.word is None else {"CANCELLED": EXIT_CANCELLED, "RESULT-UNKNOWN": admit.EXIT_RESULT_UNKNOWN}.get(
            self.word, 0)  # fmt: skip

    def status(self) -> int:
        """The slot of 08 and the contract. No engine call, so it proves nothing about the run."""
        record, data = self.slot.load(), self.contracts.load()
        run = data["run"]
        holds = active(data, record.token) if record else None
        lacks = bool(record) and not holds and os.path.lexists(self.folder(record.token))
        if lacks:
            say("CONTRACT", "the run that holds the slot was enrolled, but its contract is not on file. No client reads its result or "
                "removes it, and its own supervisor may still end it")  # fmt: skip
        elif not holds:
            say("CONTRACT", "the run that holds the slot has none on file. Whether it needs one only the engine can say, "
                "`recheck` asks" if record else "none")  # fmt: skip
        if run:
            say("CONTRACT", f"{'the run in the slot' if holds else 'an earlier run'} {run['token']}. {self.agreed(run)}. "
                f"{'Bound to the start at ' + run['startedAt'] if run['startedAt'] else 'No start is bound'}")  # fmt: skip
            if run["startChanged"]:
                say("CONTRACT", "its container showed another start or another identity, so its result is not known")
            self.tell("OUTCOME", run)
        if data["lastStop"]:
            self.tell("LAST-STOP", data["lastStop"])
        if record and record.exitCode is not None and (lacks or holds and not proven(record, holds)):
            shown = replace(record, exitCode=None)  # not a proven one, so 08 does not get to show it
            self.slot.load = lambda: shown
        return super().status()

    def tell(self, word: str, entry: dict[str, Any]) -> None:
        outcome = entry["outcome"]
        if outcome or entry["graceful"]:
            code = "unknown" if not outcome or outcome["exitCode"] is None else outcome["exitCode"]
            say(word, f"run {entry['token']}: {outcome['word'] if outcome else 'not on file'}, exit code {code}. "
                f"{self.requested(entry)}")  # fmt: skip


# --------------------------------------------------------------------------- CLI


def parser() -> argparse.ArgumentParser:
    top = base_parser()
    top.prog, top.description = "enrolled.py", "Trial: one admitted heavy run per Project with an agreed time limit."
    verbs = next(action for action in top._actions if isinstance(action, argparse._SubParsersAction)).choices
    for verb in verbs.values():
        verb.prog = verb.prog.replace("admit.py", "enrolled.py")
    run = verbs["run"]
    run.usage = ("enrolled.py run --demand SIZE --image IMAGE --max-runtime SECONDS --grace SECONDS "
                 "--after-grace kill|leave [options] -- COMMAND...")  # fmt: skip
    run.add_argument("--max-runtime", type=limit.runtime, required=True, help="whole seconds, then its supervisor ends the run")
    run.add_argument("--grace", type=limit.grace, required=True, help="whole seconds between TERM and more")
    run.add_argument("--after-grace", choices=limit.AFTER, required=True, help="one KILL, or leave it to a person")
    return top


def main() -> int:
    """The command line of 08 with the words, the arguments and the admission of 09."""
    admit.say, admit.parser, admit.Admission = say, parser, Enrolled
    return admit.main()


if __name__ == "__main__":
    sys.exit(main())
