#!/usr/bin/env python3
"""Print release.json without the client's digest, which pack.py adds. Every value comes from its pin."""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
pins = dict(line.split("=", 1) for line in (HERE / "pins.env").read_text().splitlines()
            if re.match("[A-Z]", line))
lab = (HERE.parent / "t3.py").read_text()
version, server = (re.search(rf'^{name} = "(.+)"$', lab, re.MULTILINE)[1] for name in ("VERSION", "SHA256"))
if version != pins["T3_VERSION"]:
    raise SystemExit(f"scripts/t3.py has T3 {version}, pins.env {pins['T3_VERSION']}")


def listed(paths):
    return [{"path": str(path.relative_to(HERE)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in paths]


# Tests lie beside the modules and do not reach the bundle.
modules = [path for path in sorted((HERE / "modules").rglob("*"))
           if path.is_file() and ".test." not in path.name and "testing" not in path.parts]
print(json.dumps({
    "release": pins["RELEASE"],
    "t3": {"version": version, "commit": pins["T3_COMMIT"], "serverSha256": server,
           "serverTreeSha256": pins["T3_SERVER_TREE_SHA256"]},
    "modules": sorted(path.name for path in (HERE / "modules").iterdir() if path.is_dir()),
    "inputs": {
        "lockfile": pins["T3_LOCKFILE_SHA256"], "node": pins["NODE_VERSION"], "nodeSha256": pins["NODE_SHA256"],
        "pnpm": pins["PNPM_VERSION"], "modules": listed(modules),
        "patches": listed(sorted((HERE / "patches").glob("*.patch"))),
        "settings": {name.removeprefix("BUILD_"): value for name, value in pins.items() if name.startswith("BUILD_")},
        "connect": ".env.example of the source",
        "recipe": listed([HERE / "pins.env", HERE / "steps.sh"]),
    },
}, indent=2))
