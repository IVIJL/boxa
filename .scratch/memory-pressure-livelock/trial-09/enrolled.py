#!/usr/bin/env -S python3 -IB
"""Trial of one cancellation contract for one enrolled disposable run (issue 09).

    enrolled.py run --demand 3G --image IMAGE --max-runtime S --grace S
                    --after-grace kill|leave [options of admit.py] -- COMMAND...
    enrolled.py status | recheck | withdraw --token TOKEN

It is the admission of issue 08 (`admit.py`, imported and not changed) plus a
contract that is stored before the container exists. The only trigger of a stop is
that the agreed maximum runtime of this one run has passed. `decide` is the only
function that says so, and it gets the contract, the bound start and the clock,
nothing else. Memory, PSI, CPU, a lost sample, a lost connection, an ended launcher
and an interrupted client never reach it. See RESULTS.md.

A stop is one `docker container kill --signal` for the full ID of the dedicated
container of this run. No PID is ever signalled for it. It is a trial: not installed,
no existing command, Job or service uses it.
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
from typing import Any, Iterator, NamedTuple, Optional

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trial-08"))
import admit  # noqa: E402
from admit import Contended, Lost, Record, Sample, Seen, StateError, Verdict  # noqa: E402

EXIT_CANCELLED = 88
SECOND = 10**9
STAGES = {"graceful": "TERM", "forced": "KILL"}
NEVER = "0001-01-01T00:00:00Z"  # the start time of a container that never started
FACTS = "{{.Id}}\t{{.Created}}\t{{.State.Status}}\t{{.State.StartedAt}}"
FILE_LIMIT = 4096
UNWATCHED = "After this client ends nobody watches the deadline until a later `enrolled.py recheck`"
ERROR_LIMIT = 200
base_say, base_parser = admit.say, admit.parser


def say(word: str, text: str = "") -> None:
    """The words of 08, but a hint must name the program that knows the contract."""
    base_say(word, text.replace("admit.py", "enrolled.py"))


# ----------------------------------------------------------- the contract clock


def clock() -> int:
    """Nanoseconds on the monotonic clock. They mean nothing on another boot."""
    return time.monotonic_ns()


def boot_id() -> str:
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as fh:
            return fh.read().strip()
    except OSError:
        return ""


class Now(NamedTuple):
    clock: int
    boot: str
    generation: str


def now() -> Now:
    return Now(clock(), boot_id(), admit.identity.container_run_id())


def seconds(nanoseconds: int) -> str:
    return f"{nanoseconds / SECOND:.1f} s"


def decide(run: dict[str, Any], at: Now) -> str:
    """What the contract allows at this moment. The only source of a stop.

    `graceful` and `forced` mean that this one request may be sent. All other words
    send nothing: unbound, stale, early, grace, ignored, ending, unanswered, refused.
    """
    contract, start, graceful, forced = run["contract"], run["start"], run["graceful"], run["forced"]
    if start is None:
        return "unbound"
    last = forced or graceful
    if last and last["reply"] != "accepted":
        return last["reply"] or "unanswered"  # an intent without a reply may have been sent
    if forced:
        return "ending"
    if at.boot != start["boot"] or at.generation != run["generation"] or at.clock < start["mark"]:
        return "stale"
    if graceful is None:
        return "graceful" if at.clock - start["mark"] >= contract["maxRuntime"] * SECOND else "early"
    if at.clock < graceful["graceMark"]:
        return "stale"
    if at.clock - graceful["graceMark"] < contract["grace"] * SECOND:
        return "grace"
    return "forced" if contract["afterGrace"] == "kill" else "ignored"


# ---------------------------------------------------------------- contract file


def _word(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[!-~]{1,64}", value))


def _stamp(value: Any) -> bool:
    return isinstance(value, str) and value != NEVER and bool(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,9})?(Z|[+-]\d\d:\d\d)", value, re.ASCII))  # fmt: skip


def _error(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[ !#-\[\]-~]{0,%d}" % ERROR_LIMIT, value))


def plain(text: str) -> str:
    """The start of an error text of the engine, in characters that need no escape.

    Docker repeats the full ID in it, which would push the reason out of the limit.
    """
    short = re.sub(r"\b[0-9a-f]{64}\b", lambda match: match[0][:12], " ".join(text.split()))
    return re.sub(r"[^ !#-\[\]-~]", "?", short[:ERROR_LIMIT].strip())


def _one_of(*words: str) -> Any:
    return lambda value: isinstance(value, str) and value in words


_ns, _seconds = admit._count(0), admit._count(1, 7 * 86400)
# Closed shapes. A tuple means: this or null. Nothing else may be in the file.
CONTRACT = {"maxRuntime": _seconds, "grace": _seconds, "afterGrace": _one_of("kill", "leave")}
START = {"startedAt": _stamp, "mark": _ns, "boot": _word}
STOP = {
    "reason": _one_of("deadline"), "at": admit._count(0, 1 << 40), "clock": _ns, "boot": _word, "runtime": _ns,
    "reply": (_one_of("accepted", "unanswered", "refused"),), "error": (_error,),
}  # fmt: skip
GRACEFUL = {**STOP, "graceMark": (_ns,)}
FORCED = {**STOP, "sinceGraceMark": _ns}
OUTCOME = {
    "word": _one_of("CANCELLED", "FINISHED", "RESULT-UNKNOWN", "NOT-STARTED"), "exitCode": (admit._count(0, 255),),
}  # fmt: skip
LAST = {
    "token": admit.CHECKS["token"], "contract": CONTRACT, "graceful": GRACEFUL, "forced": (FORCED,), "outcome": (OUTCOME,),
}  # fmt: skip
RUN = {
    **LAST, "project": _word, "generation": _word, "engine": (_word,), "id": (admit.CHECKS["id"],), "created": (_stamp,),
    "start": (START,), "graceful": (GRACEFUL,),
}  # fmt: skip
FILE = {"version": lambda value: type(value) is int and value == 1, "run": (RUN,), "lastDecision": (LAST,)}


def wrong(value: Any, shape: Any, name: str) -> list[str]:
    """The names of all fields that are missing, unknown or not allowed."""
    if isinstance(shape, tuple):
        return [] if value is None else wrong(value, shape[0], name)
    if not isinstance(shape, dict):
        return [] if shape(value) else [name]
    if not isinstance(value, dict):
        return [name]
    found = [f"{name}.{key}" for key in sorted(set(value) ^ set(shape), key=str)]
    return found + [bad for key in shape if key in value for bad in wrong(value[key], shape[key], f"{name}.{key}")]


def contradictions(run: dict[str, Any]) -> list[str]:
    """Fields that are fine alone but not together. Such a file authorises nothing."""
    contract, graceful, forced = run["contract"], run["graceful"], run["forced"]
    found = []
    if "start" in run:
        start, known = run["start"], [run[key] is not None for key in ("engine", "id", "created")]
        found += ["id"] if any(known) != all(known) else []
        found += ["start"] if start and not all(known) else []
        found += ["graceful"] if graceful and not start else []
        if start and graceful and (graceful["boot"] != start["boot"] or (
                graceful["runtime"] != graceful["clock"] - start["mark"])):  # fmt: skip
            found.append("graceful.runtime")
    if graceful:
        found += ["graceful.runtime"] if graceful["runtime"] < contract["maxRuntime"] * SECOND else []
        found += ["graceful.graceMark"] if (graceful["reply"] == "accepted") != (graceful["graceMark"] is not None) else []
    if forced:
        if not graceful or graceful["reply"] != "accepted" or contract["afterGrace"] != "kill":
            found.append("forced")
        elif graceful["graceMark"] is not None and (
                forced["boot"] != graceful["boot"] or forced["sinceGraceMark"] < contract["grace"] * SECOND
                or forced["sinceGraceMark"] != forced["clock"] - graceful["graceMark"]):  # fmt: skip
            found.append("forced.sinceGraceMark")
    for stage in STAGES:
        if run[stage] and (run[stage]["error"] is not None) != (run[stage]["reply"] == "refused"):
            found.append(f"{stage}.error")
    return found


def check(data: Any) -> dict[str, Any]:
    """The same data, or ValueError. Used on every read and before every write."""
    found = wrong(data, FILE, "file")
    if not found:
        found = [name for key in ("run", "lastDecision") if data[key] for name in contradictions(data[key])]
    if found:
        raise ValueError(f"missing, wrong or contradicting fields: {', '.join(found)[:200]}")
    return data


class NotWritten(Contended):
    """The contract file could not be written. It still says what it said before."""


class Contracts:
    """`enrolled.json` beside the slot record. Every write is made under the lock of the slot.

    It keeps the latest enrolled run and, of the runs before it, only the last one
    that had a stop decision. The slot record keeps its shape of 08.
    """

    def __init__(self, slot: admit.Slot) -> None:
        self.slot = slot
        self.path = os.path.join(slot.dir, "enrolled.json")

    def load(self) -> dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                return check(json.load(fh))
        except FileNotFoundError:
            return {"version": 1, "run": None, "lastDecision": None}
        except (OSError, ValueError, RecursionError) as exc:
            slot = "held" if self.slot.load() else "unchanged"
            raise StateError(f"the contract file {self.path} is not usable ({exc}), so nothing is sent", slot) from exc

    def _store(self, data: dict[str, Any]) -> None:
        temporary = None
        try:
            text = json.dumps(check(data), indent=1)
            if len(text) >= FILE_LIMIT:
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

    @contextmanager
    def own(self, token: str) -> Iterator[tuple[Record, dict[str, Any], dict[str, Any]]]:
        """Under the lock: the slot record and the contract, both of this run."""
        with self._lock():
            record, data = self.slot._own(token), self.load()
            run = data["run"]
            if run is None or run["token"] != token:
                raise Lost("this run has no contract on file")
            same = [("project", self.slot.project), ("generation", record.generation)]
            if run["id"]:
                same += [("engine", record.engine), ("id", record.id)]
            differs = [name for name, value in same if run[name] != value]
            if differs:
                raise StateError(f"{self.path} and the slot record differ in {', '.join(differs)}, nothing is sent", "held")
            yield record, data, run

    def enroll(self, token: str, contract: dict[str, Any]) -> None:
        with self._lock():
            record, data = self.slot._own(token), self.load()
            if record.phase != "reserved":
                raise Lost(f"the slot is now {record}")
            old = data["run"]
            if old and old["graceful"]:
                data["lastDecision"] = {key: old[key] for key in LAST}
            data["run"] = {**dict.fromkeys(RUN), "token": token, "project": self.slot.project,
                           "generation": record.generation, "contract": contract}  # fmt: skip
            self._store(data)

    def identify(self, token: str, cid: str, created: str) -> None:
        """Binds the contract to one container, before its start is allowed."""
        with self.own(token) as (record, data, run):
            if record.phase != "created" or record.id != cid or run["id"]:
                raise Lost(f"the slot is now {record}")
            run.update(engine=record.engine, id=record.id, created=created)
            self._store(data)

    def bind(self, token: str, start: dict[str, Any]) -> None:
        with self.own(token) as (_, data, run):
            if run["start"] is None:
                run["start"] = start
                self._store(data)

    def claim(self, token: str, stage: str) -> bool:
        """Records the intent. Only the client that gets True may send this one request."""
        with self.own(token) as (record, data, run):
            at = now()
            if record.phase != "running" or decide(run, at) != stage:
                return False
            entry = {"reason": "deadline", "at": int(time.time()), "clock": at.clock, "boot": at.boot,
                     "runtime": at.clock - run["start"]["mark"], "reply": None, "error": None}  # fmt: skip
            if stage == "graceful":
                entry["graceMark"] = None
            else:
                entry["sinceGraceMark"] = at.clock - run["graceful"]["graceMark"]
            run[stage] = entry
            self._store(data)
            return True

    def note_reply(self, token: str, stage: str, reply: dict[str, Any]) -> None:
        with self.own(token) as (_, data, run):
            if run[stage] and run[stage]["reply"] is None:
                run[stage].update(reply)
                self._store(data)

    def note_outcome(self, token: str, word: str, exit_code: Optional[int]) -> None:
        """After the slot was given back. A newer run may have moved this one already."""
        with self._lock():
            data = self.load()
            run = find(data, token)
            if run and run["outcome"] is None:
                run["outcome"] = {"word": word, "exitCode": exit_code}
                self._store(data)


def find(data: dict[str, Any], token: Optional[str]) -> Optional[dict[str, Any]]:
    return next((data[key] for key in ("run", "lastDecision") if data[key] and data[key]["token"] == token), None)


def may_have_worked(run: Optional[dict[str, Any]]) -> bool:
    """A stop request that the engine did not refuse can have ended the run."""
    return bool(run) and any(run[stage] and run[stage]["reply"] != "refused" for stage in STAGES)


# ------------------------------------------------------------------- supervision


class Facts(NamedTuple):
    id: str
    created: str
    state: str
    started: str


class Enrolled(admit.Admission):
    def __init__(self, options: argparse.Namespace) -> None:
        super().__init__(options)
        self.contracts = Contracts(self.slot)
        self.last: Optional[dict[str, Any]] = None  # the contract of this run as last seen
        self.sent_start = False  # this client is the launcher and has sent the start
        self.first_start: Optional[dict[str, Any]] = None  # its first verified look at the running work
        self.unrecorded: dict[str, dict[str, Any]] = {}  # replies that the file does not have yet
        self.outcome_missing = self.cancelled = False
        self.told: set[str] = set()
        self.eaten, self.blind = False, ""

    def once(self, key: str, word: str, text: str) -> None:
        if key not in self.told:
            self.told.add(key)
            say(word, text)

    def contract(self) -> Optional[dict[str, Any]]:
        """The contract of the run of this client, None for a plain run of 08."""
        for stage in list(self.unrecorded):
            with suppress(Contended, Lost):
                self.contracts.note_reply(self.token, stage, self.unrecorded[stage])
                del self.unrecorded[stage]
        run = find(self.contracts.load(), self.token)
        for stage, reply in self.unrecorded.items():
            if run and run[stage]:
                run[stage].update(reply)
        self.last = run or self.last
        return run

    def facts(self, cid: str) -> tuple[Optional[Facts], str]:
        answer = self.engine.call("container", "inspect", "--format", FACTS, cid)
        if not answer.ok:
            return None, answer.reason
        parts = answer.out.strip().split("\t")
        if len(parts) != 4 or not _stamp(parts[1]) or not (parts[3] == NEVER or _stamp(parts[3])):
            return None, f"unexpected answer {answer.out[:200]!r}"
        return Facts(*parts), ""

    # ---------------------------------------------------- steps of the launcher

    def run(self) -> int:
        self.contracts.load()
        if not _word(boot_id()):
            raise StateError("the boot ID of the kernel cannot be read, so a runtime could not be counted", "unchanged")
        return super().run()

    def clear_to_create(self, engine: str) -> Record | int:
        options = self.options
        try:
            self.contracts.enroll(self.token, {
                "maxRuntime": options.max_runtime, "grace": options.grace, "afterGrace": options.after_grace})  # fmt: skip
        except (Contended, Lost, StateError) as exc:
            return self.not_started(f"nothing was requested, the contract was not stored: {exc}")
        return super().clear_to_create(engine)

    def not_started(self, text: str) -> int:
        return self.back_out(Sample("NOT-STARTED", admit.EXIT_NOT_STARTED, text))

    def create_arguments(self, token: str, generation: str) -> list[str]:
        """As in 08, and an init process, so that TERM reaches a command without a handler."""
        verb, *rest = super().create_arguments(token, generation)[1:]
        return ["container", verb, "--init", *rest]

    def clear_to_start(self, record: Record) -> Optional[int]:
        facts, reason = self.facts(record.id)
        if facts and (facts.id, facts.state, facts.started) != (record.id, "created", NEVER):
            reason = f"the engine shows {facts.id[:64]} in the state {facts.state[:40]!r}, started at {facts.started}"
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

    def bind(self, record: Record, seen: Seen, run: dict[str, Any], verdict: Verdict) -> Verdict:
        """Only here a start becomes the start of the contract. Only its own launcher comes here."""
        if self.first_start is None:
            if seen.state != "running":
                return verdict
            facts, reason = self.facts(record.id)
            at = now()  # after the answer, so the mark is later than the real start
            if facts and ((facts.id, facts.created, facts.state) != (record.id, run["created"], "running")
                          or facts.started == NEVER):  # fmt: skip
                reason = f"the engine shows {facts.state[:40]!r}, started at {facts.started}"
            if reason or not _word(at.boot):
                self.once("bind", "NOTE", f"the start is not bound to the contract yet: {reason or 'no boot ID'}")
                return self.more(verdict, "Its start is not bound to the contract yet, so nothing can be stopped")
            self.first_start = {"startedAt": facts.started, "mark": at.clock, "boot": at.boot}
        try:
            self.contracts.bind(record.token, self.first_start)
        except Contended as exc:
            self.once("bind-write", "NOTE", f"the start is not stored in the contract yet: {exc}")
            return self.more(verdict, "Its start is not stored in the contract yet, so nothing can be stopped")
        return self.more(verdict, f"{self.agreed(run)}. The runtime counts from now. {UNWATCHED}")

    # ---------------------------------------------------------- one verified look

    @staticmethod
    def more(verdict: Verdict, text: str, final: bool = False) -> Verdict:
        return replace(verdict, text=f"{verdict.text}. {text}", final=final)

    @staticmethod
    def agreed(run: dict[str, Any]) -> str:
        contract = run["contract"]
        return (f"The contract: at most {contract['maxRuntime']} s, then TERM, then {contract['grace']} s of grace, then "
                f"{'one KILL' if contract['afterGrace'] == 'kill' else 'nothing harder'}")  # fmt: skip

    def _judge(self, record: Record, seen: Seen, deadline: float) -> Verdict:
        run = self.contract()  # before anything is removed: a damaged file ends the client here
        verdict = super()._judge(record, seen, deadline)
        # `withdraw` keeps its promise of 08, it never stops a run. An entry without `start` is
        # a `lastDecision`: that run is over and a newer one is on file, so 08 alone answers.
        if run is None or "start" not in run or verdict.kind != "running" or (
                seen.state not in admit.WORKING or self.options.verb == "withdraw"):  # fmt: skip
            return verdict
        verdict = self.supervise(record, seen, verdict, deadline)
        if verdict.kind != "ended":
            self.look_at_memory(record)  # after the contract, and it decides nothing
        return verdict

    def supervise(self, record: Record, seen: Seen, verdict: Verdict, deadline: float) -> Verdict:
        """The run works. Follows the contract, at most one request per call."""
        run, at = self.contract(), now()
        if run is None or "start" not in run:  # it may have moved since `_judge` read it
            return verdict
        word = decide(run, at)
        if word == "unbound":
            if self.sent_start and self.refused is None:
                return self.bind(record, seen, run, verdict)
            text = "Its start was never bound to the contract, so its runtime is not known and this trial never stops it"
            self.once(word, "WARNING", f"{record.id}: {text}")
            return self.more(verdict, text)
        if word == "stale":
            text = ("The bound start is from another boot, another run of this Box or the future, so its runtime is not "
                    "known now and nothing is stopped")  # fmt: skip
            self.once(word, "WARNING", f"{record.id}: {text}")
            return self.more(verdict, text)
        if word == "early":
            return self.more(verdict, f"{self.agreed(run)}. It has run {seconds(at.clock - run['start']['mark'])}. "
                             f"{UNWATCHED}")  # fmt: skip
        if word == "grace":
            return self.more(verdict, "It got the graceful stop and still has time to end")
        if word == "ending":
            return self.more(verdict, "The engine accepted the forced stop and the end is not verified yet")
        if word == "refused":
            return self.more(verdict, f"{self.requested(run)} It is not asked again and nothing harder follows, a person "
                             "decides", final=True)  # fmt: skip
        if word == "unanswered":
            return self.lost_control(record, run)

        # `graceful`, `forced` or `ignored`. All three speak about the bound start, so
        # it is verified now, right after the look that says `running`.
        if seen.state != "running":
            self.once("state", "WARNING", f"{record.id} is {seen.state}, nothing is sent to it")
            return self.more(verdict, "Its time is over, but nothing is sent to a container in this state")
        facts, reason = self.facts(record.id)
        if facts is None:
            return self._held(record, f"the start could not be verified, so no stop was sent: {reason}", stuck=True)
        if (facts.id, facts.created) != (run["id"], run["created"]):
            return self._held(record, f"no stop was sent. The engine shows {facts.id[:64]} created at {facts.created}, the "
                              f"contract says {run['created']}", stuck=True, by_hand=True)  # fmt: skip
        if facts.started != run["start"]["startedAt"]:
            text = (f"It was started again at {facts.started}. That is another run, the contract covers only the start at "
                    f"{run['start']['startedAt']}, so nothing is sent")  # fmt: skip
            self.once("restart", "WARNING", f"{record.id}: {text}")
            return self.more(verdict, text)
        if facts.state != "running":
            return self.more(verdict, "It has just changed its state, nothing was sent")
        if word == "ignored":
            return self.more(verdict, "It ignored the graceful stop and its grace is over. The contract allows nothing "
                             "harder, a person decides", final=True)  # fmt: skip
        return self.stop(record, word, verdict, deadline)

    def stop(self, record: Record, stage: str, verdict: Verdict, deadline: float) -> Verdict:
        """The only place that sends a stop. The caller has just verified the target.

        The intent is written first, one client wins that write and sends one
        request. Nobody repeats it, whatever the answer is.
        """
        try:
            mine = self.contracts.claim(record.token, stage)
        except Contended as exc:
            self.once(f"claim {type(exc).__name__}", "NOT-SENT",
                      f"the {stage} stop is due, but its record cannot be written, so nothing was sent: {exc}")  # fmt: skip
            return self.more(verdict, f"The {stage} stop is due but was not sent, its record cannot be written. A later look "
                             "may try again")  # fmt: skip
        if not mine:
            return self.more(verdict, "Another client moved the contract on, this one only watches")
        answer = self.engine.call("container", "kill", "--signal", STAGES[stage], record.id)
        word = "accepted" if answer.ok else "refused" if answer.refused else "unanswered"
        reply: dict[str, Any] = {"reply": word, "error": plain(answer.err) if answer.refused else None}
        if stage == "graceful":
            reply["graceMark"] = clock() if answer.ok else None
        say("STOP", f"deadline: one {stage} stop ({STAGES[stage]}) for {record.id}, {word}{'' if answer.ok else ': '}"
            f"{'' if answer.ok else answer.reason}")  # fmt: skip
        try:
            self.contracts.note_reply(record.token, stage, reply)
        except (Contended, Lost, StateError) as exc:
            self.unrecorded[stage] = reply
            say("NOT-RECORDED", f"the {stage} stop was sent and is {word}, but the contract file lacks this answer: {exc}")
        if answer.refused:  # the refusal means either an ended run or one that goes on
            return self._judge(record, self.engine.look(record), deadline)
        if not answer.ok:
            return self.lost_control(record, self.contract())
        return self.more(verdict, f"The engine accepted the {stage} stop and the end is not verified yet")

    def requested(self, run: dict[str, Any]) -> str:
        """One sentence per stop request on file."""
        parts = []
        for stage in STAGES:
            entry = run[stage]
            if entry:
                error = f" ({entry['error']})" if entry["error"] else ""
                parts.append(f"One {stage} stop was requested at {admit.clock(entry['at'])} after "
                             f"{seconds(entry['runtime'])}, reply: {entry['reply'] or 'unanswered'}{error}.")  # fmt: skip
        return " ".join(parts)

    def lost_control(self, record: Record, run: Optional[dict[str, Any]]) -> Verdict:
        text = f"control is lost. {self.requested(run) if run else ''} It may still take effect. Nothing is sent again and "
        return self._held(record, text + "nothing harder follows", by_hand=True)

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
        eaten = memory.headroom < reserve
        if eaten != self.eaten:
            numbers = f"effective={memory.effective} headroom={memory.headroom} reserve={reserve} limit={memory.limit}"
            if eaten:
                say("WARNING", f"the reserve of this Project is in use: {numbers}. This is the whole Project, it cannot say "
                    "which process. Nothing is stopped for it, new heavy runs are refused meanwhile")  # fmt: skip
            else:
                say("CALM", f"the reserve of this Project is free again: {numbers}")
        self.eaten = eaten

    # --------------------------------------------------------- end and the result

    def _ended(self, record: Record, text: str, deadline: float) -> Verdict:
        verdict = super()._ended(record, text, deadline)
        if verdict.kind == "ended":
            try:
                self.contract()  # another client may have sent a stop since the look
                word = ("NOT-STARTED" if verdict.proof == "never" else "CANCELLED" if may_have_worked(self.last)
                        else "RESULT-UNKNOWN" if verdict.proof == "unknown" else "FINISHED")  # fmt: skip
                self.contracts.note_outcome(record.token, word, verdict.exit_code)
            except (Contended, StateError):
                self.outcome_missing = True
        return verdict

    def report(self, verdict: Verdict) -> int:
        with suppress(StateError):
            self.contract()
        run = self.last
        stage = next((stage for stage in ("forced", "graceful") if run and run[stage]), None)
        for name, reply in self.unrecorded.items():
            say("NOTE", f"the contract file lacks the answer to the {name} stop, it was: {reply['reply']}")
        if self.outcome_missing:
            say("NOTE", "the contract file lacks the outcome of this run, the RESULT line has it")
        if stage is None:
            return super().report(verdict)
        code = verdict.exit_code
        details = {"token": self.token, "container": verdict.container, "stop": stage,
                   "stop_reply": run[stage]["reply"] or "unanswered"}  # fmt: skip
        if verdict.kind == "running":
            say("RUNNING", f"{verdict.text}. The slot stays held, look again with: enrolled.py recheck --wait 500")
            return admit.result("RUNNING", "held", admit.EXIT_RUNNING, **details)
        if verdict.kind in ("held", "lost"):
            say("UNCERTAIN", f"{verdict.text}. {'The slot stays held' if verdict.kind == 'held' else 'Nothing was released'}")
            for hint in verdict.hints:
                say("HINT", hint)
            return admit.result("UNCERTAIN", verdict.slot, admit.EXIT_UNCERTAIN, **details, command_exit=code)
        if not may_have_worked(run):
            return super().report(replace(verdict, text=f"{verdict.text}. {self.requested(run)} So it did not end the run"))
        self.cancelled = True
        known = "unknown" if code is None else code
        say("CANCELLED", f"exit code {known}, {verdict.text}. {self.requested(run)} It cannot be told from here whether the "
            "command had finished by itself")  # fmt: skip
        return admit.result("CANCELLED", verdict.slot, EXIT_CANCELLED, **details, command_exit=known)

    # ------------------------------------------------------------------ recovery

    def recheck(self, withdraw: bool = False) -> int:
        self.contracts.load()
        code = super().recheck(withdraw)
        return EXIT_CANCELLED if self.cancelled else code

    def status(self) -> int:
        """The slot of 08 and the contract. No engine call, so it proves nothing about the run."""
        data, record = self.contracts.load(), self.slot.load()
        run, last = data["run"], data["lastDecision"]
        if run is None or (record and record.token != run["token"]):
            say("CONTRACT", "the run that holds the slot has none, nothing stops it" if record else "none")
        if run:
            holds = record is not None and record.token == run["token"]
            say("CONTRACT", f"{'the run in the slot' if holds else 'an earlier run'} {run['token']}. {self.agreed(run)}")
            start = run["start"]
            if start:
                ran = f", {seconds(now().clock - start['mark'])} ago" if holds and decide(run, now()) != "stale" else ""
                say("CONTRACT", f"bound to the start at {start['startedAt']}{ran}")
            else:
                say("CONTRACT", "no start is bound, so nothing can be stopped")
            self.decisions("STOP", run)
        if last:
            self.decisions("LAST-DECISION", last)
        return super().status()

    def decisions(self, word: str, run: dict[str, Any]) -> None:
        if run["graceful"]:
            outcome = run["outcome"]
            end = f"{outcome['word']}, exit code {outcome['exitCode']}" if outcome else "not on file"
            say(word, f"run {run['token']}: {self.requested(run)} Reason: deadline. Outcome: {end}")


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
    run.add_argument("--max-runtime", type=admit.bounded(1, 7 * 86400, int), required=True,
                     help="whole seconds from the verified start, then the run is stopped")  # fmt: skip
    run.add_argument("--grace", type=admit.bounded(1, 3600, int), required=True, help="whole seconds between TERM and more")
    run.add_argument("--after-grace", choices=("kill", "leave"), required=True, help="one KILL, or leave it to a person")
    return top


def main() -> int:
    """The command line of 08 with the words, the arguments and the admission of 09."""
    admit.say, admit.parser, admit.Admission = say, parser, Enrolled
    return admit.main()


if __name__ == "__main__":
    sys.exit(main())
