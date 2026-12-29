"""Local T3 launcher. The host owns Docker. Only the Project Container runs T3."""

import argparse
import contextlib
import fcntl
import hashlib
import html
import http.client
import json
import os
import platform
import re
import shutil
import signal
import socket
import socketserver
import subprocess as sp
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.18"
SHA256 = "f0e117ca1fd9319a6161db432f99db7f51ef26d59e1efdb5dd3001eab97f75b2"
RELEASES = "https://github.com/pingdotgg/t3code/releases/download"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "boxa/t3"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "boxa/t3"
HOME = "/home/node/.t3"
T3 = "/opt/t3/t3"
PORT = 38429
DESCRIPTOR = "/.well-known/t3/environment"
LABEL = "io.boxa.t3.project"
ACTIVE = STATE / "release.json"
# Host processes started from here keep the interpreter that lib/host-python.sh
# chose, and its -B, with which root leaves nothing in the system Python.
PYTHON = (sys.executable, "-IB" if sys.dont_write_bytecode else "-I")


def output(*args, timeout=30):
    return sp.check_output(args, timeout=timeout, text=True, stdin=sp.DEVNULL).strip()


@contextlib.contextmanager
def lock(key):
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (STATE / (key + ".lock")).open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def active_release():
    if not ACTIVE.exists():
        return VERSION, SHA256
    data = json.loads(ACTIVE.read_text())
    return data["version"], data["sha256"]


def release_path(release):
    version, sha = release
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or not re.fullmatch("[0-9a-f]{64}", sha):
        raise RuntimeError("Invalid T3 release.")
    return CACHE / (version if (version, sha) == (VERSION, SHA256) else f"{version}-{sha}")


def runtime(release=None):
    version, sha = release or active_release()
    dest = release_path((version,sha))
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("The pinned T3 build requires x86-64 Linux or WSL2.")
    with lock("runtime"):
        if not (dest / "t3").is_file():
            CACHE.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
                archive = Path(tmp) / "release.tar.gz"
                print(f"Downloading T3 {version} from GitHub…", file=sys.stderr)
                url = f"{RELEASES}/v{version}/t3-{version}-linux-x64.tar.gz"
                sp.run(["curl", "-qfsSL", "--proto", "=https", "--max-time", "300",
                        "-o", archive, url], check=True)
                with archive.open("rb") as stream:
                    digest = hashlib.sha256()
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                if digest.hexdigest() != sha:
                    raise RuntimeError("T3 download failed SHA-256 verification.")
                extracted = Path(tmp) / "t3"
                extracted.mkdir()
                sp.run(["tar", "-xzf", archive, "--no-same-owner", "--strip-components=1",
                        "-C", extracted], check=True)
                extracted.rename(dest)
    return dest.resolve()


def project_names(path):
    # Use the same naming rules as the CLI, including paths with spaces.
    values = output("bash", "-c", 'source "$1"; boxa::names_from_path "$2"; '
                    'printf "%s\\n%s" "$BOXA_CONTAINER_NAME" "$BOXA_VOL_T3"',
                    "boxa", ROOT / "lib/naming.sh", path)
    name, volume = values.splitlines()
    if name == "boxa-":
        raise RuntimeError("Empty Project name after normalization.")
    return name, volume


def inspect_container(name):
    # Do not bring the container's environment (including forge credentials) into logs.
    fields = "{{.Id}} {{.State.Running}} {{json .Mounts}}"
    ids = output("docker", "ps", "-aq", "--no-trunc", "--filter", f"name=^/{name}$")
    if not ids:
        return None
    cid, running, mounts = output("docker", "inspect", "-f", fields, ids).split(" ", 2)
    return cid, running == "true", {m["Destination"]: m for m in json.loads(mounts)}


def verify_mounts(mounts, path, volume):
    workspace = mounts.get(path, {})
    # Docker Desktop can report either the distro path or an opaque WSL bind
    # source for the very same mount. The destination, root-owned projectKey
    # and path-bound volume label must match in both cases.
    source = workspace.get("Source", "")
    translated = re.fullmatch(
        r"/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/[^/]+/[0-9a-f]{64}", source)
    if (workspace.get("Type") != "bind" or not workspace.get("RW")
            or (source != path and not translated)):
        raise RuntimeError("Project name collision or different workspace mount. Refusing to attach.")
    if (mounts.get(HOME, {}).get("Name") != volume
            or mounts.get("/opt/t3", {}).get("RW") is not False):
        raise RuntimeError("This Container predates T3. Finish your work, run 'boxa stop' "
                           "in the project (without --clean), then 'boxa t3'. No session was stopped.")


class ProjectBusy(RuntimeError):
    """Another boxa command holds the lock of the Project (lib/project-lock.sh)."""


def start_container(release, path, timeout=120):
    # Give the launcher its own process group. Its Docker clients must not
    # keep changing the Project after a timeout releases the startup lock.
    command = [ROOT / "docker-run.sh", "--t3-start", release, path]
    with sp.Popen(command, stdin=sp.DEVNULL, stdout=sys.stderr, start_new_session=True) as proc:
        try:
            status = proc.wait(timeout=timeout)
        except BaseException:
            # Ctrl-C reaches the caller but not the detached launcher. Clean up
            # its whole group before giving up the startup lock, just as on timeout.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    time.sleep(.3)
                finally:
                    os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise
        if status == 75:
            # The launcher printed which command it is.
            raise ProjectBusy("Another boxa command is changing this Project. Nothing was started. "
                              "Open it again when that has finished.")
        if status:
            raise sp.CalledProcessError(status,command)


def refuse_during_deletion(name, path):
    """Raise ProjectBusy when `boxa stop --clean` works on this running Container.

    Opening a running Container does not run the launcher. One look, no lock. The
    rules about owners are only in lib/project-lock.sh, which also prints the
    reason. Without an answer nothing is promised either."""
    # A missing function is status 127, so only a real answer gives 0 or 75.
    script = ('source "$1"; boxa::project_lock_deleting "$2"; case $? in 1) exit 0 ;; 0) ;; *) exit 3 ;; esac; '
              'boxa::project_lock_explain "Nothing was opened." boxa t3 "$3"; exit 75')
    try:
        status = sp.run(["bash", "-c", script, "boxa", ROOT / "lib/project-lock.sh",
                         name.removeprefix("boxa-"), path],
                        stdin=sp.DEVNULL, stdout=sys.stderr, timeout=10).returncode
    except (OSError, sp.TimeoutExpired):
        status = None
    if status == 75:
        raise ProjectBusy("Another boxa command is changing this Project. Nothing was opened. "
                          "Open it again when that has finished.")
    if status != 0:
        raise ProjectBusy("Could not check whether the data of this Project is being deleted. "
                          "Nothing was opened. Try again.")


def ensure_review_server():
    """Bring back a missing `boxa review serve` (ADR 0040), as an attach does.

    Opening a running Container does not run the launcher. No-op without a
    review policy. A failure is printed there and never stops the open."""
    script = 'BOXA_DIR="$1"; source "$1/lib/protection.sh"; protection::ensure_server'
    with contextlib.suppress(OSError, sp.TimeoutExpired):
        sp.run(["bash", "-c", script, "boxa", ROOT], stdin=sp.DEVNULL, stdout=sys.stderr, timeout=60)


def check_history(volume, key):
    labels = json.loads(output("docker", "volume", "inspect", "--format",
                               "{{json .Labels}}", volume)) or {}
    if labels.get(LABEL) != key:
        raise RuntimeError("T3 history belongs to another path or has no Project label.")


def ensure_container(path, name, volume):
    info = inspect_container(name)
    if info:
        verify_mounts(info[2], path, volume)
    key = hashlib.sha256(path.encode()).hexdigest()
    release = runtime() if not info or not info[1] else None
    # The launcher creates a missing volume, with this label. Only there is it safe
    # from a deletion of the Project's data at the same time.
    if info or volume in output("docker", "volume", "ls", "-q", "--filter", f"name={volume}").splitlines():
        check_history(volume, key)
    if not info or not info[1]:
        start_container(release,path)
        info = inspect_container(name)
        check_history(volume, key)
    else:
        refuse_during_deletion(name, path)
    if not info or not info[1]:
        raise RuntimeError("Boxa failed to start.")
    cid, _, mounts = info
    verify_mounts(mounts, path, volume)
    # The identity is written by the privileged entrypoint, not by project code.
    identity = json.loads(output("docker", "exec", "-u", "node", cid,
                                 "cat", "/etc/boxa/identity.json"))
    if identity.get("projectKey") != path or "boxa-" + identity.get("project", "") != name:
        raise RuntimeError("Unexpected Boxa identity.")
    return cid


def settings(name):
    return {
        "environmentName": name,
        "enableProviderUpdateChecks": False,
        "defaultRuntimeMode": "full-access",
        "providerInstances": {
            "codex": {"driver": "codex", "enabled": True, "config": {
                "setupMode": "existing", "binaryPath": "/home/node/.local/bin/codex"}},
            "claudeAgent": {"driver": "claudeAgent", "enabled": True, "config": {
                "binaryPath": "/home/node/.local/bin/claude"}},
        },
    }


def ensure_server(cid, name, path):
    run = ["docker", "exec", "-u", "node", "-w", path, cid]
    output(*run, "sh", "-ec", 'test -x /opt/t3/t3 && test -x /home/node/.local/bin/claude '
           '&& test -x /home/node/.local/bin/codex && test -w "$PWD"')
    # Fresh named volumes are owned by root in pre-integration images.
    if output(*run, "stat", "-c", "%u", HOME) == "0":
        output("docker", "exec", "-u", "0", cid, "/usr/bin/chown", "-h", "node:node", HOME)
    seed = 'umask 077; mkdir -p "$HOME/.t3/userdata"; f="$HOME/.t3/userdata/settings.json"; ' \
           'if [ ! -e "$f" ]; then printf "%s\\n" "$1" > "$f"; fi'
    output(*run, "sh", "-ec", seed, "seed", json.dumps(settings(name)))
    # Web-mode bootstrap handles both the initial project and reopening the same root.
    url = f"http://127.0.0.1:{PORT}{DESCRIPTOR}"

    def probe():
        result = sp.run([*run, "/usr/bin/curl", "-qfs", "--max-time", "2", "--noproxy", "*", url],
                        capture_output=True, timeout=6)
        if result.returncode:
            return None
        desc = json.loads(result.stdout)
        version = desc.get("serverVersion")
        if version != active_release()[0] and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(version)):
            raise RuntimeError(f"This Container still runs T3 {version}. Finish your work, run 'boxa stop' "
                               "in the project (without --clean), then open it again.")
        if version != active_release()[0] or not desc.get("environmentId"):
            raise RuntimeError("Unexpected T3 endpoint or version. Check the container's port.")
        if output(*run, "cat", f"{HOME}/userdata/environment-id") != desc["environmentId"]:
            raise RuntimeError("The listener does not match this Project's T3 identity.")
        return desc["environmentId"]

    environment = probe()
    if not environment:
        # Never log the startup link. The web client gets a fresh code on explicit open.
        sp.run(["docker", "exec", "-d", "-u", "node", "-w", path, cid,
                T3, "--host", "127.0.0.1", "--port", str(PORT), "--base-dir", HOME,
                "--no-browser", "--auto-bootstrap-project-from-cwd", path], check=True)
        for _ in range(60):
            time.sleep(0.35)
            environment = probe()
            if environment:
                break
        if not environment:
            raise RuntimeError("T3 did not become ready. Check the Container's ~/.t3/userdata/logs.")
    return environment


class Forward(socketserver.BaseRequestHandler):
    def handle(self):
        # One bidirectional stream per connection, including WebSocket upgrades.
        sp.run(["docker", "exec", "-i", "-u", "node", self.server.cid,
                "socat", "STDIO", f"TCP4:127.0.0.1:{PORT}"],
               stdin=self.request, stdout=self.request, stderr=sp.DEVNULL)


def serve(fd, cid):
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Forward, bind_and_activate=False) as server:
        server.socket.close()
        server.socket = socket.socket(fileno=fd)
        server.cid = cid
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # A stopped container or engine disconnect closes the listening socket.
        sp.run(["docker", "wait", cid], stdout=sp.DEVNULL)


def descriptor(port):
    """The public identity of a loopback T3 server, or nothing usable."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        connection.request("GET", DESCRIPTOR)
        response = connection.getresponse()
        data = json.loads(response.read(65536)) if response.status == 200 else None
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, http.client.HTTPException):
        return {}
    finally:
        connection.close()


def matches(port, environment):
    return descriptor(port).get("environmentId") == environment


def bridge(name, cid, environment):
    state = STATE / (name + ".json")
    port = 18000 + int(hashlib.sha256(name.encode()).hexdigest()[:6], 16) % 12000
    if state.exists():
        saved = json.loads(state.read_text())
        port = saved["port"]
        if saved["cid"] == cid and matches(port, environment):
            return port
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.listen(64)
        fd = sock.fileno()
        proc = sp.Popen([*PYTHON, __file__, "--bridge", str(fd), cid],
                        stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                        start_new_session=True, pass_fds=(fd,))
    if not matches(port, environment):
        proc.terminate()
        raise RuntimeError("Could not verify the local T3 connection.")
    temporary = state.with_suffix(".tmp")
    temporary.write_text(json.dumps({"cid": cid, "port": port}))
    temporary.replace(state)
    return port


def is_wsl():
    return bool(os.environ.get("WSL_DISTRO_NAME")) or "microsoft" in platform.release().lower()


def redirect_dir():
    # Confined Linux browsers may only see non-hidden paths in the home
    # directory. WSL normally delivers tickets to PowerShell via stdin.
    return Path.home()/"Boxa Links" if not is_wsl() and (Path.home()/"snap").is_dir() else STATE


def clean_redirect(file):
    """Only remove a private, Boxa-generated loopback redirect."""
    try:
        if (file.is_symlink() or not file.is_file() or file.resolve() != file
                or file.parent.stat().st_uid != os.getuid() or file.parent.stat().st_mode & 0o022):
            return
        info = file.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o777 != 0o600 or info.st_size > 8192:
            return
        prefix = (b'<meta name="referrer" content="no-referrer">'
                  b'<meta http-equiv="refresh" content="0;url=http://127.0.0.1:')
        content = file.read_bytes()
        if not content.startswith(prefix) or not content.endswith(b'">'):
            return
        if file.name in ("open-lab.html","open-picker.html") and not re.fullmatch(
                rb'39831/#launch=\d+\.[0-9a-f]{32}\.[0-9a-f]{64}">', content[len(prefix):]):
            return
        file.unlink()
    except FileNotFoundError:
        pass


def private_redirect(url, file):
    """Keep short-lived credentials out of desktop opener command lines."""
    file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if (file.parent.resolve() != file.parent or file.parent.stat().st_uid != os.getuid()
            or file.parent.stat().st_mode & 0o022 or file.is_symlink()):
        raise RuntimeError("Unsafe browser redirect location. Use --pair instead.")
    if file.exists() and (not file.is_file() or file.stat().st_size > 8192
                          or not file.read_bytes().startswith(b'<meta name="referrer" content="no-referrer">')):
        raise RuntimeError("Keeping an unmanaged file. Use --pair instead.")
    with tempfile.NamedTemporaryFile(mode="w", dir=file.parent, delete=False) as out:
        out.write('<meta name="referrer" content="no-referrer">'
                  '<meta http-equiv="refresh" content="0;url=' + html.escape(url) + '">')
    Path(out.name).replace(file)
    return file.absolute().as_uri()


def open_url(url, *, lab=False):
    quiet = {"stdout": sp.DEVNULL, "stderr": sp.DEVNULL}
    if is_wsl():
        if shutil.which("powershell.exe"):
            # Pass the short-lived pairing fragment through stdin, not argv.
            command = "Start-Process -FilePath ([Console]::In.ReadToEnd()) -ErrorAction Stop"
            return sp.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                          input=url.encode("ascii"), **quiet).returncode == 0
    if "#" in url:
        name = "open-web.html" if "#launch=" in url else "open-pair.html"
        url = private_redirect(url, redirect_dir() / ("open-lab.html" if lab else name))
    if is_wsl() and shutil.which("wslview") and sp.run(["wslview", url], **quiet).returncode == 0:
        return True
    for args in (["xdg-open"], ["gio", "open"]):
        if shutil.which(args[0]):
            return sp.run([*args, url], **quiet).returncode == 0
    return False


def project_choices(home, registry):
    """Offer registered Projects and direct children of one existing projects folder."""
    root = home / "Projekty"
    if not root.is_dir() and not is_wsl():
        root = next((home / n for n in ("Projects", "projects") if (home / n).is_dir()), root)
    choices = set()
    if root.is_dir():
        choices.update(p for p in root.iterdir()
                       if not p.name.startswith(".") and not p.is_symlink() and p.is_dir())
    if registry.is_file():
        for value in json.loads(registry.read_text()).get("projects", {}):
            path = Path(value)
            if path.is_absolute() and path.is_dir() and path.resolve() == path:
                choices.add(path)
    return sorted(choices - {Path("/"), home}, key=lambda p: (p.name.casefold(), str(p)))


def pick_project():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    projects = project_choices(Path.home(), config / "boxa/projects.json")
    if not projects:
        raise RuntimeError("No Projects found. Run boxa t3 with a directory path first.")
    # Paths are JSON data only. Return an index so Windows never has to translate paths.
    picker = """
$ErrorActionPreference = 'Stop'
$rows = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$selected = $rows | Out-GridView -Title 'Boxa  /  T3 Code  -  Vyber projekt ve WSL' -OutputMode Single
if ($null -ne $selected) { [Console]::WriteLine($selected.ID) }
"""
    data = [{"ID": i, "Projekt": p.name, "WSL": str(p)} for i, p in enumerate(projects)]
    result = sp.run(["powershell.exe", "-NoProfile", "-STA", "-Command", picker],
                    input=json.dumps(data).encode("ascii"), stdout=sp.PIPE, check=True)
    selection = result.stdout.strip()
    if not selection:
        sys.exit(0)
    if not selection.isdigit() or int(selection) >= len(projects):
        raise RuntimeError("Invalid project selection.")
    return projects[int(selection)]


def ensure_project(project):
    if not project.is_dir() or project in (Path.home(), Path("/")) or project.resolve() != project:
        raise RuntimeError("Choose an existing, canonical project directory.")
    path = str(project)
    if path.rstrip() != path or any(c in path for c in ("\r", "\n", ":")):
        raise RuntimeError("Invalid Project path.")
    name, volume = project_names(path)
    with lock(name):
        with lock("t3-release"):
            cid = ensure_container(path, name, volume)
        environment = ensure_server(cid, name, path)
        port = bridge(name, cid, environment)
    ensure_review_server()
    return cid, environment, f"http://127.0.0.1:{port}"


def issue_pairing_code(cid, path):
    pairing = json.loads(output("docker", "exec", "-u", "node", "-w", path, cid, T3,
                                "auth", "pairing", "create", "--ttl", "2m", "--base-dir", HOME, "--json"))
    return pairing["credential"]


def main():
    if sys.argv[1:2] == ["install"]:
        sys.path.insert(0, str(ROOT / "scripts"))
        import t3_install
        t3_install.install(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(prog="boxa t3", description=__doc__,
                                     epilog="Run 'boxa t3 install' to prepare T3 and create a Windows or Linux launcher.")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("path", nargs="?", default=".", help="Project directory (defaults to cwd)")
    target.add_argument("--pick", action="store_true", help="choose a WSL Project in a Windows dialog")
    target.add_argument("--web", action="store_true", help="open one local web client for all Projects")
    target.add_argument("--lab", action="store_true", help="open T3 Lab on the host with per-project Boxa agents")
    target.add_argument("--stop-lab", action="store_true", help="stop just the local T3 Lab server")
    target.add_argument("--lab-client", metavar="PACKAGE|new|compiled|status",
                        help="choose the web client of the stopped Lab (see docs/t3.md)")
    target.add_argument("--stop-web", action="store_true", help="stop just the shared web client")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--json", action="store_true", help="return the address and ID without credentials")
    modes.add_argument("--pair", action="store_true", help="print a private one-time link instead of opening it")
    args = parser.parse_args()
    if args.lab or args.stop_lab or args.lab_client is not None:
        if not args.lab and (args.json or args.pair):
            parser.error("--stop-lab and --lab-client do not take output flags")
        flags = ["--stop"] if args.stop_lab else ["--json"] if args.json else ["--pair"] if args.pair else []
        if args.lab_client is not None:
            flags = ["--client=" + args.lab_client]
        os.execv(sys.executable, [*PYTHON, ROOT / "scripts/t3-host-lab/launch.py", *flags])
    if args.web or args.stop_web:
        sys.path.insert(0, str(ROOT / "scripts"))
        import t3_web
        t3_web.launch(args)
        return
    project = pick_project() if args.pick else Path(args.path).expanduser().resolve(strict=True)
    cid, environment, address = ensure_project(project)
    path = str(project)
    if args.json:
        print(json.dumps({"url": address, "environmentId": environment, "project": path}))
        return
    url = address + "/pair#token=" + quote(issue_pairing_code(cid, path), safe="")
    if args.pair:
        print(url)
        return
    if not open_url(url):
        raise RuntimeError("Could not open a browser. Use boxa t3 --pair with the same project.")
    print(f"Opened {project.name} at {address}")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "--bridge":
            serve(int(sys.argv[2]), sys.argv[3])
        else:
            main()
    except (RuntimeError, OSError, sp.SubprocessError, ValueError, KeyError) as error:
        sys.exit(f"boxa t3: {error}")
