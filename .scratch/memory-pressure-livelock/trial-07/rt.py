"""Real-time measurements of the loop copy (issue 07). Run only through run.sh.

usage: rt.py cost | live | pid1 <TERM|INT>
All signals go to processes started here. The one exception is pid1: it signals
PID 1 of its own disposable container, and only after signal_own_loop() has
verified that PID 1 is the loop copy of this very run.
"""

import ctypes
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time

from sink import RECORD_BYTES, Sink, read_slot

HERE = os.path.dirname(os.path.abspath(__file__))
LOOP = os.path.join(HERE, "loop.sh")
TMP = os.environ.get("TMPDIR", "/tmp")
CAP = 10 * 1024**3
results = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    results["pass" if ok else "fail"] += 1
    print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}", flush=True)


def slurp(path):
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def put(path, text):
    """Atomic, so a tick never reads half a file."""
    with open(path + ".new", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(path + ".new", path)


def metrics(pid):
    sched = slurp(f"/proc/{pid}/schedstat").split() or ["0", "0", "0"]
    status = slurp(f"/proc/{pid}/status")
    io = slurp(f"/proc/{pid}/io")

    def field(text, name):
        match = re.search(rf"^{name}:\s+(\d+)", text, re.M)
        return int(match[1]) if match else -1

    return {
        "cpu_ns": int(sched[0]),
        "slices": int(sched[2]),
        "vol": field(status, "voluntary_ctxt_switches"),
        "rss_kb": field(status, "VmRSS"),
        "syscw": field(io, "syscw"),
        "wchar": field(io, "wchar"),
        "fds": len(os.listdir(f"/proc/{pid}/fd")),
    }


def children(pid):
    """(state, command) of each direct child."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        text = slurp(f"/proc/{name}/stat")
        if not text:
            continue
        head, _, tail = text.rpartition(")")
        parts = tail.split()
        if int(parts[1]) == pid:
            found.append((parts[0], head.split("(", 1)[1], int(name)))
    return found


def last_pid():
    """Last PID given out in this PID namespace: unchanged = nobody forked."""
    return int(slurp("/proc/loadavg").split()[4])


def subreaper():
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER


class Loop:
    """One loop copy. As a child subreaper it adopts orphans like PID 1."""

    count = 0

    def __init__(self, variant, orphans=False, stdout=None, **env):
        Loop.count += 1
        self.variant = variant
        self.dir = os.path.join(TMP, f"loop-{Loop.count}")
        os.mkdir(self.dir)
        self.notice = os.path.join(self.dir, "notice")
        self.log = os.path.join(self.dir, "log")
        full = dict(os.environ, TRIAL_NOTICE=self.notice, **env)
        argv = ["bash", LOOP, variant]
        if orphans:
            argv = ["bash", "-c", '(sleep 0.8 & sleep 1.1 & sleep 1.4 &); exec bash "$@"', "x", LOOP, variant]
        self.stdout = stdout
        with open(self.log, "wb") as log:
            self.proc = subprocess.Popen(
                argv, env=full, stdin=subprocess.DEVNULL,
                stdout=log if stdout is None else stdout, stderr=log,
                preexec_fn=subreaper,
            )
        self.pid = self.proc.pid

    def send(self, sig):
        os.kill(self.pid, sig)

    def stop(self, sig=signal.SIGTERM, limit=3.0):
        """Seconds from the signal to the end, or None when it did not end."""
        done = []
        started = time.monotonic()
        waiter = threading.Thread(target=lambda: (self.proc.wait(), done.append(time.monotonic())))
        waiter.daemon = True
        waiter.start()
        self.send(sig)
        waiter.join(limit)
        return done[0] - started if done else None

    def report(self):
        """The one line that the loop prints when it ends."""
        found = re.search(r"^trial: (.*)$", slurp(self.log), re.M)
        return dict(part.split("=") for part in found[1].split()) if found else {}


def fake_cgroup(name, stalled=False):
    path = os.path.join(TMP, name)
    os.mkdir(path)
    write_cgroup(path, 5_000_000, 100)
    put(os.path.join(path, "memory.max"), f"{CAP}\n")
    put(os.path.join(path, "memory.current"), f"{CAP * 99 // 100 if stalled else CAP // 2}\n")
    return path


def write_cgroup(path, total, hits):
    line = "avg10=0.00 avg60=0.00 avg300=0.00 total="
    put(os.path.join(path, "memory.pressure"), f"some {line}{total}\nfull {line}{total}\n")
    put(os.path.join(path, "memory.events.local"), f"low 0\nhigh 0\nmax {hits}\noom 0\noom_kill 0\n")


def start_worker(root, seconds):
    """A real Job worker (scripts/jobs/worker.py) with the real store."""
    from jobs.store import ProjectStore, fingerprint, new_job_id

    store = ProjectStore("trial-07", root)
    store.ensure()
    job = new_job_id()
    os.makedirs(store.job_dir(job), mode=0o700)
    argv = ["/bin/sleep", str(seconds)]
    with open(store.spec_path(job), "w", encoding="utf-8") as fh:
        json.dump({"key": "trial", "argv": argv, "cwd": "/tmp", "envNames": [],
                   "fingerprint": fingerprint(argv, "/tmp", [])}, fh)
    log = open(os.path.join(TMP, f"worker-{os.path.basename(root)}"), "wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "jobs.worker", "trial-07", job, root],
        stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
    )
    return proc, store.heartbeat_path(job), log.name


def wait_file(path, limit=5.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.02)
    return False


# --------------------------------------------------------------------- cost


def cost():
    window = 55.0
    live_root = os.path.join(TMP, "jobs-live")
    old_root = os.path.join(TMP, "jobs-old")
    worker, heartbeat, log = start_worker(live_root, 90)
    check("real Job worker writes its heartbeat", wait_file(heartbeat), slurp(log)[:200])
    for i in range(50):
        path = os.path.join(old_root, "0123456789abcdef", f"job-{i}")
        os.makedirs(path)
        put(os.path.join(path, "heartbeat"), "1700000000.123\n")
    healthy = fake_cgroup("cg-healthy")
    empty_root = os.path.join(TMP, "jobs-none")
    loops = {
        "idle (original)": Loop("idle"),
        "sample, own cgroup files": Loop("sample"),
        "sample, fake files": Loop("sample", TRIAL_CGROUP_DIR=healthy),
        "job, no Job": Loop("job", TRIAL_JOBS_ROOT=empty_root),
        "job, 50 finished Jobs": Loop("job", TRIAL_JOBS_ROOT=old_root),
        "job, live Job": Loop("job", TRIAL_JOBS_ROOT=live_root),
    }
    started = time.monotonic()
    relayed = ("idle (original)", "sample, own cgroup files")
    time.sleep(2.5)
    pid_before = last_pid()
    before = {name: metrics(loop.pid) for name, loop in loops.items()}
    t0 = time.monotonic()
    counts = {name: set() for name in loops}
    sleepers = {name: set() for name in loops}
    # This probe reads cpu.pressure, not memory.pressure. It was inconclusive and
    # says nothing about how often the kernel publishes the memory totals.
    psi_file = "/sys/fs/cgroup/cpu.pressure"
    psi, stamps = [], []
    while time.monotonic() - t0 < window:
        for name, loop in loops.items():
            kids = children(loop.pid)
            counts[name].add(len(kids))
            sleepers[name].update(kid[2] for kid in kids)
        if len(psi) < 100:
            for _ in range(10):
                psi.append(slurp(psi_file))
                stamps.append(time.monotonic())
                time.sleep(0.05)
        else:
            time.sleep(0.5)
    after = {name: metrics(loop.pid) for name, loop in loops.items()}
    wall = time.monotonic() - t0
    pid_after = last_pid()
    for name in relayed:
        put(loops[name].notice, "cadence probe\n")

    changes = [stamps[i] for i in range(1, len(psi)) if psi[i] != psi[i - 1]]
    gaps = [b - a for a, b in zip(changes, changes[1:])]
    print(f"PSI freshness on cpu.pressure, read every 50 ms: {len(changes)} changes in "
          f"{stamps[-1] - stamps[0]:.1f} s, median gap {statistics.median(gaps) if gaps else -1:.2f} s, "
          f"max {max(gaps) if gaps else -1:.2f} s")
    print(f"window {wall:.1f} s, new PIDs in the whole container: {pid_after - pid_before}")
    check("no fork by anybody during the window", pid_after == pid_before)
    base = None
    print("| variant | CPU ms | % of a core | run slices/s | vol. switches/s | children | sleepers seen | write calls | RSS change kB | fds |")
    for name in loops:
        a, b = before[name], after[name]
        cpu = (b["cpu_ns"] - a["cpu_ns"]) / 1e6
        print(f"| {name} | {cpu:.2f} | {cpu / wall / 10:.4f} | {(b['slices'] - a['slices']) / wall:.2f} | "
              f"{(b['vol'] - a['vol']) / wall:.2f} | {sorted(counts[name])} | {len(sleepers[name])} | "
              f"{b['syscw'] - a['syscw']} | {b['rss_kb'] - a['rss_kb']} | {a['fds']}->{b['fds']} |")
        if base is None:
            base = cpu
        check(f"{name}: one child, no write, no new fd",
              counts[name] == {1} and len(sleepers[name]) == 1 and a["syscw"] == b["syscw"]
              and a["fds"] == b["fds"])
    # Cadence: the next relay must come when the 60 s sleeper ends.
    seen = {}
    while len(seen) < len(relayed) and time.monotonic() - started < 63:
        for name in relayed:
            if name not in seen and "cadence probe" in slurp(loops[name].log):
                seen[name] = time.monotonic() - started
        time.sleep(0.02)
    for name in relayed:
        check(f"{name}: notice relayed at the 60 s mark", 59.5 <= seen.get(name, 0) <= 61.0,
              f"{seen.get(name, 0):.2f} s after the start")
    for name, loop in loops.items():
        took = loop.stop()
        report = loop.report()
        print(f"{name}: ended in {took} s, {report}")
        check(f"{name}: clean end", took is not None and loop.proc.returncode == 0)
        ticks = int(report.get("ticks", 0))
        if ticks > 40:
            cpu = (after[name]["cpu_ns"] - before[name]["cpu_ns"]) / 1e6
            print(f"  about {(cpu - base) / wall * 1000:.0f} us CPU per sample above idle")
    worker.terminate()


# --------------------------------------------------------------------- live


def latency():
    print("== TERM and INT latency")
    fresh = os.path.join(TMP, "jobs-fresh")
    os.makedirs(os.path.join(fresh, "p", "job"))
    put(os.path.join(fresh, "p", "job", "heartbeat"), f"{time.time():.3f}\n")
    kinds = {
        "idle": ("idle", {}),
        "sample": ("sample", {}),
        "job (live)": ("job", {"TRIAL_JOBS_ROOT": fresh, "TRIAL_GATE_S": "1"}),
        "sample, timer failed": ("sample", {"TRIAL_TIMER_CMD": "false"}),
        # Nearly always inside a tick, so the signal lands between its reads.
        "sample, tick after tick": ("sample", {"TRIAL_TICK_S": "0.001"}),
    }
    took = {}

    def one(kind, sig, offset):
        variant, env = kinds[kind]
        loop = Loop(variant, TRIAL_SLEEP_S="2", **env)
        time.sleep(offset)
        value = loop.stop(sig)
        took[kind, sig, offset] = (value, loop.proc.returncode)

    threads = []
    # Steps of 0.1 s from 1.5 s: idle phase, tick, end of the 2 s sleeper.
    for step in range(12):
        for sig in (signal.SIGTERM, signal.SIGINT):
            for kind in kinds:
                threads.append(threading.Thread(target=one, args=(kind, sig, round(1.5 + step / 10, 1))))
                threads[-1].start()
                time.sleep(0.01)
    for thread in threads:
        thread.join()
    for kind in kinds:
        for sig in (signal.SIGTERM, signal.SIGINT):
            rows = [took[k] for k in took if k[0] == kind and k[1] == sig]
            good = [v * 1000 for v, code in rows if v is not None and code == 0]
            check(f"{kind} {sig.name}: {len(rows)} phases end with exit 0 in 500 ms",
                  len(good) == len(rows) and max(good) < 500,
                  f"median {statistics.median(good):.1f} ms, max {max(good):.1f} ms")
    for variant in ("idle", "sample"):
        loop = Loop(variant, TRIAL_INNER_STOPS="3")
        time.sleep(0.5)
        value = loop.stop()
        check(f"{variant}: three fake inner stops of 0.5 s run in parallel",
              value is not None and 0.45 < value < 1.0, f"{value:.2f} s")


def failures():
    print("== Failures of the timer and of the files (sleeper 2 s, 9 s run)")
    script = os.path.join(TMP, "flaky")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write('#!/bin/bash\nif [ ! -e "$TRIAL_NOTICE.once" ]; then : > "$TRIAL_NOTICE.once"; exit 1; fi\nexec sleep "$1"\n')
    babble = os.path.join(TMP, "babble")
    with open(babble, "w", encoding="utf-8") as fh:
        fh.write('#!/bin/bash\necho x\nexec sleep "$1"\n')
    os.chmod(script, 0o755)
    os.chmod(babble, 0o755)
    dirs = {name: fake_cgroup(f"cg-{name}") for name in
            ("ok", "nopsi", "isdir", "garbage", "vanish", "perm", "fifo")}
    os.mkdir(os.path.join(TMP, "cg-empty"))
    os.unlink(f"{dirs['nopsi']}/memory.pressure")
    os.unlink(f"{dirs['isdir']}/memory.pressure")
    os.mkdir(f"{dirs['isdir']}/memory.pressure")
    with open(f"{dirs['garbage']}/memory.pressure", "wb") as fh:
        fh.write(b"full \x00\xff total=1e99 $(id)\nfull a b c total=-7" + b"9" * 65536)
    os.chmod(f"{dirs['perm']}/memory.pressure", 0)
    os.unlink(f"{dirs['fifo']}/memory.pressure")
    os.mkfifo(f"{dirs['fifo']}/memory.pressure")

    def sample(cg="ok", **env):
        return Loop("sample", TRIAL_SLEEP_S="2", TRIAL_CGROUP_DIR=dirs.get(cg, os.path.join(TMP, "cg-empty")), **env)

    # name: (loop, expected early, expected sampling, expected state)
    cases = {
        "idle baseline": (Loop("idle", TRIAL_SLEEP_S="2"), None, None, None),
        "no failure": (sample(), "0", "1", "ok"),
        "timer: EOF at once, every time": (sample(TRIAL_TIMER_CMD="false"), "3", "0", "unknown"),
        "timer: command missing, every time": (sample(TRIAL_TIMER_CMD="/nonexistent"), "3", "0", "unknown"),
        "timer: fails once": (sample(TRIAL_TIMER_CMD=script), "1", "1", "ok"),
        "timer: sleeper killed once": (sample(), "1", "1", "ok"),
        "timer: unexpected data": (sample(TRIAL_TIMER_CMD=babble), "0", "1", "unknown"),
        "read interrupted 300 times": (sample(TRIAL_EXTRA_TRAP="USR1"), None, "1", None),
        "loop stopped for 4 s, then continued": (sample(), "0", "1", "ok"),
        "files: all missing": (sample("none"), "0", "1", "unknown"),
        "files: PSI missing": (sample("nopsi"), "0", "1", "unknown"),
        "files: PSI is a directory": (sample("isdir"), "0", "1", "unknown"),
        "files: garbage": (sample("garbage"), "0", "1", "unknown"),
        "files: no permission": (sample("perm"), "0", "1", "unknown"),
        "files: vanish while running": (sample("vanish"), "0", "1", "unknown"),
    }
    cadence = {name: Loop(variant, TRIAL_SLEEP_S="2", **env) for name, variant, env in (
        ("idle", "idle", {}), ("sample", "sample", {}),
        ("sample, timer always fails", "sample", {"TRIAL_TIMER_CMD": "false"}))}
    orphaned = {variant: Loop(variant, orphans=True) for variant in ("idle", "sample")}
    blocked = Loop("sample", TRIAL_CGROUP_DIR=dirs["fifo"])
    soak = Loop("sample", TRIAL_SLEEP_S="1", TRIAL_TICK_S="0.001")
    roots = [os.path.join(TMP, "hb-a"), os.path.join(TMP, "hb-b")]
    workers = [start_worker(root, 60) for root in roots]
    for _, path, log in workers:
        check("real worker started", wait_file(path), slurp(log)[:200])
    watchers = [Loop("job", TRIAL_JOBS_ROOT=root, TRIAL_GATE_S="1") for root in roots]
    beats = [set(), set()]
    relays = {name: [] for name in cadence}
    seen_children = {name: 0 for name in cases}
    t0 = time.monotonic()
    before = None
    did = set()
    alone = None

    def once(key, at):
        if key in did or time.monotonic() - t0 < at:
            return False
        did.add(key)
        return True

    while time.monotonic() - t0 < 10.0:
        now = time.monotonic() - t0
        if once("before", 0.7):
            before = {name: metrics(case[0].pid) for name, case in cases.items()}
            soak_before = metrics(soak.pid)
        if once("kill sleeper", 1.0):
            kids = children(cases["timer: sleeper killed once"][0].pid)
            os.kill(kids[0][2], signal.SIGKILL)
        if once("stop", 2.0):
            cases["loop stopped for 4 s, then continued"][0].send(signal.SIGSTOP)
            watchers[0].send(signal.SIGSTOP)
            os.kill(workers[1][0].pid, signal.SIGSTOP)
        if once("vanish", 3.0):
            os.rename(dirs["vanish"], dirs["vanish"] + ".gone")
        if once("cont", 6.0):
            cases["loop stopped for 4 s, then continued"][0].send(signal.SIGCONT)
        if once("cont worker", 7.5):
            os.kill(workers[1][0].pid, signal.SIGCONT)
        if once("kill watcher", 7.0):
            alone = time.monotonic() - t0
            watchers[0].send(signal.SIGKILL)
            watchers[0].proc.wait()
        if once("blocked before", 1.6):
            blocked_before = metrics(blocked.pid)["slices"]
        if once("blocked", 3.2):
            blocked_runs = metrics(blocked.pid)["slices"] - blocked_before
            blocked_term = threading.Thread(target=lambda: setattr(blocked, "took", blocked.stop(limit=4.0)))
            blocked_term.start()
        if 3.0 < now < 6.0:
            for _ in range(3):
                cases["read interrupted 300 times"][0].send(signal.SIGUSR1)
        for i, (_, path, _) in enumerate(workers):
            try:
                beats[i].add((os.stat(path).st_mtime_ns, now))
            except OSError:
                pass
        for name, loop in cadence.items():
            if not os.path.exists(loop.notice):
                relays[name].append(now)
                put(loop.notice, "x\n")
        if int(now * 20) % 4 == 0:
            for name, case in cases.items():
                seen_children[name] = max(seen_children[name], len(children(case[0].pid)))
        time.sleep(0.03)
    end_wall = time.time()
    after = {name: metrics(case[0].pid) for name, case in cases.items()}
    span = 9.3
    print("| case | CPU ms/s | run slices/s | max children | TERM ms | report |")
    for name, (loop, early, sampling, state) in cases.items():
        cpu = (after[name]["cpu_ns"] - before[name]["cpu_ns"]) / 1e6 / span
        slices = (after[name]["slices"] - before[name]["slices"]) / span
        alive = loop.proc.poll() is None
        took = loop.stop()
        report = loop.report()
        print(f"| {name} | {cpu:.2f} | {slices:.1f} | {seen_children[name]} | "
              f"{-1 if took is None else took * 1000:.1f} | {report} |")
        ok = alive and took is not None and took < 0.5 and loop.proc.returncode == 0
        ok = ok and cpu < 20 and seen_children[name] <= 1
        if report:
            ok = ok and report["events"] == "0"
            ok = ok and (early is None or report["early"] == early)
            ok = ok and (sampling is None or report["sampling"] == sampling)
            ok = ok and (state is None or report["state"] == state)
        check(name, ok)
    soak_after = metrics(soak.pid)
    soak.stop()
    report = soak.report()
    check("soak: no growth of descriptors or memory",
          soak_after["fds"] <= soak_before["fds"] + 1 and soak_after["rss_kb"] - soak_before["rss_kb"] < 256
          and int(report["ticks"]) > 1000,
          f"{report['ticks']} ticks in 10 sleeper cycles, fds {soak_before['fds']}->{soak_after['fds']}, "
          f"RSS {soak_after['rss_kb'] - soak_before['rss_kb']:+d} kB")
    for name, loop in cadence.items():
        steps = [b - a for a, b in zip(relays[name][1:], relays[name][2:])]
        check(f"notice cadence 2 s, {name}", len(steps) >= 3 and all(1.8 < s < 2.4 for s in steps),
              " ".join(f"{s:.2f}" for s in steps))
        loop.stop()
    for variant, loop in orphaned.items():
        kids = children(loop.pid)
        check(f"{variant}: three adopted orphans reaped", len(kids) == 1 and kids[0][0] != "Z", str(kids))
        loop.stop()
    blocked_term.join()
    print(f"FINDING file read that never returns: the loop ran {blocked_runs} times in 1.6 s, "
          f"TERM ended it after {blocked.took} s, {blocked.report()}")
    if blocked.took is None:
        fd = os.open(f"{dirs['fifo']}/memory.pressure", os.O_RDWR | os.O_NONBLOCK)
        os.close(fd)
        try:
            blocked.proc.wait(2)
            print(f"FINDING ... it ended only after the read was released, exit {blocked.proc.returncode}")
        except subprocess.TimeoutExpired:
            print("FINDING ... it did not end within 2 s after the release either")
            blocked.proc.kill()

    def largest_gap(i, start, end):
        stamps = sorted({s for s, seen in beats[i] if start <= seen <= end})
        return max((b - a) / 1e9 for a, b in zip(stamps, stamps[1:]))

    check("heartbeat while the loop copy is stopped", largest_gap(0, 1.5, 7.0) < 2.6,
          f"largest gap {largest_gap(0, 1.5, 7.0):.2f} s")
    check("heartbeat after the loop copy was killed",
          any(s / 1e9 > end_wall - 2.7 for s, _ in beats[0]) and alone is not None)
    took = watchers[1].stop()
    ticks = int(watchers[1].report().get("ticks", 0))
    check("loop goes on while the worker is stopped for 5.5 s", took is not None and ticks >= 8,
          f"{ticks} ticks in about 10 s")
    print(f"heartbeat gap of the stopped worker itself: {largest_gap(1, 0, 10):.2f} s")
    for proc, _, _ in workers:
        proc.terminate()


def full_pipe():
    read_end, write_end = os.pipe()
    os.set_blocking(write_end, False)
    try:
        while True:
            os.write(write_end, b"x" * 4096)
    except BlockingIOError:
        pass
    os.set_blocking(write_end, True)
    return read_end, write_end


def delivery():
    print("== Delivery to the stub, real 1 Hz ticks, fake stall files")
    untrusted()
    tool = subprocess.Popen(["sleep", "1000"])  # the tool that never returns
    system = os.path.join(TMP, "system-psi")
    os.environ["BOXA_MEMHOOK_SYSTEM_PRESSURE_FILE"] = system
    stalled = fake_cgroup("cg-stalled", stalled=True)
    put(system, slurp(f"{stalled}/memory.pressure"))
    env = {"TRIAL_CGROUP_DIR": stalled}

    def route(name, kind, **extra):
        path = os.path.join(TMP, f"sink-{name}")
        return path, dict(env, TRIAL_ROUTE=kind, TRIAL_SINK_PATH=path, **extra)

    loops, paths = {}, {}
    for name in ("slot, no reader", "slot, reader", "slot, path replaced"):
        paths[name], extra = route(name, "slot")
        loops[name] = Loop("sample", **extra)
    paths["slot, FIFO there at start"], extra = route("prefifo", "slot")
    os.mkfifo(paths["slot, FIFO there at start"])
    loops["slot, FIFO there at start"] = Loop("sample", **extra)
    for name in ("fifo, no reader", "fifo, full"):
        paths[name], extra = route(name, "fifo")
        os.mkfifo(paths[name])
        loops[name] = Loop("sample", **extra)
    paths["child, no reader"], extra = route("child", "child")
    os.mkfifo(paths["child, no reader"])
    loops["child, no reader"] = Loop("sample", **extra)
    full = {}
    for name, variant, kind in (("stdout, full", "sample", "stdout"), ("idle, stdout full", "idle", "none")):
        full[name] = full_pipe()
        loops[name] = Loop(variant, stdout=full[name][1], **dict(env, TRIAL_ROUTE=kind))
        os.close(full[name][1])
    read_end, write_end = os.pipe()
    loops["stdout, reader gone"] = Loop("sample", stdout=write_end, **dict(env, TRIAL_ROUTE="stdout"))
    os.close(write_end)
    os.close(read_end)

    time.sleep(0.5)
    fifo_fd = os.open(paths["fifo, full"], os.O_RDWR | os.O_NONBLOCK)
    try:
        while True:
            os.write(fifo_fd, b"x" * 4096)
    except BlockingIOError:
        pass
    os.unlink(paths["slot, path replaced"])
    os.mkfifo(paths["slot, path replaced"])
    time.sleep(1.8)

    start = time.monotonic()
    sink = Sink("Project A")
    answers, first, found = [], None, None
    polls = 0
    second = None
    progress = {}
    total, hits = 5_000_000, 100
    while time.monotonic() - start < 9.5:
        now = time.monotonic() - start
        write_cgroup(stalled, total + int(now * 800_000), hits + int(now * 20))
        put(system, slurp(f"{stalled}/memory.pressure"))
        raw = read_slot(paths["slot, no reader"])
        if found is None and raw and raw.startswith(b"v1 1 1 "):
            found = now
        polls += 1
        if polls % 5 == 0:
            answers.append(sink.take(read_slot(paths["slot, reader"]), "generation-1"))
            if first is None and answers[-1] == "shown":
                first = now
        if second is None and now > 4.8:
            loops["slot, reader"].stop()
            second = Loop("sample", **dict(env, TRIAL_ROUTE="slot", TRIAL_SINK_PATH=paths["slot, reader"]))
            generation_1 = (list(sink.lines), sink.last)
            answers_1 = list(answers)
            answers = []
        if 5.5 < now and not progress:
            progress = {n: metrics(l.pid)["vol"] for n, l in loops.items() if l.proc.poll() is None}
            busy = metrics(loops["slot, no reader"].pid)["cpu_ns"]
            busy_at = now
        time.sleep(0.1)
    busy = (metrics(loops["slot, no reader"].pid)["cpu_ns"] - busy) / 1000
    print(f"CPU per sample inside an incident: about {busy / (time.monotonic() - start - busy_at):.0f} us")
    check("tool never returned, no Job: warning written", found is not None and found < 5,
          f"{found} s after the stall began")
    check("reader took it over once", answers_1.count("shown") == 1 and len(generation_1[0]) == 1,
          f"after {first} s, {answers_1.count('duplicate')} duplicates dropped")
    print(f"  generation 1: {generation_1}")
    record = read_slot(paths["slot, reader"])
    print(f"  replacement loop, same path, old generation label: {sorted(set(answers))}, record {record!r}")
    late = Sink("Project A", last=generation_1[1])
    check("reconnected reader, new Container generation is not taken for a duplicate",
          late.take(record, "generation-2") == "shown")
    again = Sink("Project A", last=late.last)
    check("reconnected reader with kept position", again.take(record, "generation-2") == "duplicate")
    forgetful = Sink("Project A")
    print(f"  reconnected reader without kept position: {forgetful.take(record, 'generation-2')} (one repeat)")
    second.stop()

    print("| route and reader | loop goes on | children | TERM ms | after release |")
    outcome = {}
    for name, loop in loops.items():
        if name == "slot, reader":
            continue
        if loop.proc.poll() is not None:
            print(f"| {name} | ended by itself, code {loop.proc.returncode} | - | - | - |")
            outcome[name] = "died"
            continue
        moves = metrics(loop.pid)["vol"] - progress[name]
        kids = len(children(loop.pid))
        took = loop.stop(limit=2.0)
        released = "-"
        if took is None:
            if name == "fifo, full":
                try:
                    while True:
                        os.read(fifo_fd, 65536)
                except BlockingIOError:
                    pass
            else:
                os.set_blocking(full[name][0], False)
                try:
                    while os.read(full[name][0], 65536):
                        pass
                except BlockingIOError:
                    pass
            try:
                loop.proc.wait(2)
                released = f"ended, code {loop.proc.returncode}"
            except subprocess.TimeoutExpired:
                released = "still there"
                loop.proc.kill()
        outcome[name] = "stuck" if took is None else "ok"
        print(f"| {name} | {'yes' if moves > 1 else 'no'} ({moves} switches) | {kids} | "
              f"{'no end in 2 s' if took is None else f'{took * 1000:.1f}'} | {released} | {loop.report()}")
    check("slot never holds the loop or TERM",
          all(outcome[n] == "ok" for n in outcome if n.startswith("slot")))
    print(f"FINDING reaction to TERM: {outcome}")
    check("the tool still runs, nobody cancelled it", tool.poll() is None)
    tool.kill()


def untrusted():
    def record(text):
        return text.encode().ljust(RECORD_BYTES - 1) + b"\n"

    good = record("v1 7 1 local 1234")
    bad = {
        "command": record("v1 7 1 $(reboot) 1234"),
        "path": record("v1 7 1 ../../etc/passwd 1"),
        "URL": record("v1 7 1 https://example.test/x 1"),
        "extra text": record("v1 7 1 local 1234 run this"),
        "terminal escape": record("v1 7 1 \x1b[2Jlocal 1"),
        "too long": good + b"x",
        "too short": good[:-2],
        "empty": b"",
        "NUL": good.replace(b" 1234", b"\x001234"),
        "negative number": record("v1 -7 1 local 1234"),
        "huge number": record("v1 99999999999999 1 local 1"),
        "unknown version": record("v2 7 1 local 1234"),
    }
    sink = Sink("Project A")
    for name, raw in bad.items():
        check(f"untrusted: {name}", sink.take(raw, "g") == "rejected" and not sink.lines)
    check("valid record", sink.take(good, "g") == "shown")
    check("repeated record", sink.take(good, "g") == "duplicate")
    check("forged high number does not mute the next one",
          sink.take(record("v1 999999 1 local 1"), "g") == "shown" and sink.take(good, "g") == "shown")
    for i in range(1, 2000):
        sink.take(record(f"v1 {i} 2 mixed 1"), "g")
    check("output stays bounded", len(sink.lines) == 10 and max(map(len, sink.lines)) < 120,
          f"{len(sink.lines)} lines after 2000 records")
    link = os.path.join(TMP, "slot-link")
    os.symlink("/etc/passwd", link)
    check("reader refuses a link", read_slot(link) is None)
    fifo = os.path.join(TMP, "slot-fifo")
    os.mkfifo(fifo)
    check("reader does not wait on a FIFO", read_slot(fifo) is None)
    check("reader without a Container", sink.take(read_slot("/nonexistent"), "g") == "rejected")


# --------------------------------------------------------------------- pid1


def refusal(proc, token, parent):
    """Why PID 1 is not proven to be the loop copy of this run, or None."""
    if not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        return "no run token in the environment, not started by run.sh"
    if parent != 1:
        return f"the parent of this process is {parent}, not PID 1"
    try:
        with open(os.path.join(proc, "1", "cmdline"), "rb") as fh:
            argv = fh.read().split(b"\0")
        with open(os.path.join(proc, "1", "environ"), "rb") as fh:
            env = fh.read().split(b"\0")
    except OSError as err:
        return f"PID 1 cannot be read: {err.strerror}"
    if argv not in ([b"bash", b"trial-07/loop.sh", variant, b""] for variant in (b"idle", b"sample")):
        return f"PID 1 is not the loop copy of the trial: {argv[:4]}"
    tokens = [entry for entry in env if entry.startswith(b"TRIAL_RUN_TOKEN=")]
    if tokens != [b"TRIAL_RUN_TOKEN=" + token.encode()]:
        return "PID 1 does not carry the token of this run"
    return None


def signal_own_loop(name, proc, token, parent, send):
    """Verifies PID 1, then sends one signal. Returns the reason of a refusal."""
    reason = refusal(proc, token, parent)
    if reason is None:
        print(f"signal {name} at {time.time():.6f}", flush=True)
        send(1, getattr(signal, "SIG" + name))
    return reason


def pid1(name, proc, token, parent, send, settle=2.2, grace=5.0):
    """Child of PID 1, which is the loop copy itself in this container.

    The tests pass a fake proc directory and a recorder as arguments. main()
    always passes the real ones, so nothing outside can switch the check off.
    """
    time.sleep(settle)
    reason = refusal(proc, token, parent)
    if reason is None:
        for _ in range(5):
            subprocess.run(["bash", "-c", "(sleep 0.3 &)"], check=True)
        held = len([k for k in children(1) if k[1] == "sleep"])
        time.sleep(1.0)
        kids = [k for k in children(1) if k[2] != os.getpid()]
        print(f"PID 1 is the loop copy of this run, held {held} sleep children, "
              f"now {kids}, zombies {sum(k[0] == 'Z' for k in kids)}")
        reason = signal_own_loop(name, proc, token, parent, send)
    if reason is not None:
        print(f"REFUSED, no signal sent: {reason}", file=sys.stderr, flush=True)
        return 3
    time.sleep(grace)
    # No SIGKILL here: from inside the container the kernel ignores it for PID 1.
    print(f"FAIL PID 1 is still there after {grace:.0f} s", flush=True)
    return 1


def main():
    if sys.argv[1] == "pid1":
        if sys.argv[2:] not in (["TERM"], ["INT"]):
            print("usage: rt.py pid1 <TERM|INT>", file=sys.stderr)
            return 2
        return pid1(sys.argv[2], "/proc", os.environ.get("TRIAL_RUN_TOKEN"), os.getppid(), os.kill)
    if sys.argv[1] == "cost":
        cost()
    else:
        for part in (latency, failures, delivery):
            part()
    print(f"RT {sys.argv[1]} pass={results['pass']} fail={results['fail']}")
    return 1 if results["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
