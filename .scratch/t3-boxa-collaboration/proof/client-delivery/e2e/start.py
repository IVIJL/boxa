"""Starts the Lab like launch.py --json, but with the server install.py selected.

This is the small change launch.py would need, made from outside so that its code stays as it is.
The rest (setup, picker, history, locks, --stop) is the real one."""
import os
import subprocess as sp
import sys
from pathlib import Path

HOME = Path.home()
sys.path.insert(0, str(HOME / ".local/share/boxa/scripts/t3-host-lab"))
import launch

INSTALL = "/w/install.py"


def selected():
    out = sp.run([sys.executable, "-IB", INSTALL, "--root", str(launch.LAB), "binary"], check=True,
                 stdout=sp.PIPE, text=True, env={"HOME": str(HOME), "PATH": "/usr/bin:/bin"})
    return Path(out.stdout.strip())


def without_node():
    env = original()
    env["PATH"] = os.pathsep.join(part for part in env["PATH"].split(os.pathsep) if "/.nvm/" not in part)
    return env


original = launch.server_environment
launch.private_runtime = selected
launch.server_environment = without_node
launch.main()
