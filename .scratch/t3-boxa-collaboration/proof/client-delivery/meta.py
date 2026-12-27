#!/usr/bin/env python3
"""Print release.json without its digest: meta.py PROOF_DIR. Every value comes from where it is pinned."""
import hashlib
import json
import re
import sys
from pathlib import Path

RELEASE = "0.1.18-boxa.1"

proof = Path(sys.argv[1]).resolve()
here = Path(__file__).resolve().parent
lab = (here.parents[3] / "scripts/t3.py").read_text()
version, server = (re.search(rf'^{name} = "(.+)"$', lab, re.M)[1] for name in ("VERSION", "SHA256"))
assert RELEASE.startswith(version + "-"), "the Lab is pinned to another T3"

steps = (proof / "fork-context/steps.sh").read_text()
pins = dict(re.findall(r"^ +(\w+)=(\S+)$", steps.split(f"  {version})")[1].split(";;")[0], re.M))
pnpm = re.search(r"pnpm@(\S+)", steps)[1]


def listed(directory, *patterns):
    """Local inputs that reach the bundle, in the order they are applied."""
    paths = [path for pattern in patterns for path in sorted((proof / directory).glob(pattern))]
    return [{"path": str(path.relative_to(proof)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in paths if path.is_file() and ".test." not in path.name and "testing" not in path.parts]


patches = [entry for name in ("fork-context", "fork-send")
           for entry in listed(name, "0.1.16/module/**/*", f"{version}/module.patch", f"{version}/integration.patch")]
settings = dict(line.split("=", 1) for line in (here / "release.env").read_text().splitlines()
                if re.match("[A-Z]", line))
print(json.dumps({
    "release": RELEASE,
    "t3": {"version": version, "commit": pins["commit"], "serverSha256": server},
    "modules": ["threadContext", "send"],
    "inputs": {"lockfile": pins["lock"], "node": pins["node"], "nodeSha256": pins["node_sha"], "pnpm": pnpm,
               "patches": patches, "settings": settings, "connect": ".env.example of the source",
               "recipe": [{"path": str((here / name).relative_to(proof)),
                           "sha256": hashlib.sha256((here / name).read_bytes()).hexdigest()}
                          for name in ("steps.sh", "release.env")]},
}, indent=2))
