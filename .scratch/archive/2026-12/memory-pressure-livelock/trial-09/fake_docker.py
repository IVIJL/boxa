"""The fake `docker` of issue 08 with what issue 09 needs. Not a real engine.

State file, plan, call log, gates and late effects come from `trial-08/fake_docker.py`.
Added here: the time of creation and of every start, an `inspect` with these times and
with labels, and the processes of one start. There is no `kill`, `stop` or any other request that ends
work, so a client that sends one gets an error.

The worker of one start plays the first process of the container. When the command that
was given to `create` begins with the supervisor, it builds one `limit.Supervisor` from
those arguments. Its child is simulated: TERM and KILL are files named after the
container and the number of the start, no process is ever signalled. The child ends with
143 on TERM, unless the file `ignore-ID` exists, with 137 on KILL, and by itself.

Files of the test in the directory of the fake:

    clock          the monotonic nanoseconds and the wall time in seconds
    hung           the supervisor does nothing while it exists
    unsupervised   a second start runs plain work. No real engine does that by itself
"""

import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trial-08"))
import fake_docker as base  # noqa: E402

sys.path.insert(0, HERE)
import limit  # noqa: E402

NEVER = "0001-01-01T00:00:00Z"
TOKEN = "boxa.admit.token"


class FakeEngine(base.FakeEngine):
    def stamp(self, data):
        """Another time for every creation and every start."""
        data["ticks"] = data.get("ticks", 0) + 1
        return f"2026-12-28T10:00:00.{data['ticks']:09d}Z"

    def apply(self, data, request):
        verb, cid = request["verb"], request["id"]
        box = data["containers"].get(cid)
        if verb == "create":
            error = super().apply(data, request)
            if not error:
                data["containers"][cid].update(created=self.stamp(data), startedAt=NEVER)
            return error
        if verb == "start" and box and box["state"] != "removing":
            box.update(state="running", starts=box["starts"] + 1, startedAt=self.stamp(data))
            data["started"].append(cid)
            with open(self.path("worker.log"), "a", encoding="utf-8") as log:
                worker = subprocess.Popen(
                    [sys.executable, "-ISB", os.path.abspath(__file__), "worker", self.base, cid, str(box["starts"])],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
            box["pid"] = worker.pid
            return None
        return super().apply(data, request)


class Child:
    """The simulated command of one start. It can only mark its own start."""

    def __init__(self, engine, cid, number):
        self.engine, self.cid, self.own = engine, cid, f"{cid}-{number}"
        self.number = number

    def there(self, name):
        return os.path.exists(self.engine.path(name))

    def start(self):
        with self.engine.state() as data:
            data.setdefault("worked", []).append([self.cid, self.number])

    def poll(self):
        if self.there(f"KILL-{self.own}"):
            return 137
        if self.there(f"TERM-{self.own}") and not self.there(f"ignore-{self.cid}"):
            return 143
        if self.there("hold") and not self.there(f"finish-{self.cid}"):
            return None
        return self.engine.read()["exit"]

    def signal(self, name):
        with open(self.engine.path(f"{name}-{self.own}"), "x", encoding="utf-8"):
            pass


def worker(folder, cid, number):
    """All processes of one start. Alive without any parent."""
    engine = FakeEngine(folder)
    child = Child(engine, cid, int(number))
    box = engine.read()["containers"][cid]
    with open(engine.path(f"create-{box['labels'][TOKEN]}"), encoding="utf-8") as fh:
        args = json.load(fh)
    image = 2
    while args[image].startswith("--"):
        image += 2
    command = args[image + 1 :]
    if command[0] != limit.SUPERVISOR or (child.number > 1 and child.there("unsupervised")):
        child.start()
        while (code := child.poll()) is None:
            time.sleep(0.02)
    else:
        code = supervised(engine, child, command, args)
    with engine.state() as data:
        box = data["containers"].get(cid)
        if box and box["starts"] == child.number:
            box.update(state="exited", exit=code)


def supervised(engine, child, command, args):
    judged = [""]

    def clock():
        with open(engine.path("clock"), encoding="ascii") as fh:
            judged[0] = fh.read()
        return int(judged[0].split()[0])

    def wall():
        with open(engine.path("clock"), encoding="ascii") as fh:
            return int(fh.read().split()[1])

    contract, _ = limit.arguments(command[1:])
    folder = next(bind[: -len(limit.TARGET) - 1] for bind in base.option(args, "--volume") if bind.endswith(":" + limit.TARGET))
    supervisor = limit.Supervisor(contract, clock, wall, child, limit.ReportFile(folder))
    code, told, path = supervisor.begin(), None, engine.path(f"judged-{child.own}")
    while code is None:
        while child.there("hung"):
            time.sleep(0.02)
        code = supervisor.step()
        if code is None and judged[0] != told:  # the test waits for this
            told = judged[0]
            with open(path + ".new", "w", encoding="ascii") as fh:
                fh.write(told)
            os.replace(path + ".new", path)
        time.sleep(0.02)
    return code


def main():
    args = sys.argv[1:]
    verb = base.words(args)
    engine, client = FakeEngine(os.environ["FAKE_DOCKER_DIR"]), os.environ.get("FAKE_CLIENT", "")
    if verb != "inspect":
        if verb == "create":  # what the worker of a start needs to know
            token = dict(label.split("=", 1) for label in base.option(args, "--label"))[TOKEN]
            with open(engine.path(f"create-{token}"), "w", encoding="utf-8") as fh:
                json.dump(args, fh)
        base.FakeEngine = FakeEngine
        return base.main()
    with open(engine.path("plan"), encoding="utf-8") as fh:
        plan = json.load(fh)
    step = plan.get(f"{client}:{verb}", plan.get(verb, {}))
    reply = step.get("reply", "ok")
    with open(engine.path("calls"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps([client, args]) + "\n")
    if reply == "down":
        print("Cannot connect to the Docker daemon. Is the docker daemon running?", file=sys.stderr)
        return 1
    if reply == "refuse":
        print("Error response from daemon: " + step["text"], file=sys.stderr)
        return 1
    if reply == "silent":
        time.sleep(base.NO_ANSWER_S)
    data = engine.read()
    box = data["containers"].get(args[-1])
    if reply == "gate":
        while not os.path.exists(engine.path(f"gate-{verb}")):
            time.sleep(0.02)
    if box is None:
        print(f"Error response from daemon: No such container: {args[-1]}", file=sys.stderr)
        return 1
    out = base.option(args, "--format")[0]
    for field, value in (("{{.Id}}", args[-1]), ("{{.Created}}", box["created"]), ("{{.State.Status}}", box["state"]),
                         ("{{.State.StartedAt}}", box["startedAt"]), ("{{.State.ExitCode}}", str(box.get("exit", 0)))):  # fmt: skip
        out = out.replace(field, value)
    print(re.sub(r'\{\{index \.Config\.Labels "([^"]+)"\}\}', lambda match: box["labels"].get(match[1], ""), out))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(*sys.argv[2:5])
    else:
        sys.exit(main())
