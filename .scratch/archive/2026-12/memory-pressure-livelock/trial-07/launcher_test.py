"""Ownership tests of run.sh and refusal tests of `rt.py pid1` (issue 07).

Run it only in a disposable offline container, see RESULTS.md. run.sh talks to
a fake `docker` that records each call, and `pid1` gets a fake proc directory
and a recorder of signal requests. No engine and no live PID 1 is involved.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rt  # noqa: E402

TMP = os.environ.get("TMPDIR", "/tmp")
OWN = "a1" * 32
FOREIGN = "f0" * 32
LABEL = "memp0-07.run"
results = {"pass": 0, "fail": 0}

FAKE = r'''#!%s -B
import json, os, sys, time
base = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
with open(base + "/calls", "a") as fh:
    fh.write(json.dumps(args) + "\n")
with open(base + "/plan") as fh:
    plan = json.load(fh)
verb = "ls" if args[:2] == ["container", "ls"] else args[0]
step = plan.get(verb, {"exit": 99, "err": "unexpected call"})
if verb == "run":
    if step.get("cid") is not None:
        with open(args[args.index("--cidfile") + 1], "w") as fh:
            fh.write(step["cid"])
    with open(base + "/token", "w") as fh:
        fh.write(args[args.index("--label") + 1].split("=", 1)[1])
    if step.get("read", True):
        sys.stdin.buffer.read()
print(step.get("err", ""), file=sys.stderr, flush=True)
time.sleep(step.get("sleep", 0))
with open(base + "/token") as fh:
    sys.stdout.write(step.get("out", "").replace("TOKEN", fh.read()))
sys.exit(step.get("exit", 0))
'''


def check(name, ok, detail=""):
    results["pass" if ok else "fail"] += 1
    print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + detail if detail and not ok else ''}", flush=True)


# ----------------------------------------------------------------- launcher

RUN = {
    "replay": (["timeout", "-k", "5", "180"], "bash trial-07/replay.sh"),
    "pid1": ([], "python3 -B trial-07/rt.py pid1 TERM & exec bash trial-07/loop.sh idle"),
}
QUERY = ["container", "ls", "-a", "--no-trunc", "--filter", f"id={OWN}",
         "--format", f'{{{{.ID}}}} {{{{.Label "{LABEL}"}}}}']
REMOVE = ["rm", "-f", OWN]


def expected_run(part, name, token, cidfile, script):
    return ["run", "-i", "--rm", "--pull", "never", "--name", name,
            "--label", f"{LABEL}={token}", "--cidfile", cidfile,
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "-u", "65534:65534",
            "--tmpfs", "/tmp:exec,mode=1777", "-e", "HOME=/tmp/home", "-e", "TMPDIR=/tmp",
            "-e", f"TRIAL_RUN_TOKEN={token}", "-w", "/tmp",
            "golang:1.22", "taskset", "-c", "0-1", *RUN[part][0], "bash", "-c", script]


def launch(number, plan, part="replay", tmp_in_repo=False):
    """Runs a copy of run.sh against the fake. Returns what can be observed."""
    base = os.path.join(TMP, f"case-{number}")
    repo = os.path.join(base, "repo")
    copy = os.path.join(repo, ".scratch", "memory-pressure-livelock", "trial-07")
    fake = os.path.join(base, "bin")
    tmp = os.path.join(repo if tmp_in_repo else base, "tmp")
    for path in (os.path.dirname(copy), fake, tmp, *(f"{repo}/scripts/{d}" for d in ("hooks", "jobs", "mcp"))):
        os.makedirs(path)
    shutil.copytree(HERE, copy)
    open(f"{repo}/scripts/hooks/boxa-memory-context.sh", "w").close()
    with open(f"{fake}/plan", "w", encoding="utf-8") as fh:
        json.dump(plan, fh)
    with open(f"{fake}/docker", "w", encoding="utf-8") as fh:
        fh.write(FAKE % sys.executable)
    os.chmod(f"{fake}/docker", 0o755)
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}", TMPDIR=tmp)
    argv = ["bash", f"{copy}/run.sh", part, *(["idle", "TERM"] if part == "pid1" else [])]
    started = time.monotonic()
    done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    calls = []
    if os.path.exists(f"{fake}/calls"):
        with open(f"{fake}/calls", encoding="utf-8") as fh:
            calls = [json.loads(line) for line in fh]
    return {"rc": done.returncode, "out": done.stdout, "err": done.stderr, "calls": calls,
            "tmp": tmp, "left": os.listdir(tmp), "wall": time.monotonic() - started}


def judge(title, seen, part, rc, after_run, says):
    """Checks the whole list of Docker calls, the status and the message."""
    calls = seen["calls"]
    run = calls[0] if calls else []
    found = {key: run[run.index(key) + 1] if key in run else "" for key in ("--name", "--label", "--cidfile")}
    token = found["--label"].partition("=")[2]
    script = run[-1] if run else ""
    shape = (
        re.fullmatch(r"[0-9a-f]{32}", token) is not None
        and found["--name"] == f"memp0-07-{part}-{token[:12]}"
        and re.fullmatch(re.escape(seen["tmp"]) + r"/tmp\.\w+/cid", found["--cidfile"]) is not None
        and script.startswith("if command -v docker") and script.endswith("\n" + RUN[part][1])
    )
    want = [expected_run(part, found["--name"], token, found["--cidfile"], script), *after_run]
    check(f"{title}: exact list of Docker calls", shape and calls == want, json.dumps(calls)[-600:])
    check(f"{title}: exit {rc} of the run is kept", seen["rc"] == rc and f"exit {rc}," in seen["out"],
          f"{seen['rc']} {seen['out'][-200:]}")
    check(f"{title}: message", all(text in seen["err"] for text in says)
          and (bool(says) or "run.sh:" not in seen["err"]), seen["err"][-500:])
    check(f"{title}: private directory removed", seen["left"] == [], str(seen["left"]))
    names = ["run", *("query" if call == QUERY else "remove" for call in after_run)]
    print(f"     calls: {', '.join(names)}; exit {seen['rc']}; {seen['wall']:.1f} s")
    return token


def launcher():
    conflict = "Conflict. The container name is already in use by container " + FOREIGN
    own = f"{OWN} TOKEN\n"
    nothing = "Nothing was queried or removed"
    unproven = "Nothing was removed"
    # A foreign container answers every query and refuses a removal with 7.
    foreign = {"ls": {"out": f"{FOREIGN} \n"}, "rm": {"exit": 7}}
    # title, part, plan, exit status, calls after `run`, texts on stderr
    cases = [
        ("name collision at create", "replay",
         {"run": {"exit": 125, "err": conflict, "read": False}, **foreign}, 125, [], [conflict, nothing]),
        ("missing cidfile", "replay", {"run": {"exit": 1, "err": "boom"}, **foreign}, 1, [], ["boom", nothing]),
        ("empty cidfile", "replay", {"run": {"exit": 125, "cid": ""}, **foreign}, 125, [], [nothing]),
        ("short ID in the cidfile", "replay",
         {"run": {"exit": 125, "cid": OWN[:12]}, **foreign}, 125, [], [nothing]),
        ("another ID in the answer", "replay",
         {"run": {"exit": 137, "cid": OWN}, "ls": {"out": f"{FOREIGN} TOKEN\n"}, "rm": {}},
         137, [QUERY], ["UNVERIFIED", OWN, unproven]),
        ("another label in the answer", "replay",
         {"run": {"exit": 137, "cid": OWN}, "ls": {"out": f"{OWN} {'0' * 32}\n"}, "rm": {}},
         137, [QUERY], ["UNVERIFIED", OWN, unproven]),
        ("no label in the answer", "replay",
         {"run": {"exit": 137, "cid": OWN}, "ls": {"out": f"{OWN} \n"}, "rm": {}},
         137, [QUERY], ["UNVERIFIED", OWN, unproven]),
        ("two containers in the answer", "replay",
         {"run": {"exit": 137, "cid": OWN}, "ls": {"out": own + f"{FOREIGN} \n"}, "rm": {}},
         137, [QUERY], ["UNVERIFIED", OWN, unproven]),
        ("engine not reachable at the query", "replay",
         {"run": {"exit": 125, "cid": OWN, "err": "lost connection"},
          "ls": {"exit": 1, "err": "Cannot connect to the Docker daemon"}, "rm": {}},
         125, [QUERY], ["lost connection", "UNVERIFIED", OWN, unproven]),
        ("engine silent at the query", "replay",
         {"run": {"exit": 137, "cid": OWN}, "ls": {"sleep": 60, "out": own}, "rm": {}},
         137, [QUERY], ["UNVERIFIED", OWN, unproven]),
        ("failed run, container already gone", "replay",
         {"run": {"exit": 1, "cid": OWN}, "ls": {}, "rm": {}}, 1, [QUERY], [OWN, "already gone"]),
        ("real timeout, verified own leftover", "pid1",
         {"run": {"sleep": 60, "cid": OWN}, "ls": {"out": own}, "rm": {}},
         124, [QUERY, REMOVE], ["removed the leftover container " + OWN]),
        ("own leftover, removal refused", "replay",
         {"run": {"exit": 124, "cid": OWN}, "ls": {"out": own}, "rm": {"exit": 7}},
         124, [QUERY, REMOVE], [OWN, "may still exist"]),
        ("own leftover, removal silent", "replay",
         {"run": {"exit": 124, "cid": OWN}, "ls": {"out": own}, "rm": {"sleep": 60}},
         124, [QUERY, REMOVE], [OWN, "may still exist"]),
        ("success", "replay", {"run": {"cid": OWN}, "ls": {"out": own}, "rm": {}}, 0, [], []),
        ("success, started again", "replay", {"run": {"cid": OWN}, "ls": {"out": own}, "rm": {}}, 0, [], []),
    ]
    with ThreadPoolExecutor(6) as pool:
        jobs = [pool.submit(launch, i, case[2], case[1]) for i, case in enumerate(cases)]
        inside = pool.submit(launch, "inside", {"run": {}}, "replay", True)
    tokens = [judge(case[0], job.result(), case[1], *case[3:]) for case, job in zip(cases, jobs)]
    check("every start has its own token", len(set(tokens)) == len(cases))
    seen = inside.result()
    check("temporary directory inside the checkout: no Docker call, exit 2",
          seen["calls"] == [] and seen["rc"] == 2 and seen["left"] == [], str(seen))


# --------------------------------------------------------------------- pid1


def fake_proc(number, argv, token):
    """A proc directory with PID 1 only. None leaves the file out."""
    base = os.path.join(TMP, f"proc-{number}")
    os.makedirs(f"{base}/1")
    env = ["HOME=/tmp/home"] + ([] if token is None else [f"TRIAL_RUN_TOKEN={token}"])
    for name, parts in (("cmdline", argv), ("environ", env)):
        if parts is not None:
            with open(f"{base}/1/{name}", "wb") as fh:
                fh.write(b"".join(part.encode() + b"\0" for part in parts))
    return base


def refusals():
    mine, other = "ab" * 16, "cd" * 16
    loop = ["bash", "trial-07/loop.sh", "idle"]
    # title, PID 1 argv, PID 1 token, own token, own parent
    cases = [
        ("foreign command line", ["/usr/bin/tini", "--", "boxa-entrypoint.sh"], mine, mine, 1),
        ("loop copy under another path", ["bash", "/srv/loop.sh", "idle"], mine, mine, 1),
        ("variant that is not allowed", loop[:2] + ["job"], mine, mine, 1),
        ("extra argument", loop + ["x"], mine, mine, 1),
        ("no own token, direct start", loop, mine, None, 1),
        ("malformed own token", loop, "x", "x", 1),
        ("PID 1 without a token", loop, None, mine, 1),
        ("PID 1 with another token", loop, other, mine, 1),
        ("foreign parent", loop, mine, mine, 4242),
        ("command line unreadable", None, mine, mine, 1),
    ]
    sent = []

    def record(pid, sig):
        sent.append((pid, sig))

    for i, (title, argv, target, token, parent) in enumerate(cases):
        proc = fake_proc(i, argv, target)
        code = rt.pid1("TERM", proc, token, parent, record, settle=0, grace=0)
        reason = rt.signal_own_loop("TERM", proc, token, parent, record)
        check(f"pid1 refuses: {title}", code == 3 and bool(reason) and sent == [], f"{code} {reason} {sent}")
    proc = fake_proc("no-environ", loop, mine)
    os.unlink(f"{proc}/1/environ")
    code = rt.pid1("TERM", proc, mine, 1, record, settle=0, grace=0)
    check("pid1 refuses: environment unreadable", code == 3 and sent == [], f"{code} {sent}")
    code = rt.pid1("INT", fake_proc("good", loop, mine), mine, 1, record, settle=0, grace=0)
    check("pid1 verified: exactly one signal request", sent == [(1, signal.SIGINT)] and code == 1, f"{code} {sent}")


def main():
    if shutil.which("docker") or os.path.exists("/var/run/docker.sock"):
        print("ABORT: Docker is reachable here", file=sys.stderr)
        return 9
    refusals()
    launcher()
    print(f"LAUNCHER pass={results['pass']} fail={results['fail']}")
    return 1 if results["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
