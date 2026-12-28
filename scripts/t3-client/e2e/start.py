"""Starts the Lab like launch.py --json, but with the packaged client next to the same server.

A stand-in for the product installer: launch.py only gets another server directory. The rest (setup,
picker, history, locks, --stop) is the real one."""
import html
import json
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

HOME = Path.home()
sys.path[:0] = ["/w", str(HOME / ".local/share/boxa/scripts/t3-host-lab")]
import launch
import preferences

import pack

TRUST = json.loads(Path("/w/release/trust.json").read_text())
PACKAGE = Path("/w/release", TRUST["archive"])
SERVER = Path(f"/w/t3-{launch.t3.VERSION}-linux-x64.tar.gz")


def need(ok, why):
    if not ok:
        raise RuntimeError(why)


def install(dest):
    need(pack.sha256(PACKAGE) == TRUST["archiveSha256"], "The package is not the one in trust.json")
    need(pack.sha256(SERVER) == TRUST["serverSha256"] == launch.t3.SHA256, "Another server than the package's")
    with tempfile.TemporaryDirectory(dir=launch.LAB) as tmp:
        with tarfile.open(SERVER) as tar:
            tar.extractall(tmp)  # both digests were checked above
        root = Path(tmp, "t3-linux-x64")
        shutil.rmtree(root / "client")
        with tarfile.open(PACKAGE) as tar:
            tar.extractall(root / "package")
        (root / "package/client").rename(root / "client")
        files = pack.manifest(root / "client")
        need(pack.client_digest(files["files"]) == TRUST["clientDigest"], "Another client than in trust.json")
        need(files == json.loads((root / "package/manifest.json").read_text()), "Not the files of the manifest")
        root.rename(dest)


def packaged_runtime():
    dest = launch.LAB / "packaged"
    if not dest.exists():
        install(dest)
    lab = preferences.load()
    look = ("showBranch", "showUsageLimits", "showContextWindow", "showRemaining", "keepComposerContext")
    settings = {"claudeContextDisplayLimit": lab["claudeContextDisplayLimit"],
                "look": {name: lab[name] for name in look}, "send": {
        "picker": "http://127.0.0.1:39831", "boxaRuntimeMode": lab["boxaRuntimeMode"],
        "hostComposerMode": preferences.desktop()["hostComposerMode"]}}
    with tarfile.open(PACKAGE) as tar:
        page = tar.extractfile("client/index.html").read()
    need(page.count(b"</head>") == 1, "Another page than expected")
    tag = f'<meta name="boxa-lab" content="{html.escape(json.dumps(settings))}">\n'.encode()
    (dest / "client/index.html").write_bytes(page.replace(b"</head>", tag + b"</head>"))
    return dest / "t3"


launch.private_runtime = packaged_runtime
launch.main()
