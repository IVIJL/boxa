"""Transfer only the two temp files used by T3's Codex text generation."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys

SCHEMA_LIMIT = 65536
OUTPUT_LIMIT = 2 * 1024 * 1024


def temporary_file(path, purpose, pid):
    match = re.fullmatch(r"/tmp/(t3code-codex-" + purpose + "-" + str(pid)
                         + r"-[a-zA-Z0-9]{6})/([a-f0-9]{12})", path)
    if not match:
        raise ValueError("Unexpected T3 temporary file")
    directory = os.open("/tmp/" + match[1], os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Expected private T3 directory")
        flags = os.O_RDONLY if purpose == "schema" else os.O_WRONLY
        fd = os.open(match[2], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or info.st_size > (SCHEMA_LIMIT if purpose == "schema" else 0)):
        os.close(fd)
        raise ValueError("Unexpected T3 temporary file metadata")
    return os.fdopen(fd, "rb" if purpose == "schema" else "wb")


def generate(docker, cid, args, pid):
    """Keep stdin for the prompt and stderr for Codex diagnostics."""
    if (not args or args[0] != "exec" or args[-1] != "-" or not pid.isdecimal()
            or args.count("--output-schema") != 1 or args.count("--output-last-message") != 1):
        raise ValueError("Unknown T3 Codex command")
    index = args.index("--output-schema")
    if index + 4 >= len(args) or args[index + 2] != "--output-last-message":
        raise ValueError("Unknown T3 Codex file arguments")
    with temporary_file(args[index + 1], "schema", pid) as source:
        schema = source.read(SCHEMA_LIMIT + 1)
        if len(schema) > SCHEMA_LIMIT or not isinstance(json.loads(schema), dict):
            raise ValueError("Invalid T3 schema")
    with temporary_file(args[index + 3], "output", pid) as result:
        # Neither host path is available to the child. No host files are
        # mounted and no container-supplied path is ever opened on the host.
        clean = [*args[:index], *args[index + 4:]]
        cmd = [*docker, "-e", "BOXA_T3_SCHEMA", cid, "/usr/bin/python3", "-IB",
               "-c", Path(__file__).read_text(), *clean]
        with sp.Popen(cmd, stdout=sp.PIPE,
                      env={**os.environ, "BOXA_T3_SCHEMA": schema.decode()}) as child:
            data = child.stdout.read(OUTPUT_LIMIT + 1)
            if len(data) > OUTPUT_LIMIT:
                child.kill()
                raise ValueError("T3 Codex output too large")
            status = child.wait()
        if status:
            return status
        if not data.strip():
            raise ValueError("No T3 Codex output")
        result.write(data)
    return 0


def inside(args):
    # This side runs as node in the verified project Container. stdout is
    # exclusively the last-message file. Leave the caller's stdin untouched.
    schema = os.environ.pop("BOXA_T3_SCHEMA")
    import tempfile
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="boxa-text-") as tmp:
        spec = Path(tmp) / "schema.json"
        out = Path(tmp) / "answer"
        spec.write_text(schema)
        cmd = ["/home/node/.local/bin/codex", *args[:-1], "--output-schema", str(spec),
               "--output-last-message", str(out), "-"]
        status = sp.call(cmd, stdout=sp.DEVNULL)
        if status:
            return status
        fd = os.open(out, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("Invalid Codex result")
            sys.stdout.buffer.write(stream.read(OUTPUT_LIMIT + 1))
    return 0


if __name__ == "__main__":
    sys.exit(inside(sys.argv[1:]))
