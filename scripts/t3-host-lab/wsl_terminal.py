"""Optional WezTerm tab for an existing, registered Boxa. No host shell fallback."""
import functools
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import projects
import routing
from stacks import ControlError
import wsl_open


@functools.lru_cache(maxsize=1)
def desktop():
    distro = os.environ.get("WSL_DISTRO_NAME", "")
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", distro)
            or any(k in os.environ for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY", "container"))):
        return None
    local = wsl_open.local_app_data()
    roots = ([local/"Programs"] if local else []) + [Path("/mnt/c/Program Files")]
    for folder in roots:
        exe = folder/"WezTerm/wezterm.exe"
        if exe.is_file() and exe.resolve() == exe:
            return exe, "WSL:" + distro
    return None


def target(key):
    root = projects.resolve(key)
    if root not in routing.roots().values() or str(root) not in routing.registered():
        raise ControlError("Projekt nejdřív přidej do T3 přes Projekty.")
    cid = projects.regular_container(root, wake=False)
    if not re.fullmatch(r"[a-f0-9]{64}", cid):
        raise ControlError("Identitu Boxy nelze ověřit.")
    return root, cid


def open_tab(key):
    app = desktop()
    if not app:
        raise ControlError("WezTerm se ve Windows nepodařilo najít.")
    exe, domain = app
    _, cid = target(key)
    # Pass only verified identifiers, never a Project path or a command from
    # the browser. The new pane checks the binding again after WSL starts.
    argv = [exe, "start", "--new-tab", "--domain", domain, "--",
            "/usr/bin/python3", "-I", Path(__file__).resolve(), key, cid]
    try:
        proc = subprocess.Popen(argv, cwd=wsl_open.WINDOWS, env=wsl_open.interop(),
                                start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if proc.wait(timeout=.35):
            raise ControlError("WezTerm odmítl spuštění. Zkontroluj doménu WSL.")
    except subprocess.TimeoutExpired:
        pass  # The first GUI process can stay alive for the life of the window.
    except OSError:
        raise ControlError("WezTerm se nepodařilo spustit. Zkontroluj Windows interop.") from None
    return {}


def attach(key, expected):
    if os.geteuid() == 0 or not os.isatty(0) or Path("/etc/boxa/identity.json").exists():
        raise ControlError("Tento příkaz vyžaduje terminál ve WSL.")
    os.environ["PATH"] = routing.trusted_environment()["PATH"]
    root, cid = target(key)
    if cid != expected:
        raise ControlError("Boxa se mezitím změnila. Otevři novou kartu.")
    os.execvp("docker", ["docker", "exec", "-it", "-u", "node", "-w", str(root), cid, "zsh"])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(64)
    try:
        attach(*sys.argv[1:])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        sys.exit("Boxu nelze ověřit nebo už neběží. V T3 otevři Projekty a zkus to znovu.")
