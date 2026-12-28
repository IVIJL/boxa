"""Loaded by the picker's Python before the Lab's own code. Records what reaches its socket and every look
of ready.cjs at the T3 server. While fake/hold-answer exists, a finished /wake waits before its answer
goes out. While fake/no-preheat exists, the picker does not see that the page asked for a preparation."""
import json
import os
import subprocess
import sys
import time

if "--picker" in getattr(sys, "orig_argv", ()):
    from http.server import BaseHTTPRequestHandler as Handler

    def log(**entry):
        with open("/home/tester/fake/picker.jsonl", "a") as out:
            out.write(json.dumps({"t": time.time(), **entry}) + "\n")

    class Reader:
        def __init__(self, stream, path):
            self.stream, self.path = stream, path

        def read(self, size=-1):
            body = self.stream.read(size)
            log(path=self.path, body=body.decode("utf-8", "replace"))
            if self.path == "/sleep" and os.path.exists("/home/tester/fake/no-preheat"):
                return b"{}"
            return body

        def __getattr__(self, name):
            return getattr(self.stream, name)

    run = subprocess.run

    def audited(command, *args, **kwargs):
        if os.path.basename(str(command[1:2][0] if command[1:2] else "")) != "ready.cjs":
            return run(command, *args, **kwargs)
        asked = json.loads(kwargs["input"])
        entry = {"ready": "preheat"} if "catalog" in asked else {
            "ready": "send", "instance": asked["instance"], "fresh": asked["started"]}
        log(**entry)
        code = None
        try:
            done = run(command, *args, **kwargs)
            code = done.returncode
            return done
        finally:
            log(**entry, code=code)

    subprocess.run = audited
    parse, respond = Handler.parse_request, Handler.send_response

    def parse_request(self):
        ok = parse(self)
        if ok and self.command == "POST":
            self.rfile = Reader(self.rfile, self.path)
        return ok

    def send_response(self, code, message=None):
        if self.command == "POST":
            hold = "/home/tester/fake/hold-answer"
            if self.path == "/wake" and os.path.exists(hold):
                log(held=self.path)
                while os.path.exists(hold):
                    time.sleep(.05)
            log(path=self.path, status=code)
        return respond(self, code, message)

    Handler.parse_request, Handler.send_response = parse_request, send_response
