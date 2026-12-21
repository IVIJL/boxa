"""Run with python3 -I inside one T3 Container. Never run npm in the checkout."""

import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

PREFIX = Path("/usr/local/share/npm-global")
WRAPPER = Path("/home/node/.local/bin/codex")
NPM = ["/usr/local/bin/npm", "--registry=https://registry.npmjs.org/",
       "--ignore-scripts", "--no-audit", "--no-fund", "--fetch-retries=1",
       "--fetch-timeout=40000", "--userconfig=/dev/null"]
VERSION = r"\d+\.\d+\.\d+"


def run(*cmd, timeout=10):
    return sp.check_output(cmd, cwd="/tmp", env={**os.environ, "PATH": "/usr/local/bin:/usr/bin:/bin"},
                           stdin=sp.DEVNULL, stderr=sp.DEVNULL, text=True, timeout=timeout).strip()


def installed():
    match = re.fullmatch("codex-cli (" + VERSION + ")", run(WRAPPER, "--version"))
    if not match:
        raise ValueError("Invalid wrapper")
    return match[1]


def latest():
    value = run(*NPM, "view", "@openai/codex@latest", "version", timeout=18)
    if not re.fullmatch(VERSION, value):
        raise ValueError("Invalid npm version")
    return value


def swap(left, right):
    # Atomic on the Linux Docker volume. No gap in the executable path and no
    # changes to the npm bin directory while installing a new package.
    exchange = ctypes.CDLL(None, use_errno=True).renameat2
    if exchange(-100, os.fsencode(left), -100, os.fsencode(right), 2):
        raise OSError(ctypes.get_errno(), "Cannot exchange package directories")


def upgrade(version):
    if not re.fullmatch(VERSION, version) or latest() != version:
        raise ValueError("Stale target")
    old = installed()
    if tuple(map(int, old.split("."))) >= tuple(map(int, version.split("."))):
        return old
    relative = Path("lib/node_modules/@openai/codex")
    current = PREFIX / relative
    if current.resolve() != current or not current.is_dir() or not WRAPPER.is_file():
        raise ValueError("Unexpected installation")
    with tempfile.TemporaryDirectory(prefix=".t3-", dir=current.parent) as tmp:
        stage = Path(tmp)
        run(*NPM, "install", "-g", "--prefix=" + tmp, "@openai/codex@" + version, timeout=180)
        package = stage / relative
        if package.resolve() != package or not package.is_dir():
            raise ValueError("Unexpected package")
        entry = package / "bin/codex.js"
        if run("/usr/local/bin/node", entry, "--version") != "codex-cli " + version:
            raise ValueError("Preflight failed")
        if installed() != old:
            raise ValueError("Concurrent change")
        wrapper = stage / "wrapper"
        shutil.copyfile(WRAPPER, wrapper)
        wrapper.chmod(0o755)
        swap(current, package)
        try:
            if installed() != version:
                raise ValueError("Wrapper check failed")
            wrapper.replace(PREFIX / "bin/codex")
        except BaseException:
            swap(current, package)
            raise
    return version


if __name__ == "__main__":
    if len(sys.argv) == 1:
        result = {"current": installed()}
        try:
            result["latest"] = latest()
        except (ValueError, OSError, sp.SubprocessError):
            result["latest"] = None
    else:
        result = {"current": upgrade(sys.argv[1])}
    print(json.dumps(result))
