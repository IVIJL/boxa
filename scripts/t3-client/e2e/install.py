"""The owner's commands around the web client, with the real package and the official server: refusals, a
killed and a damaged install, repeat, preferences and the return. Leaves the package installed."""
import hashlib
import html
import json
import re
import signal
import subprocess as sp
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
SCRIPTS = HOME / ".local/share/boxa/scripts"
LAB = HOME / ".local/state/boxa/t3-host-lab"
CLIENTS = LAB / "web-client"
PACKAGE, = Path("/w/release").glob("*.tar.gz")
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print("  ok  " if ok else "  FAIL", name, f"| {detail}" if detail != "" else "", flush=True)


def boxa(*args, code=0, tool="t3.py"):
    """What `boxa t3 ...` runs. Returns its output, or the last lines of it for a wrong exit code."""
    started = time.monotonic()
    done = sp.run([sys.executable, "-IB", SCRIPTS / tool, *args], capture_output=True, text=True, stdin=sp.DEVNULL)
    text = (done.stdout + done.stderr).strip()
    print(f"      {time.monotonic() - started:4.1f} s  boxa t3 {' '.join(map(str, args))}: {text.splitlines()[-1][:160] if text else ''}")
    if done.returncode != code or "Traceback" in text:
        check(f"exit code {code}", False, f"{done.returncode} {text[-600:]}")
    return text


def files(folder):
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    return {str(path): (path.stat().st_mtime_ns, digest(path)) for path in sorted(folder.rglob("*")) if path.is_file()}


def bytes_only(state):
    return {path: digest for path, (_, digest) in state.items()}


def page():
    """The client the browser would get, and the preferences in its page."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:39830/", timeout=3) as answer:
            text = answer.read().decode()
    except OSError:
        return "nothing", None
    tag = re.search(r'<meta name="boxa-lab" content="([^"]*)">', text)
    kind = "both" if tag and "importmap" in text else "new" if tag else "compiled" if "importmap" in text else "plain T3"
    return kind, tag and json.loads(html.unescape(tag[1]))


def start():
    boxa("--lab", "--json")
    return page()


def threads():
    return sp.check_output([sys.executable, "-c", "import sqlite3, sys; print(sorted(sqlite3.connect(sys.argv[1])"
                            ".execute('select thread_id, title from projection_threads')))",
                            LAB / "data/userdata/statev2.sqlite"], text=True)


runtime = next(LAB.glob("runtime-*"))
known = threads()
check("the compiled client is the default", "compiled one. No new client" in boxa("--lab-client", "status"))
compiled = files(runtime)
data = files(LAB / "data")

broken = HOME / "broken.tar.gz"
broken.write_bytes(PACKAGE.read_bytes()[:-1000])
check("an incomplete package is refused", "is not the package" in boxa("--lab-client", broken, code=1))
for seconds in (.7, 2, 4):
    process = sp.Popen([sys.executable, "-IB", SCRIPTS / "t3.py", "--lab-client", PACKAGE], stdout=sp.DEVNULL)
    time.sleep(seconds)
    process.send_signal(signal.SIGKILL)
    check(f"killed after {seconds} s it selects nothing", process.wait() < 0 and not (CLIENTS / "selected.json").exists(),
          [path.name for path in CLIENTS.glob("*")])
check("the compiled Lab and its data are unchanged", files(runtime) == compiled and files(LAB / "data") == data)
check("the compiled client starts after that", start()[0] == "compiled")
check("a running Lab refuses the switch", "Lab is running" in boxa("--lab-client", PACKAGE, code=1) and page()[0] == "compiled")
boxa("--stop-lab")

data = files(LAB / "data")
check("installed", "the new one" in boxa("--lab-client", PACKAGE))
name = json.loads((CLIENTS / "selected.json").read_text())["installed"]
check("no leftovers", sorted(path.name for path in CLIENTS.iterdir()) == [name, "selected.json"])
installed = files(CLIENTS)
boxa("--lab-client", PACKAGE)
check("a repeated install changes nothing", files(CLIENTS) == installed)
check("the compiled Lab and its data are unchanged by the install", files(runtime) == compiled and files(LAB / "data") == data)

kind, first = start()
check("the new client with the preferences", kind == "new" and first["look"]["showBranch"] is True, first)
check("the same threads", threads() == known)
check("a running Lab refuses the return", "Lab is running" in boxa("--lab-client", "compiled", code=1) and page()[0] == "new")
boxa("--stop-lab")
preferences = LAB / "preferences.json"
original = preferences.read_text()
preferences.write_text(json.dumps({**json.loads(original), "showBranch": False}))
kind, second = start()
check("a changed preference is there at the next start", kind == "new" and second["look"].pop("showBranch") is False
      and first["look"].pop("showBranch") and second == first)
boxa("--stop-lab")
preferences.write_text(original)
own = f"{CLIENTS}/{name}/client/index.html"
check("without an install", {p: s for p, s in files(CLIENTS).items() if p != own} == {p: s for p, s in installed.items() if p != own})

text = boxa("install", "--lab", "--no-shortcut")
check("a refresh of the compiled client keeps the choice", "the new one" in text and "compiled" in text)
boxa("--check-install", tool="t3-host-lab/launch.py")

asset = next(path for path in sorted((CLIENTS / name / "client/assets").glob("ChatView-*.js")))
content = asset.read_bytes()
asset.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
check("a damaged new client does not start", "damaged" in boxa("--lab", "--json", code=1) and page()[0] == "nothing")
boxa("--check-install", code=1, tool="t3-host-lab/launch.py")
check("a refresh says what to do", "--lab-client compiled" in boxa("install", "--lab", "--no-shortcut", code=1))
check("the return works", "compiled one" in boxa("--lab-client", "compiled"))
boxa("--check-install", tool="t3-host-lab/launch.py")
check("a damaged client is not selected again", "damaged" in boxa("--lab-client", "new", code=1))
check("the compiled client with the same threads", start()[0] == "compiled" and threads() == known)
boxa("--stop-lab")
check("the compiled client is the same byte for byte", bytes_only(files(runtime)) == bytes_only(compiled))
check("the package repairs it", "the new one" in boxa("--lab-client", PACKAGE) and start()[0] == "new")
boxa("--stop-lab")
boxa("--lab-client", "compiled")
check("selected again without the package", "the new one" in boxa("--lab-client", "new"))
sys.exit(bool(failed))
