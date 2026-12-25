"""Narrow Windows launchers for the local T3 server's Open in editor menu."""
import base64
import hashlib
import json
import os
import pwd
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath

WINDOWS = Path("/mnt/c/Windows")
NAMES = {"code", "zeditor", "explorer.exe"}


def interop():
    return {k: os.environ[k] for k in ("WSL_INTEROP",) if k in os.environ}


def local_app_data():
    # Read a single Windows variable. No command, cwd or PATH from the Project.
    try:
        result = subprocess.run([WINDOWS/"System32/cmd.exe", "/d", "/u", "/c", "set LOCALAPPDATA"],
                                cwd=WINDOWS, env=interop(), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=3, check=True)
        line = result.stdout.decode("utf-16le").strip()
        match = re.fullmatch(r"LOCALAPPDATA=C:\\Users\\([^\\/\r\n]+)\\AppData\\Local", line, re.I)
        if match and match[1] not in (".", ".."):
            return Path("/mnt/c/Users")/match[1]/"AppData/Local"
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    return None


def discover():
    distro = os.environ.get("WSL_DISTRO_NAME", "")
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", distro)
            or any(k in os.environ for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY", "container"))
            or not (WINDOWS/"explorer.exe").is_file()):
        return {}
    apps = {"explorer.exe": WINDOWS/"explorer.exe"}
    local = local_app_data()
    roots = ([local/"Programs"] if local else []) + [Path("/mnt/c/Program Files")]
    for root in roots:
        for name, suffix in (("code", "Microsoft VS Code/Code.exe"), ("zeditor", "Zed/bin/zed.exe")):
            program = root/suffix
            if program.is_file() and program.resolve() == program:
                apps.setdefault(name, program)
    return {name: (str(program), distro) for name, program in apps.items()}


def shebang():
    """First line of an adapter that Linux starts as a program."""
    return b"#!" + os.fsencode(sys.executable) + b" -I\n"


def install(folder):
    """Pin paths when starting the server. No imports from a checkout on click."""
    apps = discover()
    source = shebang() + Path(__file__).read_bytes()
    for name in NAMES:
        launcher = folder/name
        if name not in apps:
            launcher.unlink(missing_ok=True)
            continue
        program, distro = apps[name]
        with tempfile.NamedTemporaryFile(dir=folder.parent, delete=False) as out:
            out.write(source)
            out.write(f"\nsys.exit(main({name!r}, {program!r}, {distro!r}, sys.argv[1:]))\n".encode())
        tmp = Path(out.name)
        tmp.chmod(0o700)
        tmp.replace(launcher)


def reveal_target(payload):
    # T3 0.1.16 externalLauncher.ts, buildFileManagerRevealPowerShellSource.
    # Only read the literal path. Never run the encoded command, even when it matches.
    if len(payload) > 32768:
        raise ValueError
    source = base64.b64decode(payload, validate=True).decode("utf-16le")
    prefix, delimiter, suffix = source.partition("Invoke-Item -LiteralPath ")
    if not delimiter or hashlib.sha256((prefix + delimiter).encode()).hexdigest() != (
            "38e834423dcb518c9ea2aed47240469dca907efe0b581d4dc7c4fe71b137296e"):
        raise ValueError
    middle = """' } else { Start-Process 'explorer.exe' -ArgumentList ('/select,"' + '"""
    end = """' + '"') }"""
    if not suffix.startswith("'") or not suffix.endswith(end):
        raise ValueError
    parent, sep, literal = suffix[1:-len(end)].partition(middle)
    target = re.sub(r"(['\u2018-\u201b])\1", r"\1", literal)
    def quote(path):
        return re.sub(r"['\u2018-\u201b]", lambda m: m[0]*2, str(path))
    if not sep or quote(target) != literal or quote(PureWindowsPath(target).parent) != parent:
        raise ValueError
    return target


def project_path(raw, registry):
    if not raw.startswith("/"):
        raise ValueError
    target = Path(raw).resolve(strict=True)
    if (re.search(r'[\x00-\x1f\\:"<>|?*]', str(target))
            or any(part.endswith((" ", ".")) for part in target.parts)):
        raise ValueError
    roots = json.loads(registry.read_text())
    if not isinstance(roots, list) or not any(
        root.is_absolute() and root not in (Path("/"), Path.home())
        and target.is_relative_to(root) and root.resolve() == root
        for root in map(Path, roots)
    ):
        raise ValueError
    if not (target.is_file() or target.is_dir()):
        raise ValueError
    return target


def windows_path(path):
    return subprocess.check_output(["/usr/bin/wslpath", "-w", str(path)], cwd="/",
                                   timeout=3, text=True).rstrip("\n")


def arguments(name, program, distro, args, registry):
    if name == "explorer.exe":
        reveal = len(args) == 2 and args[0] == "--reveal"
        if not reveal and len(args) != 1:
            raise ValueError
        raw = reveal_target(args[1]) if reveal else args[0]
        prefix = "\\\\wsl.localhost\\" + distro + "\\"
        if not raw.startswith(prefix):
            raise ValueError
        path = project_path("/" + raw[len(prefix):].replace("\\", "/"), registry)
        # Never ask Explorer to execute a file's default verb.
        return [program, *(["/select,"] if reveal or path.is_file() else []), windows_path(path)]

    if name not in ("code", "zeditor") or not (len(args) == 1 or (
            name == "code" and len(args) == 2 and args[0] in ("--new-window", "--goto"))):
        raise ValueError
    match = re.fullmatch(r"([^:]+)((?::[1-9][0-9]*){1,2})?", args[-1])
    if not match:
        raise ValueError
    path = project_path(match[1], registry)
    position = match[2] or ""
    if ((path.is_dir() and position) or (args[0] == "--new-window" and not path.is_dir())
            or (args[0] == "--goto" and not position)):
        raise ValueError
    if name == "zeditor":
        user = pwd.getpwuid(os.getuid()).pw_name
        return [program, "--wsl", user + "@" + distro, str(path) + position]
    local = local_app_data()
    if local and any((local.parents[1]/".vscode/extensions").glob("ms-vscode-remote.remote-wsl-*/package.json")):
        # Without --goto, Remote WSL takes an extensionless file for a folder.
        flags = ["--new-window"] if path.is_dir() else ["--goto"]
        return [program, "--remote", "wsl+" + distro, *flags, str(path) + ("/" if path.is_dir() else position)]
    flags = ["--new-window"] if path.is_dir() else ["--goto"] if position else []
    return [program, *flags, windows_path(path) + position]


def main(name, program, distro, args):
    try:
        registry = Path(__file__).parent.parent/"routes.json"
        command = arguments(name, program, distro, args, registry)
        os.chdir(WINDOWS)
        os.execve(program, command, interop())
    except (OSError, ValueError, RuntimeError, TypeError, subprocess.SubprocessError):
        return 64
