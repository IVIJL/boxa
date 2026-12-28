"""Experimental WSL T3 server with selectable Boxa projects and explicit native providers."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import t3

sys.path.insert(0, str(HERE))
import preferences
import routing
from routing import ATTACH, DATA, LAB, PID, ROOTS

PORT = 39830
HTML_SHA = "c047243ae467487f317f0ece29a68db653b15a971bddfbff4054fcdeacb694e1"
WEB = f"http://127.0.0.1:{PORT}"


def container(root):
    import projects
    return projects.regular_container(root)


def agent(target, kind, args):
    cwd = Path.cwd()
    workspace = max((k for k, path in ROOTS.items() if cwd.is_relative_to(path)),
                    key=lambda key: len(ROOTS[key].parts), default=None)
    if target == "auto" and kind == "terminal" and workspace:
        target = workspace
    elif (target, kind) not in routing.INSTANCES:
        raise ValueError("Invalid launcher or terminal outside the lab")
    if cwd.is_relative_to(DATA / "scratch"):
        if target != "host" or not routing.scratch_thread(cwd):
            raise RuntimeError("Select HOST WSL in an active T3 'No project' thread")
    elif workspace is None and cwd not in (LAB, DATA, DATA / "userdata", Path.home(), Path("/")):
        raise RuntimeError("Unregistered lab checkout")
    if target == "host":
        if not preferences.load()["offerHost"]:
            raise RuntimeError("Host providers disabled in Lab preferences")
        binary = routing.host_binary(kind)
        if kind == "codex":
            os.environ["PATH"] = str(binary.parent) + os.pathsep + os.environ["PATH"]
        os.execv(binary, [str(binary), *args])
    # Codex can start in the server directory before a thread exists.
    # Select by provider instance. Cwd only preserves a valid subdirectory.
    root = ROOTS[target]
    cid = container(root)
    if workspace != target:
        cwd = root
    argv = ["docker", "exec", "-i", "-u", "node", "-w", str(cwd)]
    terminal_tty = kind == "terminal" and os.isatty(0)
    if terminal_tty:
        argv.append("-t")
    # Keep provider origin labels when explicitly supplied by stock T3.
    for key in ("CODEX_INTERNAL_ORIGINATOR_OVERRIDE", "CLAUDE_CODE_ENTRYPOINT", "TERM", "COLORTERM"):
        if key in os.environ:
            argv += ["-e", key]
    if kind == "terminal":
        # Match the ordinary Boxa attach and load node's .zshrc. Keep the
        # Bash contract for explicit commands and non-interactive input.
        binary = "zsh" if terminal_tty and not args else "/bin/bash"
    else:
        binary = "/home/node/.local/bin/" + kind
    if (kind == "codex" and args[:1] == ["exec"] and "--output-schema" in args
            and any(s.startswith("/tmp/t3code-codex-") for s in args)):
        import codex_text
        sys.exit(codex_text.generate(argv, cid, args, PID.read_text().strip()))
    if kind in ("codex", "claude"):
        import lab_mcp
        args = lab_mcp.prepare(kind, args)
    os.execvp("docker", [*argv, cid, binary, *args])


def environment_id():
    path = DATA / "userdata/environment-id"
    return path.read_text().strip() if path.is_file() else ""


def ready():
    identity = environment_id()
    return bool(identity and t3.matches(PORT, identity))


def wrappers():
    launchers = LAB / "bin"
    launchers.mkdir(exist_ok=True)
    for (target, kind), name in {**routing.INSTANCES, ("auto", "terminal"): "terminal"}.items():
        file = launchers / name
        command = shlex.join([*t3.PYTHON, str(HERE / "launch.py"), "--exec", target, kind])
        script = '#!/bin/sh\nexec ' + command + ' "$@"\n'
        if not file.is_symlink() and file.is_file() and file.read_text() == script and os.access(file, os.X_OK):
            continue
        with tempfile.NamedTemporaryFile(mode="w", dir=launchers, delete=False) as out:
            out.write(script)
        tmp = Path(out.name)
        tmp.chmod(0o700)
        tmp.replace(file)


def back_up_data():
    """Copy the stopped Lab before a different T3 opens its database.

    T3 migrates it in place and the previous release cannot read the result.
    The marker lives with the data, so a restored copy counts as old again."""
    marker = DATA / "boxa-t3-version"
    if not (DATA / "userdata/statev2.sqlite").exists() or (
            marker.is_file() and marker.read_text().strip() == t3.VERSION):
        return
    dest = LAB / time.strftime(f"data-before-{t3.VERSION}-%Y%m%d-%H%M%S")
    print(f"Backing up Lab data to {dest}", file=sys.stderr)
    with tempfile.TemporaryDirectory(dir=LAB) as tmp:
        sp.run(["cp", "-a", "--reflink=auto", DATA, Path(tmp) / "data"], check=True)
        (Path(tmp) / "data").rename(dest)


def setup(*, running):
    if any(p.resolve() != p for p in (DATA, ATTACH, LAB)):
        raise RuntimeError("Refusing redirected lab paths")
    if running:
        return
    back_up_data()
    routing.reload_routes()
    ATTACH.mkdir(parents=True, exist_ok=True)
    wrappers()
    config = DATA / "userdata/settings.json"
    if config.exists():
        settings = json.loads(config.read_text())
    else:
        # Seed once. T3 can omit a key when the owner restores its own default.
        settings = t3.settings("Boxa Lab · WSL")
        settings["enableAgentBrowserAccess"] = False
    # Global fallback can silently cross project or HOST boundaries. Retain the
    # last user choice separately so it is recoverable without enabling it.
    if settings.get("fallbackModelSelection") is not None:
        with tempfile.NamedTemporaryFile(mode="w", dir=LAB, delete=False) as out:
            json.dump(settings["fallbackModelSelection"], out)
        Path(out.name).replace(LAB / "previous-fallback.json")
        print("Global model fallback disabled. Previous choice saved in previous-fallback.json.", file=sys.stderr)
    tmp = config.with_suffix(".lab.tmp")
    tmp.write_text(json.dumps(routing.configure_startup(settings), indent=2) + "\n")
    tmp.replace(config)
    (DATA / "boxa-t3-version").write_text(t3.VERSION + "\n")


def private_runtime():
    source = t3.runtime((t3.VERSION, t3.SHA256))
    html = (source / "client/index.html").read_bytes()
    if hashlib.sha256(html).hexdigest() != HTML_SHA:
        raise RuntimeError("Check the sidebar hook for this T3 version")
    # Build everything first. An unknown client must not leave a new or half-patched runtime.
    import web_hooks
    files = web_hooks.build(source / "client", html, preferences.desktop(install=True))
    dest = LAB / ("runtime-" + t3.VERSION)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=LAB) as tmp:
            shutil.copytree(source, Path(tmp) / "dist", symlinks=True).rename(dest)
    for rel, content in files:
        path = dest / "client" / rel
        if not path.exists() or path.read_bytes() != content:
            tmp = path.with_suffix(".lab.tmp")
            tmp.write_bytes(content)
            tmp.replace(path)
    return dest / "t3"


def lab_client():
    """The choice between the compiled client and the one built from source (ADR 0043)."""
    sys.path.append(str(HERE.parent / "t3-client"))
    import lab_client as module
    return module


def web_runtime():
    """The server with the chosen client. A damaged new one stops here, nothing is served in its place."""
    client = lab_client()
    if not client.chosen(LAB):
        return private_runtime()
    import picker
    return client.runtime(LAB, (t3.VERSION, t3.SHA256), picker.ORIGIN, preferences.desktop(install=True), ready())


def switch_client(choice):
    client = lab_client()
    client.need_stopped(LAB)
    private_runtime()  # The way back is complete before and after every change.
    release = (t3.VERSION, t3.SHA256)
    if choice == "compiled":
        client.compiled(LAB)
    elif choice == "new":
        client.select(LAB, release)
    else:
        client.install(LAB, Path(choice).expanduser().absolute(), t3.runtime(release), release)
    print(client.describe(LAB))


def check_client():
    client = lab_client()
    if name := client.chosen(LAB):
        client.verified(LAB, name, (t3.VERSION, t3.SHA256))
    return client.describe(LAB)


def check_guard():
    # The user need not enable a global daemon. Verify the bundled picker
    # helpers during --prepare and --check-install without starting them.
    import lab_awake  # noqa: F401 - confirm the guard and its dependencies load
    if t3.is_wsl():
        (HERE / "lab-keep-awake.ps1").read_text(encoding="ascii")


def prepare():
    """Initialize a fresh Lab without rewriting live settings on reinstall or repair."""
    check_guard()
    private_runtime()
    if not DATA.exists():
        setup(running=False)
    # A refresh of the compiled client leaves the choice alone, and cannot repair a new one.
    if lab_client().chosen(LAB):
        print(check_client())


def check_install():
    check_guard()
    import web_hooks
    routing.node()
    root = LAB / ("runtime-" + t3.VERSION)
    if not (root/"t3").is_file() or not preferences.FILE.exists():
        raise RuntimeError("Missing Lab runtime or preferences")
    client = t3.CACHE/t3.VERSION/"client"
    for rel, content in web_hooks.build(client,(client/"index.html").read_bytes(),preferences.desktop()):
        if (root/"client"/rel).read_bytes() != content:
            raise RuntimeError("Lab assets need refreshing")
    check_client()


def server_environment():
    env = routing.trusted_environment()
    if t3.is_wsl():
        # Only the server sees these private adapters. Provider launchers rebuild
        # their own PATH. Never add Windows directories to trusted_bins().
        import wsl_open
        folder = LAB / "wsl-sleep"
        if folder.resolve() != folder or os.pathsep in str(folder):
            raise RuntimeError("Refusing redirected Lab WSL adapter directory")
        folder.mkdir(mode=0o700, exist_ok=True)
        helper = folder / "powershell.exe"
        if any(item != helper and item.name not in wsl_open.NAMES for item in folder.iterdir()):
            raise RuntimeError("Unexpected files in Lab WSL adapter directory")
        with tempfile.NamedTemporaryFile(dir=LAB, delete=False) as out:
            out.write(wsl_open.shebang() + (HERE / "wsl_keep_awake.py").read_bytes())
        tmp = Path(out.name)
        tmp.chmod(0o700)
        tmp.replace(helper)
        wsl_open.install(folder)
        env["PATH"] = str(folder) + os.pathsep + env["PATH"]
    return env


def start(binary):
    running = ready()
    if running and t3.descriptor(PORT).get("serverVersion") != t3.VERSION:
        raise RuntimeError("The previous T3 is still running. Finish your work, run "
                           "'boxa t3 --stop-lab', then open the Lab again.")
    if not running:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", PORT))
    setup(running=running)
    if running:
        return
    env = {**server_environment(), "T3CODE_TERMINAL_SHELL": str(LAB / "bin/terminal"),
           "T3CODE_AUTO_BOOTSTRAP_PROJECT_FROM_CWD": "false"}
    with (LAB / "server.log").open("ab") as log:
        proc = sp.Popen([binary, "--base-dir", DATA, "--host", "127.0.0.1", "--port", str(PORT),
                         "--no-browser"],
                        cwd=LAB, stdin=sp.DEVNULL, stdout=log, stderr=log, env=env, start_new_session=True)
    PID.write_text(str(proc.pid))
    for _ in range(120):
        if ready():
            return
        if proc.poll() is not None:
            break
        time.sleep(0.25)
    raise RuntimeError(f"T3 lab did not start. Private log in {LAB}/server.log")


def windows_chrome():
    shell = shutil.which("powershell.exe")
    if not shell:
        return False
    script = "$probeBoxaChrome = $true\n" + (HERE / "open-chrome.ps1").read_text(encoding="ascii")
    probe = sp.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                   stdin=sp.DEVNULL, capture_output=True, timeout=15, check=False)
    return probe.returncode == 0 and probe.stdout.strip() == b"available"


def linux_chrome():
    # Do not resolve a browser from the Project directory or an arbitrary preference.
    for name in ("google-chrome-stable", "google-chrome", "chromium"):
        path = Path("/usr/bin") / name
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def open_picker(url):
    windows = t3.is_wsl()
    key = "windowsBrowser" if windows else "linuxBrowser"
    if preferences.desktop()[key] == "system":
        return t3.open_url(url,lab=True)
    if not re.fullmatch(r"http://127[.]0[.]0[.]1:39831/#launch=[0-9]{10}[.][a-f0-9]{32}[.][a-f0-9]{64}",url):
        raise ValueError("Invalid Lab launch URL")
    if windows:
        shell = shutil.which("powershell.exe")
        if not shell:
            raise RuntimeError("Chrome app mode requires Windows PowerShell via WSL interop.")
        script = (HERE / "open-chrome.ps1").read_text(encoding="ascii")
        result = sp.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                        input=url.encode("ascii"), stdout=sp.DEVNULL, stderr=sp.DEVNULL, check=False)
        if result.returncode:
            raise RuntimeError("Chrome app launch failed. Check Chrome or set windowsBrowser to system.")
        return True
    binary = linux_chrome()
    if not binary:
        raise RuntimeError("Chrome or Chromium is missing. Run boxa t3 install --lab --browser system.")
    profile = LAB / "chromium"
    if profile.resolve() != profile:
        raise RuntimeError("Refusing redirected Lab profile.")
    profile.mkdir(mode=0o700, exist_ok=True)
    redirect = t3.private_redirect(url, t3.redirect_dir() / "open-lab.html")
    sp.Popen([binary, "--class=boxa-t3-lab", "--no-first-run", "--no-default-browser-check",
              "--user-data-dir=" + str(profile), "--app=" + redirect], cwd=LAB,
             stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, start_new_session=True)
    return True


def stop():
    def finished():
        PID.unlink(missing_ok=True)
        (LAB / "picker.session").unlink(missing_ok=True)
        t3.clean_redirect(LAB / "open-picker.html")
        for folder in {t3.STATE, t3.redirect_dir()}:
            t3.clean_redirect(folder / "open-lab.html")
    if not PID.exists():
        return finished()
    pid = int(PID.read_text())
    path = Path(f"/proc/{pid}/cmdline")
    try:
        args = path.read_bytes().split(b"\0")
    except FileNotFoundError:
        return finished()
    if pid <= 1 or os.fsencode(DATA) not in args or str(PORT).encode() not in args:
        if ready():
            raise RuntimeError("Unexpected process. Refusing to stop it.")
        return finished()
    os.kill(pid, signal.SIGTERM)
    for _ in range(60):
        if not path.exists() or not path.read_bytes():
            return finished()
        time.sleep(.2)
    raise RuntimeError("Server still stopping")


def recover_history():
    with t3.lock("lab-registration"):
        if (LAB / "pending-import.json").exists():
            try:
                sp.run([routing.node(), HERE / "register.cjs"],
                       input='{"recoveryOnly":true}', text=True, timeout=120,
                       cwd=LAB, env=routing.trusted_environment(), check=True)
            except (OSError, sp.SubprocessError, RuntimeError, ValueError) as err:
                # Keep the picker available for recovery. Pending journals still block sends.
                print("Lab history recovery failed", type(err).__name__,
                      "– reopen the project via Projects.", file=sys.stderr)


def main():
    if sys.argv[1:2] in (["--picker"], ["--watch"], ["--exec"]):
        os.environ["PATH"] = routing.trusted_environment()["PATH"]
    if sys.argv[1:] == ["--picker"]:
        import picker
        picker.serve()
        return
    if sys.argv[1:] == ["--watch"]:
        routing.watch()
        return
    if sys.argv[1:2] == ["--exec"]:
        agent(sys.argv[2], sys.argv[3], sys.argv[4:])
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--json", action="store_true", help="start without opening a browser")
    modes.add_argument("--stop", action="store_true", help="stop just this host server")
    modes.add_argument("--prepare", action="store_true", help="verify prerequisites and prepare the private runtime")
    modes.add_argument("--check-install", action="store_true", help="check the Lab installation without writing")
    modes.add_argument("--pair", action="store_true", help="private short-lived link")
    modes.add_argument("--client", metavar="PACKAGE|new|compiled|status", help="choose the web client of the stopped Lab")
    parser.add_argument("--browser", choices=("auto", *preferences.BROWSERS))
    args = parser.parse_args()
    if args.browser and not args.prepare:
        parser.error("--browser requires --prepare")
    if os.geteuid() == 0 or Path("/etc/boxa/identity.json").exists():
        raise RuntimeError("Run Boxa T3 Lab as your normal user on the host.")
    os.umask(0o077)
    if LAB.resolve() != LAB:
        raise RuntimeError("Refusing redirected Lab directory.")
    if args.check_install:
        return check_install()
    if args.client == "status":
        return print(check_client())
    LAB.mkdir(parents=True, exist_ok=True)
    LAB.chmod(0o700)
    with (LAB / "host.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.stop:
            stop()
            return
        if args.client is not None:
            switch_client(args.client)
            return
        routing.node()
        if args.prepare:
            if args.browser:
                if t3.is_wsl():
                    preferences.select_browser("windowsBrowser", args.browser, windows_chrome)
                else:
                    preferences.select_browser("linuxBrowser", args.browser, linux_chrome)
            prepare()
            return
        import picker
        start(web_runtime())
        recover_history()
        picker.start()
        with (LAB / "exports.log").open("ab") as log:
            sp.Popen([*t3.PYTHON, str(HERE / "launch.py"), "--watch"],
                     cwd=LAB, stdin=sp.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                     env=routing.trusted_environment())
    if args.json:
        print(json.dumps({"url": WEB, "projects": [str(p) for p in ROOTS.values()
                                                    if p.is_dir()],
                          "environment": environment_id()}))
        return
    link = picker.link()
    if args.pair:
        print(link)
    elif not open_picker(link):
        raise RuntimeError("Open the private link from launch.py --pair")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, RuntimeError, OSError, sp.SubprocessError) as err:
        sys.exit(f"Boxa T3 lab: {err}")
