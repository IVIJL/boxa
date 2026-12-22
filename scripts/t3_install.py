"""Install the per-user Boxa T3 launcher and prepare the local web runtime."""

import argparse
import base64
import json
import os
import pwd
import re
import shutil
import stat
import struct
import subprocess as sp
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import t3
import t3_web

MARKER = "X-Boxa-Managed=true"

# Pass the arguments as data on stdin. The link needs neither a stored
# pairing link nor a Windows-side copy of Boxa.
WINDOWS_SHORTCUTS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$cfg = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$shell = New-Object -ComObject WScript.Shell
$system = [Environment]::GetFolderPath('System')
$exe = Join-Path $system 'wsl.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'WSL is unavailable.' }
$tag = 'Boxa T3 - managed by boxa t3 install'
$name = 'Boxa T3.lnk'
if ($cfg.lab) {
    $name = 'Boxa T3 Lab.lnk'
    $tag = 'Boxa T3 Lab - managed by boxa t3 install --lab'
}
$appId = ''
if ($cfg.lab -and !$cfg.remove) {
    $icon = Install-BoxaLabIcon ([Environment]::GetFolderPath('LocalApplicationData')) $cfg.icon
    if ($cfg.chrome) { $appId = Get-BoxaChromeAppId ([IO.Path]::GetDirectoryName($icon)) }
    $explorer = New-Object -ComObject Shell.Application
}
$installed = 0
foreach ($kind in @('Programs','DesktopDirectory')) {
    $dir = if ($cfg.remove) { [Environment]::GetFolderPath($kind) } else { [Environment]::GetFolderPath($kind, 'Create') }
    if (!$dir) { throw "Missing Windows folder $kind" }
    $path = Join-Path $dir $name
    $existing = Test-Path -LiteralPath $path
    # An earlier hand-installed Lab may already use the shorter name.
    # Never adopt or rewrite it, or confuse it with the --web launcher.
    if (!$existing -and $cfg.lab -and !$cfg.remove -and $cfg.chrome) {
        $other = Join-Path $dir 'Boxa T3.lnk'
        if ((Test-Path -LiteralPath $other -PathType Leaf) -and
            !((Get-Item -LiteralPath $other -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            $prior = $shell.CreateShortcut($other)
            if ($prior.TargetPath -eq $exe -and $prior.Arguments -ceq $cfg.arguments -and
                $prior.IconLocation -eq "$icon,0" -and
                $explorer.Namespace($dir).ParseName('Boxa T3.lnk').ExtendedProperty('System.AppUserModel.ID') -ceq $appId) {
                Write-Output "Ready $other"
                $installed++
                continue
            }
        }
    }
    if ($existing -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        Write-Output "Skipped linked path $path"
        continue
    }
    $link = $shell.CreateShortcut($path)
    if ($cfg.remove) {
        if ($existing -and $link.Description -eq $tag -and $link.TargetPath -eq $exe -and
            $link.Arguments -ceq $cfg.arguments) {
            Remove-Item -LiteralPath $path -ErrorAction Stop
        }
        continue
    }
    if ($existing) {
        $same = $link.TargetPath -eq $exe -and $link.Arguments -ceq $cfg.arguments
        if ($same -and $cfg.lab -and $link.Description -eq $tag) {
            $currentId = $explorer.Namespace($dir).ParseName($name).ExtendedProperty('System.AppUserModel.ID')
            $same = $link.IconLocation -eq "$icon,0" -and [string]$currentId -ceq $appId
        }
        if ($same) {
            Write-Output "Ready $path"
            $installed++
            continue
        }
        if ($link.Description -ne $tag) {
            Write-Output "Kept existing shortcut $path"
            continue
        }
    }
    $link.TargetPath = $exe
    $link.Arguments = $cfg.arguments
    $link.Description = $tag
    $link.WorkingDirectory = $system
    $link.WindowStyle = 7
    if ($cfg.lab) { $link.IconLocation = "$icon,0" }
    $link.Save()
    if ($cfg.lab) {
        [BoxaT3AppId]::Set($path,$appId)
        $savedId = $explorer.Namespace($dir).ParseName($name).ExtendedProperty('System.AppUserModel.ID')
        if ([string]$savedId -cne $appId) { throw 'Failed to verify Lab identity.' }
    }
    $saved = $shell.CreateShortcut($path)
    if ($saved.TargetPath -ne $exe -or $saved.Arguments -cne $cfg.arguments -or
        ($cfg.lab -and $saved.IconLocation -ne "$icon,0")) {
        throw 'Failed to verify shortcut.'
    }
    Write-Output "Installed $path"
    $installed++
}
if (!$cfg.remove -and !$installed) { throw 'No available Boxa T3 shortcut location.' }
"""


def launcher():
    script = t3.ROOT / "docker-run.sh"
    command = shutil.which("boxa")
    if command and Path(command).resolve() == script:
        return Path(command).absolute()
    if not os.access(script, os.X_OK):
        raise RuntimeError("The Boxa launcher is missing or not executable.")
    return script


def lab_dir():
    return Path.home() / ".local/state/boxa/t3-host-lab"


def lab_icon():
    """Package the pinned client's PNGs in an ICO container, without another download."""
    client = lab_dir() / ("runtime-" + t3.VERSION) / "client"
    entries = bytearray(struct.pack("<HHH", 0, 1, 3))
    images = bytearray()
    for size, name in [(16,"favicon-16x16"), (32,"favicon-32x32"), (192,"icon-192x192")]:
        png = (client / (name + ".png")).read_bytes()
        if len(png) > 300000 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Unexpected T3 icon")
        entries.extend(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png), 54 + len(images)))
        images.extend(png)
    return base64.b64encode(entries + images).decode("ascii")


def windows(command, lab=False, remove=False):
    distro = os.environ.get("WSL_DISTRO_NAME")
    shell = shutil.which("powershell.exe")
    if not distro or not shell:
        raise RuntimeError("Run in WSL with Windows interop enabled, or use 'boxa t3 install --no-shortcut'.")
    user = pwd.getpwuid(os.getuid()).pw_name
    arguments = sp.list2cmdline(["--distribution", distro, "--user", user,
                                 "--exec", str(command), "t3", "--lab" if lab else "--web"])
    options = {"arguments": arguments, "lab":lab, "remove":remove}
    script = WINDOWS_SHORTCUTS
    if lab and not remove:
        prefs = json.loads((lab_dir() / "desktop.json").read_text())
        options.update(icon=lab_icon(), chrome=prefs.get("windowsBrowser") == "chrome-app")
        helper = t3.ROOT / "scripts/t3-host-lab/windows-lab.ps1"
        script = "$ErrorActionPreference = 'Stop'\n" + helper.read_text(encoding="ascii") + "\n" + script
    result = sp.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                    input=json.dumps(options).encode("ascii"), stdout=sp.PIPE, timeout=30, check=False)
    print(result.stdout.decode("utf-8", "replace").strip())
    if result.returncode:
        raise RuntimeError("Windows shortcut installation failed.")


def desktop_exec(command, lab=False):
    # The desktop file parser unescapes backslashes before parsing Exec.
    value = str(command)
    if any(ord(c) < 32 for c in value):
        raise ValueError("Invalid launcher path")
    value = "".join(("\\" if c in ('"', "\\", "$", chr(96)) else "") + c for c in value)
    return '"' + value.replace("\\", "\\\\").replace("%", "%%") + '" t3 ' + ("--lab" if lab else "--web")


def desktop_directory():
    # A disabled XDG desktop resolves to HOME. Never drop a launcher there.
    tool = shutil.which("xdg-user-dir", path=os.defpath)
    if not tool:
        return None
    result = sp.run([tool, "DESKTOP"], capture_output=True, text=True, timeout=5, check=False)
    folder = Path(result.stdout.rstrip("\n"))
    if (result.returncode or not folder.is_absolute() or folder == Path.home()
            or folder.resolve() != folder or not folder.is_relative_to(Path.home())
            or not folder.is_dir() or folder.stat().st_uid != os.getuid()):
        return None
    return folder


def linux(command, lab=False, remove=False, desktop=False):
    data = Path(os.environ.get("XDG_DATA_HOME") or ".")
    if not data.is_absolute():
        data = Path.home() / ".local/share"
    folder = data / "applications"
    file = folder / ("boxa-t3-lab.desktop" if lab else "boxa-t3.desktop")
    icon = "utilities-terminal"
    if lab:
        icon = str(lab_dir() / ("runtime-" + t3.VERSION) / "client/icon-192x192.png")
        if any(ord(c) < 32 for c in icon):
            raise ValueError("Invalid Lab icon path")
        icon = icon.replace("\\", "\\\\")
    content = "\n".join([
        "[Desktop Entry]", "Version=1.0", "Type=Application", "Name=Boxa T3" + (" Lab" if lab else ""),
        "Comment=Open the local T3 Code web client for Boxa projects",
        "Exec=" + desktop_exec(command,lab), "Icon=" + icon,
        *(["StartupWMClass=boxa-t3-lab"] if lab else []),
        "Terminal=false", "Categories=Development;", "Keywords=Boxa;T3;Codex;Claude;",
        MARKER, "",
    ])
    destination = desktop_directory() if lab and (desktop or remove) else None
    if desktop and not destination:
        raise RuntimeError("Enable an XDG Desktop folder under HOME or omit --desktop.")
    linux_entry(file, content, remove, 0o644)
    if destination:
        linux_entry(destination / file.name, content, remove, 0o755)


def linux_entry(file, content, remove, mode):
    folder = file.parent
    if remove:
        if (folder.resolve()==folder and file.is_file() and not file.is_symlink()
                and file.read_text()==content):
            file.unlink()
        return
    folder.mkdir(parents=True, exist_ok=True)
    if file.is_symlink() or (file.exists() and
            (not file.is_file() or MARKER not in file.read_text().splitlines())):
        raise RuntimeError(f"Unmanaged launcher exists at {file}. Kept the original.")
    if file.exists() and file.read_text() == content and stat.S_IMODE(file.stat().st_mode) == mode:
        print(f"Ready {file}")
        return
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        target = Path(tmp) / file.name
        target.write_text(content, encoding="utf-8")
        target.chmod(mode)
        target.replace(file)
    print(f"Installed {file}")


def install(argv):
    parser = argparse.ArgumentParser(prog="boxa t3 install", description=__doc__)
    parser.add_argument("--no-shortcut", action="store_true", help="prepare just the T3 runtime")
    parser.add_argument("--lab", action="store_true", help="prepare the separate host Lab and its own launcher")
    parser.add_argument("--browser", choices=("system", "chrome-app"),
                        help="select the Lab browser (fresh desktop installs prefer Chrome or Chromium)")
    parser.add_argument("--desktop", action="store_true", help="also install an XDG Desktop launcher on Linux")
    args = parser.parse_args(argv)
    if (args.desktop or args.browser) and (not args.lab or args.no_shortcut):
        parser.error("--desktop and --browser require --lab with shortcuts")
    if args.desktop and t3.is_wsl():
        parser.error("WSL already creates a Windows desktop shortcut. Omit --desktop.")
    if sys.version_info < (3, 9):  # noqa: UP036 - give older hosts an install hint
        raise RuntimeError("Install Python 3.9 or newer.")
    if os.geteuid() == 0:
        raise RuntimeError("Run 'boxa t3 install' as your normal Boxa user without sudo.")
    missing = [exe for exe in ("curl", "tar", "docker") if not shutil.which(exe)]
    if missing:
        raise RuntimeError("Missing host commands: " + ", ".join(missing))
    if args.lab:
        prepare = [sys.executable, "-I", t3.ROOT / "scripts/t3-host-lab/launch.py", "--prepare"]
        if not args.no_shortcut:
            prepare.extend(["--browser", args.browser or "auto"])
        sp.run(prepare,check=True)
        if not args.no_shortcut:
            if t3.is_wsl():
                windows(launcher(), lab=True)
                print("Pin the Boxa launcher directly from Start.")
            else:
                linux(launcher(), lab=True, desktop=args.desktop)
                if args.desktop:
                    print("If prompted, choose Allow Launching on the desktop entry.")
        print("Lab preferences:", lab_dir() / "preferences.json")
        print("Lab browser:", lab_dir() / "desktop.json")
        print("Boxa T3 Lab is ready. Run 'boxa t3 --lab'.")
        return
    with t3.lock("t3-release"):
        root = t3.runtime()
        t3_web.prepare_client(root / "client", t3.active_release())
        if not (root / "t3").stat().st_mode & stat.S_IXUSR:
            raise RuntimeError("T3 is not executable. Check its cache permissions.")
        print(f"T3 {t3.active_release()[0]} ready at {root}")
        if not args.no_shortcut:
            (windows if t3.is_wsl() else linux)(launcher())
        with tempfile.NamedTemporaryFile(dir=t3.STATE,delete=False) as flag:
            flag.write(b"Boxa T3 web\n")
        Path(flag.name).replace(t3.STATE/"web-installed")
    print("Run 'boxa t3 --web' to open your projects." if args.no_shortcut else
          "Open Boxa T3 from your application menu or run 'boxa t3 --web'.")


def check_web():
    release = t3.active_release()
    root = t3.release_path(release)
    if not (root/"t3").is_file() or not os.access(root/"t3",os.X_OK):
        raise RuntimeError("Missing web runtime")
    t3_web.prepare_client(root/"client",release)


def clean_cache():
    """Called by build.sh after shutdown and removal of Project Containers."""
    if t3.CACHE.resolve()!=t3.CACHE:
        raise RuntimeError("Refusing redirected T3 cache")
    if t3.CACHE.is_dir():
        for root in t3.CACHE.iterdir():
            if not (root.name==t3.VERSION or re.fullmatch(r"\d+\.\d+\.\d+-[a-f0-9]{64}",root.name)):
                continue
            if root.is_symlink() or not root.is_dir() or root.stat().st_uid!=os.getuid():
                continue
            # Never recursively remove the cache root, backups or a foreign layout.
            if (not (root/"t3").is_file() or (root/"t3").is_symlink()
                    or (root/"client").is_symlink() or not (root/"client/index.html").is_file()
                    or {p.name for p in root.iterdir()} - {"t3","lib","client","node_modules","resource-monitor"}):
                continue
            shutil.rmtree(root)


def clean_web():
    """Only disposable web state. Leave mounted releases and private Lab data alone."""
    state = t3.STATE
    if state.resolve()!=state:
        raise RuntimeError("Refusing redirected T3 state")
    for path in state.glob("boxa-*.json"):
        if path.is_symlink() or not path.is_file() or path.stat().st_size>512:
            continue
        try:
            value = json.loads(path.read_text())
        except ValueError:
            continue
        if (isinstance(value,dict) and set(value)=={"cid","port"}
                and isinstance(value["port"],int) and re.fullmatch("[a-f0-9]{64}",str(value["cid"]))):
            path.unlink()
    for name in ("web-installed","web.key","release.json"):
        path = state/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size>1024:
            continue
        if name=="web-installed" and path.read_bytes()!=b"Boxa T3 web\n":
            continue
        if name=="web.key" and path.stat().st_size!=32:
            continue
        if name=="release.json":
            try:
                release = json.loads(path.read_text())
                if not isinstance(release,dict) or set(release)!={"version","sha256"}:
                    continue
                t3.release_path((release["version"],release["sha256"]))
            except (TypeError, ValueError, RuntimeError):
                continue
        path.unlink()
    for folder in {state,t3.redirect_dir()}:
        for name in ("open-web.html","open-pair.html","open-lab.html"):
            t3.clean_redirect(folder/name)


def uninstall():
    failures = []
    def attempt(label, operation, *args, **kwargs):
        try:
            operation(*args, **kwargs)
            return True
        except (OSError,ValueError,RuntimeError,sp.SubprocessError) as err:
            failures.append(label)
            print("T3 cleanup skipped",label,type(err).__name__,file=sys.stderr)
            return False

    lab = Path.home()/".local/state/boxa/t3-host-lab"
    if not (lab.exists() or t3.STATE.exists() or t3.CACHE.exists()):
        return True
    stopped = True
    for option, marker in (("--stop-lab",lab/"host.pid"),("--stop-web",t3.STATE/"web.key")):
        if marker.exists():
            if marker.resolve()!=marker:
                failures.append(option)
                stopped = False
            elif not attempt(option,sp.run,[sys.executable,"-I",t3.ROOT/"scripts/t3.py",option],
                             stdin=sp.DEVNULL,timeout=25,check=True):
                stopped = False
    for is_lab in (False,True):
        attempt("Lab shortcut" if is_lab else "web shortcut",
                lambda lab=is_lab: (windows if t3.is_wsl() else linux)(launcher(),lab=lab,remove=True))
    if stopped:
        attempt("web state",clean_web)
    else:
        print("Keeping T3 cache and state because shutdown was not confirmed.",file=sys.stderr)
    print("Private T3 Lab history and preferences are retained.")
    return not failures


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-web"]:
        check_web()
    elif sys.argv[1:] == ["--uninstall"]:
        sys.exit(0 if uninstall() else 1)
    elif sys.argv[1:] == ["--clean-cache"]:
        clean_cache()
    else:
        raise SystemExit("Use boxa t3 install")
