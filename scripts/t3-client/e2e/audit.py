"""Loaded by the picker's Python before the Lab's own code. Records what reaches its socket. While
fake/hold-answer exists, a finished /wake waits before its answer goes out."""
import json
import os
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
            return body

        def __getattr__(self, name):
            return getattr(self.stream, name)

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
