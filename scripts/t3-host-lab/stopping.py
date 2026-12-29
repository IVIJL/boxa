"""Stops of verified Containers: one CLI run per Project, at most three at once.

The course and the result of each run come from the report of `boxa stop`
(ADR 0035, seventh amendment). Everything else that the CLI prints is dropped,
so no text from outside gets into the picker.
"""
from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait
from contextlib import suppress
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
LINE = re.compile(r"boxa-stop 1 ([0-9a-f]{64}) (?:step (check|prepare|inner|outer|remove)"
                  r"|long ([0-9]{1,9}) ([0-9]{1,9})"
                  r"|result (stopped|stopped-errors|gone|changed|unknown|unverified|refused|no-grace|no-helper))")


class Problem(ControlError):
    """A stop without a plain success, with its state."""
    def __init__(self, state, text=None):
        super().__init__(text or TEXTS[state])
        self.state = state


class Record:
    """The last operation, for /progress. Only fixed texts, numbers, names from
    the catalog and verified IDs. It never waits for the operation itself."""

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

    def begin(self, action, targets):
        def change():
            self.id = secrets.token_hex(8)
            self.data = {"action": action, "done": None, "note": "", "rows": {
                name: {"name": root.name, "container": cid, "state": "queued", "text": "Čeká.",
                       "long": "", "check": "", "from": None, "seconds": None}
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

    def finish(self, note):
        self._update(lambda: self.data.update(note=note, done=time.monotonic()))

    def view(self):
        with self.changed:
            now, data = time.monotonic(), self.data
            if not data or (data["done"] is not None and now - data["done"] > KEEP):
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
                "ok": done and not data["note"] and all(r["state"] in SUCCESS for r in rows),
                "rows": rows}}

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


def _run(args, line, limit):
    """Run the CLI and pass each line of its report on. Returns its exit status,
    or None after the limit. Only a start that failed raises UNTOUCHED."""
    try:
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


def run_cli(name, cid, started, limit=None):
    """One verified stop. Returns the word of the result line and the exit
    status. The word is None without exactly one valid result as the last line."""
    word, valid = None, True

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
        else:
            word = match[5]

    status = _run([name.removeprefix("boxa-"), "--expect-id", cid, "--expect-started", started],
                  line, LIMIT if limit is None else limit)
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


def stop(name, cid, started):
    RECORD.running(name, STEPS["check"] + "…")
    try:
        return judge(name, cid, *run_cli(name, cid, started))
    except Problem:
        raise
    except Exception:
        # The CLI was running, so it may have changed the Container.
        raise Problem(UNVERIFIED) from None


def each(check, items):
    """Run a check for all items, three at once. The first error is raised."""
    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(check, items))


def stop_many(action, targets, stop_one, admit, *, halt=False):
    """Stop the confirmed targets and raise when one had no plain success.

    `admit` runs in this thread right before each one. It returns False to skip
    the target. With `halt` the first problem closes the admission: started work
    ends on its own and the rest stays untouched. Returns {root: state}.
    """
    RECORD.begin(action, targets)
    states, texts, active, queue, closed = {}, {}, {}, list(targets), False

    def settle(target, state, text=None):
        root, (name, _, _) = target
        states[root], texts[root] = state, text or TEXTS[state]
        RECORD.settle(name, state, texts[root])

    def problem(exc):
        if isinstance(exc, Problem):
            return exc.state, str(exc)
        # Everything else comes from the checks before the CLI.
        return UNTOUCHED, str(exc) if isinstance(exc, ControlError) else "Boxu se nepodařilo ověřit. Nic se s ní nestalo."

    def work(target):
        RECORD.row(target[1][0], **{"from": time.monotonic()}, state="working", text=STEPS["check"] + "…")
        return stop_one(*target)

    def collect(futures):
        nonlocal closed
        for future in futures:
            target, exc = active.pop(future), future.exception()
            state = future.result() if exc is None else None
            if state in ENDED:
                settle(target, state)
            else:
                settle(target, *(problem(exc) if exc else (UNVERIFIED, None)))
            closed |= halt and states[target[0]] not in SUCCESS

    note = "Zastavení se nečekaně přerušilo. Ověř stav Box."
    try:
        with ThreadPoolExecutor(max_workers=AT_ONCE, thread_name_prefix="stop") as pool:
            while queue or active:
                collect([future for future in active if future.done()])
                if queue and (closed or len(active) < AT_ONCE):
                    target = queue.pop(0)
                    if closed:
                        settle(target, UNTOUCHED)
                        continue
                    try:
                        admitted = admit(*target)
                    except Exception as exc:
                        settle(target, *problem(exc))
                        closed |= halt
                        continue
                    if admitted is False:
                        settle(target, SKIPPED)
                        continue
                    active[pool.submit(work, target)] = target
                elif active:
                    wait(active, return_when=FIRST_COMPLETED)
        note = ""
        if any(state in ENDED for state in states.values()) and not shared():
            note = ("Stav společných služeb Traefik a DNS není jistý. Mohou ještě běžet. "
                    "Ověř je příkazem docker ps -a --filter name=boxa_")
    finally:
        RECORD.finish(note)

    def names(*wanted):
        return ", ".join(root.name for root, _ in targets if states[root] in wanted)

    parts = []
    failed = [root for root, _ in targets if states[root] not in SUCCESS + (SKIPPED, UNTOUCHED)
              or texts[root] not in TEXTS.values() and states[root] == UNTOUCHED]
    if failed:
        parts.append("Zastavení nebo úklid se nezdařil u " + ", ".join(root.name for root in failed) + ". "
                     + (texts[failed[0]] if len(failed) == 1 else "Ověř stav."))
    if names(SKIPPED):
        parts.append("Vynecháno kvůli změně aktivity · " + names(SKIPPED) + ".")
    untouched = [root.name for root, _ in targets if states[root] == UNTOUCHED and root not in failed]
    if untouched:
        parts.append("Nedotčené Boxy · " + ", ".join(untouched) + ".")
    if note:
        parts.append(("" if parts else "Boxy jsou zastavené. ") + note)
    if parts:
        raise ControlError(" ".join(parts))
    return states
