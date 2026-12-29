"""Stops of verified Containers: one CLI run per Project, at most three at once.

The course and the result of each run come from the report of `boxa stop`
(ADR 0035, seventh amendment). Everything else that the CLI prints is dropped,
so no text from outside gets into the picker.

A stop, a stop of all and a quit also have the recovery of the eleventh amendment.
When the preparation of a stop cannot finish, its Project gets one window with a
countdown. This process has the clock and the only decision, the browser just shows
it and sends a choice. The CLI proves the target again before each step.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, suppress
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import signal
import subprocess as sp
import threading
import time

from stacks import ControlError
import t3

AT_ONCE = 3
LIMIT = 480  # s for one run; tests/stop-bounds.sh compares it with lib/deadline.sh
GRACE = 2    # s between TERM and KILL for a run over the limit
REPORT_BYTES = 4096
KEEP = 600   # s that the picker still shows a finished operation

# The recovery window, test_stopping.py compares it with lib/deadline.sh.
WINDOW = 120       # s of the countdown
RECHECK = 15       # s until the next look at the Boxa
GAP = 5            # the most that counts between two samples of the clock, in s
TICK = .2          # s between two samples
STEP_LIMIT = 90    # s for one step of the recovery, which has 36 s for the stop itself
RESERVE = 30       # s on top of the longest time that a run says for itself
OBSERVE = 30       # s to see the end after an emergency stop without a clear answer
clock = time.monotonic

STOPPED, GONE, ERRORS = "stopped", "gone", "errors"
RUNNING, CHANGED, UNVERIFIED = "running", "changed", "unverified"
SKIPPED, UNTOUCHED = "skipped", "untouched"
KEPT, CANCELLED = "kept", "cancelled"   # ended but not removed; its stop did not go on
STATES = (STOPPED, GONE, ERRORS, KEPT, RUNNING, CHANGED, UNVERIFIED)
ENDED = (STOPPED, GONE, ERRORS, KEPT)
SUCCESS = (STOPPED, GONE, KEPT)
OPEN = {"queued", "working"}            # a row without a result yet
STEPS = {"check": "Ověřuje se kontejner", "prepare": "Připravuje se zastavení",
         "inner": "Zastavují se vnitřní služby", "outer": "Zastavuje se Boxa",
         "remove": "Uklízí se zastavený kontejner"}
TEXTS = {
    STOPPED: "Zastaveno.",
    GONE: "Boxu mezitím odstranil někdo jiný.",
    ERRORS: "Boxa je zastavená, ale úklid skončil s chybou.",
    RUNNING: "Boxa stále běží.",
    CHANGED: "Boxa se mezitím změnila. Nová Boxa zůstala beze změny.",
    UNVERIFIED: "Výsledek zastavení se nepodařilo ověřit.",
    SKIPPED: "Vynecháno, aktivita se od potvrzení změnila.",
    UNTOUCHED: "Nedotčeno.",
    KEPT: "Boxa skončila sama. Kontejner a svazky zůstaly.",
    CANCELLED: "Zastavení se nedokončilo, Boxa běží dál.",
}
FORCED = "Nouzově zastaveno. Služby uvnitř se nevypnuly řádně. Kontejner a svazky zůstaly."
REASONS = {"refused": "Docker zastavení odmítl. Boxa stále běží.",
           "no-grace": "Boxa nemá konečný limit pro zastavení. Stále běží.",
           "no-helper": "Úklid uvnitř Boxy se nepodařilo spustit. Boxa stále běží."}
# What a stop left of the Agent-browser session on the host, for `warnings` of a
# row. Only old files can wait: everything else is an open access or may be one.
FILES_ONLY = {"files", "files-unknown"}
KINDS = FILES_ONLY | {"processes", "display-grant", "firewall-rule", "unknown"}
LINE = re.compile(r"boxa-stop 1 ([0-9a-f]{64}) (?:step (check|prepare|inner|outer|remove)"
                  r"|long ([0-9]{1,9}) ([0-9]{1,9})"
                  r"|browser (processes|display-grant|firewall-rule|files|files-unknown|unknown)"
                  r"|result (stopped|stopped-errors|gone|changed|unknown|unverified|refused|no-grace|no-helper))")

# More lines, only for a run that may end in a recovery window.
MORE = re.compile(r"boxa-stop 1 ([0-9a-f]{64}) (?:stalled ((?:probe|helper|cleanup)-(?:silent|lost)|grace-unreadable"
                  r"|helper-(?:unusable|missing|failed)) ([0-9]{1,9}) ([0-9]{1,9}) ([0-9]{1,40})"
                  r"|(eligible|recheck|emergency|blocked) (\S+))")
SAID = {"eligible": re.compile(r"direct|[0-9]{1,10}:[0-9]{1,10}/[0-9]{1,20}"),
        "recheck": re.compile(r"same|ready|ended|done-(?:0|[1-9][0-9]{0,2})"),
        "emergency": re.compile("sent|stopped|pending|refused|unknown"),
        "blocked": re.compile("docker|state|owner")}

# Why a stop waits for a recovery: the stage, the reason and what a person can do.
_CHECK, _PREPARE, _INNER = "Ověření před zastavením", "Příprava zastavení", "Zastavování vnitřních služeb"
_BUSY = ("Boxu může blokovat přetížení nebo málo paměti. Ukonči náročnou práci jinde a zvol Znovu ověřit, "
         "nebo počkej, T3 Lab to zkouší sám.")
_HELPER = "Bez pomocníka pro vypnutí se služby nezastaví řádně. Oprav ho a zvol Znovu ověřit, nebo Boxu zastav nouzově."
_WAIT = "Služby se můžou ještě dovypínat samy. Počkej, T3 Lab to kontroluje, nebo zvol Znovu ověřit."
STALLS = {
    "inside": (_CHECK, "Boxa neodpověděla na ověření své identity.", _BUSY),
    "job": (_CHECK, "Nejde ověřit, jestli v Boxě běží Boxa Job. Zastavením by skončil.", _BUSY),
    "run-silent": (_PREPARE, "Příkaz boxa neskončil včas, proto ho T3 Lab ukončil. Zastavení Boxy ještě neposlal.", _BUSY),
    "probe-silent": (_PREPARE, "Docker uvnitř Boxy neodpověděl včas.", _BUSY),
    "probe-lost": (_PREPARE, "Výsledek kontroly Dockeru uvnitř Boxy se ztratil.", _BUSY),
    "grace-unreadable": (_PREPARE, "Nejde zjistit, kolik času potřebují služby v Boxě na vypnutí.", _BUSY),
    "helper-silent": (_PREPARE, "Boxa neodpověděla včas na kontrolu pomocníka pro vypnutí.", _BUSY),
    "helper-lost": (_PREPARE, "Výsledek kontroly pomocníka pro vypnutí se ztratil.", _BUSY),
    "helper-unusable": (_PREPARE, "Pomocník pro vypnutí v Boxě nejde použít.", _HELPER),
    "helper-missing": (_PREPARE, "Boxa nemá pomocníka pro vypnutí a chybí i v instalaci na hostu.", _HELPER),
    "helper-failed": (_INNER, "Pomocník pro vypnutí se v Boxě nespustil.", _HELPER),
    "cleanup-silent": (_INNER, "Služby v Boxě se nevypnuly včas. Jejich vypínání může uvnitř ještě běžet.", _WAIT),
    "cleanup-lost": (_INNER, "Spojení s vypínáním služeb se ztratilo. Uvnitř může ještě běžet.", _WAIT),
}
RISK = ("Nouzové zastavení ukončí agenty, terminály i služby bez řádného vypnutí. Rozepsaná data a neuložená "
        "práce se můžou ztratit. Kontejner a svazky zůstanou.")
# Why there is no countdown: nothing that could be done at its end is safe.
BLOCKED = {
    "docker": "Docker neodpovídá, takže Boxu nejde ověřit ani zvenku. Ověř, že Docker běží, a zvol Znovu ověřit.",
    "state": "Boxa není v běžném běhu, například je pozastavená. Obnov její běh a zvol Znovu ověřit.",
    "owner": "Zvenku nejde potvrdit, že kontejner patří tomuto projektu. Zkontroluj jeho složku a zvol Znovu ověřit.",
    "unclear": "Kontrola zvenku nedala použitelný výsledek. Zvol Znovu ověřit.",
}


class Problem(ControlError):
    """A stop without a plain success, with its state."""
    def __init__(self, state, text=None):
        super().__init__(text or TEXTS[state])
        self.state = state


class Stall(ControlError):
    """A stop that cannot go on, and nothing confirms a failure. No outer stop was
    sent for it. `rest` is what a lost cleanup has left of its own time limit."""
    def __init__(self, reason, rest=0, nonce=""):
        super().__init__(STALLS[reason][1])
        self.reason, self.rest, self.nonce = reason, rest, nonce


class Record:
    """The last operation, for /progress. Only fixed texts, numbers, names from
    the catalog and verified IDs. It never waits for the operation itself.

    The stops settle their rows. `done` and `ok` come only from the end of the
    whole action, so a restart or a quit is not over with its last stop.

    A write to a row names its `owner`, the Gate of the operation that it was made for.
    A worker can outlive its operation, and the next one can have the same Container, so
    neither the name nor the ID of a Container says whose write it is."""

    def __init__(self):
        self.changed = threading.Condition()
        self.version = 0
        self.id = secrets.token_hex(8)  # also voids a confirmation given before
        self.data = None
        self.gate = None                # owns the rows and takes the decisions while an operation runs
        self.left = {}                  # an open access that nobody has acknowledged, by Project
        self.file = None

    def _update(self, change):
        with self.changed:
            change()
            self.version += 1
            self.changed.notify_all()

    def begin(self, action, targets, operation, gate):
        def change():
            self.id, self.gate = operation or secrets.token_hex(8), gate
            self.data = {"action": action, "done": None, "ok": False, "note": "", "rows": {
                name: {"name": root.name, "container": cid, "state": "queued", "text": "Čeká.",
                       "long": "", "check": "", "warnings": [], "from": None, "seconds": None,
                       "sent": False, "window": None}
                for root, (name, cid, _) in targets}}
        self._update(change)

    def _row(self, name, owner):
        """The row while the operation of `owner` runs, else None. Only under `changed`."""
        return self.data["rows"].get(name) if self.data and self.data["done"] is None and self.gate is owner else None

    def row(self, name, owner, **values):
        with self.changed:
            # A worker that a cancel left behind can still be here after the end of its row
            # or of the action. It brings nothing back, only what a stop has left counts.
            row = self._row(name, owner)
            if row and (row["state"] in OPEN or values.keys() == {"warnings"}):
                self._update(lambda: row.update(values))

    def running(self, name, owner, text):
        self.row(name, owner, state="working", text=text)

    def touch(self):
        self._update(lambda: None)

    # --- What a stop left on the host ---
    # An access that is still open stays on record until a person acknowledges it,
    # also after the next stop and the next start of the Lab.

    def load(self, file):
        self.file = file
        with suppress(OSError, ValueError, TypeError, AttributeError):
            for name, entry in json.loads(file.read_text()).items():
                if (re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]*", name) and re.fullmatch("[0-9a-f]{16}", entry["id"])
                        and entry["kinds"] and KINDS.issuperset(entry["kinds"])):
                    self.left[name] = {"id": entry["id"], "kinds": list(entry["kinds"])}

    def _save(self):
        if self.file:
            with suppress(OSError):   # it stays in memory then
                part = Path(f"{self.file}.new")
                part.write_text(json.dumps(self.left, sort_keys=True))
                part.replace(self.file)

    def warn(self, name, owner, kinds):
        self.row(name, owner, warnings=list(kinds))
        # Not bound to the operation: a late run can have left an open access too.
        if not FILES_ONLY.issuperset(kinds):
            def change():
                self.left[name.removeprefix("boxa-")] = {"id": secrets.token_hex(8), "kinds": list(kinds)}
                self._save()
            self._update(change)

    def cleanup(self):
        with self.changed:
            return [{"name": name, **entry} for name, entry in sorted(self.left.items())]

    def acknowledge(self, ident):
        def change():
            for name in [name for name, entry in self.left.items() if entry["id"] == ident]:
                del self.left[name]
                row = self.data and self.data["rows"].get("boxa-" + name)
                if row:
                    row["warnings"] = []
            self._save()
        self._update(change)

    # --- What a person decides ---

    def choose(self, body):
        """A choice from the panel. It has only the random numbers that the server gave
        for this operation, this window or this notice, and never a target. One for
        anything that is over does nothing."""
        choice = body.get("choice")
        fields = {"acknowledge": {"cleanup"}, "cancel": {"operation"}, "check": {"operation", "window"},
                  "now": {"operation", "window"}}.get(choice if isinstance(choice, str) else "")
        if (fields is None or set(body) != fields | {"choice"}
                or any(not isinstance(body[key], str) or not re.fullmatch("[0-9a-f]{16}", body[key]) for key in fields)):
            raise ValueError()
        if choice == "acknowledge":
            self.acknowledge(body["cleanup"])
            return self.view()
        with self.changed:
            gate = self.gate if self.id == body["operation"] else None
        if not gate:
            raise ControlError("Tato akce už skončila. Zkontroluj stav Box.")
        gate.cancel() if choice == "cancel" else gate.choose(body["window"], choice)
        return self.view()

    def settle(self, name, owner, state, text):
        with self.changed:
            row = self._row(name, owner)
            if not row:
                return
            start, cid = row["from"], row["container"]
            # With its window: the worker takes it away too, but maybe later.
            self.row(name, owner, state=state, text=text, window=None,
                     seconds=start and round(time.monotonic() - start),
                     check=f"docker inspect -f '{{{{.State.Status}}}}' {cid}"
                     if state in (RUNNING, UNVERIFIED) else "")

    def note(self, text):
        self._update(lambda: self.data.update(note=f"{self.data['note']} {text}".strip()))

    def finish(self, ok):
        def change():
            open_rows = {row["state"] for row in self.data["rows"].values()}.difference(SUCCESS)
            if not ok and not self.data["note"] and (not open_rows or open_rows & OPEN):
                self.data["note"] = "Akce se nečekaně přerušila. Ověř stav Box."
            for row in self.data["rows"].values():
                row["window"] = None
            self.data.update(ok=ok, done=time.monotonic())
            self.gate = None
        self._update(change)

    def view(self):
        with self.changed:
            now, data = time.monotonic(), self.data
            left = self.cleanup()
            left = {"cleanup": left} if left else {}
            # An open access does not disappear from the record by itself.
            if not data or (data["done"] is not None and now - data["done"] > KEEP
                            and all(FILES_ONLY.issuperset(row["warnings"]) for row in data["rows"].values())):
                return {"version": self.version, "operation": None} | left
            rows, closed = [], self.gate and self.gate.closed    # it takes no choice then
            for row in data["rows"].values():
                row = dict(row)
                start, window = row.pop("from"), row.pop("window")
                row["recovery"] = window.view() if window and not closed else None
                if row["state"] == "working" and start is not None:
                    row["seconds"] = round(now - start)
                rows.append(row)
            done = data["done"] is not None
            return {"version": self.version, "operation": {
                "id": self.id, "action": data["action"], "done": done, "note": data["note"],
                "ok": data["ok"], "rows": rows, "cancel": bool(self.gate and self.gate.cancellable())}} | left

    def wait(self, seen, limit):
        with self.changed:
            self.changed.wait_for(lambda: self.version != seen, timeout=limit)
        return self.view()


RECORD = Record()


def _session(sid):
    """Live processes of the session of a CLI run."""
    for entry in os.listdir("/proc"):
        if entry.isdecimal():
            with suppress(OSError, ValueError, IndexError):
                if _member(int(entry), sid):
                    yield int(entry)


def _member(pid, sid):
    with open(f"/proc/{pid}/stat", "rb") as file:
        fields = file.read().rpartition(b") ")[2].split()
    return fields[0] not in (b"Z", b"X") and int(fields[3]) == sid


def _end(proc):
    """End a CLI run and only it. The leader is not reaped before that, so the
    number of its session cannot belong to somebody else."""
    with suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    limit = time.monotonic() + GRACE
    while time.monotonic() < limit and any(_session(proc.pid)):
        time.sleep(.05)
    for _ in range(20):  # again while one of them still starts another one
        left = list(_session(proc.pid))
        if not left:
            break
        for pid in left:
            with suppress(OSError, ValueError, IndexError):
                handle = os.pidfd_open(pid)
                try:
                    if _member(pid, proc.pid):
                        signal.pidfd_send_signal(handle, signal.SIGKILL)
                finally:
                    os.close(handle)
        time.sleep(.02)


def _run(args, line, limit, start=nullcontext, abort=None):
    """Run the CLI and pass each line of its report on. Returns its exit status,
    or None after the limit, which can be a function, or when `abort` says so. Only a
    run that did not begin raises UNTOUCHED."""
    try:
        with start():
            proc = sp.Popen([t3.ROOT / "docker-run.sh", "stop", *args], stdin=sp.DEVNULL, stdout=sp.PIPE,
                            stderr=sp.DEVNULL, start_new_session=True)
    except (OSError, ValueError, sp.SubprocessError):
        raise Problem(UNTOUCHED, "Příkaz boxa se nepodařilo spustit.") from None
    ended, size, rest = False, 0, b""

    def feed(chunk):
        nonlocal size, rest
        size += len(chunk)
        if size <= REPORT_BYTES:
            *lines, rest = (rest + chunk).split(b"\n")
            for item in lines:
                line(item.decode("ascii", "replace"))
        elif chunk:
            line("")  # too long to be a report

    try:
        out, leader = proc.stdout.fileno(), os.pidfd_open(proc.pid)
        try:
            os.set_blocking(out, False)
            begin, sources = time.monotonic(), [out, leader]
            while True:
                left = begin + (limit() if callable(limit) else limit) - time.monotonic()
                ready = select.select(sources, [], [], max(0, min(left, TICK) if abort else left))[0]
                if not ready:
                    if left > 0 and not (abort and abort()):
                        continue
                    # What it wrote is read only after it is over, so the caller knows
                    # whether it had begun an outer stop.
                    _end(proc)
                    ended = True
                    with suppress(BlockingIOError):
                        while chunk := os.read(out, REPORT_BYTES + 1):
                            feed(chunk)
                    return None
                # The end of the CLI counts, not the end of the pipe. What it wrote
                # before is there already.
                ended = leader in ready
                chunk = b""
                if out in sources:
                    with suppress(BlockingIOError):
                        chunk = os.read(out, REPORT_BYTES + 1)
                        if not chunk:
                            sources.remove(out)
                feed(chunk)
                if ended and not chunk:
                    if rest:
                        line("")
                    return proc.wait()
        finally:
            os.close(leader)
    finally:
        if not ended:
            _end(proc)
        proc.stdout.close()
        proc.wait()


class Report:
    """What one CLI run says. One unexpected line makes all of it worthless. `owner` is
    the Gate of its operation, see Record. With `recovery` it can have the lines of the
    recovery too. `turn` is the target of an operation that has one, for a run that may
    stop something."""

    def __init__(self, name, cid, owner, recovery=False, turn=None):
        self.name, self.cid, self.owner, self.recovery, self.turn = name, cid, owner, recovery, turn
        self.word, self.valid, self.warnings = None, True, []
        self.stall, self.said, self.longest, self.sent = None, None, 0, False

    def line(self, text):
        match = LINE.fullmatch(text) or (self.recovery and MORE.fullmatch(text))
        if not match or match[1] != self.cid or self.word:
            self.valid = False
        elif match.re is MORE:
            self._more(match)
        elif match[2]:
            if self.turn:
                self.turn.step = match[2]
            if match[2] in ("outer", "remove"):
                self._sent()
            RECORD.running(self.name, self.owner, STEPS[match[2]] + "…")
        elif match[3]:
            self.longest = int(match[3])
            RECORD.row(self.name, self.owner,
                       long=f"Zastavení může trvat až {self.longest} s, z toho vnitřní služby až "
                       f"{int(match[4])} s. " + ("T3 Lab na ně počká." if self.recovery
                                                 else f"T3 Lab čeká nejvýš {LIMIT} s."))
        elif match[5]:
            if match[5] not in self.warnings:
                self.warnings.append(match[5])
                RECORD.warn(self.name, self.owner, self.warnings)
        else:
            self.word = match[6]

    def _more(self, match):
        if match[2]:
            if self.stall or self.sent:
                self.valid = False
            else:
                self.stall = Stall(match[2], int(match[4]), match[5])
        elif not SAID[match[6]].fullmatch(match[7]):
            self.valid = False
        elif (match[6], match[7]) == ("emergency", "sent"):
            self._sent()
        elif match[6] == "emergency" and not self.sent:
            self.valid = False
        else:
            self.said = (match[6], match[7])

    def _sent(self):
        """From here on an outer stop may have reached Docker."""
        self.sent = True
        if self.turn:
            self.turn.sent = True
            RECORD.row(self.name, self.owner, sent=True)


def run_cli(name, cid, started, limit, start, report, more=(), abort=None):
    """One verified stop. Returns the word of the result line and the exit
    status. The word is None without exactly one valid result as the last line."""
    status = _run([name.removeprefix("boxa-"), "--expect-id", cid, "--expect-started", started, *more],
                  report.line, limit, start, abort)
    return (report.word if report.valid else None), status


def shared():
    """Stop the idle Traefik and DNS, once after all Projects. False when their
    state is not clear."""
    lines = []
    try:
        return _run(["--shared-if-idle"], lines.append, LIMIT) == 0 and lines == ["boxa-stop 1 shared ok"]
    except (OSError, ValueError, sp.SubprocessError, Problem):
        return False


def judge(name, cid, word, status):
    """The state after a CLI run, from its result and one look at the name."""
    try:
        rows = [row.split(" ") for row in t3.output(
            "docker", "ps", "-a", "--no-trunc", "--filter", f"name=^/{name}$",
            "--format", "{{.ID}} {{.State}}", timeout=8).splitlines()]
    except (OSError, ValueError, sp.SubprocessError):
        rows = None
    if word == "changed" or (rows and rows[0][0] != cid):
        return CHANGED, TEXTS[CHANGED]
    if status is None:
        return UNVERIFIED, (f"T3 Lab přestal po {LIMIT} s čekat. Docker mohl zastavení ještě dokončit.")
    if rows == []:
        if status == 0 and word in SUCCESS:
            return word, TEXTS[word]
        if word in ("stopped", "stopped-errors", "gone"):
            return ERRORS, TEXTS[ERRORS]
    elif rows and word in REASONS:
        if rows[0][1:] == ["running"]:
            return RUNNING, REASONS[word]
        return UNVERIFIED, "Boxa zůstala na místě a není jisté, jestli její úklid proběhl."
    return UNVERIFIED, TEXTS[UNVERIFIED]


def stop(name, cid, started, start=nullcontext, *, turn):
    """One ordinary stop. When `turn` has a recovery it can raise a Stall instead of a result."""
    RECORD.running(name, turn.gate, STEPS["check"] + "…")
    if turn.fallback:
        return _recoverable(turn, "--report-stalls")
    try:
        return judge(name, cid, *run_cli(name, cid, started, LIMIT, start, Report(name, cid, turn.gate)))
    except Problem:
        raise
    except Exception:
        # The CLI was running, so it may have changed the Container.
        raise Problem(UNVERIFIED) from None


def _recoverable(turn, *more):
    """The ordinary stop, or the rest of it after a window. A stall counts only when it
    is certain that no outer stop was sent."""
    name, cid, started = turn.expected
    report = Report(name, cid, turn.gate, recovery=True, turn=turn)
    try:
        # A run that says that it needs longer has its own limits, so it is not cut. That
        # would hide the end of a cleanup and lead to a window that is not needed.
        word, status = run_cli(name, cid, started, lambda: max(LIMIT, report.longest + RESERVE),
                               turn.start, report, more, turn.aborted)
        if report.valid and not report.sent and (status is None or report.stall):
            turn.running = False
            if turn.gate.cancelled:
                raise Problem(*turn.refused())
            raise report.stall or Stall("run-silent")
        if status is None and report.sent:
            return after_a_stop(cid, started)
        return judge(name, cid, word, status)
    except ControlError:
        raise
    except Exception:
        raise Problem(UNVERIFIED) from None


def observe(cid, started, limit=0):
    """What became of this run of the Container: ended, running, changed or None. Only
    reads, again until it has ended or `limit` seconds are over."""
    end = time.monotonic() + limit
    while True:
        try:
            begun, _, state = t3.output("docker", "inspect", "--type", "container", "-f",
                                        "{{.State.StartedAt}} {{.State.Status}}", cid, timeout=8).partition(" ")
            seen = "changed" if begun != started else "ended" if state in ("exited", "dead") else "running"
        except (OSError, ValueError, sp.SubprocessError):
            seen = None
        if seen in ("ended", "changed") or time.monotonic() >= end:
            return seen
        time.sleep(1)


def after_a_stop(cid, started):
    """An ordinary stop was sent, but its run ended without a result."""
    seen = observe(cid, started)
    if seen == "ended":
        return ERRORS, "Boxa je zastavená, ale její kontejner se neodstranil."
    if seen == "changed":
        return CHANGED, TEXTS[CHANGED]
    return UNVERIFIED, "Zastavení už bylo odeslané, ale konec Boxy není ověřený. Další se neposílá."


def forced(turn, place):
    """Send the one emergency stop. Returns the state and its text, or None when the
    Boxa had ended by itself before. Nothing is ever sent again."""
    name, cid, started = turn.expected
    report = Report(name, cid, turn.gate, recovery=True, turn=turn)
    try:
        run_cli(name, cid, started, STEP_LIMIT, turn.start, report, ("--recovery-emergency", place), turn.aborted)
    except Problem:
        raise
    except Exception:
        report.valid = False
    if report.valid and not report.sent:
        turn.running = False
        if report.said == ("recheck", "ended"):
            return None
        if turn.gate.cancelled:
            raise Problem(*turn.refused())
        if report.word in (CHANGED, GONE):
            return report.word, TEXTS[report.word]
        return UNVERIFIED, ("Nouzové zastavení se neposlalo. Těsně před ním nešlo znovu ověřit, "
                            "že jde o stejnou Boxu. Zkontroluj ji a zkus zastavení znovu.")
    # It may have reached Docker, whatever the run said.
    turn.sent = True
    refused = report.said == ("emergency", "refused")
    seen = observe(cid, started, 0 if refused else OBSERVE)
    if seen == "ended":
        return KEPT, FORCED
    if seen == "changed":
        return CHANGED, TEXTS[CHANGED]
    if seen == "running" and refused:
        return RUNNING, "Docker nouzové zastavení odmítl. Boxa stále běží."
    return UNVERIFIED, "Nouzové zastavení bylo odeslané, ale konec Boxy není ověřený. Další se neposílá."


def each(check, items):
    """Run a check for all items, three at once. The first error is raised."""
    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(check, items))


class Gate:
    """The shared decision of one operation whether another stop may begin.

    A stop has begun when `Popen` of its CLI run is called, which happens only in
    `start` and under the same lock as a cancel. So exactly one of them is first. A
    problem of one Project closes nothing. With `halt` an admission error does,
    because then it is about the whole operation, as a newly busy Lab for a quit. A
    run that has begun is ended only by a cancel, and only before its outer stop.
    """
    fallback = False    # see Turn

    def __init__(self, admit, halt):
        self.admit, self.halt = admit, halt
        self.cond = threading.Condition()
        self.closed = self.cancelled = self.sealed = False
        self.windows = {}
        self.free, self.urgent = AT_ONCE, 0
        self.turns = {}

    def close(self):
        with self.cond:
            self.closed = True
            self.cond.notify_all()

    def check(self, root, expected):
        """May this target be stopped now? A worker asks again inside the lock of
        the Container, because it can wait there for a long time."""
        try:
            if self.admit(root, expected) is False:
                raise Problem(SKIPPED)
        except Stall:
            raise
        except Exception:
            if self.halt:
                self.close()
            raise
        if self.closed:
            raise Problem(UNTOUCHED)

    @contextmanager
    def start(self):
        with self.cond:
            if self.closed:
                raise Problem(UNTOUCHED)
            yield

    # --- Three at once. One that waits in a window gives its place away. ---

    def take(self, turn, urgent=False):
        """Wait for a place. The rest of a recovery goes first. False when closed."""
        with self.cond:
            self.urgent += urgent
            try:
                while not self.closed and (not self.free or (self.urgent and not urgent)):
                    self.cond.wait()
                if not self.closed:
                    self.free -= 1
                    turn.slot = True
                return not self.closed
            finally:
                self.urgent -= urgent
                self.cond.notify_all()

    def give(self, turn):
        with self.cond:
            self.free += turn.slot
            turn.slot = False
            self.cond.notify_all()

    # --- What a person decides ---

    def cancellable(self):
        return any(turn.fallback for turn in self.turns.values()) and not (self.cancelled or self.sealed)

    def cancel(self):
        with self.cond:
            if self.sealed or not (self.cancelled or self.cancellable()):
                raise ControlError("Tuhle akci už zrušit nejde. Zkontroluj její výsledek.")
            self.cancelled = self.closed = True
            self.cond.notify_all()

    def choose(self, ident, choice):
        with self.cond:
            window = self.windows.get(ident)
            if not window or self.closed:
                raise ControlError("Tohle rozhodnutí už neplatí, stav se mezitím změnil.")
            if choice == "check":
                window.again = True
            elif not window.place:
                raise ControlError("Boxu teď nejde bezpečně zastavit nouzově. Nejdřív ji znovu ověř.")
            else:
                window.now = True
            self.cond.notify_all()

    def seal(self):
        """After the stops: from now on a cancel comes too late. False after one."""
        with self.cond:
            self.sealed = not self.cancelled
            return self.sealed


class Turn:
    """One target of an operation, for `stop_one` and its recovery."""

    def __init__(self, gate, root, expected, fallback):
        self.gate, self.root, self.expected, self.fallback = gate, root, expected, fallback
        self.slot = self.running = self.sent = False
        self.step = ""      # the last step that the CLI has said

    def check(self, root, expected):
        self.gate.check(root, expected)

    @contextmanager
    def start(self):
        with self.gate.start():
            self.running = True
            yield

    def aborted(self):
        return self.gate.cancelled and not self.sent

    def refused(self):
        """The state and its text when the operation does not go on with this target."""
        begun = {"prepare": " Příprava už ale začala, okno Allow-for a Agent-browser mohly skončit.",
                 "inner": " Její služby se ale už začaly vypínat a uvnitř to může pokračovat."}.get(self.step)
        why = "Vypnutí je zrušené." if self.gate.cancelled else "Zastavování nepokračuje, protože se změnil stav T3."
        if begun:
            return CANCELLED, why + " Boxa běží dál." + begun
        return UNTOUCHED, why + " S Boxou se nic nestalo." if self.gate.cancelled else TEXTS[UNTOUCHED]


class Window:
    """What the panel shows of one stalled stop. Only its own thread changes it, and
    `Gate.choose` leaves a choice in it."""

    def __init__(self, stall, left):
        self.id, self.stall, self.left = secrets.token_hex(8), stall, left
        self.place = ""         # the directory of the check from outside, empty before it
        self.blocked = ""       # why there is no such check, a key of BLOCKED
        self.patience = WINDOW  # s to get one
        self.looks, self.looking, self.next = 0, False, 0
        self.now = self.again = False
        self.sample = clock()

    def charge(self):
        """Take the time since the last sample from the countdown. Time that nobody could
        see it, as in a suspended machine, counts only GAP seconds."""
        now = clock()
        passed = min(max(0, now - self.sample), GAP)
        self.sample = now
        self.next -= passed
        if self.place:
            self.left -= passed
        else:
            self.patience -= passed

    def view(self):
        stage, reason, advice = STALLS[self.stall.reason]
        left = self.left - min(max(0, clock() - self.sample), GAP)
        return {"window": self.id, "stage": stage, "reason": reason, "looking": self.looking,
                "next": BLOCKED[self.blocked] if self.blocked else advice, "looks": self.looks,
                "risk": RISK if self.place else "", "left": math.ceil(max(0, left)) if self.place else None}


class Probe(threading.Thread):
    """One look at a waiting Boxa. It only reads. Its window does not wait for it: a
    choice, the end of the countdown or a cancel leaves it behind."""

    def __init__(self, turn, window, look, by_hand):
        super().__init__(daemon=True, name="look")
        self.turn, self.window, self.look, self.by_hand = turn, window, look, by_hand
        self.first = not window.looks
        self.answer, self.abandoned = None, False
        self.start()

    def run(self):
        try:
            answer = self.ask()
        except Exception as exc:
            answer = ("problem", exc)
        with self.turn.gate.cond:
            self.answer = answer
            self.turn.gate.cond.notify_all()

    def ask(self):
        """`again` when the checks of the Lab pass now, `resume` with the end of the
        preparation, `eligible` with the directory, `blocked` with why, `gone` or `same`."""
        stall = self.window.stall
        early = stall.reason in ("inside", "job")
        if early and not self.first:
            try:
                self.look(self.turn.root, self.turn.expected, self.turn)
                return "again", ""
            except Stall:
                pass
        if early and self.window.place:
            return "same", ""
        if self.window.place and stall.nonce:
            what, value = self.cli("--recovery-look", stall.reason, stall.nonce, "true" if self.by_hand else "false")
        else:
            what, value = self.cli("--recovery-check")
        if what == "recheck":
            return ("same", "") if value == "same" else ("resume", value)
        if self.window.place and what in ("eligible", "blocked"):
            return "same", ""   # the last step asks for all of it again
        return what, value

    def cli(self, *more):
        name, cid, started = self.turn.expected
        report = Report(name, cid, self.turn.gate, recovery=True)
        with suppress(Problem):
            run_cli(name, cid, started, STEP_LIMIT, nullcontext, report, more,
                    lambda: self.abandoned or self.turn.gate.closed)
        if report.valid and report.word == CHANGED:
            raise Problem(CHANGED)
        if report.valid and report.word == GONE:
            return "gone", ""
        return report.said if report.valid and report.said else ("blocked", "unclear")


def wait_for_a_decision(turn, stall, left, look):
    """Show one window until exactly one thing ends it, in this order: the preparation
    is over, a cancel or a closed gate, the choice of the owner, the end of the
    countdown. Returns what to do, its value and what is left of the countdown."""
    gate, window, probe = turn.gate, Window(stall, left), None
    with gate.cond:
        gate.windows[window.id] = window
    RECORD.row(turn.expected[0], gate, window=window, state="working", text="Řádné zastavení nepokračuje.")
    try:
        while True:
            with gate.cond:
                if gate.closed:
                    raise Problem(*turn.refused())
                window.charge()
                answer = probe and probe.answer
                if answer:
                    probe, window.looking = None, False
                    window.looks, window.next = window.looks + 1, RECHECK
                elif window.place and (window.now or window.left <= 0):
                    return "force", window.place, window.left
                elif not window.place and window.patience <= 0:
                    raise Problem(UNVERIFIED, f"{STALLS[stall.reason][1]} {BLOCKED[window.blocked or 'unclear']} "
                                  "Nouzové zastavení se neposlalo.")
                elif not probe and (window.again or window.next <= 0):
                    probe = Probe(turn, window, look, window.again)
                    window.looking, window.again = True, False
                else:
                    gate.cond.wait(TICK)
                    continue
                if answer:
                    what, value = answer
                    if what == "eligible":
                        window.place, window.blocked = value, ""
                    elif what == "blocked":
                        window.blocked = value
                    elif what == "problem":
                        raise value
                    elif what != "same":
                        return what, value, window.left
            RECORD.touch()
    finally:
        with gate.cond:
            gate.windows.pop(window.id, None)
        if probe:
            probe.abandoned = True
        RECORD.row(turn.expected[0], gate, window=None)


def recover(turn, stall, stop_one, rescue, look):
    """Bring a stalled stop to its end. Returns the state and its text."""
    name, left = turn.expected[0], WINDOW
    while True:
        # A cleanup that ran since the last window gets its own one, and first the rest
        # of its limit, because the configured grace of the services is in it. What was
        # left when a Boxa answered for a moment is not given again.
        if stall.reason.startswith("cleanup-"):
            left = WINDOW + stall.rest
        turn.gate.give(turn)
        what, value, left = wait_for_a_decision(turn, stall, left, look)
        if what == "gone":
            return GONE, TEXTS[GONE]
        early = stall.reason in ("inside", "job")
        if early and what == "resume":
            return KEPT, TEXTS[KEPT]    # it ended before its identity was verified inside
        RECORD.running(name, turn.gate, f"Čeká se na volné místo, najednou běží nejvýš {AT_ONCE} zastavení…")
        if not turn.gate.take(turn, urgent=True):
            raise Problem(*turn.refused())
        try:
            if what == "again":
                return stop_one(turn.root, turn.expected, turn), None
            RECORD.running(name, turn.gate, "Znovu se ověřuje Boxa a práce v T3…")
            with rescue(turn.root, turn.expected, turn):
                if what == "force":
                    result = forced(turn, value)
                    if result:
                        return result
                    if early:
                        return KEPT, TEXTS[KEPT]
                    value = "ended"
                return _recoverable(turn, "--recovery-resume", value)
        except Stall as again:
            stall = again


@contextmanager
def step(failure):
    """Work after the stops. `failure` is what the record says when it raises."""
    try:
        yield
    except BaseException:
        RECORD.note(failure)
        raise


def cancelled(action, targets, states):
    """What a cancelled operation had done until then."""
    parts = ["Vypnutí je zrušené. Nic dalšího se nezastaví a nic se znovu nespouští."]
    for title, group in (("Zastavené Boxy", ENDED), ("Výsledek vyžaduje kontrolu", (RUNNING, CHANGED, UNVERIFIED)),
                         ("Nezastavené Boxy", (CANCELLED, SKIPPED, UNTOUCHED))):
        names = [root.name for root, _ in targets if states[root] in group]
        if names:
            parts.append(title + " · " + ", ".join(names) + ".")
    return " ".join(parts + ["T3 Lab běží dál."] * (action == "quit"))


def stop_many(action, targets, stop_one, admit, *, halt=False, operation=None, failure="", then=None,
              rescue=None, look=None):
    """Stop the confirmed targets and raise when one had no plain success.

    `admit` returns False to skip a target and raises to refuse it. It runs in
    this thread before a target is handed over and again in the worker, where
    `stop_one(root, expected, gate)` calls `gate.check` and begins its CLI run in
    `gate.start`. With `halt` an admission error closes the gate (see Gate).

    This is the whole action for the record. `then` gets {root: state} after a
    success, does what follows the stops and gives the result. `failure` is
    added to the error of the stops. `operation` is the ID for the record.

    With `rescue` a stalled stop gets a recovery window. `rescue(root, expected, gate)`
    is the context for its last step: the lock of the Container, and a refusal when
    there is new work. `look(root, expected, gate)` repeats the checks before the CLI.
    """
    gate, states, texts, ok = Gate(admit, halt), {}, {}, False
    turns = {root: Turn(gate, root, expected, rescue is not None) for root, expected in targets}

    def settle(target, state, text=None):
        root, (name, _, _) = target
        with gate.cond:
            if root in states:
                return      # a cancel did not wait for its worker
            states[root], texts[root] = state, text or TEXTS[state]
            RECORD.settle(name, gate, state, texts[root])
            gate.cond.notify_all()

    def problem(target, exc):
        if isinstance(exc, Problem):
            if gate.cancelled and exc.state == UNTOUCHED:
                return turns[target[0]].refused()
            return exc.state, str(exc)
        # Everything else comes from the checks before the CLI.
        text = str(exc) if isinstance(exc, ControlError) else ""
        if turns[target[0]].step in ("prepare", "inner"):   # the ones after a window
            return CANCELLED, f"{text or 'Boxu se nepodařilo znovu ověřit.'} Boxa běží dál, její zastavení se nedokončilo."
        return UNTOUCHED, text or "Boxu se nepodařilo ověřit. Nic se s ní nestalo."

    def work(target):
        turn, text = turns[target[0]], None
        try:
            RECORD.row(target[1][0], gate, **{"from": time.monotonic()})
            RECORD.running(target[1][0], gate, STEPS["check"] + "…")
            try:
                state = stop_one(*target, turn)
            except Stall as stall:
                state, text = recover(turn, stall, stop_one, rescue, look)
            result = (state, text) if state in STATES else (UNVERIFIED,)
        except Exception as exc:
            result = problem(target, exc)
        # Here and not in the main thread, which can be busy with a slow check.
        settle(target, *result)
        gate.give(turn)

    gate.turns = turns
    RECORD.begin(action, targets, operation, gate)
    try:
        for target in targets:
            turn = turns[target[0]]
            if not gate.take(turn):
                settle(target, *turn.refused())
                continue
            try:
                gate.check(*target)
            except Stall:
                pass    # the worker asks again and opens the window
            except Exception as exc:
                settle(target, *problem(target, exc))
                gate.give(turn)
                continue
            # Not joined: after a cancel one can still wait for a lock or for Docker. It
            # begins nothing any more, because the gate is closed.
            threading.Thread(target=work, args=(target,), daemon=True, name="stop").start()
        with gate.cond:
            while len(states) < len(targets):
                if gate.cancelled:
                    for target in targets:
                        turn = turns[target[0]]
                        if not (turn.running or turn.sent):
                            settle(target, *turn.refused())
                if len(states) < len(targets):
                    gate.cond.wait(TICK if gate.cancelled else None)

        note = ""
        if not gate.cancelled and any(state in ENDED for state in states.values()) and not shared():
            note = ("Stav společných služeb Traefik a DNS není jistý. Mohou ještě běžet. "
                    "Ověř je příkazem docker ps -a --filter name=boxa_")
            RECORD.note(note)
        parts = []
        failed = [root for root, _ in targets if states[root] not in SUCCESS + (SKIPPED, UNTOUCHED)
                  or texts[root] not in TEXTS.values() and states[root] == UNTOUCHED]
        if failed:
            parts.append("Zastavení nebo úklid se nezdařil u " + ", ".join(root.name for root in failed) + ". "
                         + (texts[failed[0]] if len(failed) == 1 else "Ověř stav."))
        skipped = {}
        for root, _ in targets:
            if states[root] == SKIPPED:
                skipped.setdefault(texts[root], []).append(root.name)
        for text, left in skipped.items():
            reason = "Vynecháno kvůli změně aktivity" if text == TEXTS[SKIPPED] else text.rstrip(".")
            parts.append(reason + " · " + ", ".join(left) + ".")
        untouched = [root.name for root, _ in targets if states[root] == UNTOUCHED and root not in failed]
        if untouched:
            parts.append("Nedotčené Boxy · " + ", ".join(untouched) + ".")
        if note:
            parts.append(("" if parts else "Boxy jsou zastavené. ") + note)
        if parts and not gate.cancelled:
            if failure:
                parts.append(failure)
                RECORD.note(failure)
            raise ControlError(" ".join(parts))
        if not gate.seal():
            RECORD.note(cancelled(action, targets, states))
            raise ControlError(cancelled(action, targets, states))
        result = then(states) if then else states
        ok = True
        return result
    finally:
        # Closed, not cancelled: a window that is still open sends nothing any more, and a run
        # that has begun goes on. Under one lock, so no worker writes between the two.
        with gate.cond:
            gate.close()
            RECORD.finish(ok)
