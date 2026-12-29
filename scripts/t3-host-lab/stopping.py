"""Stops of verified Containers: one CLI run per Project, at most three at once.

The course and the result of each run come from the report of `boxa stop`
(ADR 0035, seventh amendment). Everything else that the CLI prints is dropped,
so no text from outside gets into the picker.
"""
from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait
from contextlib import contextmanager, nullcontext, suppress
import os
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

STOPPED, GONE, ERRORS = "stopped", "gone", "errors"
RUNNING, CHANGED, UNVERIFIED = "running", "changed", "unverified"
SKIPPED, UNTOUCHED = "skipped", "untouched"
ENDED = (STOPPED, GONE, ERRORS)
SUCCESS = (STOPPED, GONE)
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
}
REASONS = {"refused": "Docker zastavení odmítl. Boxa stále běží.",
           "no-grace": "Boxa nemá konečný limit pro zastavení. Stále běží.",
           "no-helper": "Úklid uvnitř Boxy se nepodařilo spustit. Boxa stále běží."}
# What a stop left of the Agent-browser session on the host, for `warnings` of a
# row. Only old files can wait: everything else is an open access or may be one.
FILES_ONLY = {"files", "files-unknown"}
LINE = re.compile(r"boxa-stop 1 ([0-9a-f]{64}) (?:step (check|prepare|inner|outer|remove)"
                  r"|long ([0-9]{1,9}) ([0-9]{1,9})"
                  r"|browser (processes|display-grant|firewall-rule|files|files-unknown|unknown)"
                  r"|result (stopped|stopped-errors|gone|changed|unknown|unverified|refused|no-grace|no-helper))")


class Problem(ControlError):
    """A stop without a plain success, with its state."""
    def __init__(self, state, text=None):
        super().__init__(text or TEXTS[state])
        self.state = state


class Record:
    """The last operation, for /progress. Only fixed texts, numbers, names from
    the catalog and verified IDs. It never waits for the operation itself.

    The stops settle their rows. `done` and `ok` come only from the end of the
    whole action, so a restart or a quit is not over with its last stop."""

    def __init__(self):
        self.changed = threading.Condition()
        self.version = 0
        self.id = secrets.token_hex(8)  # also voids a confirmation given before
        self.data = None

    def _update(self, change):
        with self.changed:
            change()
            self.version += 1
            self.changed.notify_all()

    def begin(self, action, targets, operation=None):
        def change():
            self.id = operation or secrets.token_hex(8)
            self.data = {"action": action, "done": None, "ok": False, "note": "", "rows": {
                name: {"name": root.name, "container": cid, "state": "queued", "text": "Čeká.",
                       "long": "", "check": "", "warnings": [], "from": None, "seconds": None}
                for root, (name, cid, _) in targets}}
        self._update(change)

    def row(self, name, **values):
        with self.changed:
            row = self.data and self.data["rows"].get(name)
        if row:
            self._update(lambda: row.update(values))

    def running(self, name, text):
        self.row(name, state="working", text=text)

    def settle(self, name, state, text):
        with self.changed:
            row = self.data["rows"][name]
            start, cid = row["from"], row["container"]
        self.row(name, state=state, text=text, seconds=start and round(time.monotonic() - start),
                 check=f"docker inspect -f '{{{{.State.Status}}}}' {cid}"
                 if state in (RUNNING, UNVERIFIED) else "")

    def note(self, text):
        self._update(lambda: self.data.update(note=f"{self.data['note']} {text}".strip()))

    def finish(self, ok):
        def change():
            open_rows = {row["state"] for row in self.data["rows"].values()}.difference(SUCCESS)
            if not ok and not self.data["note"] and (not open_rows or open_rows & {"queued", "working"}):
                self.data["note"] = "Akce se nečekaně přerušila. Ověř stav Box."
            self.data.update(ok=ok, done=time.monotonic())
        self._update(change)

    def view(self):
        with self.changed:
            now, data = time.monotonic(), self.data
            # An open access does not disappear from the record by itself.
            if not data or (data["done"] is not None and now - data["done"] > KEEP
                            and all(FILES_ONLY.issuperset(row["warnings"]) for row in data["rows"].values())):
                return {"version": self.version, "operation": None}
            rows = []
            for row in data["rows"].values():
                row = dict(row)
                start = row.pop("from")
                if row["state"] == "working" and start is not None:
                    row["seconds"] = round(now - start)
                rows.append(row)
            done = data["done"] is not None
            return {"version": self.version, "operation": {
                "id": self.id, "action": data["action"], "done": done, "note": data["note"],
                "ok": data["ok"], "rows": rows}}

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


def _run(args, line, limit, start=nullcontext):
    """Run the CLI and pass each line of its report on. Returns its exit status,
    or None after the limit. Only a run that did not begin raises UNTOUCHED."""
    try:
        with start():
            proc = sp.Popen([t3.ROOT / "docker-run.sh", "stop", *args], stdin=sp.DEVNULL, stdout=sp.PIPE,
                            stderr=sp.DEVNULL, start_new_session=True)
    except (OSError, ValueError, sp.SubprocessError):
        raise Problem(UNTOUCHED, "Příkaz boxa se nepodařilo spustit.") from None
    ended = False
    try:
        out, leader = proc.stdout.fileno(), os.pidfd_open(proc.pid)
        try:
            os.set_blocking(out, False)
            deadline, sources, size, rest = time.monotonic() + limit, [out, leader], 0, b""
            while True:
                ready = select.select(sources, [], [], max(0, deadline - time.monotonic()))[0]
                if not ready:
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
                size += len(chunk)
                if size <= REPORT_BYTES:
                    *lines, rest = (rest + chunk).split(b"\n")
                    for item in lines:
                        line(item.decode("ascii", "replace"))
                elif chunk:
                    line("")  # too long to be a report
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


def run_cli(name, cid, started, limit=None, start=nullcontext):
    """One verified stop. Returns the word of the result line and the exit
    status. The word is None without exactly one valid result as the last line."""
    word, valid, warnings = None, True, []

    def line(text):
        nonlocal word, valid
        match = LINE.fullmatch(text)
        if not match or match[1] != cid or word:
            valid = False
        elif match[2]:
            RECORD.running(name, STEPS[match[2]] + "…")
        elif match[3]:
            RECORD.row(name, long=f"Zastavení může trvat až {int(match[3])} s, z toho vnitřní služby až "
                       f"{int(match[4])} s. T3 Lab čeká nejvýš {LIMIT} s.")
        elif match[5]:
            if match[5] not in warnings:
                warnings.append(match[5])
                RECORD.row(name, warnings=list(warnings))
        else:
            word = match[6]

    status = _run([name.removeprefix("boxa-"), "--expect-id", cid, "--expect-started", started],
                  line, LIMIT if limit is None else limit, start)
    return (word if valid else None), status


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


def stop(name, cid, started, start=nullcontext):
    RECORD.running(name, STEPS["check"] + "…")
    try:
        return judge(name, cid, *run_cli(name, cid, started, start=start))
    except Problem:
        raise
    except Exception:
        # The CLI was running, so it may have changed the Container.
        raise Problem(UNVERIFIED) from None


def each(check, items):
    """Run a check for all items, three at once. The first error is raised."""
    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(check, items))


class Gate:
    """The shared decision of one operation whether another stop may begin.

    A stop has begun when `Popen` of its CLI run is called, which happens only
    in `start`. With `halt` the first problem closes the gate under the same
    lock, so a stop begins either before that problem is known or never. A run
    that has begun is not ended by it.
    """

    def __init__(self, admit, halt):
        self.admit, self.halt = admit, halt
        self.lock = threading.Lock()
        self.closed = False

    def check(self, root, expected):
        """May this target be stopped now? A worker asks again inside the lock of
        the Container, because it can wait there for a long time."""
        if self.admit(root, expected) is False:
            raise Problem(SKIPPED)
        if self.closed:
            raise Problem(UNTOUCHED)

    @contextmanager
    def start(self):
        with self.lock:
            if self.closed:
                raise Problem(UNTOUCHED)
            yield

    def ended(self, state):
        with self.lock:
            self.closed |= self.halt and state not in SUCCESS


@contextmanager
def step(failure):
    """Work after the stops. `failure` is what the record says when it raises."""
    try:
        yield
    except BaseException:
        RECORD.note(failure)
        raise


def stop_many(action, targets, stop_one, admit, *, halt=False, operation=None, failure="", then=None):
    """Stop the confirmed targets and raise when one had no plain success.

    `admit` returns False to skip a target and raises to refuse it. It runs in
    this thread before a target is handed over and again in the worker, where
    `stop_one(root, expected, gate)` calls `gate.check` and begins its CLI run in
    `gate.start`. With `halt` the first problem closes the gate (see Gate).

    This is the whole action for the record. `then` gets {root: state} after a
    success, does what follows the stops and gives the result. `failure` is
    added to the error of the stops. `operation` is the ID for the record.
    """
    gate, states, texts, ok = Gate(admit, halt), {}, {}, False

    def settle(target, state, text=None):
        root, (name, _, _) = target
        gate.ended(state)
        states[root], texts[root] = state, text or TEXTS[state]
        RECORD.settle(name, state, texts[root])

    def problem(exc):
        if isinstance(exc, Problem):
            return exc.state, str(exc)
        # Everything else comes from the checks before the CLI.
        return UNTOUCHED, str(exc) if isinstance(exc, ControlError) else "Boxu se nepodařilo ověřit. Nic se s ní nestalo."

    def work(target):
        RECORD.row(target[1][0], **{"from": time.monotonic()}, state="working", text=STEPS["check"] + "…")
        try:
            state = stop_one(*target, gate)
            result = (state if state in ENDED else UNVERIFIED,)
        except Exception as exc:
            result = problem(exc)
        # Here and not in the main thread, which can be busy with a slow check.
        settle(target, *result)

    RECORD.begin(action, targets, operation)
    try:
        with ThreadPoolExecutor(max_workers=AT_ONCE, thread_name_prefix="stop") as pool:
            active = set()
            for target in targets:
                if len(active) == AT_ONCE:
                    active = wait(active, return_when=FIRST_COMPLETED).not_done
                if gate.closed:
                    settle(target, UNTOUCHED)
                    continue
                try:
                    gate.check(*target)
                except Exception as exc:
                    settle(target, *problem(exc))
                    continue
                active.add(pool.submit(work, target))

        note = ""
        if any(state in ENDED for state in states.values()) and not shared():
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
        if parts:
            if failure:
                parts.append(failure)
                RECORD.note(failure)
            raise ControlError(" ".join(parts))
        result = then(states) if then else states
        ok = True
        return result
    finally:
        RECORD.finish(ok)
