"""A fake `docker` for the tests of admit.py (issue 08). Not a real engine.

It keeps its containers in one JSON file, records every call and follows a plan
per verb. The plan separates the effect of a request from its reply, so a test
can lose the reply and let the effect land later, exactly when it says so.

    effect  now (default) | pending (the test calls `land`) | none
    reply   ok (default) | silent | gate (until the test opens it) | eof | refuse | down
    first   an older pending request of this verb lands just before this one
    until   after `first`, wait until its container is in this state
    text    the error of the daemon, for `refuse` and for the answer behind a `gate`

A key `CLIENT:VERB` of the plan wins over the plain verb. Like the real engine it
refuses a container name that is taken, at the moment the request takes effect.

A started container is a real detached process. It ends when the test allows it.
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager

ZERO = "0" * 64
NO_ANSWER_S = 600


class FakeEngine:
    def __init__(self, base):
        self.base = base

    def path(self, name):
        return os.path.join(self.base, name)

    @contextmanager
    def state(self):
        with open(self.path("lock"), "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(self.path("engine.json"), encoding="utf-8") as fh:
                data = json.load(fh)
            yield data
            with open(self.path("engine.new"), "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.replace(self.path("engine.new"), self.path("engine.json"))

    def read(self):
        with open(self.path("engine.json"), encoding="utf-8") as fh:
            return json.load(fh)

    # ---- effects

    def apply(self, data, request):
        """Carries out one accepted request. Returns an error text or None."""
        verb, cid = request["verb"], request["id"]
        box = data["containers"].get(cid)
        if verb == "create":
            name = request["container"]["name"]
            for other, taken in data["containers"].items():
                if taken["name"] == name:
                    return (f'Conflict. The container name "/{name}" is already in use by container "{other}". '
                            "You have to remove (or rename) that container to be able to reuse that name.")
            data["containers"][cid] = dict(request["container"], state="created", starts=0)
            return None
        if box is None:
            return f"No such container: {cid}"
        if verb == "start":
            if box["state"] == "removing":
                return "container is marked for removal and cannot be started"
            box.update(state="running", starts=box["starts"] + 1)
            data["started"].append(cid)
            with open(self.path("worker.log"), "a", encoding="utf-8") as log:
                worker = subprocess.Popen(
                    [sys.executable, "-ISB", os.path.abspath(__file__), "worker", self.base, cid],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
            box["pid"] = worker.pid
            return None
        if verb == "rm":
            if box["state"] in ("running", "paused", "restarting"):
                return f"cannot remove container {cid}: container is {box['state']}: stop the container before removing"
            del data["containers"][cid]
            return None
        raise AssertionError(verb)

    def land(self, verb):
        """The accepted request takes effect now."""
        with self.state() as data:
            index = next(i for i, request in enumerate(data["pending"]) if request["verb"] == verb)
            request = data["pending"].pop(index)
            error = self.apply(data, request)
            data["landed"].append([verb, error])
        return error


def words(args):
    """The verb without the leading `container`, for the plan."""
    return args[1] if args[0] == "container" else args[0]


def option(args, name):
    return [args[i + 1] for i, arg in enumerate(args) if arg == name]


def render(template, cid, box):
    text = template.replace("{{.ID}}", cid).replace("{{.State}}", box["state"]).replace("{{.Names}}", box["name"])
    return re.sub(r'\{\{\.Label "([^"]+)"\}\}', lambda m: box["labels"].get(m[1], ""), text)


def worker(base, cid):
    """The work inside the Inner container, alive without any parent."""
    engine = FakeEngine(base)
    while os.path.exists(engine.path("hold")) and not os.path.exists(engine.path(f"finish-{cid}")):
        time.sleep(0.02)
    with engine.state() as data:
        data["containers"][cid].update(state="exited")


def main():
    engine = FakeEngine(os.environ["FAKE_DOCKER_DIR"])
    args = sys.argv[1:]
    with open(engine.path("calls"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps([os.environ.get("FAKE_CLIENT", ""), args]) + "\n")
    verb = words(args)
    with open(engine.path("plan"), encoding="utf-8") as fh:
        plan = json.load(fh)
    step = plan.get(f"{os.environ.get('FAKE_CLIENT', '')}:{verb}", plan.get(verb, {}))
    effect, reply = step.get("effect", "now"), step.get("reply", "ok")
    if reply == "down":
        print("Cannot connect to the Docker daemon. Is the docker daemon running?", file=sys.stderr)
        return 1
    if reply == "refuse":
        print("Error response from daemon: " + step["text"], file=sys.stderr)
        return 1
    if step.get("first"):
        engine.land(step["first"])
        while step.get("until") and engine.read()["containers"][args[-1]]["state"] != step["until"]:
            time.sleep(0.02)

    out, error = "", None
    with engine.state() as data:
        boxes = data["containers"]
        if verb == "info":
            out = data["id"]
        elif verb == "ls":
            (key, _, value) = option(args, "--filter")[0].partition("=")
            label, _, wanted = value.partition("=")
            for cid, box in boxes.items():
                if (key == "id" and cid.startswith(value)) or (key == "label" and box["labels"].get(label) == wanted):
                    out += render(option(args, "--format")[0], cid, box) + "\n"
        elif verb in ("inspect", "logs"):
            box = boxes.get(args[-1])
            error = None if box else f"No such container: {args[-1]}"
            out = "" if error else str(data["exit"]) if verb == "inspect" else data["output"]
        elif verb in ("create", "start", "rm"):
            cid = args[-1]
            request = {"verb": verb, "id": cid}
            if verb == "create":
                data["count"] += 1
                cid = request["id"] = f"{data['count']:064x}".replace("0", "c", 8)
                request["container"] = {
                    "name": option(args, "--name")[0],
                    "labels": dict(label.split("=", 1) for label in option(args, "--label")),
                }
            if effect == "now":
                error = engine.apply(data, request)
            elif effect == "pending":
                data["pending"].append(request)
                if verb == "rm" and cid in boxes:
                    boxes[cid]["state"] = "removing"
            out = cid
        else:
            error = f"the fake has no `{verb}`"
    if reply == "silent":
        time.sleep(NO_ANSWER_S)
    if reply == "eof":
        print("error during connect: EOF", file=sys.stderr)
        return 1
    if reply == "gate":
        while not os.path.exists(engine.path(f"gate-{verb}")):
            time.sleep(0.02)
        error = error or step.get("text")
    if error:
        print("Error response from daemon: " + error, file=sys.stderr)
        return 1
    if verb == "logs":
        sys.stdout.write(out)  # as the command wrote it, also without an end of line
        sys.stderr.write(data["errors"])
    elif out:
        print(out.rstrip("\n"))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(sys.argv[2], sys.argv[3])
    else:
        sys.exit(main())
