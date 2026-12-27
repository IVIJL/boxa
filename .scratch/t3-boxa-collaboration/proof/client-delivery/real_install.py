#!/usr/bin/env python3
"""Installs the real package with the official server and measures it. Starts no server.

    real_install.py OFFICIAL.tar.gz PACKAGE.tar.gz TRUST.json LAB_SCRIPTS WORK

LAB_SCRIPTS is scripts/t3-host-lab. Its web_hooks.py makes the existing Lab runtime, as launch.py does.
"""
import json
import os
import random
import shutil
import signal
import subprocess as sp
import sys
import tarfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
official, package, trust, scripts, work = map(Path, sys.argv[1:])
sys.path[:0] = [str(HERE), str(scripts)]
import pack
import preferences
import web_hooks

LAB = work / "lab"
SETTINGS = {"picker": "http://127.0.0.1:39831", "boxaRuntimeMode": "full-access",
            "hostComposerMode": "approval-required", "claudeContextDisplayLimit": 400000}


def installer(*args, code=0, show=True):
    started = time.monotonic()
    result = sp.run([sys.executable, "-I", HERE / "install.py", "--root", LAB, *map(str, args)],
                    capture_output=True, text=True)
    seconds = time.monotonic() - started
    output = (result.stdout + result.stderr).strip()
    if result.returncode != code:
        sys.exit(f"{args[0]} ended with {result.returncode}: {output}")
    if show:
        print(f"{args[0]:9} {seconds:5.1f} s  {output.splitlines()[0][:150]}", flush=True)
    return output


def disk(folder):
    return f"{sum(path.lstat().st_blocks for path in folder.rglob('*')) * 512 / 1e6:.0f} MB"


def state(folder):
    return {path: (path.stat().st_mtime_ns, pack.sha256(path)) for path in sorted(folder.rglob("*")) if path.is_file()}


def hook(source, runtime, **changes):
    """launch.py does this on every start, also after a changed preference."""
    options = {**preferences.DEFAULTS, **preferences.DESKTOP_DEFAULTS, **changes}
    page = (source / "client/index.html").read_bytes()
    for path, content in web_hooks.build(source / "client", page, options):
        (runtime / "client" / path).write_bytes(content)


def existing_lab(source):
    """What launch.py has on disk: the official tree with web_hooks.py applied, and data."""
    runtime = LAB / "runtime-0.1.18"
    LAB.mkdir(mode=0o700)
    shutil.copytree(source, runtime)
    hook(source, runtime)
    (LAB / "data/userdata").mkdir(parents=True)
    (LAB / "data/userdata/statev2.sqlite").write_bytes(b"synthetic")
    (LAB / "data/boxa-t3-version").write_text("0.1.18\n")
    return runtime


def repack(client, number):
    """A package made from another client, with a trust record that claims everything is fine."""
    out = work / f"other{number}"
    out.mkdir()
    meta = {"release": f"0.1.18-boxa.{number}", "modules": ["threadContext", "send"],
            "t3": {"version": "0.1.18", "serverSha256": pack.sha256(official)}}
    record = pack.pack(client, meta, dict.fromkeys(pack.DOCS, b"x"), out)
    (out / "trust.json").write_text(json.dumps(record))
    return ["install", "--archive", out / record["archive"], "--trust", out / "trust.json", *rest]


with tarfile.open(official) as tar:
    tar.extractall(work / "official")
source = next((work / "official").iterdir())
settings = work / "settings.json"
settings.write_text(json.dumps(SETTINGS))
rest = ["--server", official, "--settings", settings]
install = ["install", "--archive", package, "--trust", trust, *rest]
runtime = existing_lab(source)
untouched = state(runtime), state(LAB / "data")
print(f"existing runtime {disk(runtime)}, release archive {official.stat().st_size / 1e6:.0f} MB, "
      f"package {package.stat().st_size / 1e6:.0f} MB")

killed = 0
for _ in range(6):
    process = sp.Popen([sys.executable, "-I", HERE / "install.py", "--root", LAB, *map(str, install)],
                       stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    time.sleep(random.uniform(.3, 5))
    process.send_signal(signal.SIGKILL)
    if process.wait() == -signal.SIGKILL:
        killed += 1
        assert not (LAB / "selection.json").exists()
print(f"killed    {killed} of 6 installs, leftovers now: {json.loads(installer('status', show=False))['leftovers']}")
if (LAB / "selection.json").exists():
    sys.exit("An install finished before its kill. Use shorter times.")

installer(*install)
assert json.loads(installer("status", show=False))["leftovers"] == []
pair = Path(installer("binary")).parent
print(f"pair {disk(pair)}, client {disk(pair / 'client')}, pair.json {(pair / 'pair.json').stat().st_size / 1e6:.1f} MB, "
      f"pairs/ {disk(LAB / 'pairs')}")
installer(*install)
installer("check")
installer("rollback")
assert installer("binary") == str(runtime / "t3")
installer("rollback")
assert installer("binary") == str(pair / "t3")
assert (state(runtime), state(LAB / "data")) == untouched
print("existing runtime and data unchanged")
hook(source, runtime, showBranch=False)
installer("check")
installer(*repack(source / "client", 2), code=1)
installer(*repack(runtime / "client", 3), code=1)
digest = installer("server-digest", official, "--sha256", pack.sha256(official))
record = work / "trust-with-tree.json"
record.write_text(json.dumps({**json.loads(trust.read_text()), "serverTreeSha256": digest}))
settings.write_text(json.dumps({**SETTINGS, "hostComposerMode": "auto"}))
installer("install", "--archive", package, "--trust", record, "--server", source, "--settings", settings)
print(f"pairs/ with two own pairs {disk(LAB / 'pairs')}")
installer("check")
assert os.path.basename(installer("binary")) == "t3"
