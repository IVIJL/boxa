"""The fake `docker` of issue 08 with what issue 09 needs. Not a real engine.

State file, plan, call log, gates and late effects come from `trial-08/fake_docker.py`.
Added here: `kill`, the time of creation and of every start, a work process that ends
on a signal, a second start of an ended container, and two keys of the plan:

    hold    the client is stopped before its request reaches the engine
    ended   the work ends by itself just before this request

Signals are files, no process of the test is ever signalled by this fake. The work
ends with 143 on TERM, unless the file `ignore-ID` exists, and with 137 on KILL.
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "trial-08"))
import fake_docker as base  # noqa: E402

NEVER = "0001-01-01T00:00:00Z"


def wait_for(condition):
    while not condition():
        time.sleep(0.02)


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
        if verb == "kill":
            if box is None:
                return f"No such container: {cid}"
            if box["state"] not in ("running", "paused", "restarting"):
                return f"cannot kill container: {cid}: container {cid} is not running"
            with open(self.path(f"{request['signal']}-{cid}-{box['starts']}"), "w", encoding="utf-8"):
                return None
        return super().apply(data, request)


def worker(folder, cid, number):
    """The work of one start. Alive without any parent."""
    engine = FakeEngine(folder)

    def there(name):
        return os.path.exists(engine.path(name))

    code = None
    while True:
        if there(f"KILL-{cid}-{number}"):
            code = 137
        elif there(f"TERM-{cid}-{number}") and not there(f"ignore-{cid}"):
            code = 143
        elif there("hold") and not there(f"finish-{cid}"):
            time.sleep(0.02)
            continue
        break
    with engine.state() as data:
        box = data["containers"].get(cid)
        if box and str(box["starts"]) == number:
            box.update(state="exited", exit=data["exit"] if code is None else code)


def main():
    args = sys.argv[1:]
    verb = base.words(args)
    if verb not in ("kill", "inspect"):
        base.FakeEngine = FakeEngine
        return base.main()
    engine, client = FakeEngine(os.environ["FAKE_DOCKER_DIR"]), os.environ.get("FAKE_CLIENT", "")
    with open(engine.path("plan"), encoding="utf-8") as fh:
        plan = json.load(fh)
    step = plan.get(f"{client}:{verb}", plan.get(verb, {}))
    effect, reply = step.get("effect", "now"), step.get("reply", "ok")
    if step.get("hold"):
        with open(engine.path("held.new"), "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        os.replace(engine.path("held.new"), engine.path("held"))
        time.sleep(base.NO_ANSWER_S)
        return 1
    with open(engine.path("calls"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps([client, args]) + "\n")
    if reply == "down":
        print("Cannot connect to the Docker daemon. Is the docker daemon running?", file=sys.stderr)
        return 1
    if reply == "refuse":
        print("Error response from daemon: " + step["text"], file=sys.stderr)
        return 1
    cid, out = args[-1], ""
    if step.get("ended"):
        with open(engine.path(f"finish-{cid}"), "w", encoding="utf-8"):
            pass
        wait_for(lambda: engine.read()["containers"][cid]["state"] == "exited")
    with engine.state() as data:
        box = data["containers"].get(cid)
        error = None if box else f"No such container: {cid}"
        if verb == "kill":
            request, out = {"verb": verb, "id": cid, "signal": base.option(args, "--signal")[0]}, cid
            if effect == "now":
                error = engine.apply(data, request)
            elif effect == "pending":
                data["pending"].append(request)
        elif box:
            out = base.option(args, "--format")[0]
            for field, value in (("{{.Id}}", cid), ("{{.Created}}", box.get("created", "")),
                                 ("{{.State.Status}}", box["state"]), ("{{.State.StartedAt}}", box.get("startedAt", "")),
                                 ("{{.State.ExitCode}}", str(box.get("exit", data["exit"])))):  # fmt: skip
                out = out.replace(field, value)
    if reply == "silent":
        time.sleep(base.NO_ANSWER_S)
    if reply == "eof":
        print("error during connect: EOF", file=sys.stderr)
        return 1
    if reply == "gate":
        wait_for(lambda: os.path.exists(engine.path(f"gate-{verb}")))
    if error:
        print("Error response from daemon: " + error, file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(*sys.argv[2:5])
    else:
        sys.exit(main())
