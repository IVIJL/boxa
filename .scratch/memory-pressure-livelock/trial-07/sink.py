"""Stub receiver for the issue 07 trial. It shows nothing on any desktop.

Everything read from the Container is untrusted: one fixed 64-byte record,
fixed enums, no text taken over into the output. The caller supplies the
Project label and the Container generation; the record cannot name either.
"""

import os
import re
import stat

RECORD_BYTES = 64
RECORD = re.compile(
    rb"v1 (0|[1-9][0-9]{0,5}) ([012]) (none|local|mixed|wider|pressure) [0-9]{1,9} *\n"
)
TEXT = {
    b"1": "memory stall",
    b"2": "memory stall for more than 10 s",
    b"0": "memory stall is over",
}
CAUSE = {
    b"none": "no cause given",
    b"local": "the Project is at its Memory limit",
    b"mixed": "the Project is at its Memory limit, pressure elsewhere too",
    b"wider": "pressure outside the Project",
    b"pressure": "cause not confirmed",
}


def read_slot(path):
    """At most one record, or None. Never follows a link, never waits."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, RECORD_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)


class Sink:
    """`last` is (generation, sequence); keep it over a reconnect."""

    def __init__(self, project, last=None, limit=10):
        self.project = project
        self.last = last
        self.limit = limit
        self.lines = []

    def take(self, raw, generation):
        if raw is None or len(raw) != RECORD_BYTES:
            return "rejected"
        match = RECORD.fullmatch(raw)
        if match is None:
            return "rejected"
        sequence = int(match[1])
        if sequence == 0:
            return "empty"
        # Not "greater than": a forged high number must not mute later ones.
        if (generation, sequence) == self.last:
            return "duplicate"
        self.last = (generation, sequence)
        if len(self.lines) >= self.limit:
            return "limited"
        self.lines.append(f"{self.project}: {TEXT[match[2]]}, {CAUSE[match[3]]}")
        return "shown"
